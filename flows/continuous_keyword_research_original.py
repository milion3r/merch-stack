#!/usr/bin/env python3
"""Continuous keyword research runner — runs flow in a loop.

Designed to run inside prefect-worker container.
5 API calls per keyword, cycles through all keywords, then sleeps.
"""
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

PAUSE_BETWEEN_RUNS = 600  # 10 min between cycles
MIN_QUOTA_TO_CONTINUE = 500


def main():
    log.info("=" * 60)
    log.info("KEYWORD RESEARCH RUNNER STARTED")
    log.info("=" * 60)

    cycle = 0

    while True:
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

            if monthly_rem is not None and monthly_rem < MIN_QUOTA_TO_CONTINUE:
                log.info(f"QUOTA LOW: {monthly_rem}. Stopping.")
                break

        except KeyboardInterrupt:
            log.info("Interrupted.")
            break
        except Exception as e:
            log.error(f"CYCLE {cycle} FAILED: {e}")
            log.error(traceback.format_exc())
            time.sleep(120)
            continue

        log.info(f"Sleeping {PAUSE_BETWEEN_RUNS}s until next cycle...")
        time.sleep(PAUSE_BETWEEN_RUNS)

    log.info("KEYWORD RESEARCH RUNNER FINISHED")


if __name__ == "__main__":
    main()
