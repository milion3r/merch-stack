"""System B — Self-healing utilities: Circuit Breaker, Retry, Lock, Health."""
import time
import logging
import psycopg2
from typing import Callable, Any

from ..config import (
    CB_FAILURE_THRESHOLD, CB_RECOVERY_SECONDS, CB_CAPTCHA_MULTIPLIER,
    ORCHESTRATOR_LOCK_ID, DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD,
    OPENCLAW_API_URL, OPENCLAW_API_TOKEN, AI_GATEWAY_URL,
)

logger = logging.getLogger(__name__)


class CircuitBreaker:
    """Circuit breaker — stops requests after too many failures."""

    def __init__(self):
        self.failure_threshold = CB_FAILURE_THRESHOLD
        self.recovery_sec = CB_RECOVERY_SECONDS
        self._failures = 0
        self._last_fail = 0.0
        self._state = "closed"

    @property
    def state(self) -> str:
        if self._state == "open":
            if time.time() - self._last_fail > self.recovery_sec:
                self._state = "half_open"
        return self._state

    @property
    def is_open(self) -> bool:
        return self.state == "open"

    def success(self):
        self._failures = 0
        self._state = "closed"

    def failure(self, is_captcha: bool = False):
        self._failures += 1
        self._last_fail = time.time()
        if is_captcha:
            self._state = "open"
            self.recovery_sec = CB_RECOVERY_SECONDS * CB_CAPTCHA_MULTIPLIER
            logger.warning(f"⚡ Circuit OPEN (CAPTCHA) — wait {self.recovery_sec}s")
        elif self._failures >= self.failure_threshold:
            self._state = "open"
            self.recovery_sec = CB_RECOVERY_SECONDS
            logger.warning(f"⚡ Circuit OPEN (failures={self._failures}) — wait {self.recovery_sec}s")

    def reset(self):
        self._failures = 0
        self._state = "closed"
        self.recovery_sec = CB_RECOVERY_SECONDS


# Global circuit breaker
circuit = CircuitBreaker()


def retry_with_backoff(
    fn: Callable, max_retries: int = 3, base_delay: float = 5.0,
    on_captcha: Callable = None,
) -> Any:
    """Execute fn with exponential backoff retry."""
    for attempt in range(max_retries + 1):
        try:
            if circuit.is_open:
                wait = circuit.recovery_sec - (time.time() - circuit._last_fail)
                if wait > 0:
                    logger.info(f"⏳ Circuit open, waiting {wait:.0f}s...")
                    interruptible_sleep(wait)
                    circuit._state = "half_open"

            result = fn()
            circuit.success()
            return result
        except Exception as e:
            err_str = str(e).lower()
            is_captcha = "captcha" in err_str

            if is_captcha:
                circuit.failure(is_captcha=True)
                if on_captcha:
                    on_captcha()
                raise

            circuit.failure()
            if attempt < max_retries:
                delay = base_delay * (2 ** attempt)
                logger.warning(f"🔄 Retry {attempt+1}/{max_retries} in {delay}s: {e}")
                time.sleep(delay)
            else:
                raise


def interruptible_sleep(seconds: float, check_interval: float = 30.0):
    """Sleep in chunks so Prefect worker isn't blocked."""
    remaining = seconds
    while remaining > 0:
        chunk = min(remaining, check_interval)
        time.sleep(chunk)
        remaining -= chunk


def acquire_lock() -> tuple:
    """Acquire PostgreSQL advisory lock. Returns (conn, acquired)."""
    conn = psycopg2.connect(
        host=DB_HOST, port=DB_PORT, dbname=DB_NAME,
        user=DB_USER, password=DB_PASSWORD,
    )
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute("SELECT pg_try_advisory_lock(%s)", (ORCHESTRATOR_LOCK_ID,))
    acquired = cur.fetchone()[0]
    if not acquired:
        conn.close()
        return None, False
    return conn, True


def release_lock(conn):
    """Release advisory lock and close connection."""
    if conn:
        try:
            conn.cursor().execute(
                "SELECT pg_advisory_unlock(%s)", (ORCHESTRATOR_LOCK_ID,)
            )
        except Exception:
            pass
        finally:
            try:
                conn.close()
            except Exception:
                pass


def health_check() -> dict:
    """Check all system components. Returns HealthStatus dict."""
    import requests

    status = {
        "openclaw_ok": False, "db_ok": False, "ai_ok": False,
        "circuit_breaker_state": circuit.state,
    }

    # DB check
    try:
        with psycopg2.connect(
            host=DB_HOST, port=DB_PORT, dbname=DB_NAME,
            user=DB_USER, password=DB_PASSWORD,
            connect_timeout=5,
        ) as conn:
            conn.cursor().execute("SELECT 1")
            status["db_ok"] = True
    except Exception as e:
        logger.warning(f"❌ DB health: {e}")

    # OpenClaw check
    try:
        resp = requests.get(
            f"{OPENCLAW_API_URL}/health",
            timeout=10,
        )
        status["openclaw_ok"] = resp.status_code == 200
    except Exception as e:
        logger.warning(f"❌ OpenClaw health: {e}")

    # AI Gateway check
    try:
        resp = requests.get(f"{AI_GATEWAY_URL}/models", timeout=5)
        status["ai_ok"] = resp.status_code == 200
    except Exception as e:
        logger.warning(f"❌ AI health: {e}")

    return status
