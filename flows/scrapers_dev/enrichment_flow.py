"""Enrichment flow — fetch BSR + details for products missing enrichment.

Picks products that have no primary_bsr or were enriched >24h ago,
fetches amazon_product for each, upserts full details + BSR snapshot.
"""
import time
import logging
from typing import Optional
from datetime import datetime

from prefect import flow, task, get_run_logger
from prefect.cache_policies import NO_CACHE

from .oxylabs_client import OxylabsClient
from .db_ops import (
    run_migration,
    upsert_product_enriched,
    get_products_needing_enrichment,
    log_quota,
    get_db_stats,
)

logger = logging.getLogger(__name__)


@task(name="enrich-product", retries=2, retry_delay_seconds=30, cache_policy=NO_CACHE)
def enrich_product(client: OxylabsClient, asin: str, marketplace: str = "com") -> dict:
    """Fetch full product details and update DB."""
    log = get_run_logger()
    start = time.time()

    try:
        result = client.get_product(asin, domain=marketplace)
    except Exception as e:
        log.error(f"Enrichment failed for {asin}: {e}")
        return {"asin": asin, "success": False, "error": str(e)}

    results = result.get("results", [{}])
    content = results[0].get("content", {}) if results else {}

    if not content:
        log.warning(f"No content returned for {asin}")
        return {"asin": asin, "success": False, "error": "empty_content"}

    try:
        upsert_product_enriched(asin, content, marketplace)
    except Exception as e:
        log.error(f"DB upsert failed for {asin}: {e}")
        return {"asin": asin, "success": False, "error": str(e)}

    elapsed_ms = int((time.time() - start) * 1000)
    quota = client.get_quota_status()

    # Extract key info for logging
    sales_ranks = content.get("sales_rank", [])
    primary_bsr = None
    if sales_ranks:
        best = min(sales_ranks, key=lambda r: r.get("rank", 999999999))
        primary_bsr = best.get("rank")

    log_quota(
        key_suffix="rotated",
        source="amazon_product",
        status=200,
        time_ms=elapsed_ms,
        monthly_rem=quota.get("monthly_remaining"),
        hourly_rem=quota.get("hourly_remaining"),
    )

    log.info(f"{asin}: BSR={primary_bsr}, price={content.get('price')}, "
             f"rating={content.get('rating')} ({elapsed_ms}ms)")

    return {
        "asin": asin,
        "success": True,
        "primary_bsr": primary_bsr,
        "price": content.get("price"),
        "brand": content.get("brand"),
    }


@flow(name="oxylabs-enrichment", log_prints=True)
def enrichment_flow(
    batch_size: int = 50,
    marketplace: str = "com",
    asins: Optional[list[str]] = None,
):
    """Enrich products with BSR and full details.

    1. Get products needing enrichment (or use provided ASINs)
    2. Fetch amazon_product for each
    3. Update DB with BSR, brand, sales_volume, etc.
    4. Save BSR daily snapshot

    Args:
        batch_size: Max products to enrich per run (controls API usage)
        marketplace: Amazon domain
        asins: Optional explicit list of ASINs to enrich
    """
    log = get_run_logger()
    log.info(f"=== Enrichment Flow started at {datetime.utcnow().isoformat()} ===")

    client = OxylabsClient()

    # Step 0: Ensure DB is ready
    run_migration()

    # Step 1: Get ASINs to enrich
    if asins:
        asin_list = asins[:batch_size]
        log.info(f"Using {len(asin_list)} provided ASINs")
    else:
        asin_list = get_products_needing_enrichment(limit=batch_size)
        log.info(f"Found {len(asin_list)} products needing enrichment")

    if not asin_list:
        log.info("No products need enrichment. Done.")
        return {"enriched": 0, "skipped": 0}

    # Step 2: Enrich each product
    results = []
    success_count = 0
    fail_count = 0

    for asin in asin_list:
        result = enrich_product(client, asin, marketplace)
        results.append(result)
        if result.get("success"):
            success_count += 1
        else:
            fail_count += 1

    # Step 3: Summary
    stats = get_db_stats()
    quota = client.get_quota_status()

    summary = {
        "total_attempted": len(asin_list),
        "enriched": success_count,
        "failed": fail_count,
        "db_stats": stats,
        "quota_remaining": quota,
        "api_calls_made": len(asin_list),
    }

    log.info(f"=== Enrichment complete ===")
    log.info(f"Enriched: {success_count}/{len(asin_list)}, Failed: {fail_count}")
    log.info(f"DB with BSR: {stats.get('with_bsr')}/{stats.get('total_products')}")
    log.info(f"Quota remaining: {quota.get('monthly_remaining')}")

    return summary


if __name__ == "__main__":
    enrichment_flow(batch_size=5)
