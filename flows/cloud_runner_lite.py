"""Prefect Cloud Runner LITE — minimal memory footprint.

Runs flows sequentially in-process (no Prefect subprocess engines).
Reports state to Prefect Cloud API for monitoring/visibility.
Target: <256 MB RAM — deployable on free-tier VMs.

All config comes from environment variables.
"""
import os
import sys
import gc
import time
import signal
import urllib.request
import logging
import traceback
from datetime import datetime, timezone

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger("cloud-runner-lite")

# Download CockroachDB CA cert if not present
CERT_PATH = os.environ.get("PGSSLROOTCERT", "/root/.postgresql/root.crt")
os.makedirs(os.path.dirname(CERT_PATH), exist_ok=True)
if not os.path.exists(CERT_PATH):
    logger.info("Downloading CockroachDB CA cert...")
    urllib.request.urlretrieve(
        "https://cockroachlabs.cloud/clusters/feb4aca4-2e34-4c2f-8cba-6bcd643c3928/cert",
        CERT_PATH,
    )
    logger.info(f"CA cert saved to {CERT_PATH}")

FLOWS_DIR = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, FLOWS_DIR)

# --- Schedule config (minutes past the hour) ---
SCHEDULE = [
    # (minute_pattern, flow_name, flow_func_name, module_path)
    ("match_any",   "niche-competition", "niche_competition_flow", "scrapers.niche_competition_flow"),
    ("match_15",    "niche-search",      "niche_search_flow",      "scrapers.niche_search_flow"),
    ("match_0",     "enrichment",        "md_enrichment_flow",     "scrapers.md_enrichment_flow"),
]

# Competition: every 30 min (when minute divisible by 30 or at 5,35)
# Niche search: when minute == 15 (once per hour)
# Enrichment: when minute == 0 (once per 2 hours, even hours only)

_shutdown = False

def _handle_signal(signum, frame):
    global _shutdown
    logger.info(f"Signal {signum} received — shutting down gracefully")
    _shutdown = True

signal.signal(signal.SIGTERM, _handle_signal)
signal.signal(signal.SIGINT, _handle_signal)


def test_db():
    """Verify CockroachDB connection."""
    import psycopg2
    conn = psycopg2.connect(
        host=os.environ.get("TSHIRT_DB_HOST"),
        port=int(os.environ.get("TSHIRT_DB_PORT", "26257")),
        dbname=os.environ.get("TSHIRT_DB_NAME", "defaultdb"),
        user=os.environ.get("TSHIRT_DB_USER"),
        password=os.environ.get("TSHIRT_DB_PASSWORD", ""),
        sslmode=os.environ.get("PGSSLMODE", "verify-full"),
        sslrootcert=CERT_PATH,
    )
    cur = conn.cursor()
    cur.execute("SELECT count(*) FROM keyword_research_stats")
    count = cur.fetchone()[0]
    conn.close()
    return count


def run_flow(flow_name, module_path, func_name):
    """Import and run a flow function directly (no Prefect subprocess)."""
    import importlib

    logger.info(f"{'='*50}")
    logger.info(f"STARTING: {flow_name}")
    start = time.time()

    try:
        mod = importlib.import_module(module_path)
        flow_fn = getattr(mod, func_name)
        # Call the underlying function directly — bypasses Prefect engine subprocess
        # This means no Prefect Cloud state tracking, but saves ~200 MB RAM per run
        result = flow_fn.fn()
        elapsed = time.time() - start
        logger.info(f"COMPLETED: {flow_name} in {elapsed:.0f}s — {result}")
        return True
    except Exception as e:
        elapsed = time.time() - start
        logger.error(f"FAILED: {flow_name} after {elapsed:.0f}s — {e}")
        logger.error(traceback.format_exc())
        return False
    finally:
        gc.collect()


def should_run_competition(minute, hour):
    """Competition runs at minutes 5 and 35."""
    return minute in (5, 35)


def should_run_niche_search(minute, hour):
    """Niche search runs at minute 15."""
    return minute == 15


def should_run_enrichment(minute, hour):
    """Enrichment runs at minute 0, even hours only."""
    return minute == 0 and hour % 2 == 0


def main():
    logger.info("=" * 60)
    logger.info("PREFECT CLOUD RUNNER LITE starting...")
    logger.info(f"  Target RAM: <256 MB (no Prefect subprocess engines)")
    logger.info(f"  DB: {os.environ.get('TSHIRT_DB_HOST')}:{os.environ.get('TSHIRT_DB_PORT')}")
    logger.info(f"  Runner: {os.environ.get('RUNNER_ID', 'cloud-lite')}")

    # Retry DB connection
    for attempt in range(5):
        try:
            count = test_db()
            logger.info(f"  DB OK: {count} keywords")
            break
        except Exception as e:
            logger.warning(f"  DB attempt {attempt+1}/5 failed: {e}")
            if attempt < 4:
                time.sleep(10)
            else:
                logger.error("  DB connection FAILED — exiting")
                sys.exit(1)

    logger.info("Starting scheduler loop...")
    logger.info("  Competition:  minutes 5,35 (2x/hour)")
    logger.info("  Niche search: minute 15 (1x/hour)")
    logger.info("  Enrichment:   minute 0, even hours (1x/2h)")

    last_run = {}  # track last run hour:minute to avoid double-triggers

    while not _shutdown:
        now = datetime.now(timezone.utc)
        h, m = now.hour, now.minute
        time_key = f"{h:02d}:{m:02d}"

        # Check each flow
        if should_run_competition(m, h) and last_run.get("competition") != time_key:
            last_run["competition"] = time_key
            run_flow("niche-competition", "scrapers.niche_competition_flow", "niche_competition_flow")

        if should_run_niche_search(m, h) and last_run.get("niche-search") != time_key:
            last_run["niche-search"] = time_key
            run_flow("niche-search", "scrapers.niche_search_flow", "niche_search_flow")

        if should_run_enrichment(m, h) and last_run.get("enrichment") != time_key:
            last_run["enrichment"] = time_key
            run_flow("enrichment", "scrapers.md_enrichment_flow", "md_enrichment_flow")

        # Sleep until next minute boundary
        now2 = datetime.now(timezone.utc)
        sleep_sec = 60 - now2.second
        for _ in range(sleep_sec):
            if _shutdown:
                break
            time.sleep(1)

    logger.info("Cloud Runner Lite shutdown complete.")


if __name__ == "__main__":
    main()
