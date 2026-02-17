#!/usr/bin/env python3
"""Continuous ASIN harvest runner — runs harvest flow in a loop.

Designed to run inside Docker container (harvest-runner service).
Each batch searches one query with limited combos to manage quota.
"""
import os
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
log = logging.getLogger("harvest_runner")

# Default queries to cycle through
QUERIES = [
    "graphic t-shirts",
    "funny t-shirts",
    "vintage t-shirts",
    "novelty t-shirts",
    "sarcastic t-shirts",
    "dad joke t-shirts",
    "anime t-shirts",
    "gaming t-shirts",
    "cat t-shirts",
    "dog t-shirts",
]

MAX_COMBOS_PER_BATCH = 15   # ~15 Oxylabs queries per batch
MAX_PAGES = 3                # pages per combo
PAUSE_BETWEEN_RUNS = 30      # seconds
MIN_QUOTA_TO_CONTINUE = 500


def run_one_batch(batch_num: int, query: str):
    """Run one harvest batch for a single query."""
    from scrapers.asin_harvest_flow import asin_harvest_flow

    md_token = os.getenv("MERCHDOMINATOR_TOKEN", "")
    if not md_token:
        log.warning("MERCHDOMINATOR_TOKEN not set — enrichment disabled")

    log.info(f"=== BATCH {batch_num}: '{query}' ===")

    result = asin_harvest_flow(
        query=query,
        max_pages=MAX_PAGES,
        max_combos=MAX_COMBOS_PER_BATCH,
        md_token=md_token,
        enrich=bool(md_token),
        save_to_db=True,
    )

    unique = result.get("unique_asins", 0)
    enriched = result.get("enriched", 0)
    quota_info = result.get("quota_remaining")
    monthly_rem = None
    if quota_info and hasattr(quota_info, 'monthly_remaining'):
        monthly_rem = quota_info.monthly_remaining

    log.info(
        f"BATCH {batch_num} done: query='{query}' "
        f"asins={unique} enriched={enriched} quota={monthly_rem}"
    )

    return monthly_rem, result


def main():
    log.info("=" * 60)
    log.info("CONTINUOUS HARVEST RUNNER STARTED")
    log.info(f"Queries: {len(QUERIES)}")
    log.info(f"Combos/batch: {MAX_COMBOS_PER_BATCH}, Pages: {MAX_PAGES}")
    log.info(f"Min quota: {MIN_QUOTA_TO_CONTINUE}")
    log.info("=" * 60)

    batch_num = 0
    total_asins = 0
    total_enriched = 0
    query_idx = 0

    while True:
        batch_num += 1
        query = QUERIES[query_idx % len(QUERIES)]
        query_idx += 1

        try:
            monthly_rem, result = run_one_batch(batch_num, query)
            total_asins += result.get("unique_asins", 0)
            total_enriched += result.get("enriched", 0)

            if monthly_rem is not None and monthly_rem < MIN_QUOTA_TO_CONTINUE:
                log.info(
                    f"QUOTA EXHAUSTED: {monthly_rem} < {MIN_QUOTA_TO_CONTINUE}. "
                    f"Total: asins={total_asins} enriched={total_enriched}. Stopping."
                )
                break

            log.info(
                f"Sleeping {PAUSE_BETWEEN_RUNS}s... "
                f"(total_asins={total_asins}, enriched={total_enriched})"
            )
            time.sleep(PAUSE_BETWEEN_RUNS)

        except KeyboardInterrupt:
            log.info(f"Interrupted. Total: asins={total_asins} enriched={total_enriched}")
            break
        except Exception as e:
            log.error(f"BATCH {batch_num} FAILED: {e}")
            log.error(traceback.format_exc())
            log.info("Waiting 120s before retry...")
            time.sleep(120)

    log.info(
        f"HARVEST RUNNER FINISHED. "
        f"Batches: {batch_num}, ASINs: {total_asins}, Enriched: {total_enriched}"
    )


if __name__ == "__main__":
    main()
