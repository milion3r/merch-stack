"""Niche search flow — keyword → products WITH BSR only.

RULE: Every product MUST have BSR. No BSR = not saved.
Flow: search → get ASINs → get_product each (BSR) → save only if BSR exists.

Keyword source priority:
  1. Explicit `keywords` parameter
  2. Keyword queue file (written by OpenClaw keyword_discover.py)
  3. DEFAULT_KEYWORDS fallback
"""
import time
import math
import json
import logging
import os
from typing import Optional
from datetime import datetime, timezone

from prefect import flow, task, get_run_logger
from prefect.cache_policies import NO_CACHE

from .oxylabs_client import OxylabsClient
from .db_ops import (
    run_migration,
    upsert_product_with_bsr,
    save_competition,
    log_quota,
    get_db_stats,
)
from .merch_detector import is_merch_by_amazon as _detect_merch

logger = logging.getLogger(__name__)

# Shared keyword queue file (mounted via docker volume at /opt/prefect/data)
KEYWORD_QUEUE_FILE = os.environ.get(
    "KEYWORD_QUEUE_FILE",
    "/opt/prefect/data/keyword_queue/queue.json",
)


def load_keyword_queue(max_keywords: int = 50) -> list[str]:
    """Read pending keywords from the shared queue file.

    Moves taken keywords from 'pending' → 'processing' atomically.
    Returns up to max_keywords.
    """
    if not os.path.exists(KEYWORD_QUEUE_FILE):
        return []
    try:
        with open(KEYWORD_QUEUE_FILE, "r") as f:
            q = json.load(f)
    except (json.JSONDecodeError, OSError):
        return []

    pending = q.get("pending", [])
    if not pending:
        return []

    taken = pending[:max_keywords]
    q["pending"] = pending[max_keywords:]
    q["processing"] = q.get("processing", []) + taken
    q["last_updated"] = datetime.now(timezone.utc).isoformat()

    try:
        tmp = KEYWORD_QUEUE_FILE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(q, f, indent=2)
        os.replace(tmp, KEYWORD_QUEUE_FILE)
    except OSError as e:
        logger.warning(f"Failed to update queue file: {e}")

    return taken


def mark_keywords_done(keywords: list[str]):
    """Move keywords from 'processing' → 'done' in queue file."""
    if not os.path.exists(KEYWORD_QUEUE_FILE):
        return
    try:
        with open(KEYWORD_QUEUE_FILE, "r") as f:
            q = json.load(f)
    except (json.JSONDecodeError, OSError):
        return

    done_set = set(q.get("done", []))
    proc_set = set(q.get("processing", []))
    for kw in keywords:
        proc_set.discard(kw)
        done_set.add(kw)
    q["processing"] = list(proc_set)
    q["done"] = list(done_set)
    q["last_updated"] = datetime.now(timezone.utc).isoformat()

    try:
        tmp = KEYWORD_QUEUE_FILE + ".tmp"
        with open(tmp, "w") as f:
            json.dump(q, f, indent=2)
        os.replace(tmp, KEYWORD_QUEUE_FILE)
    except OSError as e:
        logger.warning(f"Failed to update queue file: {e}")


# Default seed keywords for Merch by Amazon t-shirt niches
DEFAULT_KEYWORDS = [
    "funny cat t-shirt",
    "retro vintage sunset shirt",
    "dad joke tshirt",
    "sarcastic humor tee",
    "dog lover t-shirt",
    "camping adventure shirt",
    "fishing funny tshirt",
    "nurse life shirt",
    "programmer coding tee",
    "gym motivation shirt",
]

# Amazon Clothing, Shoes & Jewelry department node — forces apparel results
AMAZON_CLOTHING_CATEGORY = "7141123011"

# Non-apparel product terms — keywords containing these are NOT t-shirt niches
_NON_APPAREL_BLOCKLIST = [
    "decorations", "decor", "stickers", "labels", "postcards", "poster",
    "mug", "mugs", "cup", "cups", "tumbler", "candle", "ornament",
    "figurine", "banner", "tablecloth", "napkin", "coaster", "magnet",
    "keychain", "earring", "necklace", "bracelet", "rug", "carpet",
    "curtain", "towel", "blanket", "pillow case", "pillowcase",
    "phone case", "popsocket", "tote bag", "shower curtain",
    "wall art", "canvas", "tapestry", "bedding", "comforter",
    "sleeper gown", "bodysuit", "diaper", "bib",
]

# Terms that confirm a keyword is t-shirt related
_TSHIRT_TERMS = ["shirt", "tshirt", "t-shirt", " tee ", " tee", "tee ", "apparel"]


def _is_tshirt_keyword(keyword: str) -> bool:
    """Return True if keyword is likely a t-shirt/apparel niche (not decorations/mugs/etc)."""
    kw = keyword.lower()
    # If it explicitly mentions a non-apparel product type, reject it
    for blocked in _NON_APPAREL_BLOCKLIST:
        if blocked in kw:
            return False
    return True


def _ensure_tshirt_query(keyword: str) -> str:
    """Append 't shirt' to query if it doesn't already contain a shirt-related term.

    This ensures Amazon returns apparel results, not decorations or mugs.
    """
    kw = keyword.lower()
    for term in _TSHIRT_TERMS:
        if term in kw:
            return keyword
    return f"{keyword} t shirt"


def get_unsearched_keywords_from_db(max_keywords: int = 20, reverse: bool = False) -> list[str]:
    """Get t-shirt keywords from keyword_research_stats that haven't been niche-searched yet.

    Filters out non-apparel keywords (decorations, mugs, stickers etc).
    Uses reverse order for cloud runner to avoid overlap with local.
    """
    from .config import DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD
    import psycopg2
    direction = "DESC" if reverse else "ASC"
    # Fetch more candidates than needed — we filter in Python for flexibility
    fetch_limit = max_keywords * 5
    try:
        conn = psycopg2.connect(
            host=DB_HOST, port=DB_PORT, dbname=DB_NAME,
            user=DB_USER, password=DB_PASSWORD,
        )
        cur = conn.cursor()
        cur.execute(f"""
            SELECT DISTINCT krs.keyword
            FROM keyword_research_stats krs
            WHERE NOT EXISTS (
                SELECT 1 FROM keyword_products_enriched kpe
                WHERE kpe.keyword = krs.keyword
            )
            ORDER BY krs.keyword {direction}
            LIMIT %s
        """, (fetch_limit,))
        raw = [r[0] for r in cur.fetchall()]
        conn.close()
        # Filter: only t-shirt/apparel keywords
        keywords = [kw for kw in raw if _is_tshirt_keyword(kw)][:max_keywords]
        skipped = len(raw) - len([kw for kw in raw if _is_tshirt_keyword(kw)])
        logger.info(
            f"Found {len(keywords)} t-shirt keywords from DB "
            f"(skipped {skipped} non-apparel, order={direction})"
        )
        return keywords
    except Exception as e:
        logger.warning(f"Failed to get unsearched keywords from DB: {e}")
        return []


def estimate_free_search_volume(total_results: int, scanned: int, recent_sales_hits: int) -> dict:
    """Estimate keyword demand without paid volume APIs (proxy model)."""
    scanned_safe = max(scanned, 1)
    recent_ratio = min(max(recent_sales_hits / scanned_safe, 0.0), 1.0)
    competition_signal = min(math.log10(max(total_results, 1)) / 6.0, 1.0)

    # Weighted proxy score (0..100)
    score = (recent_ratio * 0.7 + competition_signal * 0.3) * 100.0
    estimated_search_volume = int(round(50 + (score / 100.0) * 5950))  # ~50..6000

    if scanned >= 25:
        confidence = "HIGH"
    elif scanned >= 10:
        confidence = "MEDIUM"
    else:
        confidence = "LOW"

    return {
        "estimated_search_volume": estimated_search_volume,
        "volume_score": round(score, 2),
        "confidence": confidence,
        "method": "free_proxy_v1(recent_sales_ratio+competition)",
    }


@task(name="search-and-enrich-keyword", retries=1, retry_delay_seconds=30, cache_policy=NO_CACHE, timeout_seconds=600)
def search_and_enrich_keyword(
    client: OxylabsClient,
    keyword: str,
    marketplace: str = "com",
    search_pages: int = 2,
    max_products: int = 96,
    recent_sales_only: bool = True,
    bad_streak_limit: int = 5,
    bad_bsr_threshold: int = 1_500_000,
) -> dict:
    """Search keyword → for each ASIN get_product → save ONLY if BSR + recent sales.

    Step 0: Page 4 trick — get real total_results, save to keyword_competition.
    Step 1: Scan page 1..N, enrich each product, save with search_results_count.

    Early exit: if `bad_streak_limit` consecutive products are "bad" (no BSR or
    BSR > bad_bsr_threshold), skip remaining products on this keyword — the niche
    is too weak to justify more API calls.
    """
    log = get_run_logger()
    start = time.time()

    def _has_recent_sales(detail_content: dict) -> bool:
        bought = detail_content.get("bought_past_month")
        if isinstance(bought, int):
            return bought > 0
        if isinstance(bought, str):
            digits = "".join(ch for ch in bought if ch.isdigit())
            if digits:
                return int(digits) > 0

        sales_volume = detail_content.get("sales_volume")
        if isinstance(sales_volume, str):
            sv = sales_volume.lower()
            if "bought" in sv:
                digits = "".join(ch for ch in sales_volume if ch.isdigit())
                return int(digits) > 0 if digits else True
        return False

    def _is_bad_product(valid_ranks: list[dict]) -> bool:
        """No BSR at all, or best BSR > threshold."""
        if not valid_ranks:
            return True
        best_rank = min(r.get("rank", 999_999_999) for r in valid_ranks)
        return best_rank > bad_bsr_threshold

    # --- Step 0: Page 4 trick — real competition count ---
    search_query = _ensure_tshirt_query(keyword)
    real_total_results = 0
    try:
        comp = client.get_competition_count(search_query, domain=marketplace)
        if not isinstance(comp, dict):
            log.warning(f"Competition response is {type(comp).__name__}, skipping")
            comp = {}
        real_total_results = comp.get("total_results", 0)
        page_used = comp.get("page_used", 0)

        level = save_competition(
            keyword,
            real_total_results,
            page_used,
            comp.get("organic_count", 0),
            marketplace,
        )
        log.info(f"🔍 '{keyword}' competition: {real_total_results:,} results (page {page_used}) → {level}")
    except Exception as e:
        log.warning(f"Competition check failed for '{keyword}': {e} — continuing with page 1 count")

    # --- Step 1: Scan pages ---
    saved = 0
    skipped_no_bsr = 0
    skipped_not_recent = 0
    skipped_high_bsr = 0
    errors = 0
    total_found = 0
    total_scanned = 0
    pages_fetched = 0
    seen_asins: set[str] = set()
    saved_asins: list[str] = []
    bad_streak = 0
    early_exit = False
    merch_count = 0

    for page in range(1, search_pages + 1):
        if early_exit:
            break

        # Fetch one search page (with t-shirt qualifier + clothing category)
        search_query = _ensure_tshirt_query(keyword)
        try:
            result = client.search_products(
                search_query,
                domain=marketplace,
                pages=1,
                start_page=page,
                category_id=AMAZON_CLOTHING_CATEGORY,
            )
            pages_fetched += 1
        except Exception as e:
            log.warning(f"Search failed for '{keyword}' page {page}: {e}")
            continue

        results = result.get("results", [{}])
        content = results[0].get("content", {}) if results else {}
        if page == 1 and real_total_results == 0:
            # Fallback: use page 1 count if page 4 trick failed
            real_total_results = content.get("total_results_count", 0)

        inner_results = content.get("results", {})
        if isinstance(inner_results, dict):
            page_organic = inner_results.get("organic", [])
        else:
            log.warning(f"  Page {page}: results is {type(inner_results).__name__}, expected dict — skipping")
            page_organic = []
        candidates = []
        for item in page_organic:
            asin = item.get("asin")
            if not asin or asin in seen_asins:
                continue
            seen_asins.add(asin)
            candidates.append(item)

        total_found += len(candidates)

        # Cap per-keyword total
        remaining_budget = max_products - total_scanned
        if remaining_budget <= 0:
            break
        candidates = candidates[:remaining_budget]

        # Enrich each product, tracking bad streak
        for item in candidates:
            asin = item.get("asin", "")
            if not asin:
                continue
            total_scanned += 1

            try:
                detail = client.get_product(asin, domain=marketplace)
                detail_results = detail.get("results", [{}])
                detail_content = detail_results[0].get("content", {}) if detail_results else {}

                sales_ranks = detail_content.get("sales_rank", [])
                valid_ranks = [r for r in sales_ranks if isinstance(r, dict) and r.get("rank") is not None]

                if _is_bad_product(valid_ranks):
                    if not valid_ranks:
                        skipped_no_bsr += 1
                        log.debug(f"SKIP {asin} — no BSR")
                    else:
                        skipped_high_bsr += 1
                        best = min(valid_ranks, key=lambda r: r.get("rank", 999_999_999))
                        log.debug(f"SKIP {asin} — BSR {best.get('rank'):,} > {bad_bsr_threshold:,}")
                    bad_streak += 1
                    if bad_streak >= bad_streak_limit:
                        log.info(
                            f"⚡ Early exit '{keyword}' — {bad_streak_limit} consecutive bad products"
                        )
                        early_exit = True
                        break
                    continue

                # Good product — reset streak
                bad_streak = 0

                if recent_sales_only and not _has_recent_sales(detail_content):
                    skipped_not_recent += 1
                    log.debug(f"SKIP {asin} — no recent sales signal")
                    continue

                upsert_product_with_bsr(
                    search_data=item,
                    detail_content=detail_content,
                    keyword=keyword,
                    marketplace=marketplace,
                    search_results_count=real_total_results,
                )
                saved += 1
                saved_asins.append(asin)

                # Merch detection already runs inside upsert; count for stats
                is_m, _ = _detect_merch(detail_content)
                if is_m:
                    merch_count += 1

                best = min(valid_ranks, key=lambda r: r.get("rank", 999_999_999))
                log.info(f"✓ {asin} BSR={best.get('rank'):,} {'🏷️MERCH' if is_m else ''} saved")

            except Exception as e:
                errors += 1
                log.warning(f"Failed {asin}: {e}")

    elapsed_ms = int((time.time() - start) * 1000)
    quota = client.get_quota_status()

    log_quota(
        key_suffix="rotated",
        source="amazon_search+product",
        status=200,
        time_ms=elapsed_ms,
        monthly_rem=quota.get("monthly_remaining"),
        hourly_rem=quota.get("hourly_remaining"),
    )

    log.info(
        f"'{keyword}' → found:{total_found} scanned:{total_scanned} saved:{saved} merch:{merch_count} "
        f"no_bsr:{skipped_no_bsr} high_bsr:{skipped_high_bsr} not_recent:{skipped_not_recent} "
        f"errors:{errors} pages:{pages_fetched} early_exit:{early_exit} ({elapsed_ms}ms)"
    )

    return {
        "keyword": keyword,
        "found": total_found,
        "pages_fetched": pages_fetched,
        "scanned": total_scanned,
        "saved": saved,
        "saved_asins": saved_asins,
        "merch_count": merch_count,
        "skipped_no_bsr": skipped_no_bsr,
        "skipped_high_bsr": skipped_high_bsr,
        "skipped_not_recent": skipped_not_recent,
        "errors": errors,
        "total_results": real_total_results,
        "early_exit": early_exit,
    }


@task(name="analyze-competition", retries=2, retry_delay_seconds=30, cache_policy=NO_CACHE)
def analyze_competition(
    client: OxylabsClient,
    keyword: str,
    marketplace: str = "com",
    volume_estimate: Optional[dict] = None,
) -> dict:
    """Get real competition count using page 4 trick."""
    log = get_run_logger()
    start = time.time()

    try:
        comp = client.get_competition_count(keyword, domain=marketplace)
    except Exception as e:
        log.error(f"Competition analysis failed for '{keyword}': {e}")
        return {"keyword": keyword, "error": str(e)}

    total = comp.get("total_results", 0)
    page_used = comp.get("page_used", 0)

    level = save_competition(
        keyword,
        total,
        page_used,
        comp.get("organic_count", 0),
        marketplace,
        estimated_search_volume=(volume_estimate or {}).get("estimated_search_volume"),
        estimated_volume_score=(volume_estimate or {}).get("volume_score"),
        estimated_volume_confidence=(volume_estimate or {}).get("confidence"),
        estimated_volume_method=(volume_estimate or {}).get("method"),
    )

    elapsed_ms = int((time.time() - start) * 1000)
    log.info(f"Competition '{keyword}': {total:,} results (page {page_used}) → {level}")

    return {
        "keyword": keyword,
        "total_results": total,
        "competition_level": level,
        "page_used": page_used,
        "estimated_search_volume": (volume_estimate or {}).get("estimated_search_volume"),
        "volume_score": (volume_estimate or {}).get("volume_score"),
    }


@task(name="expand-keywords", retries=1, retry_delay_seconds=10, cache_policy=NO_CACHE)
def expand_keywords(
    client: OxylabsClient,
    seed_keywords: list[str],
    marketplace: str = "com",
    max_expand: int = 5,
    expand_source: str = "amazon",
    expand_suffixes: int = 12,
) -> list[str]:
    """Expand keywords via suggestion APIs (Amazon expander by default)."""
    log = get_run_logger()
    all_keywords = set(seed_keywords)
    source = (expand_source or "amazon").lower()

    for keyword in seed_keywords[:max_expand]:
        try:
            if source == "amazon":
                # Use isolated client so failed amazon_suggest doesn't poison main search client keys.
                suggest_client = OxylabsClient()
                payload = suggest_client.expand_amazon_suggestions(
                    keyword,
                    domain=marketplace,
                    max_suffixes=expand_suffixes,
                )
                suggestions = payload.get("suggestions", [])
                if not suggestions:
                    suggestions = client.get_google_suggestions(keyword)
            elif source == "google":
                suggestions = client.get_google_suggestions(keyword)
            else:
                # fallback: merge both
                suggest_client = OxylabsClient()
                amazon_payload = suggest_client.expand_amazon_suggestions(
                    keyword,
                    domain=marketplace,
                    max_suffixes=expand_suffixes,
                )
                suggestions = list(
                    set(amazon_payload.get("suggestions", [])) | set(client.get_google_suggestions(keyword))
                )
            for s in suggestions:
                s_lower = s.lower()
                if any(term in s_lower for term in ["shirt", "tee", "merch", "apparel", "hoodie"]):
                    all_keywords.add(s)
        except Exception as e:
            log.warning(f"Suggestions failed for '{keyword}': {e}")

    expanded = list(all_keywords)
    log.info(
        f"Expanded {len(seed_keywords)} seeds → {len(expanded)} keywords "
        f"(source={source}, suffixes={expand_suffixes})"
    )
    return expanded


@flow(name="oxylabs-niche-search", log_prints=True, timeout_seconds=3600)
def niche_search_flow(
    keywords: Optional[list[str]] = None,
    marketplace: str = "com",
    expand: bool = True,
    max_expand: int = 5,
    expand_source: str = "amazon",
    expand_suffixes: int = 12,
    search_pages: int = 2,
    max_products_per_keyword: int = 96,
    recent_sales_only: bool = True,
    skip_competition: bool = False,
    use_keyword_queue: bool = True,
    max_queue_keywords: int = 20,
):
    """Main niche search flow — BSR REQUIRED for every product.

    Keyword source priority:
      1. Explicit `keywords` parameter
      2. Keyword queue file (OpenClaw → queue.json → Prefect)
      3. DEFAULT_KEYWORDS fallback

    1. Optionally expand keywords via Amazon Suggestion Expander
    2. Search 2-3 pages per keyword → get_product per ASIN → save ONLY if BSR + recent sales
    3. Analyze competition per keyword
    4. Log stats

    API budget per keyword: 1 (search) + N (get_product) + 1 (competition)
    With 3 pages max: up to ~146 calls per keyword.
    """
    log = get_run_logger()
    log.info(f"=== Niche Search Flow started at {datetime.utcnow().isoformat()} ===")
    log.info("RULE: Every product MUST have BSR + recent sales — otherwise not saved")

    client = OxylabsClient()

    # Step 0: Ensure DB is ready
    run_migration()

    # Step 1: Prepare keywords (queue-aware)
    kw_source = "explicit"
    reverse_order = os.environ.get("ENRICHMENT_KEYWORD_ORDER", "asc").lower() == "reverse"
    if keywords:
        kw_list = keywords
    elif use_keyword_queue:
        queue_kws = load_keyword_queue(max_keywords=max_queue_keywords)
        if queue_kws:
            kw_list = queue_kws
            kw_source = "keyword_queue"
            log.info(f"Loaded {len(kw_list)} keywords from queue file")
        else:
            # Try unsearched keywords from DB before falling back to defaults
            db_kws = get_unsearched_keywords_from_db(
                max_keywords=max_queue_keywords, reverse=reverse_order
            )
            if db_kws:
                kw_list = db_kws
                kw_source = "db_unsearched"
                log.info(f"Loaded {len(kw_list)} unsearched keywords from DB")
            else:
                kw_list = DEFAULT_KEYWORDS
                kw_source = "defaults"
                log.info("Queue empty + no unsearched DB keywords, using DEFAULT_KEYWORDS")
    else:
        kw_list = DEFAULT_KEYWORDS
        kw_source = "defaults"
    if expand:
        kw_list = expand_keywords(
            client,
            kw_list,
            marketplace=marketplace,
            max_expand=max_expand,
            expand_source=expand_source,
            expand_suffixes=expand_suffixes,
        )

    # Filter non-apparel keywords regardless of source
    before = len(kw_list)
    kw_list = [kw for kw in kw_list if _is_tshirt_keyword(kw)]
    if before != len(kw_list):
        log.info(f"Filtered {before - len(kw_list)} non-apparel keywords, {len(kw_list)} remaining")

    log.info(f"Processing {len(kw_list)} keywords on amazon.{marketplace}")

    # Step 2: Search + enrich each keyword (BSR required)
    search_results = []
    total_saved = 0
    total_skipped = 0
    total_skipped_not_recent = 0
    keyword_volume_estimates: dict[str, dict] = {}
    for kw in kw_list:
        result = search_and_enrich_keyword(
            client,
            kw,
            marketplace,
            search_pages=search_pages,
            max_products=max_products_per_keyword,
            recent_sales_only=recent_sales_only,
        )
        search_results.append(result)
        total_saved += result.get("saved", 0)
        total_skipped += result.get("skipped_no_bsr", 0)
        total_skipped_not_recent += result.get("skipped_not_recent", 0)
        vol_est = estimate_free_search_volume(
            total_results=result.get("total_results", 0),
            scanned=result.get("scanned", 0),
            recent_sales_hits=result.get("saved", 0),
        )
        keyword_volume_estimates[kw] = vol_est

        # Persist volume estimate to keyword_competition table
        if result.get("total_results", 0) > 0:
            save_competition(
                kw,
                result["total_results"],
                0,  # page_used already saved in Step 0
                0,
                marketplace,
                estimated_search_volume=vol_est.get("estimated_search_volume"),
                estimated_volume_score=vol_est.get("volume_score"),
                estimated_volume_confidence=vol_est.get("confidence"),
                estimated_volume_method=vol_est.get("method"),
            )

    # Step 3: Competition is now done inside search_and_enrich_keyword (page 4 trick first)

    # Step 3.5: MerchDominator batch enrichment for all saved ASINs
    all_saved_asins = []
    for r in search_results:
        all_saved_asins.extend(r.get("saved_asins", []))
    md_enriched_count = 0
    md_history_points = 0
    if all_saved_asins:
        import asyncio
        md_token = os.environ.get("MERCHDOMINATOR_TOKEN", "")
        if md_token:
            log.info(f"MD enrichment: {len(all_saved_asins)} ASINs...")
            try:
                from .merchdominator_client import MerchDominatorClient
                from .db_ops import save_md_history, update_product_md_enrichment
                md_client = MerchDominatorClient(auth_token=md_token, concurrency=5)
                md_results, md_stats = asyncio.run(
                    md_client.batch_history(all_saved_asins)
                )
                for r in md_results:
                    if r.found and r.history:
                        try:
                            pts = save_md_history(r.asin, r.history)
                            md_history_points += pts
                            update_product_md_enrichment(
                                r.asin, r.latest_bsr, r.latest_sales,
                                r.data_points, r.oldest_date, r.newest_date,
                                marketplace=marketplace,
                            )
                            md_enriched_count += 1
                        except Exception as e:
                            log.warning(f"MD save {r.asin}: {e}")
                log.info(
                    f"MD: {md_stats.found}/{md_stats.total} found, "
                    f"{md_enriched_count} saved, {md_history_points} history pts"
                )
            except Exception as e:
                log.warning(f"MD batch failed: {e}")
        else:
            log.info("Skipping MD enrichment — no MERCHDOMINATOR_TOKEN")

    # Step 4: Summary
    stats = get_db_stats()
    quota = client.get_quota_status()

    summary = {
        "keyword_source": kw_source,
        "keywords_processed": len(kw_list),
        "total_saved_with_bsr": total_saved,
        "total_skipped_no_bsr": total_skipped,
        "total_skipped_not_recent_sales": total_skipped_not_recent,
        "md_enriched": md_enriched_count,
        "md_history_points": md_history_points,
        "keyword_volume_estimates": keyword_volume_estimates,
        "db_stats": stats,
        "quota_remaining": quota,
    }

    # Mark queue keywords as done
    if kw_source == "keyword_queue":
        mark_keywords_done(kw_list)
        log.info(f"Marked {len(kw_list)} queue keywords as done")

    log.info(f"=== Niche Search complete (source={kw_source}) ===")
    log.info(
        f"Keywords: {len(kw_list)}, Saved: {total_saved}, "
        f"Skipped no BSR: {total_skipped}, Skipped not recent: {total_skipped_not_recent}"
    )
    log.info(f"MD enriched: {md_enriched_count}, MD history: {md_history_points} pts")
    log.info(f"DB total: {stats.get('total_products')}, With BSR: {stats.get('with_bsr')}")
    log.info(f"Quota remaining: {quota.get('monthly_remaining')}")

    return summary


if __name__ == "__main__":
    niche_search_flow(keywords=["funny cat t-shirt"], expand=False, skip_competition=False)
