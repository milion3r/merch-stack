#!/usr/bin/env python3
"""Continuous niche search runner — runs flow in a loop until quota exhausted.

Designed to run inside prefect-worker container.
Processes 3 keywords per batch, small pages, to maximize coverage.
Sleeps between batches to stay within rate limits.
"""
import sys
import time
import logging
import traceback
from datetime import datetime, timezone

sys.path.insert(0, "/opt/prefect/flows")

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
log = logging.getLogger("continuous_runner")

BATCH_SIZE = 3          # keywords per run
SEARCH_PAGES = 2        # pages per keyword (2 pages = ~96 products max)
MAX_PRODUCTS = 96       # products per keyword
PAUSE_BETWEEN_RUNS = 15  # seconds between batches
MIN_QUOTA_TO_CONTINUE = 500  # stop if monthly remaining < this
MAX_BATCHES = 999999    # run continuously


def run_one_batch(batch_num: int):
    """Run one batch of the niche search flow."""
    from scrapers.niche_search_flow import niche_search_flow

    log.info(f"=== BATCH {batch_num} starting ===")

    result = niche_search_flow(
        keywords=None,                   # use queue or defaults
        marketplace="com",
        expand=False,                    # skip expansion to save quota
        search_pages=SEARCH_PAGES,
        max_products_per_keyword=MAX_PRODUCTS,
        recent_sales_only=True,
        skip_competition=False,          # test competition with new thresholds
        use_keyword_queue=True,          # use shared keyword queue
        max_queue_keywords=BATCH_SIZE,
    )

    quota = result.get("quota_remaining", {})
    monthly_rem = quota.get("monthly_remaining")
    saved = result.get("total_saved_with_bsr", 0)
    processed = result.get("keywords_processed", 0)
    source = result.get("keyword_source", "unknown")

    log.info(
        f"BATCH {batch_num} done: source={source} keywords={processed} "
        f"saved={saved} quota_remaining={monthly_rem}"
    )

    return monthly_rem, result


def main():
    log.info("=" * 60)
    log.info("CONTINUOUS SCRAPING RUNNER STARTED")
    log.info(f"Config: batch={BATCH_SIZE} pages={SEARCH_PAGES} max_products={MAX_PRODUCTS}")
    log.info(f"Min quota to continue: {MIN_QUOTA_TO_CONTINUE}")
    log.info("=" * 60)

    batch_num = 0
    total_saved = 0

    while batch_num < MAX_BATCHES:
        batch_num += 1

        try:
            monthly_rem, result = run_one_batch(batch_num)
            total_saved += result.get("total_saved_with_bsr", 0)

            if monthly_rem is not None and monthly_rem < MIN_QUOTA_TO_CONTINUE:
                log.info(
                    f"QUOTA EXHAUSTED: {monthly_rem} remaining < {MIN_QUOTA_TO_CONTINUE}. "
                    f"Total saved across all batches: {total_saved}. Stopping."
                )
                break

            log.info(
                f"Sleeping {PAUSE_BETWEEN_RUNS}s before next batch... "
                f"(total_saved={total_saved}, quota={monthly_rem})"
            )
            time.sleep(PAUSE_BETWEEN_RUNS)

        except KeyboardInterrupt:
            log.info(f"Interrupted. Total saved: {total_saved}")
            break
        except Exception as e:
            log.error(f"BATCH {batch_num} FAILED: {e}")
            log.error(traceback.format_exc())
            # Wait longer on error, then retry
            log.info("Waiting 120s before retry...")
            time.sleep(120)

    log.info(f"CONTINUOUS RUNNER FINISHED. Batches: {batch_num}, Total saved: {total_saved}")


if __name__ == "__main__":
    main()
