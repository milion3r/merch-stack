"""Keyword Snowball Flow — generates new keywords from top-selling product titles.

Strategy:
  1. Query enriched products by BSR tier (best first)
  2. Extract 2-4 word phrases from titles
  3. Filter out already-queued keywords
  4. Add new keywords to queue with source='snowball' and priority based on BSR tier

BSR Tiers (priority order):
  A: <100k   → highest priority (proven sellers)
  B: 100k-500k → high priority (good sellers)
  C: 500k-800k → medium priority
"""
import logging
import re
from collections import Counter
from prefect import flow, task, get_run_logger

from scrapers.keyword_research_db import get_conn, enqueue_keywords
from scrapers.workflow_settings import get_setting_int
from scrapers.workflow_settings import get_active_tiers, init_search_profiles_tables

logger = logging.getLogger(__name__)

# Stop words to filter out from extracted phrases
STOP_WORDS = {
    "t-shirt", "tshirt", "t shirt", "shirt", "tee", "top", "tank",
    "men", "women", "boys", "girls", "kids", "adult", "unisex",
    "mens", "womens", "children", "toddler", "infant", "baby",
    "small", "medium", "large", "xl", "xxl", "xxxl",
    "black", "white", "blue", "red", "green", "pink", "gray", "grey",
    "navy", "yellow", "orange", "purple",
    "gift", "gifts", "idea", "ideas",
    "size", "color", "pack", "set",
    "the", "and", "for", "with", "from", "that", "this", "are", "was",
    "not", "but", "all", "can", "had", "her", "his", "one", "our",
    "out", "you", "your", "who", "its",
    "amazon", "prime", "brand", "new",
    # Non-apparel product types to filter out
    "case", "iphone", "phone", "samsung", "galaxy", "pixel",
    "mug", "cup", "sticker", "decal", "poster", "canvas",
    "hoodie", "sweatshirt", "pullover",  # keep separate from t-shirt searches
}

# Min/max word count for extracted keyword phrases (defaults, overridden by DB)
MIN_WORDS = 3
MAX_WORDS = 5

# BSR tiers for prioritization (defaults, overridden by DB)
BSR_TIERS = [
    ("A", 0, 100_000),
    ("B", 100_000, 500_000),
    ("C", 500_000, 800_000),
]


def _get_snowball_config():
    """Read snowball settings from DB, falling back to module defaults."""
    min_w = get_setting_int("snowball_min_words", MIN_WORDS)
    max_w = get_setting_int("snowball_max_words", MAX_WORDS)
    tier_a = get_setting_int("snowball_tier_a_max_bsr", 100_000)
    tier_b = get_setting_int("snowball_tier_b_max_bsr", 500_000)
    tier_c = get_setting_int("snowball_tier_c_max_bsr", 800_000)
    tiers = [
        ("A", 0, tier_a),
        ("B", tier_a, tier_b),
        ("C", tier_b, tier_c),
    ]
    return min_w, max_w, tiers


def _clean_title(title: str) -> str:
    """Remove noise from product title."""
    if not title:
        return ""
    # Remove common suffixes
    for suffix in ["T-Shirt", "Tshirt", "T Shirt", "Tee Shirt", "Tank Top",
                   "Long Sleeve", "Sweatshirt", "Hoodie", "Pullover"]:
        title = re.sub(rf"\s*{re.escape(suffix)}\s*$", "", title, flags=re.IGNORECASE)
    # Remove size info like "Small", "X-Large"
    title = re.sub(r"\b(X{0,3}S|X{0,3}L|Small|Medium|Large|X-?Large|XX-?Large)\b", "", title, flags=re.IGNORECASE)
    # Remove special chars but keep spaces and hyphens
    title = re.sub(r"[^\w\s'-]", " ", title)
    # Collapse whitespace
    title = re.sub(r"\s+", " ", title).strip()
    return title


def _extract_phrases(title: str, min_words: int = None, max_words: int = None) -> list[str]:
    """Extract meaningful 3-5 word phrases from a product title.
    
    Strategy: prefer longer, more specific phrases over short fragments.
    Only generates the LONGEST meaningful phrase from each position.
    """
    if min_words is None:
        min_words = MIN_WORDS
    if max_words is None:
        max_words = MAX_WORDS
    cleaned = _clean_title(title)
    if not cleaned:
        return []

    words = cleaned.lower().split()
    # Filter stop words
    meaningful = [w for w in words if w not in STOP_WORDS and len(w) > 1]

    if len(meaningful) < 3:
        return []

    phrases = []

    # Generate only 3-5 word phrases, prefer longest
    for n in range(max(3, min_words), min(max_words + 1, len(meaningful) + 1)):
        for i in range(len(meaningful) - n + 1):
            phrase = " ".join(meaningful[i:i + n])
            if len(phrase) >= 10:  # at least 10 chars
                phrases.append(phrase)

    # Full cleaned title if reasonable
    if 3 <= len(meaningful) <= 6:
        phrases.append(" ".join(meaningful))

    return list(set(phrases))


def _dedup_similar(candidates: list[dict]) -> list[dict]:
    """Remove shorter phrases that are substrings of longer, better-scoring ones.
    
    If 'st patricks day shamrock' exists, remove 'st patricks day', 'patricks day', etc.
    Keep the longest/most specific version.
    """
    if not candidates:
        return []

    # Sort by keyword length descending (longest first), then by count desc
    sorted_cands = sorted(candidates, key=lambda c: (-len(c["keyword"]), -c["count"]))
    
    kept = []
    kept_phrases = set()
    
    for c in sorted_cands:
        phrase = c["keyword"]
        # Check if this phrase is a substring of any already-kept phrase
        is_substring = False
        for kept_phrase in kept_phrases:
            if phrase in kept_phrase:
                is_substring = True
                break
        
        if not is_substring:
            kept.append(c)
            kept_phrases.add(phrase)
    
    # Re-sort by count desc, avg_bsr asc (original priority)
    kept.sort(key=lambda c: (-c["count"], c["avg_bsr"]))
    return kept


@task(name="extract_snowball_keywords")
def extract_snowball_keywords(bsr_min: int, bsr_max: int, tier_label: str,
                               min_words: int = 3, max_words: int = 5,
                               min_date_added: str = None,
                               min_phrase_count: int = None) -> list[dict]:
    """Extract keyword phrases from product titles in a BSR tier."""
    log = get_run_logger()

    with get_conn() as conn:
        with conn.cursor() as cur:
            date_filter = ""
            query_params = [bsr_min, bsr_max]
            if min_date_added:
                date_filter = "AND scraped_at >= %s"
                query_params.append(min_date_added)

            cur.execute(f"""
                SELECT DISTINCT ON (asin) asin, title, md_bsr
                FROM keyword_products_enriched
                WHERE md_bsr IS NOT NULL
                  AND md_bsr >= %s AND md_bsr < %s
                  AND md_found = TRUE
                  AND title IS NOT NULL
                  {date_filter}
                ORDER BY asin, md_bsr ASC
            """, query_params)
            products = cur.fetchall()

    log.info(f"Tier {tier_label} (BSR {bsr_min:,}-{bsr_max:,}): {len(products)} products")

    phrase_counter = Counter()
    phrase_sources = {}  # phrase -> list of ASINs

    for asin, title, bsr in products:
        phrases = _extract_phrases(title, min_words=min_words, max_words=max_words)
        for phrase in phrases:
            phrase_counter[phrase] += 1
            if phrase not in phrase_sources:
                phrase_sources[phrase] = []
            phrase_sources[phrase].append({"asin": asin, "bsr": bsr})

    # Keep phrases that appear in 2+ products (validated demand)
    # For tier A (<100k), also keep unique phrases (proven sellers)
    min_count = min_phrase_count if min_phrase_count is not None else (1 if tier_label == "A" else 2)
    candidates = [
        {
            "keyword": phrase,
            "count": count,
            "tier": tier_label,
            "avg_bsr": round(sum(s["bsr"] for s in phrase_sources[phrase]) / len(phrase_sources[phrase])),
            "source_asins": len(phrase_sources[phrase]),
        }
        for phrase, count in phrase_counter.most_common()
        if count >= min_count
    ]

    log.info(f"  Extracted {len(candidates)} candidate phrases (min_count={min_count})")
    return candidates


@task(name="filter_new_keywords")
def filter_new_keywords(candidates: list[dict]) -> list[dict]:
    """Remove keywords that are already in queue or already scraped."""
    log = get_run_logger()

    if not candidates:
        return []

    with get_conn() as conn:
        with conn.cursor() as cur:
            # Get all existing keywords
            cur.execute("SELECT keyword FROM keyword_queue")
            existing_queue = {r[0].lower() for r in cur.fetchall()}

            cur.execute("SELECT DISTINCT keyword FROM keyword_research_stats")
            existing_scraped = {r[0].lower() for r in cur.fetchall()}

    existing = existing_queue | existing_scraped
    new_candidates = [c for c in candidates if c["keyword"].lower() not in existing]

    # Dedup similar phrases (remove substrings of longer phrases)
    deduped = _dedup_similar(new_candidates)

    log.info(f"Filtered: {len(candidates)} candidates → {len(new_candidates)} new "
             f"→ {len(deduped)} after dedup "
             f"(removed {len(candidates) - len(deduped)} total)")
    return deduped


@task(name="extract_newest_keywords")
def extract_newest_keywords() -> list[dict]:
    """Extract keyword phrases from titles of newest/freshest products.
    
    These products may not have BSR yet but indicate emerging niches.
    Source: keyword_research_products WHERE sort_type='newest'.
    """
    log = get_run_logger()

    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT DISTINCT ON (asin) asin, title
                FROM keyword_research_products
                WHERE sort_type = 'newest'
                  AND title IS NOT NULL
                ORDER BY asin, scraped_at DESC
            """)
            products = cur.fetchall()

    log.info(f"Tier N (newest products): {len(products)} products")

    phrase_counter = Counter()
    phrase_sources = {}

    for asin, title in products:
        phrases = _extract_phrases(title)
        for phrase in phrases:
            phrase_counter[phrase] += 1
            if phrase not in phrase_sources:
                phrase_sources[phrase] = []
            phrase_sources[phrase].append(asin)

    # Newest = unproven, require 3+ products to validate demand
    candidates = [
        {
            "keyword": phrase,
            "count": count,
            "tier": "N",
            "avg_bsr": 0,
            "source_asins": len(phrase_sources[phrase]),
        }
        for phrase, count in phrase_counter.most_common()
        if count >= 3
    ]

    log.info(f"  Extracted {len(candidates)} candidate phrases (min_count=3)")
    return candidates


@task(name="enqueue_snowball_keywords")
def enqueue_snowball_keywords(candidates: list[dict], max_per_tier: int = 50) -> int:
    """Add snowball keywords to queue with source tracking."""
    log = get_run_logger()

    if not candidates:
        log.info("No new keywords to enqueue")
        return 0

    # Sort by count (more products = more validated) then by avg_bsr (lower = better)
    sorted_candidates = sorted(candidates, key=lambda c: (-c["count"], c["avg_bsr"]))
    to_enqueue = sorted_candidates[:max_per_tier]

    keywords = [c["keyword"] for c in to_enqueue]
    added = enqueue_keywords(keywords)

    # Auto-approve snowball keywords (they come from validated products)
    if added > 0:
        with get_conn() as conn:
            with conn.cursor() as cur:
                placeholders = ",".join(["%s"] * len(keywords))
                cur.execute(f"""
                    UPDATE keyword_queue
                    SET status = 'auto_approved'
                    WHERE keyword IN ({placeholders})
                    AND status = 'queued'
                """, keywords)
                conn.commit()

    log.info(f"Tier {to_enqueue[0]['tier'] if to_enqueue else '?'}: "
             f"enqueued {added} keywords, top: {[c['keyword'] for c in to_enqueue[:5]]}")

    for c in to_enqueue[:10]:
        log.info(f"  '{c['keyword']}' (count={c['count']}, avg_bsr={c['avg_bsr']:,}, "
                 f"asins={c['source_asins']})")

    return added


@task(name="measure_snowball_quality")
def measure_snowball_quality() -> dict:
    """Measure quality of recent snowball cycle.
    
    Checks what % of recently scraped keywords produced good products (BSR < 500k).
    Returns quality metrics and recommendation (continue/reset).
    """
    log = get_run_logger()

    with get_conn() as conn:
        with conn.cursor() as cur:
            # Last 20 scraped keywords quality
            cur.execute("""
                SELECT 
                    s.keyword,
                    count(DISTINCT e.asin) FILTER (WHERE e.md_bsr IS NOT NULL) as enriched,
                    count(DISTINCT e.asin) FILTER (WHERE e.md_bsr < 500000) as good,
                    count(DISTINCT e.asin) FILTER (WHERE e.md_bsr < 100000) as great
                FROM keyword_research_stats s
                LEFT JOIN keyword_research_products p ON p.keyword = s.keyword
                LEFT JOIN keyword_products_enriched e ON e.asin = p.asin
                GROUP BY s.keyword, s.scraped_at
                ORDER BY s.scraped_at DESC
                LIMIT 20
            """)
            recent = cur.fetchall()

            # Overall stats
            cur.execute("""
                SELECT
                    count(DISTINCT asin) as total_asins,
                    count(DISTINCT asin) FILTER (WHERE md_bsr < 100000) as tier_a,
                    count(DISTINCT asin) FILTER (WHERE md_bsr BETWEEN 100000 AND 499999) as tier_b,
                    count(DISTINCT asin) FILTER (WHERE md_bsr BETWEEN 500000 AND 799999) as tier_c,
                    count(DISTINCT asin) FILTER (WHERE md_bsr BETWEEN 800000 AND 1199999) as tier_d,
                    count(DISTINCT asin) FILTER (WHERE md_bsr >= 1200000) as tier_e
                FROM keyword_products_enriched
                WHERE md_bsr IS NOT NULL
            """)
            overall = cur.fetchone()

    # Calculate recent quality
    total_enriched = sum(r[1] for r in recent)
    total_good = sum(r[2] for r in recent)
    total_great = sum(r[3] for r in recent)
    
    quality_pct = round(100.0 * total_good / max(total_enriched, 1), 1)
    great_pct = round(100.0 * total_great / max(total_enriched, 1), 1)

    # Barren keywords = 0 good products
    barren_count = sum(1 for r in recent if r[2] == 0 and r[1] > 0)
    barren_pct = round(100.0 * barren_count / max(len(recent), 1), 1)

    # Decision thresholds
    # STALE: >60% barren keywords OR <5% good products → snowball exhausted
    # WARN:  >40% barren OR <10% good → quality declining
    # OK:    otherwise
    if barren_pct > 60 or quality_pct < 5:
        health = "STALE"
    elif barren_pct > 40 or quality_pct < 10:
        health = "WARN"
    else:
        health = "OK"

    result = {
        "health": health,
        "recent_keywords": len(recent),
        "recent_enriched": total_enriched,
        "recent_good": total_good,
        "recent_great": total_great,
        "quality_pct": quality_pct,
        "great_pct": great_pct,
        "barren_pct": barren_pct,
        "barren_count": barren_count,
        "total_asins": overall[0],
        "pyramid": {
            "A_under100k": overall[1],
            "B_100k_500k": overall[2],
            "C_500k_800k": overall[3],
            "D_800k_1200k": overall[4],
            "E_over1200k": overall[5],
        },
    }

    log.info(f"SNOWBALL QUALITY: {health}")
    log.info(f"  Recent 20 keywords: {quality_pct}% good (BSR<500k), "
             f"{great_pct}% great (BSR<100k), {barren_pct}% barren")
    log.info(f"  Pyramid: A={overall[1]} B={overall[2]} C={overall[3]} "
             f"D={overall[4]} E={overall[5]}")

    return result


@task(name="reset_snowball")
def reset_snowball() -> int:
    """Reset snowball: remove unscraped snowball keywords from queue.
    
    Keeps manually added/approved keywords. Only removes auto_approved
    that haven't been scraped yet.
    """
    log = get_run_logger()

    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                DELETE FROM keyword_queue
                WHERE status = 'auto_approved'
                AND keyword NOT IN (SELECT DISTINCT keyword FROM keyword_research_stats)
            """)
            removed = cur.rowcount
            conn.commit()

    log.info(f"SNOWBALL RESET: removed {removed} unscraped auto_approved keywords")
    return removed


@flow(name="keyword-snowball-flow", log_prints=True)
def keyword_snowball_flow(max_per_tier: int = 50) -> dict:
    """Extract keywords from top-selling products and add to queue.

    Processes BSR tiers from best to worst, plus newest products:
      A: <100k (proven sellers) → up to max_per_tier keywords
      B: 100k-500k (good sellers) → up to max_per_tier keywords
      C: 500k-800k (mid range) → up to max_per_tier keywords
      N: newest products (emerging niches) → up to max_per_tier keywords
    """
    log = get_run_logger()
    log.info("=" * 60)
    log.info("KEYWORD SNOWBALL — Extracting keywords from top sellers + newest")
    log.info("=" * 60)

    # Read settings from DB
    min_w, max_w, bsr_tiers = _get_snowball_config()
    log.info(f"Snowball config: words={min_w}-{max_w}, tiers={[(t[0], t[1], t[2]) for t in bsr_tiers]}")

    init_search_profiles_tables()
    db_tiers = get_active_tiers()

    # Step 0: Measure quality of current snowball
    quality = measure_snowball_quality()

    if quality["health"] == "STALE":
        log.info("⚠️  Snowball STALE — resetting and starting fresh from enriched products")
        removed = reset_snowball()
        # After reset, continue with fresh extraction from current enriched base

    total_added = 0
    tier_results = {}

    # BSR-based tiers
    if db_tiers:
        log.info(f"Using {len(db_tiers)} tiers from DB")
        for tier in db_tiers:
            tier_name = tier["name"]
            if tier["source"] == "newest":
                candidates = extract_newest_keywords()
            else:
                candidates = extract_snowball_keywords(
                    tier["bsr_min"], tier["bsr_max"], tier_name,
                    min_words=tier.get("min_words", 3),
                    max_words=tier.get("max_words", 5),
                    min_date_added=str(tier["min_date_added"]) if tier.get("min_date_added") else None,
                    min_phrase_count=tier.get("min_phrase_count"),
                )
            new_keywords = filter_new_keywords(candidates)
            added = enqueue_snowball_keywords(new_keywords, max_per_tier=tier.get("max_keywords_per_tier", 50))
            total_added += added
            tier_results[tier_name] = {
                "candidates": len(candidates), "new": len(new_keywords),
                "added": added,
                "bsr_range": f"{tier['bsr_min']:,}-{tier['bsr_max']:,}" if tier["source"] == "bsr" else "newest",
            }
    else:
        # Fallback: use old hardcoded tiers from workflow_settings (backward compatible)
        log.info("No DB tiers found, using legacy config")
        for tier_label, bsr_min, bsr_max in bsr_tiers:
            candidates = extract_snowball_keywords(bsr_min, bsr_max, tier_label)
            new_keywords = filter_new_keywords(candidates)
            added = enqueue_snowball_keywords(new_keywords, max_per_tier=max_per_tier)
            total_added += added
            tier_results[tier_label] = {
                "candidates": len(candidates), "new": len(new_keywords),
                "added": added, "bsr_range": f"{bsr_min:,}-{bsr_max:,}",
            }

        # Legacy newest tier
        newest_candidates = extract_newest_keywords()
        newest_new = filter_new_keywords(newest_candidates)
        newest_added = enqueue_snowball_keywords(newest_new, max_per_tier=max_per_tier)
        total_added += newest_added
        tier_results["N"] = {
            "candidates": len(newest_candidates), "new": len(newest_new),
            "added": newest_added, "bsr_range": "newest",
        }

    log.info(f"\n{'=' * 60}")
    log.info(f"SNOWBALL COMPLETE — {total_added} new keywords added to queue")
    log.info(f"  Health: {quality['health']} | Quality: {quality['quality_pct']}% good | "
             f"Barren: {quality['barren_pct']}%")
    for tier, res in tier_results.items():
        log.info(f"  Tier {tier} ({res['bsr_range']}): "
                 f"{res['candidates']} candidates → {res['new']} new → {res['added']} queued")
    log.info(f"{'=' * 60}")

    return {
        "total_added": total_added,
        "tiers": tier_results,
        "quality": quality,
    }
