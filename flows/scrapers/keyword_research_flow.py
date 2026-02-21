"""Keyword Research Flow — Prefect workflow.

Per keyword runs 5 Oxylabs amazon_search queries:
  1. Bestsellers page 1 (price $13.39-$23, seller: Amazon)
  2. Bestsellers page 2
  3. Bestsellers page 3 → saves total_results_count from here
  4. Featured page 1
  5. Newest Arrivals page 1

All products saved with keyword, sort_type, page, position.
Keyword stats (total_results) saved from bestseller page 3.
"""
import logging
import time
from typing import Optional
from prefect import flow, task, get_run_logger

from scrapers.oxylabs_client import OxylabsClient
from scrapers.config import AMAZON_SELLER_ID
from scrapers.keyword_research_db import (
    init_keyword_research_tables,
    save_search_results,
    save_keyword_stats,
    get_queued_keywords,
    update_keyword_status,
    get_next_keywords_to_process,
    update_workflow_progress,
)
from scrapers.workflow_settings import get_setting_float, get_setting_int, get_active_profiles, init_search_profiles_tables
from scrapers.amazon_refinements import build_refinements_list, SORT_TYPES

# Sort values for Oxylabs amazon_search
SORT_BESTSELLERS = "bestsellers"
SORT_FEATURED = "featured"
SORT_NEWEST = "most_recent"

DEFAULT_KEYWORDS = [
    "If You Understand This 18436572 Funny Mechanic Car Guy T-Shirt",
    "Easily Distracted by Old Cars Classic Car Guy Funny Vintage T-Shirt",
    "Just One More Car Part I Promise - Car Enthusiast Gift T-Shirt",
]


@task(name="bs_check_keyword", retries=1, retry_delay_seconds=10, cache_policy=None)
def bs_check_keyword(client: OxylabsClient, keyword: str) -> dict:
    """Quick check: scrape only BS page 3 to get total_results_count.

    Returns dict with total_results and auto/pending decision.
    """
    logger = get_run_logger()
    logger.info(f"BS-check: '{keyword[:60]}'")

    price_min = get_setting_float("price_min", 13.39)
    price_max = get_setting_float("price_max", 23.00)
    auto_approve_threshold = get_setting_int("auto_approve_threshold", 1000)

    data = client.search_products(
        query=keyword,
        pages=1,
        start_page=3,
        sort_by=SORT_BESTSELLERS,
        seller=AMAZON_SELLER_ID,
        price_min=price_min,
        price_max=price_max,
    )

    results = data.get("results", [{}])
    content = results[0].get("content", {}) if results else {}
    total_results = content.get("total_results_count", 0) or 0

    if total_results < auto_approve_threshold:
        status = "auto_approved"
        logger.info(f"  → {total_results} results < {auto_approve_threshold} → AUTO-APPROVED ✅")
    else:
        status = "pending"
        logger.info(f"  → {total_results} results ≥ {auto_approve_threshold} → PENDING (needs approval) ⏳")

    update_keyword_status(keyword, status, total_results)

    return {
        "keyword": keyword,
        "total_results": total_results,
        "status": status,
    }


@flow(name="keyword-bs-check-flow", log_prints=True)
def keyword_bs_check_flow() -> dict:
    """Phase 1: Check queued keywords — BS p3 only (1 API call each).

    < 1000 results → auto_approved (will be scraped next cycle)
    ≥ 1000 results → pending (needs manual approval in dashboard)
    """
    logger = get_run_logger()
    init_keyword_research_tables()

    queued = get_queued_keywords("queued")
    if not queued:
        logger.info("No queued keywords to check")
        update_workflow_progress("keyword_research", status="idle", current_keyword=None, current_step=None)
        return {"checked": 0}

    logger.info(f"BS-checking {len(queued)} queued keywords")
    client = OxylabsClient()
    results = []

    update_workflow_progress("keyword_research", status="running", current_step="bs_check",
                             items_total=len(queued), items_done=0, progress_pct=0)

    for i, kw_row in enumerate(queued):
        update_workflow_progress("keyword_research", current_keyword=kw_row["keyword"],
                                 items_done=i, progress_pct=round(i / len(queued) * 100, 1))
        result = bs_check_keyword(client, kw_row["keyword"])
        results.append(result)

    auto = sum(1 for r in results if r["status"] == "auto_approved")
    pending = sum(1 for r in results if r["status"] == "pending")
    logger.info(f"BS-check done: {auto} auto-approved, {pending} pending")

    return {
        "checked": len(results),
        "auto_approved": auto,
        "pending": pending,
        "quota_remaining": client.get_quota_status(),
    }


def parse_all_results(content) -> list[dict]:
    """Parse ALL result types from search response (organic + paid + amazons_choices)."""
    if not content or not isinstance(content, dict):
        return []

    products = []
    result_groups = content.get("results", {})

    # Handle case where results is a list instead of dict
    if isinstance(result_groups, list):
        for item in result_groups:
            if isinstance(item, dict) and item.get("asin"):
                products.append({**item, "result_type": "organic"})
        return products

    for result_type in ["organic", "paid", "amazons_choices", "suggested"]:
        items = result_groups.get(result_type, [])
        for item in items:
            asin = item.get("asin")
            if not asin:
                continue
            products.append({
                **item,
                "result_type": result_type,
            })

    return products


@task(name="search_keyword_sort", retries=1, retry_delay_seconds=10, cache_policy=None)
def search_keyword_sort(client: OxylabsClient, keyword: str,
                        sort_by: str, page: int,
                        price_min: float = 13.39, price_max: float = 23.00,
                        extra_refinements: list[str] = None) -> dict:
    """Run one Oxylabs search request and save results."""
    logger = get_run_logger()

    sort_label = {
        SORT_BESTSELLERS: "bestsellers",
        SORT_FEATURED: "featured",
        SORT_NEWEST: "newest",
    }.get(sort_by, sort_by)

    logger.info(f"Searching '{keyword[:50]}...' sort={sort_label} page={page}")

    data = client.search_products(
        query=keyword,
        pages=1,
        start_page=page,
        sort_by=sort_by,
        seller=AMAZON_SELLER_ID,
        price_min=price_min,
        price_max=price_max,
        extra_refinements=extra_refinements,
    )

    results = data.get("results", [{}])
    content = results[0].get("content", {}) if results else {}

    # Guard: Oxylabs sometimes returns content as string instead of dict
    if not isinstance(content, dict):
        logger.warning(f"  content is {type(content).__name__}, not dict — skipping parse")
        content = {}

    # Parse products
    products = parse_all_results(content)

    # Meta info
    total_results = content.get("total_results_count", 0)
    last_visible_page = content.get("last_visible_page", 0)
    refinements = content.get("refinements")

    # Count result types
    result_groups = content.get("results", {})
    result_types = {}
    if isinstance(result_groups, dict):
        for rtype in ["organic", "paid", "amazons_choices", "suggested"]:
            items = result_groups.get(rtype, [])
            if items:
                result_types[rtype] = len(items)
    elif isinstance(result_groups, list):
        result_types["organic"] = len(result_groups)

    # Save to DB
    saved = save_search_results(keyword, sort_label, page, products,
                                {"total_results": total_results})

    logger.info(
        f"  {sort_label} p{page}: {len(products)} products ({saved} saved), "
        f"total_results={total_results}, last_page={last_visible_page}, "
        f"types={result_types}"
    )

    return {
        "keyword": keyword,
        "sort_type": sort_label,
        "page": page,
        "products_found": len(products),
        "products_saved": saved,
        "total_results_count": total_results,
        "last_visible_page": last_visible_page,
        "refinements": refinements,
        "result_types": result_types,
    }


@flow(name="keyword-research-flow", log_prints=True)
def keyword_research_flow(keywords: Optional[list[str]] = None) -> dict:
    """Run keyword research for all keywords.

    Per keyword: 3 bestseller pages + 1 featured + 1 newest = 5 requests.
    Total_results_count taken from bestseller page 3 (or last available page).

    If no keywords passed, uses approved/auto_approved from queue, then DEFAULT_KEYWORDS.
    """
    logger = get_run_logger()

    if keywords is None:
        # Pull from queue first
        queue_kws = get_next_keywords_to_process()
        if queue_kws:
            keywords = queue_kws
            logger.info(f"Using {len(keywords)} keywords from queue (approved/auto_approved)")
        else:
            keywords = DEFAULT_KEYWORDS
            logger.info(f"No queued keywords, using {len(keywords)} default keywords")

    logger.info(f"Keyword Research Flow starting with {len(keywords)} keywords")

    price_min = get_setting_float("price_min", 13.39)
    price_max = get_setting_float("price_max", 23.00)
    bestseller_pages = get_setting_int("bestseller_pages", 3)
    logger.info(f"Price filter: ${price_min}-${price_max}, Seller: Amazon, BS pages: {bestseller_pages}")

    # Init DB tables
    init_keyword_research_tables()

    init_search_profiles_tables()
    profiles = get_active_profiles()
    if not profiles:
        # Fallback: use global settings (backward compatible)
        profiles = [{
            "id": 0, "name": "Global Settings",
            "seller": AMAZON_SELLER_ID,
            "price_min": price_min, "price_max": price_max,
            "sort_types": ["bestsellers", "featured", "most_recent"],
            "bestseller_pages": bestseller_pages,
        }]
    logger.info(f"Active profiles: {[p['name'] for p in profiles]}")

    client = OxylabsClient()
    all_results = []
    total_api_calls = 0

    update_workflow_progress("keyword_research", status="running", current_step="scraping",
                             items_total=len(keywords), items_done=0, progress_pct=0)

    for kw_idx, keyword in enumerate(keywords):
        logger.info(f"\n{'='*60}")
        logger.info(f"[{kw_idx+1}/{len(keywords)}] Keyword: '{keyword}'")
        logger.info(f"{'='*60}")

        update_workflow_progress("keyword_research", current_keyword=keyword,
                                 items_done=kw_idx,
                                 progress_pct=round(kw_idx / len(keywords) * 100, 1))

        keyword_total_results = None
        keyword_last_page = None
        keyword_refinements = None
        keyword_result_types = {}
        bestseller_pages_scraped = 0

        for profile in profiles:
            prof_name = profile["name"]
            prof_price_min = profile.get("price_min") or price_min
            prof_price_max = profile.get("price_max") or price_max
            prof_seller = profile.get("seller") or AMAZON_SELLER_ID
            prof_bs_pages = profile.get("bestseller_pages") or bestseller_pages
            prof_sorts = profile.get("sort_types") or ["bestsellers", "featured", "most_recent"]

            # Build refinements from profile filters (only for real profiles, not fallback)
            extra_refs = build_refinements_list(profile) if profile.get("id") else None

            logger.info(f"  Profile '{prof_name}': sorts={prof_sorts}, refinements={len(extra_refs or [])}")

            for sort_type_key in prof_sorts:
                sort_value = SORT_TYPES.get(sort_type_key, sort_type_key)
                pages_to_scrape = prof_bs_pages if sort_value == "bestsellers" else 1

                for page in range(1, pages_to_scrape + 1):
                    result = search_keyword_sort(
                        client, keyword, sort_value, page,
                        price_min=prof_price_min, price_max=prof_price_max,
                        extra_refinements=extra_refs,
                    )
                    total_api_calls += 1

                    keyword_last_page = result["last_visible_page"]

                    if page == 1 and sort_value == "bestsellers" and keyword_refinements is None:
                        keyword_refinements = result.get("refinements")

                    for rtype, count in result.get("result_types", {}).items():
                        keyword_result_types[rtype] = keyword_result_types.get(rtype, 0) + count

                    if sort_value == "bestsellers":
                        bestseller_pages_scraped = page

                    if result["products_found"] == 0:
                        logger.info(f"  No more results at page {page}, stopping")
                        break

                    if result["total_results_count"]:
                        keyword_total_results = result["total_results_count"]

                    all_results.append(result)

        # --- Save keyword stats (after all profiles) ---
        save_keyword_stats(
            keyword=keyword,
            total_results=keyword_total_results or 0,
            last_visible_page=keyword_last_page or 0,
            bestseller_pages=bestseller_pages_scraped,
            refinements=keyword_refinements,
            result_types=keyword_result_types,
        )

        logger.info(
            f"[{kw_idx+1}/{len(keywords)}] '{keyword[:40]}' done: "
            f"total_results={keyword_total_results}, "
            f"pages={keyword_last_page}, "
            f"types={keyword_result_types}"
        )

    # Summary
    total_saved = sum(r.get("products_saved", 0) for r in all_results)
    summary = {
        "keywords_processed": len(keywords),
        "total_api_calls": total_api_calls,
        "total_products_saved": total_saved,
        "quota_remaining": client.get_quota_status(),
    }

    logger.info(f"\n{'='*60}")
    logger.info(f"KEYWORD RESEARCH COMPLETE")
    logger.info(f"Keywords: {len(keywords)}, API calls: {total_api_calls}, Saved: {total_saved}")
    logger.info(f"Quota: {summary['quota_remaining']}")
    logger.info(f"{'='*60}")

    update_workflow_progress("keyword_research", status="sleeping",
                             current_keyword=None, current_step="done",
                             items_done=len(keywords), progress_pct=100)

    return summary
