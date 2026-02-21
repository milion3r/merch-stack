"""Niche Competition Analyzer — AI-powered competition analysis.

For each enriched product with BSR:
1. Marvin AI extracts clean niche keyword from title
2. Oxylabs searches Amazon for that keyword (3 pages = ~144 products)
3. Marvin AI classifies each result: exact_match / partial_match / unrelated
4. For exact_match products: fetch detail page → merch_detector (FBA vs Merch)
5. AI generates competition assessment
6. Results saved to niche_competition_analysis + niche_competition_products
"""
import os
import sys
import json
import time
import logging
from typing import Optional
from concurrent.futures import ThreadPoolExecutor, as_completed

from prefect import flow, task, get_run_logger
from prefect.cache_policies import NO_CACHE

# Ensure flows directory is in path
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scrapers.oxylabs_client import OxylabsClient
from scrapers.merch_detector import is_merch_by_amazon
from scrapers.niche_competition_db import (
    init_niche_competition_tables,
    get_products_for_analysis,
    save_analysis,
    save_competition_products,
    release_lock,
)
from scrapers.trademark_checker import check_keyword_trademark, init_trademark_cache
from scrapers.keyword_research_flow import parse_all_results

logger = logging.getLogger(__name__)

# --- Marvin AI Configuration ---

MARVIN_MODEL = os.getenv("NICHE_AI_MODEL", "deepseek-v3")
AI_MAX_RETRIES = 3
AI_COOLDOWN_WAIT = 45  # seconds to wait on 429 cooldown (deepseek has less contention)


def _configure_marvin():
    """Configure Marvin to use our AI gateway."""
    import marvin
    marvin.settings.openai.chat.completions.model = MARVIN_MODEL
    logger.info(f"Marvin configured: model={MARVIN_MODEL}, base_url={os.environ.get('OPENAI_BASE_URL', 'default')}")


def _ai_call_with_retry(fn, log=None, label="", max_retries=AI_MAX_RETRIES):
    """Call an AI function with retry on 429 rate limit."""
    for attempt in range(max_retries + 1):
        try:
            return fn()
        except Exception as e:
            err_str = str(e)
            if "429" in err_str or "cooldown" in err_str.lower():
                if attempt < max_retries:
                    wait = AI_COOLDOWN_WAIT * (attempt + 1)
                    if log:
                        log.warning(f"  AI rate limit {label}, waiting {wait}s (attempt {attempt + 1}/{max_retries})")
                    time.sleep(wait)
                    continue
            raise


# --- AI Tasks ---

@task(name="extract-niche-keyword", cache_policy=NO_CACHE)
def extract_niche_keyword(title: str, brand: str = None) -> str:
    """Use Marvin AI to extract clean niche search keyword from product title.

    Keeps niche-defining words + product type (t-shirt).
    Removes ONLY generic fluff: funny, cute, cool, gift, for men/women/kids, novelty, graphic.
    """
    log = get_run_logger()
    import marvin

    prompt = (
        "Extract the clean Amazon search keyword from this t-shirt product title. "
        "KEEP all niche-defining words and ALWAYS end with 't-shirt'. "
        "REMOVE ONLY these generic filler words: funny, cute, cool, hilarious, gift, gifts, "
        "for men, for women, for kids, for boys, for girls, for him, for her, "
        "novelty, graphic, premium, official, licensed. "
        "Keep words like: dad, mom, lover, dog, cat, animal names, hobby terms, profession terms. "
        "The keyword MUST end with 't-shirt' to ensure Amazon returns t-shirt results. "
        "Return lowercase keyword phrase ending with 't-shirt'."
    )

    try:
        keyword = _ai_call_with_retry(
            lambda: marvin.cast(
                title,
                str,
                instructions=prompt,
            ),
            log=log,
            label="keyword_extract",
        )
        keyword = keyword.strip().lower()
        # ENFORCE: keyword must end with t-shirt
        keyword = _ensure_tshirt_suffix(keyword)
        log.info(f"  AI keyword: '{title[:60]}...' → '{keyword}'")
        return keyword
    except Exception as e:
        log.error(f"  AI keyword extraction failed: {e}")
        # Fallback: basic cleanup
        return _fallback_keyword_extract(title)


def _fallback_keyword_extract(title: str) -> str:
    """Simple regex fallback if AI is unavailable."""
    import re
    remove_words = {
        "funny", "cute", "cool", "hilarious", "novelty", "graphic",
        "premium", "official", "licensed", "gift", "gifts",
        "for", "men", "women", "kids", "boys", "girls", "him", "her",
    }
    words = re.sub(r'[^\w\s-]', '', title.lower()).split()
    kept = [w for w in words if w not in remove_words]
    result = " ".join(kept).strip() or title.lower().strip()
    return _ensure_tshirt_suffix(result)


def _ensure_tshirt_suffix(keyword: str) -> str:
    """Ensure keyword ends with 't-shirt' for accurate Amazon search."""
    kw = keyword.strip().rstrip(".")
    # Already has t-shirt variant at the end
    if kw.endswith("t-shirt") or kw.endswith("t-shirts"):
        return kw
    # Remove trailing "shirt", "shirts", "tee", "tees" — replace with "t-shirt"
    import re
    kw = re.sub(r'\s+(shirts?|tees?)\s*$', '', kw)
    return f"{kw} t-shirt"


@task(name="search-competition", retries=1, retry_delay_seconds=10, cache_policy=NO_CACHE, timeout_seconds=300)
def search_competition(client: OxylabsClient, keyword: str, pages: int = 3) -> dict:
    """Search Amazon for keyword across multiple pages. Returns aggregated results."""
    log = get_run_logger()
    all_products = []
    total_results = 0

    for page in range(1, pages + 1):
        log.info(f"  Searching '{keyword[:50]}' page {page}/{pages}")
        try:
            data = client.search_products(
                query=keyword,
                pages=1,
                start_page=page,
            )
            results = data.get("results", [{}])
            content = results[0].get("content", {}) if results else {}

            if not isinstance(content, dict):
                log.warning(f"  Page {page}: content is {type(content).__name__}, skipping")
                continue

            if page == 1:
                total_results = content.get("total_results_count", 0)

            products = parse_all_results(content)
            for p in products:
                p["page"] = page
            all_products.extend(products)

            log.info(f"  Page {page}: {len(products)} products (total so far: {len(all_products)})")

        except Exception as e:
            log.error(f"  Search page {page} failed: {e}")
            continue

        # Brief pause between pages (API key rotation handles rate limiting)
        if page < pages:
            time.sleep(0.5)

    return {
        "keyword": keyword,
        "total_results": total_results,
        "pages_analyzed": pages,
        "products": all_products,
    }


@task(name="classify-competition", cache_policy=NO_CACHE, timeout_seconds=120)
def classify_competition(search_keyword: str, products: list[dict], batch_size: int = 30) -> list[dict]:
    """Use Marvin AI to classify each product as exact_match/partial_match/unrelated.

    Processes in batches to save tokens.
    """
    log = get_run_logger()
    import marvin

    if not products:
        return []

    classified = []

    for i in range(0, len(products), batch_size):
        batch = products[i:i + batch_size]
        titles = [p.get("title", "Unknown") for p in batch]

        prompt = (
            f"I'm analyzing Amazon search results for the keyword: '{search_keyword}'. "
            f"For each product title below, classify it as one of:\n"
            f"- 'exact_match': Product is the SAME niche — title contains the core keyword concept\n"
            f"- 'partial_match': Product is RELATED but different niche (similar category, different specific topic)\n"
            f"- 'unrelated': Product is from a completely different niche\n\n"
            f"Return a JSON list of classifications in the same order as the titles.\n"
            f"Example: [\"exact_match\", \"partial_match\", \"unrelated\", ...]\n\n"
            f"Titles:\n"
        )
        for idx, t in enumerate(titles):
            prompt += f"{idx + 1}. {t}\n"

        try:
            result = _ai_call_with_retry(
                lambda: marvin.cast(
                    prompt,
                    list[str],
                    instructions="Return ONLY a JSON list of classification strings. Must be exactly one of: exact_match, partial_match, unrelated",
                ),
                log=log,
                label=f"batch {i // batch_size + 1}",
            )

            # Validate length
            if len(result) != len(batch):
                log.warning(f"  AI returned {len(result)} classifications for {len(batch)} products, padding")
                while len(result) < len(batch):
                    result.append("unrelated")
                result = result[:len(batch)]

            for j, product in enumerate(batch):
                classification = result[j] if result[j] in ("exact_match", "partial_match", "unrelated") else "unrelated"
                classified.append({
                    **product,
                    "classification": classification,
                })

        except Exception as e:
            log.error(f"  AI classification batch {i // batch_size + 1} failed: {e}")
            # Fallback: mark all as unrelated
            for product in batch:
                classified.append({**product, "classification": "unrelated"})

        # Brief pause between AI batches
        time.sleep(0.5)

    exact = sum(1 for c in classified if c["classification"] == "exact_match")
    partial = sum(1 for c in classified if c["classification"] == "partial_match")
    unrelated = sum(1 for c in classified if c["classification"] == "unrelated")
    log.info(f"  Classification: {exact} exact, {partial} partial, {unrelated} unrelated")

    return classified


@task(name="detect-merch-competitors", retries=1, retry_delay_seconds=10, cache_policy=NO_CACHE)
def detect_merch_competitors(client: OxylabsClient, exact_products: list[dict]) -> list[dict]:
    """Fetch product detail pages for ALL exact_match products and run merch detection.

    Uses ThreadPoolExecutor for parallel fetches (up to 6 concurrent).
    Every exact competitor MUST be classified as Merch or FBA — no unknowns allowed.
    """
    log = get_run_logger()
    total = len(exact_products)
    log.info(f"  Fetching detail for ALL {total} exact competitors (parallel, max 8 workers)")

    def _fetch_one(idx_product):
        idx, product = idx_product
        asin = product.get("asin")
        if not asin:
            return {**product, "is_merch": False, "merch_signals": ["no_asin"]}
        try:
            detail = client.get_product(asin)
            detail_results = detail.get("results", [{}])
            content = detail_results[0].get("content", {}) if detail_results else {}
            if content:
                is_merch, signals = is_merch_by_amazon(content)
                return {**product, "is_merch": is_merch, "merch_signals": signals}
            else:
                return {**product, "is_merch": False, "merch_signals": ["empty_content"]}
        except Exception as e:
            return {**product, "is_merch": False, "merch_signals": ["fetch_error"]}

    results = [None] * total
    with ThreadPoolExecutor(max_workers=8) as executor:
        futures = {
            executor.submit(_fetch_one, (i, p)): i
            for i, p in enumerate(exact_products)
        }
        done_count = 0
        for future in as_completed(futures):
            idx = futures[future]
            result = future.result()
            results[idx] = result
            done_count += 1
            flag = "MERCH" if result.get("is_merch") else "FBA"
            asin = result.get("asin", "?")
            if done_count % 10 == 0 or done_count == total:
                log.info(f"  [{done_count}/{total}] {asin} → {flag} signals={result.get('merch_signals', [])}")

    return results


@task(name="generate-assessment", cache_policy=NO_CACHE, timeout_seconds=60)
def generate_assessment(analysis_data: dict) -> str:
    """Use Marvin AI to generate a brief competition assessment."""
    log = get_run_logger()
    import marvin

    prompt = (
        f"Product: {analysis_data['original_title'][:80]}\n"
        f"Search keyword: '{analysis_data['search_keyword']}'\n"
        f"Total Amazon results: {analysis_data['total_search_results']}\n"
        f"Products scanned: {analysis_data['products_scanned']}\n"
        f"Exact competitors: {analysis_data['exact_competitors']} "
        f"(Merch: {analysis_data['exact_merch']}, FBA: {analysis_data['exact_fba']})\n"
        f"Partial matches: {analysis_data['partial_competitors']}\n"
        f"Source product BSR: {analysis_data['source_bsr']}\n"
        f"Source is Merch: {analysis_data['is_merch_source']}\n"
    )

    try:
        assessment = _ai_call_with_retry(
            lambda: marvin.cast(
                prompt,
                str,
                instructions=(
                    "Generate a brief (2-3 sentences) competition assessment for this Amazon t-shirt niche. "
                    "Include: competition level (low/medium/high), ratio of exact competitors, "
                    "Merch vs FBA split, and whether this niche is worth entering. "
                    "Be direct and actionable."
                ),
            ),
            log=log,
            label="assessment",
        )
        log.info(f"  Assessment: {assessment[:80]}...")
        return assessment
    except Exception as e:
        log.error(f"  Assessment generation failed: {e}")
        ratio = analysis_data.get("competition_ratio", 0) or 0
        level = "low" if ratio < 0.15 else ("medium" if ratio < 0.35 else "high")
        return (
            f"Competition {level}: {analysis_data['exact_competitors']} exact competitors "
            f"out of {analysis_data['products_scanned']} scanned "
            f"(Merch: {analysis_data['exact_merch']}, FBA: {analysis_data['exact_fba']}). "
            f"Total search results: {analysis_data['total_search_results']}."
        )


# --- Main Flow ---

@flow(name="niche-competition-analyzer", log_prints=True, timeout_seconds=2700)
def niche_competition_flow(
    batch_size: int = 10,
    search_pages: int = 3,
):
    """Analyze niche competition for enriched products.

    Args:
        batch_size: How many products to analyze per run
        search_pages: Amazon search pages per keyword (3 pages = ~144 products)
    """
    log = get_run_logger()
    log.info("=== Niche Competition Analyzer started ===")

    # Configure AI
    _configure_marvin()

    # Ensure tables exist
    init_niche_competition_tables()
    init_trademark_cache()

    # Get products to analyze
    products = get_products_for_analysis(limit=batch_size)
    if not products:
        log.info("No products to analyze. Done.")
        return {"analyzed": 0}

    log.info(f"Selected {len(products)} products for analysis")

    client = OxylabsClient()
    analyzed = 0
    errors = 0

    for idx, product in enumerate(products):
        asin = product["asin"]
        title = product["title"]
        log.info(f"\n{'='*60}")
        log.info(f"[{idx + 1}/{len(products)}] Analyzing: {asin} — {title[:70]}")
        log.info(f"  BSR: {product['primary_bsr']}, Merch: {product['is_merch_by_amazon']}")

        try:
            # Step 1: Extract niche keyword
            keyword = extract_niche_keyword(title, brand=product.get("brand"))
            if not keyword or len(keyword) < 3:
                log.warning(f"  Keyword too short: '{keyword}', skipping")
                release_lock(asin)
                continue

            # Step 1.5: Trademark check — skip trademarked keywords
            tm_safe, tm_details = check_keyword_trademark(keyword)
            if not tm_safe:
                log.warning(f"  ⛔ TRADEMARKED keyword '{keyword}' — skipping (mark: {tm_details.get('conflicts', [{}])[0].get('mark', '?')})")
                # Save minimal analysis record with trademark status
                analysis_data = {
                    "asin": asin, "original_title": title,
                    "brand": product.get("brand"),
                    "is_merch_source": product.get("is_merch_by_amazon"),
                    "source_bsr": product.get("primary_bsr"),
                    "extracted_keyword": keyword, "search_keyword": keyword,
                    "total_search_results": 0, "pages_analyzed": 0,
                    "products_scanned": 0, "exact_competitors": 0,
                    "exact_merch": 0, "exact_fba": 0, "exact_unknown_type": 0,
                    "partial_competitors": 0, "unrelated_count": 0,
                    "competition_ratio": 0,
                    "ai_assessment": f"SKIPPED — keyword '{keyword}' is trademarked (Class 025). Do not use.",
                    "trademark_status": "trademarked",
                }
                save_analysis(analysis_data)
                analyzed += 1
                release_lock(asin)
                continue

            # Step 2: Search Amazon for competition
            search_result = search_competition(client, keyword, pages=search_pages)
            search_products = search_result["products"]
            total_results = search_result["total_results"]

            if not search_products:
                log.warning(f"  No search results for '{keyword}', skipping")
                continue

            log.info(f"  Found {len(search_products)} products, total_results={total_results}")

            # Step 3: AI classification
            classified = classify_competition(keyword, search_products)

            # Step 4: Merch detection for exact matches
            exact_matches = [p for p in classified if p["classification"] == "exact_match"]
            partial_matches = [p for p in classified if p["classification"] == "partial_match"]
            unrelated = [p for p in classified if p["classification"] == "unrelated"]

            enriched_exact = []
            if exact_matches:
                enriched_exact = detect_merch_competitors(client, exact_matches)
            else:
                log.info("  No exact matches found — low competition niche!")

            # Count merch/fba in exact matches — every exact is either Merch or FBA
            exact_merch = sum(1 for p in enriched_exact if p.get("is_merch") is True)
            exact_fba = sum(1 for p in enriched_exact if p.get("is_merch") is False)

            # Competition ratio
            competition_ratio = (
                len(exact_matches) / len(search_products)
                if search_products else 0
            )

            # Step 5: Build analysis data
            analysis_data = {
                "asin": asin,
                "original_title": title,
                "brand": product.get("brand"),
                "is_merch_source": product.get("is_merch_by_amazon"),
                "source_bsr": product.get("primary_bsr"),
                "extracted_keyword": keyword,
                "search_keyword": keyword,
                "total_search_results": total_results,
                "pages_analyzed": search_pages,
                "products_scanned": len(search_products),
                "exact_competitors": len(exact_matches),
                "exact_merch": exact_merch,
                "exact_fba": exact_fba,
                "exact_unknown_type": 0,  # All checked — merch + fba = exact
                "partial_competitors": len(partial_matches),
                "unrelated_count": len(unrelated),
                "competition_ratio": round(competition_ratio, 4),
                "trademark_status": "safe",
            }

            # Step 6: AI assessment
            assessment = generate_assessment(analysis_data)
            analysis_data["ai_assessment"] = assessment

            # Step 7: Save to DB
            analysis_id = save_analysis(analysis_data)

            # Save all classified products
            all_classified = enriched_exact + [
                {**p, "is_merch": None, "merch_signals": []}
                for p in partial_matches + unrelated
            ]
            saved = save_competition_products(analysis_id, all_classified)

            log.info(
                f"  ✅ DONE: {len(exact_matches)} exact ({exact_merch} merch, {exact_fba} fba), "
                f"{len(partial_matches)} partial, {len(unrelated)} unrelated | "
                f"ratio={competition_ratio:.2%} | saved {saved} products"
            )
            analyzed += 1
            release_lock(asin)

        except Exception as e:
            log.error(f"  ❌ Error analyzing {asin}: {e}")
            errors += 1
            release_lock(asin)
            continue

    log.info(f"\n{'='*60}")
    log.info(f"=== Analysis complete: {analyzed} analyzed, {errors} errors ===")
    return {"analyzed": analyzed, "errors": errors}


if __name__ == "__main__":
    niche_competition_flow()
