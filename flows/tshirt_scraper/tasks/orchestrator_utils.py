"""Shared utilities for orchestrators — lock, scrape_run logging, non-blocking wait."""
import time
import logging
from contextlib import contextmanager
from datetime import datetime
from typing import Optional

from ..db import get_connection

logger = logging.getLogger(__name__)


# ── Distributed Lock (PostgreSQL advisory lock) ──────────────

ORCHESTRATOR_LOCK_ID = 73571  # arbitrary unique ID for t-shirt orchestrator

@contextmanager
def orchestrator_lock(lock_name: str = "orchestrator"):
    """PostgreSQL advisory lock — tylko jeden orchestrator naraz.
    
    Jeśli lock jest zajęty, yield False (nie blokuj, po prostu skip).
    """
    conn = None
    acquired = False
    try:
        from ..config import DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD
        import psycopg2
        conn = psycopg2.connect(
            host=DB_HOST, port=DB_PORT, dbname=DB_NAME,
            user=DB_USER, password=DB_PASSWORD,
        )
        conn.autocommit = True
        cur = conn.cursor()
        # pg_try_advisory_lock — non-blocking, returns true/false
        cur.execute("SELECT pg_try_advisory_lock(%s)", (ORCHESTRATOR_LOCK_ID,))
        acquired = cur.fetchone()[0]
        if not acquired:
            logger.warning(f"[{lock_name}] Lock zajęty — inny orchestrator działa, pomijam cykl")
        yield acquired
    except Exception as e:
        logger.error(f"Advisory lock error: {e}")
        yield False
    finally:
        if acquired and conn:
            try:
                cur = conn.cursor()
                cur.execute("SELECT pg_advisory_unlock(%s)", (ORCHESTRATOR_LOCK_ID,))
            except Exception:
                pass
        if conn:
            try:
                conn.close()
            except Exception:
                pass


# ── Scrape Run Logging ────────────────────────────────────────

def log_orchestrator_cycle(orchestrator_name: str, action: str, marketplace: str = None) -> int:
    """Loguj start cyklu orchestratora jako scrape_run. Zwraca run_id."""
    from ..db import log_scrape_run
    return log_scrape_run(
        run_type=f"{orchestrator_name}:{action}",
        marketplace=marketplace,
        source=orchestrator_name,
    )


def finish_orchestrator_cycle(run_id: int, products: int = 0, keywords: int = 0,
                               duration_sec: int = 0, success: bool = True, error: str = None):
    """Zakończ cykl orchestratora."""
    from ..db import finish_scrape_run
    finish_scrape_run(
        run_id=run_id,
        products_found=products,
        products_with_bsr=keywords,  # reuse column for keywords count
        duration_seconds=duration_sec,
        status="completed" if success else "failed",
        error=error,
    )


# ── Non-blocking Wait ────────────────────────────────────────

def interruptible_sleep(seconds: int, check_interval: int = 30):
    """Sleep w krótkich interwałach — pozwala workerowi obsłużyć cancellation.
    
    Zamiast time.sleep(300) które blokuje worker na 5 minut,
    śpimy w kawałkach po 30s.
    """
    remaining = seconds
    while remaining > 0:
        chunk = min(remaining, check_interval)
        time.sleep(chunk)
        remaining -= chunk


# ── Recently Scraped Check ────────────────────────────────────

def get_recently_scraped_keywords(hours: int = 4) -> set[str]:
    """Zwróć keywords scrapowane w ostatnich N godzinach (unikaj duplikatów)."""
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT DISTINCT run_type FROM scrape_runs
            WHERE started_at > NOW() - INTERVAL '%s hours'
            AND status = 'completed'
            AND run_type LIKE '%%:scrape_new'
        """, (hours,))
        # Extract keywords from error_message/notes if stored there
        # For now, return empty — will be populated as runs are logged
        return set()


# ── Quality Gate Integration ──────────────────────────────────

def check_quality_flag() -> bool:
    """Sprawdź czy ostatni quality gate ustawił needs_rescrape=true."""
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT error_message FROM scrape_runs
            WHERE error_message LIKE '%%QUALITY%%needs_rescrape%%true%%'
            AND started_at > NOW() - INTERVAL '24 hours'
            ORDER BY started_at DESC LIMIT 1
        """)
        row = cur.fetchone()
        return row is not None
