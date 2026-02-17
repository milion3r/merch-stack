"""Dynamic workflow settings stored in PostgreSQL.

Flows read settings from DB instead of hardcoded values.
Dashboard at :5558 provides UI to change them.
"""
import logging
from contextlib import contextmanager

import psycopg2
import psycopg2.extras

from .config import DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD

logger = logging.getLogger(__name__)

_conn_cache = None


def _get_conn():
    global _conn_cache
    if _conn_cache is None or _conn_cache.closed:
        _conn_cache = psycopg2.connect(
            host=DB_HOST, port=DB_PORT, dbname=DB_NAME,
            user=DB_USER, password=DB_PASSWORD,
        )
        _conn_cache.autocommit = True
    return _conn_cache


def init_settings_table():
    """Create workflow_settings table if not exists and seed defaults."""
    conn = _get_conn()
    with conn.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS workflow_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                description TEXT,
                category TEXT DEFAULT 'general',
                updated_at TIMESTAMPTZ DEFAULT NOW()
            );
        """)

        # Seed defaults (ON CONFLICT DO NOTHING — don't overwrite user changes)
        defaults = [
            # MD Enrichment
            ("bsr_skip_threshold", "1200000", "Skip products with BSR above this value", "enrichment"),
            ("bsr_skip_consecutive", "3", "Skip rest of BKW after N consecutive high-BSR products", "enrichment"),
            ("stale_days", "4", "MD data older than this triggers Oxylabs fallback", "enrichment"),
            ("md_batch_concurrency", "10", "Concurrent MD API requests per batch", "enrichment"),
            ("enrichment_pause_seconds", "180", "Pause between enrichment cycles (seconds)", "enrichment"),
            ("process_mode", "skip_high_bsr", "Processing mode: 'all' or 'skip_high_bsr'", "enrichment"),

            # Auto-research rule
            ("auto_research_enabled", "true", "Auto-queue keyword research for low-BSR products", "auto_research"),
            ("auto_research_bsr_threshold", "500000", "BSR threshold for auto keyword research", "auto_research"),

            # Keyword Research
            ("keyword_pause_seconds", "120", "Pause between keyword research cycles (seconds)", "keyword"),
            ("min_quota_to_continue", "500", "Stop if monthly API quota drops below this", "keyword"),
            ("price_min", "13.39", "Amazon search price filter minimum", "keyword"),
            ("price_max", "23.00", "Amazon search price filter maximum", "keyword"),
            ("bestseller_pages", "3", "Number of bestseller pages to scrape per keyword", "keyword"),
            ("auto_approve_threshold", "1000", "Auto-approve keywords with fewer results than this", "keyword"),

            # Snowball
            ("snowball_min_words", "3", "Minimum words in snowball phrases", "snowball"),
            ("snowball_max_words", "5", "Maximum words in snowball phrases", "snowball"),
            ("snowball_tier_a_max_bsr", "100000", "BSR ceiling for Tier A (proven sellers)", "snowball"),
            ("snowball_tier_b_max_bsr", "500000", "BSR ceiling for Tier B", "snowball"),
            ("snowball_tier_c_max_bsr", "800000", "BSR ceiling for Tier C", "snowball"),
        ]

        for key, value, desc, cat in defaults:
            cur.execute("""
                INSERT INTO workflow_settings (key, value, description, category)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (key) DO NOTHING
            """, (key, value, desc, cat))

    logger.info("workflow_settings table initialized with defaults")


def get_setting(key: str, default=None):
    """Get a setting value. Returns string, caller converts type."""
    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute("SELECT value FROM workflow_settings WHERE key = %s", (key,))
            row = cur.fetchone()
            return row[0] if row else default
    except Exception as e:
        logger.warning(f"Failed to read setting '{key}': {e}")
        return default


def get_setting_int(key: str, default: int = 0) -> int:
    """Get setting as integer."""
    val = get_setting(key)
    if val is None:
        return default
    try:
        return int(val)
    except (ValueError, TypeError):
        return default


def get_setting_float(key: str, default: float = 0.0) -> float:
    """Get setting as float."""
    val = get_setting(key)
    if val is None:
        return default
    try:
        return float(val)
    except (ValueError, TypeError):
        return default


def get_setting_bool(key: str, default: bool = False) -> bool:
    """Get setting as boolean."""
    val = get_setting(key)
    if val is None:
        return default
    return val.lower() in ("true", "1", "yes", "on")


def get_all_settings() -> list[dict]:
    """Get all settings for dashboard display."""
    try:
        conn = _get_conn()
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("""
                SELECT key, value, description, category, updated_at
                FROM workflow_settings
                ORDER BY category, key
            """)
            return [dict(r) for r in cur.fetchall()]
    except Exception as e:
        logger.warning(f"Failed to read all settings: {e}")
        return []


def set_setting(key: str, value: str) -> bool:
    """Update a setting value."""
    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE workflow_settings
                SET value = %s, updated_at = NOW()
                WHERE key = %s
            """, (value, key))
            return cur.rowcount > 0
    except Exception as e:
        logger.warning(f"Failed to set setting '{key}': {e}")
        return False
