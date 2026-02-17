"""ASIN Harvesting Flow — collect Merch ASINs via Oxylabs + enrich with MerchDominator.

Strategy:
  1. Oxylabs amazon_search with filter combinations (price × sort × pages)
  2. Dedup ASINs against DB
  3. MerchDominator Product History for free BSR/sales enrichment
  4. Save to PostgreSQL

Filter multiplication:
  11 price ranges ($13-24) × 5 sorts × 7 pages = 385 queries = ~18k ASINs
"""
import logging
import time
from datetime import datetime, timezone
from itertools import product as cartesian
from typing import Optional

from prefect import flow, task
from prefect.tasks import task_input_hash

from .config import AMAZON_SELLER_ID
from .oxylabs_client import OxylabsClient
from .merchdominator_client import MerchDominatorClient

logger = logging.getLogger(__name__)

# Sort options for Amazon search (Oxylabs RapidAPI accepted values)
SORT_OPTIONS = [
    "bestsellers",
    "price_low_to_high",
    "price_high_to_low",
    "average_review",
    "most_recent",
]

# Merch price ranges ($13-24 in $1 steps)
PRICE_RANGES = [(p, p + 1) for p in range(13, 24)]

MAX_PAGES = 7


def generate_filter_combos(
    price_ranges: list[tuple] = None,
    sorts: list[str] = None,
    max_pages: int = MAX_PAGES,
) -> list[dict]:
    """Generate all filter combinations for maximum ASIN coverage."""
    prices = price_ranges or PRICE_RANGES
    sort_opts = sorts or SORT_OPTIONS

    combos = []
    for (pmin, pmax), sort_by in cartesian(prices, sort_opts):
        for page in range(1, max_pages + 1):
            combos.append({
                "price_min": pmin,
                "price_max": pmax,
                "sort_by": sort_by,
                "start_page": page,
            })
    return combos


@task(retries=1, retry_delay_seconds=5)
def search_asins(
    client: OxylabsClient,
    query: str,
    price_min: float,
    price_max: float,
    sort_by: str,
    start_page: int,
    seller: str = AMAZON_SELLER_ID,
) -> list[str]:
    """Run one Oxylabs search and extract ASINs from results."""
    asins, _ = search_asins_with_data(client, query, price_min, price_max, sort_by, start_page, seller)
    return asins


def search_asins_with_data(
    client: OxylabsClient,
    query: str,
    price_min: float,
    price_max: float,
    sort_by: str,
    start_page: int,
    seller: str = AMAZON_SELLER_ID,
) -> tuple[list[str], list[dict]]:
    """Run one Oxylabs search and extract ASINs + item data."""
    try:
        data = client.search_products(
            query=query,
            sort_by=sort_by,
            seller=seller,
            price_min=price_min,
            price_max=price_max,
            start_page=start_page,
        )
    except Exception as e:
        logger.error(f"Search failed: ${price_min}-${price_max} sort={sort_by} p={start_page}: {e}")
        return [], []

    results = data.get("results", [{}])
    content = results[0].get("content", {}) if results else {}
    organic = content.get("results", {}).get("organic", [])

    asins = []
    items = []
    for item in organic:
        asin = item.get("asin", "")
        if asin and asin.startswith("B"):
            asins.append(asin)
            items.append(item)

    logger.info(
        f"Search ${price_min}-${price_max} sort={sort_by[:10]} p={start_page}: "
        f"{len(asins)} ASINs"
    )
    return asins, items


@flow(name="asin-harvest", log_prints=True)
def asin_harvest_flow(
    query: str = "graphic t-shirts",
    price_ranges: Optional[list] = None,
    sorts: Optional[list] = None,
    max_pages: int = 3,
    max_combos: Optional[int] = None,
    md_token: Optional[str] = None,
    enrich: bool = True,
    save_to_db: bool = True,
):
    """Harvest ASINs with staging → enrichment → live pipeline.

    Stage 1: Oxylabs search → staging_products (raw discovery)
    Stage 2: MerchDominator enrichment → md_product_history
    Stage 3: Promote enriched products → amazon_products (live/dashboard)
    """
    started_at = datetime.now(timezone.utc)
    start_time = time.time()
    client = OxylabsClient()
    combos = generate_filter_combos(price_ranges, sorts, max_pages)
    if max_combos:
        combos = combos[:max_combos]

    print(f"Harvesting ASINs for '{query}': {len(combos)} search combos")

    # --- STAGE 1: Oxylabs search → staging ---
    all_asins = set()
    search_data = {}
    for combo in combos:
        asins, items = search_asins_with_data(
            client, query,
            combo["price_min"], combo["price_max"],
            combo["sort_by"], combo["start_page"],
        )
        before = len(all_asins)
        all_asins.update(asins)
        for asin, item in zip(asins, items):
            if asin not in search_data:
                search_data[asin] = item
        new = len(all_asins) - before
        if new > 0:
            print(f"  +{new} new (total unique: {len(all_asins)})")

    print(f"Total unique ASINs: {len(all_asins)}")

    # Get search_results_count from the content metadata
    sr_count = getattr(client, '_last_total_results', None)

    # Save to staging table
    if save_to_db and search_data:
        try:
            from .db_ops import upsert_staging_product, run_harvest_migration
            run_harvest_migration()
            staged = 0
            for asin, item in search_data.items():
                try:
                    upsert_staging_product(item, query)
                    staged += 1
                except Exception as e:
                    logger.debug(f"Skip staging {asin}: {e}")
            print(f"Stage 1: {staged} products → staging")
        except Exception as e:
            logger.warning(f"Staging save failed (non-fatal): {e}")

    result = {
        "query": query,
        "combos_used": len(combos),
        "unique_asins": len(all_asins),
        "asins": list(all_asins),
        "quota_remaining": getattr(client, 'quota', None),
        "started_at": started_at,
    }

    # --- STAGE 2: MerchDominator enrichment ---
    if enrich and all_asins and md_token:
        import asyncio
        from .db_ops import (save_md_history, mark_staging_enriched,
                             promote_to_live, get_staging_asins_for_enrichment)

        # Enrich ASINs from this batch (they're freshly staged)
        md_client = MerchDominatorClient(auth_token=md_token, concurrency=5)
        md_results, stats = asyncio.run(
            md_client.batch_history(list(all_asins))
        )
        print(
            f"Stage 2: MD {stats.found}/{stats.total} found, "
            f"{stats.not_found} not in MD, {stats.errors} errors, "
            f"{stats.elapsed_seconds:.1f}s"
        )

        enriched = [r for r in md_results if r.found]
        not_found = [r for r in md_results if not r.found and not r.error]

        # --- STAGE 3: Save history + promote to live ---
        if save_to_db:
            promoted = 0
            total_points = 0
            for i, r in enumerate(enriched):
                try:
                    # Save BSR/sales history
                    pts = save_md_history(r.asin, r.history)
                    total_points += pts
                    # Promote to live with complete data
                    promote_to_live(r.asin, r)
                    promoted += 1
                    if (i + 1) % 50 == 0:
                        logger.info(f"Stage 3 progress: {i+1}/{len(enriched)} promoted, {total_points} history pts")
                except Exception as e:
                    logger.warning(f"Promote {r.asin} failed: {e}")

            # Mark non-found ASINs as enriched (checked but not in MD)
            for r in not_found:
                try:
                    mark_staging_enriched(r.asin, found=False)
                except Exception:
                    pass

            print(f"Stage 3: {promoted} products → live, {total_points} history points saved")
            print(f"  {len(not_found)} ASINs not in MD (stay in staging)")

        result.update({
            "enriched": len(enriched),
            "promoted": promoted if save_to_db else 0,
            "not_in_md": stats.not_found,
            "errors": stats.errors,
        })

    # Save harvest run stats
    elapsed = time.time() - start_time
    result["elapsed_seconds"] = round(elapsed, 1)
    if save_to_db:
        try:
            from .db_ops import save_harvest_run
            quota_rem = None
            if hasattr(client, 'quota') and client.quota:
                quota_rem = client.quota.monthly_remaining
            run_id = save_harvest_run({
                "query": query,
                "combos_used": len(combos),
                "unique_asins": len(all_asins),
                "enriched": result.get("enriched", 0),
                "not_in_md": result.get("not_in_md", 0),
                "errors": result.get("errors", 0),
                "oxylabs_queries_used": len(combos),
                "quota_remaining": quota_rem,
                "elapsed_seconds": elapsed,
                "started_at": started_at,
            })
            print(f"Harvest run #{run_id} saved")
        except Exception as e:
            logger.warning(f"Harvest run save failed (non-fatal): {e}")

    return result
