#!/usr/bin/env python3
"""Standalone test for ASIN harvest pipeline (no Prefect/Docker needed).

Tests the full pipeline:
1. Oxylabs search with filters → collect ASINs
2. MerchDominator history enrichment → BSR/sales data
3. Print results summary

Usage:
    set RAPIDAPI_KEYS=key1,key2
    set MERCHDOMINATOR_TOKEN=eyJ...
    python flows/test_asin_harvest.py
"""
import sys
import os
import time
import asyncio
import logging

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%H:%M:%S",
)
log = logging.getLogger("test_harvest")


def test_oxylabs_search_with_filters():
    """Test 1: Oxylabs search with price/sort/seller filters."""
    from scrapers.oxylabs_client import OxylabsClient
    from scrapers.config import AMAZON_SELLER_ID

    client = OxylabsClient()

    log.info("=" * 60)
    log.info("TEST 1: Oxylabs search with filters")
    log.info("=" * 60)

    # Single search: graphic t-shirts, $15-16, bestsellers, seller=Amazon
    log.info("Searching: 'graphic t-shirts' $15-16 bestsellers seller=Amazon.com")
    t0 = time.time()
    data = client.search_products(
        query="graphic t-shirts",
        sort_by="bestsellers",
        seller=AMAZON_SELLER_ID,
        price_min=15,
        price_max=16,
        start_page=1,
    )
    elapsed = time.time() - t0

    results = data.get("results", [{}])
    content = results[0].get("content", {}) if results else {}
    total_results = content.get("total_results_count", 0)
    organic = content.get("results", {}).get("organic", [])

    asins = []
    for item in organic:
        asin = item.get("asin", "")
        if asin and asin.startswith("B"):
            asins.append(asin)

    log.info(f"  Total results: {total_results}")
    log.info(f"  Organic items: {len(organic)}")
    log.info(f"  ASINs extracted: {len(asins)}")
    log.info(f"  Time: {elapsed:.1f}s")
    log.info(f"  Quota: monthly_rem={client.quota.monthly_remaining}")

    if asins:
        log.info(f"  Sample ASINs: {asins[:5]}")
        for item in organic[:3]:
            title = item.get("title", "")[:60]
            price = item.get("price", "?")
            log.info(f"    {item.get('asin')}: ${price} - {title}")
    else:
        log.warning("  No ASINs found! Check if filters are correct.")

    return asins, client


def test_multi_filter_search(client):
    """Test 2: Multiple filter combos to see dedup rate."""
    from scrapers.config import AMAZON_SELLER_ID

    log.info("")
    log.info("=" * 60)
    log.info("TEST 2: Multi-filter search (3 combos)")
    log.info("=" * 60)

    combos = [
        {"price_min": 15, "price_max": 16, "sort_by": "bestsellers", "page": 1},
        {"price_min": 15, "price_max": 16, "sort_by": "most_recent", "page": 1},
        {"price_min": 16, "price_max": 17, "sort_by": "bestsellers", "page": 1},
    ]

    all_asins = set()
    for i, combo in enumerate(combos):
        log.info(f"  Combo {i+1}: ${combo['price_min']}-${combo['price_max']} sort={combo['sort_by'][:15]} p={combo['page']}")
        data = client.search_products(
            query="graphic t-shirts",
            sort_by=combo["sort_by"],
            seller=AMAZON_SELLER_ID,
            price_min=combo["price_min"],
            price_max=combo["price_max"],
            start_page=combo["page"],
        )
        results = data.get("results", [{}])
        content = results[0].get("content", {}) if results else {}
        organic = content.get("results", {}).get("organic", [])
        asins = [item.get("asin") for item in organic if item.get("asin", "").startswith("B")]

        before = len(all_asins)
        all_asins.update(asins)
        new = len(all_asins) - before
        log.info(f"    → {len(asins)} ASINs, {new} new (total unique: {len(all_asins)})")

    log.info(f"  Total unique ASINs from 3 combos: {len(all_asins)}")
    return list(all_asins)


def test_merchdominator_enrichment(asins: list[str]):
    """Test 3: Enrich ASINs with MerchDominator history."""
    from scrapers.merchdominator_client import MerchDominatorClient

    token = os.getenv("MERCHDOMINATOR_TOKEN", "")
    if not token:
        log.warning("MERCHDOMINATOR_TOKEN not set — skipping enrichment test")
        return

    log.info("")
    log.info("=" * 60)
    log.info(f"TEST 3: MerchDominator enrichment ({len(asins)} ASINs)")
    log.info("=" * 60)

    client = MerchDominatorClient(auth_token=token, concurrency=5)
    results, stats = asyncio.run(client.batch_history(asins))

    log.info(f"  Found: {stats.found}/{stats.total}")
    log.info(f"  Not in DB: {stats.not_found}")
    log.info(f"  Errors: {stats.errors}")
    log.info(f"  Time: {stats.elapsed_seconds:.1f}s")

    enriched = [r for r in results if r.found]
    if enriched:
        log.info(f"  Enriched products:")
        for r in enriched[:10]:
            log.info(
                f"    {r.asin}: BSR={r.latest_bsr:,} sales={r.latest_sales:,} "
                f"price=${r.latest_price} pts={r.data_points} "
                f"({r.oldest_date}..{r.newest_date})"
            )

    not_found = [r for r in results if not r.found and not r.error]
    log.info(f"  Not in MD database: {len(not_found)} ASINs")
    if not_found:
        log.info(f"    Sample: {[r.asin for r in not_found[:5]]}")

    return enriched


def main():
    log.info("ASIN HARVEST PIPELINE — STANDALONE TEST")
    log.info("")

    # Check env
    keys = os.getenv("RAPIDAPI_KEYS", "")
    md_token = os.getenv("MERCHDOMINATOR_TOKEN", "")
    log.info(f"RapidAPI keys: {len(keys.split(',')) if keys else 0}")
    log.info(f"MD token: {'set' if md_token else 'NOT SET'}")

    if not keys:
        log.error("RAPIDAPI_KEYS not set! Cannot run Oxylabs tests.")
        sys.exit(1)

    # Test 1: Single search with filters
    asins_single, client = test_oxylabs_search_with_filters()

    # Test 2: Multi-filter search + dedup
    all_asins = test_multi_filter_search(client)

    # Test 3: MerchDominator enrichment
    if all_asins:
        test_merchdominator_enrichment(all_asins)
    else:
        log.warning("No ASINs to enrich — skipping test 3")

    log.info("")
    log.info("=" * 60)
    log.info("SUMMARY")
    log.info(f"  Oxylabs queries used: 4 (1 + 3)")
    log.info(f"  Unique ASINs collected: {len(all_asins)}")
    log.info(f"  Quota remaining: {client.quota.monthly_remaining}")
    log.info("=" * 60)


if __name__ == "__main__":
    main()
