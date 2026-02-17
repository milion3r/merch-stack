#!/usr/bin/env python3
"""Continuous keyword research runner — runs flow in a loop.

Designed to run inside prefect-worker container.
5 API calls per keyword, cycles through all keywords, then sleeps.
"""
import signal
import sys
import time
import logging
import traceback

sys.path.insert(0, "/opt/prefect/flows")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("keyword_research_runner")

PAUSE_BETWEEN_RUNS = 120  # 2 min between cycles (was 600)

shutdown_requested = False


def handle_shutdown(signum, frame):
    global shutdown_requested
    log.info(f"Signal {signum} received, finishing current cycle then stopping...")
    shutdown_requested = True


signal.signal(signal.SIGTERM, handle_shutdown)
signal.signal(signal.SIGINT, handle_shutdown)


def main():
    log.info("=" * 60)
    log.info("KEYWORD RESEARCH RUNNER STARTED (optimized v2)")
    log.info("=" * 60)

    cycle = 0

    while not shutdown_requested:
        cycle += 1
        log.info(f"=== CYCLE {cycle} starting ===")

        try:
            from scrapers.keyword_research_flow import (
                keyword_bs_check_flow,
                keyword_research_flow,
            )

            # Phase 1: BS-check any queued keywords (1 API call each)
            log.info("Phase 1: BS-check queued keywords")
            bs_result = keyword_bs_check_flow()
            log.info(
                f"BS-check: checked={bs_result.get('checked', 0)} "
                f"auto={bs_result.get('auto_approved', 0)} "
                f"pending={bs_result.get('pending', 0)}"
            )

            # Phase 2: Full research for approved keywords
            log.info("Phase 2: Full keyword research")
            result = keyword_research_flow()

            quota = result.get("quota_remaining", {})
            monthly_rem = quota.get("monthly_remaining")

            log.info(
                f"CYCLE {cycle} done: calls={result.get('total_api_calls', 0)} "
                f"saved={result.get('total_products_saved', 0)} "
                f"quota={monthly_rem}"
            )

            # Phase 3: Snowball — extract keywords from top sellers
            try:
                from scrapers.keyword_snowball_flow import keyword_snowball_flow
                log.info("Phase 3: Snowball keyword extraction")
                snow = keyword_snowball_flow()
                log.info(f"Snowball: {snow.get('total_added', 0)} new keywords queued")
            except Exception as e:
                log.warning(f"Snowball failed (non-critical): {e}")

            if monthly_rem is not None:
                try:
                    from scrapers.workflow_settings import get_setting_int
                    min_quota = get_setting_int("min_quota_to_continue", 500)
                except Exception:
                    min_quota = 500
                if monthly_rem < min_quota:
                    log.info(f"QUOTA LOW: {monthly_rem} < {min_quota}. Stopping.")
                    break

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
            pause = get_setting_int("keyword_pause_seconds", PAUSE_BETWEEN_RUNS)
        except Exception:
            pause = PAUSE_BETWEEN_RUNS
        log.info(f"Sleeping {pause}s until next cycle...")
        for _ in range(pause):
            if shutdown_requested:
                break
            time.sleep(1)

    log.info("KEYWORD RESEARCH RUNNER FINISHED")


if __name__ == "__main__":
    main()
