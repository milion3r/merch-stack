#!/usr/bin/env python3
"""Continuous MD enrichment runner — runs flow in a loop.

Processes keyword research products through MerchDominator/Oxylabs enrichment.
Checks for pending test requests between cycles.
"""
import os
import signal
import sys
import time
import logging
import traceback

import psycopg2

sys.path.insert(0, "/opt/prefect/flows")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("md_enrichment_runner")

PAUSE_BETWEEN_RUNS = 180  # 3 min between cycles (was 900)

DB_URL = os.getenv("TSHIRT_DB_URL", "postgresql://postgres:postgres@postgres:5432/tshirt_db")

shutdown_requested = False


def handle_shutdown(signum, frame):
    global shutdown_requested
    log.info(f"Signal {signum} received, finishing current cycle then stopping...")
    shutdown_requested = True


signal.signal(signal.SIGTERM, handle_shutdown)
signal.signal(signal.SIGINT, handle_shutdown)


def _init_test_requests_table():
    """Create test_requests table if not exists."""
    conn = psycopg2.connect(DB_URL)
    try:
        with conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS test_requests (
                    id TEXT PRIMARY KEY,
                    status TEXT DEFAULT 'pending',
                    test_keyword TEXT DEFAULT '',
                    created_at TIMESTAMPTZ DEFAULT NOW(),
                    started_at TIMESTAMPTZ,
                    finished_at TIMESTAMPTZ
                )
            """)
            conn.commit()
    finally:
        conn.close()


def _check_and_run_test():
    """Check for pending test request and run it. Returns True if a test was executed."""
    conn = psycopg2.connect(DB_URL)
    try:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT id, test_keyword FROM test_requests
                WHERE status = 'pending'
                ORDER BY created_at ASC LIMIT 1
            """)
            row = cur.fetchone()
            if not row:
                return False

            request_id, test_keyword = row
            log.info(f"🧪 TEST REQUEST found: {request_id}")

            cur.execute("""
                UPDATE test_requests SET status = 'running', started_at = NOW()
                WHERE id = %s
            """, (request_id,))
            conn.commit()
    finally:
        conn.close()

    # Run test flow
    try:
        from scrapers.md_enrichment_flow import md_enrichment_flow
        result = md_enrichment_flow(test_mode=True, test_keyword=test_keyword or "")
        log.info(f"🧪 TEST COMPLETE: {result}")
        status = "completed" if "error" not in result else "failed"
    except Exception as e:
        log.error(f"🧪 TEST FAILED: {e}")
        log.error(traceback.format_exc())
        result = {"error": str(e)}
        status = "failed"

    # Update request status and store request_id in test_run_results
    conn = psycopg2.connect(DB_URL)
    try:
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE test_requests SET status = %s, finished_at = NOW()
                WHERE id = %s
            """, (status, request_id))
            # Overwrite flow_run_id on the newest test_run_results row with our request_id
            if status == "completed":
                cur.execute("""
                    UPDATE test_run_results SET flow_run_id = %s
                    WHERE id = (SELECT id FROM test_run_results ORDER BY created_at DESC LIMIT 1)
                """, (request_id,))
            conn.commit()
    finally:
        conn.close()

    return True


def main():
    log.info("=" * 60)
    log.info("MD ENRICHMENT RUNNER STARTED (optimized v2)")
    log.info("=" * 60)

    _init_test_requests_table()

    cycle = 0

    while not shutdown_requested:
        # Check for pending test requests first
        try:
            if _check_and_run_test():
                continue  # re-check for more tests before normal cycle
        except Exception as e:
            log.error(f"Test request check failed: {e}")

        cycle += 1
        log.info(f"=== CYCLE {cycle} starting ===")

        try:
            from scrapers.md_enrichment_flow import md_enrichment_flow
            result = md_enrichment_flow()

            log.info(
                f"CYCLE {cycle} done: enriched={result.get('total_enriched', 0)} "
                f"skipped={result.get('total_skipped', 0)} "
                f"ox_calls={result.get('total_oxylabs_calls', 0)}"
            )

        except KeyboardInterrupt:
            log.info("Interrupted.")
            break
        except Exception as e:
            log.error(f"CYCLE {cycle} FAILED: {e}")
            log.error(traceback.format_exc())
            time.sleep(120)
            continue

        if shutdown_requested:
            log.info("Shutdown requested, exiting after completed cycle.")
            break

        try:
            from scrapers.workflow_settings import get_setting_int
            pause = get_setting_int("enrichment_pause_seconds", PAUSE_BETWEEN_RUNS)
        except Exception:
            pause = PAUSE_BETWEEN_RUNS
        log.info(f"Sleeping {pause}s until next cycle...")
        for _ in range(pause):
            if shutdown_requested:
                break
            time.sleep(1)

    log.info("MD ENRICHMENT RUNNER FINISHED")


if __name__ == "__main__":
    main()
