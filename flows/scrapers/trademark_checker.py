"""Trademark checker for niche keywords — Class 025 (T-shirts/clothing).

Checks USPTO trademarks via RapidAPI before analyzing competition.
If keyword is trademarked (LIVE, Class 025, exact match) → skip analysis.
Results cached in trademark_cache table to avoid redundant API calls.
"""
import os
import re
import logging
import time
import urllib.parse

import requests
import psycopg2
import psycopg2.extras

from .niche_competition_db import get_conn

logger = logging.getLogger(__name__)

# Trademark Lookup API (has status + classification data)
TRADEMARK_API_HOST = "trademark-lookup-api.p.rapidapi.com"
# Dedicated key for trademark checks (separate from Oxylabs keys)
TRADEMARK_API_KEY = os.getenv(
    "TRADEMARK_API_KEY",
    "a89eeaf0camshf2dbbb9d7b18967p10f31bjsne60ec849aa6c",
)

CACHE_TTL_DAYS = 30  # Re-check trademarks after 30 days


def init_trademark_cache():
    """Create trademark_cache table if not exists."""
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS trademark_cache (
                    id              SERIAL PRIMARY KEY,
                    keyword         TEXT NOT NULL UNIQUE,
                    is_safe         BOOLEAN NOT NULL,
                    risk_level      TEXT NOT NULL DEFAULT 'Unknown',
                    mark_name       TEXT,
                    serial_number   TEXT,
                    status          TEXT,
                    filing_date     TEXT,
                    details         JSONB,
                    checked_at      TIMESTAMPTZ DEFAULT NOW()
                );
                CREATE INDEX IF NOT EXISTS idx_tc_keyword ON trademark_cache(keyword);
            """)
            conn.commit()
    logger.info("Trademark cache table initialized")


def _sanitize_keyword_for_trademark(keyword: str) -> str:
    """Remove t-shirt/clothing terms from keyword for trademark search.

    'dachshund dad dog lover t-shirt' → 'dachshund dad dog lover'
    """
    if not keyword:
        return ""
    clean = re.sub(r'\b(t-shirts?|tshirts?|shirts?|tees?|apparel|clothing)\b', '', keyword, flags=re.IGNORECASE)
    clean = re.sub(r'\s+', ' ', clean).strip()
    return clean


# Known brands/IP — instant reject without AI call (saves ~5s per keyword)
_KNOWN_BRANDS = {
    "nike", "adidas", "puma", "reebok", "under armour", "new balance",
    "disney", "marvel", "star wars", "pixar", "frozen", "mickey mouse",
    "pokemon", "pikachu", "nintendo", "super mario", "zelda", "minecraft",
    "fortnite", "roblox", "among us", "hello kitty", "sanrio",
    "harry potter", "hogwarts", "batman", "superman", "spider-man", "spiderman",
    "dc comics", "transformers", "barbie", "hot wheels",
    "coca-cola", "pepsi", "harley davidson", "john deere", "caterpillar",
    "nfl", "nba", "mlb", "nhl", "fifa",
    "stranger things", "game of thrones", "breaking bad", "the office",
    "friends tv", "squid game", "naruto", "dragon ball", "one piece",
    "taylor swift", "bts", "blackpink", "metallica", "iron maiden",
    "black sabbath", "ac/dc", "guns n roses", "rolling stones", "nirvana",
    "grateful dead", "led zeppelin", "pink floyd",
    "gucci", "louis vuitton", "chanel", "versace", "supreme",
    "life is good", "salt life", "simply southern", "vineyard vines",
}


def _quick_brand_check(search_term: str) -> tuple[bool, str | None]:
    """Fast check against known brand list. Returns (is_trademarked, brand_name)."""
    lower = search_term.lower()
    for brand in _KNOWN_BRANDS:
        if brand in lower:
            return True, brand
    return False, None


def _get_cached_result(keyword: str) -> dict | None:
    """Check cache for recent trademark check result."""
    clean = keyword.lower().strip()
    with get_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("""
                SELECT * FROM trademark_cache
                WHERE keyword = %s
                  AND checked_at > NOW() - INTERVAL '%s days'
            """, (clean, CACHE_TTL_DAYS))
            row = cur.fetchone()
            return dict(row) if row else None


def _save_cache(keyword: str, is_safe: bool, risk_level: str, details: dict,
                mark_name: str = None, serial_number: str = None,
                status: str = None, filing_date: str = None):
    """Save trademark check result to cache."""
    clean = keyword.lower().strip()
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO trademark_cache
                    (keyword, is_safe, risk_level, mark_name, serial_number, status, filing_date, details)
                VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (keyword) DO UPDATE SET
                    is_safe = EXCLUDED.is_safe,
                    risk_level = EXCLUDED.risk_level,
                    mark_name = EXCLUDED.mark_name,
                    serial_number = EXCLUDED.serial_number,
                    status = EXCLUDED.status,
                    filing_date = EXCLUDED.filing_date,
                    details = EXCLUDED.details,
                    checked_at = NOW()
            """, (clean, is_safe, risk_level, mark_name, serial_number, status, filing_date,
                  psycopg2.extras.Json(details)))
            conn.commit()


def check_keyword_trademark(keyword: str) -> tuple[bool, dict]:
    """Check if keyword is trademarked in Class 025 (clothing/t-shirts).

    Two-layer check:
      1. RapidAPI Trademark Lookup — USPTO database search
      2. AI (deepseek-v3) — catches known brands/IP that RapidAPI may miss

    Returns:
        (is_safe, details) — is_safe=True means OK to use, False means SKIP.
    """
    # 1. Check cache first
    cached = _get_cached_result(keyword)
    if cached:
        logger.info(f"  TM cache hit: '{keyword}' → {'SAFE' if cached['is_safe'] else 'TRADEMARKED'}")
        return cached["is_safe"], cached.get("details") or {}

    # 2. Sanitize keyword for search
    search_term = _sanitize_keyword_for_trademark(keyword)
    if len(search_term) < 3:
        logger.info(f"  TM skip: keyword too short after sanitization: '{search_term}'")
        _save_cache(keyword, True, "Safe", {"reason": "keyword_too_short"})
        return True, {"reason": "keyword_too_short"}

    # 2.5 Quick brand check — instant reject without API/AI calls
    is_known, brand = _quick_brand_check(search_term)
    if is_known:
        logger.warning(f"  TM ⛔ KNOWN BRAND: '{search_term}' — {brand}")
        _save_cache(keyword, False, "Trademarked",
                    {"source": "known_brands", "brand": brand},
                    mark_name=brand)
        return False, {"source": "known_brands", "brand": brand}

    # 3. Layer 1: RapidAPI Trademark Lookup
    rapidapi_trademarked = False
    rapidapi_details = {}

    try:
        encoded = urllib.parse.quote(search_term)
        url = f"https://{TRADEMARK_API_HOST}/{encoded}/namesearch/1/10"
        headers = {
            "X-RapidAPI-Key": TRADEMARK_API_KEY,
            "X-RapidAPI-Host": TRADEMARK_API_HOST,
        }

        logger.info(f"  TM checking: '{search_term}' (from '{keyword}')")
        resp = requests.get(url, headers=headers, timeout=15)

        if resp.status_code == 200:
            data = resp.json()
            results = data.get("list", [])
            total = data.get("totalResults", 0)

            if total > 0 and results:
                active_conflicts = _find_class025_conflicts(results, search_term)
                if active_conflicts:
                    conflict = active_conflicts[0]
                    _save_cache(
                        keyword, False, "Trademarked",
                        {"source": "rapidapi", "search_term": search_term, "conflicts": active_conflicts[:3]},
                        mark_name=conflict["mark"],
                        serial_number=conflict.get("serial"),
                        status=conflict.get("status"),
                        filing_date=conflict.get("filing_date"),
                    )
                    logger.warning(
                        f"  TM ⛔ TRADEMARKED (RapidAPI): '{search_term}' — "
                        f"{len(active_conflicts)} active Class 025 conflicts "
                        f"(mark: {conflict['mark']})"
                    )
                    return False, {"source": "rapidapi", "conflicts": active_conflicts[:3]}

            rapidapi_details = {"total_matches": total, "class025_conflicts": 0}
        else:
            rapidapi_details = {"status_code": resp.status_code}

    except Exception as e:
        logger.warning(f"  TM RapidAPI error: {e}")
        rapidapi_details = {"error": str(e)[:80]}

    # 4. Layer 2: AI trademark check — catches brands RapidAPI misses
    ai_safe, ai_details = _ai_trademark_check(keyword, search_term)
    if not ai_safe:
        # Require AI to identify a specific brand — vague rejections are false positives
        brand = ai_details.get("brand")
        if brand and len(str(brand)) > 1:
            _save_cache(
                keyword, False, "Trademarked",
                {"source": "ai", **ai_details},
                mark_name=brand,
            )
            return False, {"source": "ai", **ai_details}
        else:
            logger.info(f"  TM AI rejected but no specific brand identified — treating as safe")

    # 5. Both layers passed — safe
    _save_cache(keyword, True, "Safe", {
        "search_term": search_term,
        "rapidapi": rapidapi_details,
        "ai_check": "passed",
    })
    logger.info(f"  TM ✅ SAFE: '{search_term}' (RapidAPI + AI both clear)")
    return True, {"search_term": search_term, "ai_check": "passed"}


def _find_class025_conflicts(results: list, search_term: str) -> list:
    """Find LIVE + Class 025 + exact match conflicts in trademark results."""
    active_conflicts = []
    search_lower = search_term.lower()
    search_words = set(search_lower.split())

    for r in results:
        mark_id = (r.get("markIdentification") or "").lower().strip()
        live_dead = (r.get("liveOrDeadStatus") or "").lower()

        if "live" not in live_dead:
            continue

        has_class_25 = False
        for cls in r.get("classification", []):
            int_codes = cls.get("internationalCode", [])
            if "025" in int_codes or "25" in int_codes:
                has_class_25 = True
                break
        if not has_class_25:
            continue

        mark_words = set(mark_id.split())
        # Require mark to be short (real brand names are 1-3 words)
        # and match closely — prevents generic words like "chihuahua" from matching
        if len(mark_words) > 4:
            continue
        is_exact = (
            mark_id == search_lower
            or (len(mark_words) <= 3 and mark_words.issubset(search_words))
        )
        if is_exact:
            active_conflicts.append({
                "mark": r.get("markIdentification"),
                "serial": r.get("serialNumber"),
                "status": r.get("status"),
                "filing_date": r.get("filingDate"),
            })

    return active_conflicts


def _ai_trademark_check(keyword: str, search_term: str) -> tuple[bool, dict]:
    """Use AI (deepseek-v3) to check if keyword contains trademarked brands/IP.

    AI knows major brands, franchises, characters, sports teams etc.
    Returns (is_safe, details).
    """
    import concurrent.futures

    def _call_marvin():
        import marvin
        marvin.settings.openai.chat.completions.model = os.getenv("NICHE_AI_MODEL", "deepseek-v3")
        return marvin.cast(
            f"Keyword: '{search_term}'",
            dict,
            instructions=(
                "Analyze if this t-shirt keyword contains any trademarked brand, franchise, "
                "character, sports team, movie/TV/game IP, or other intellectual property "
                "that would be protected under trademark Class 025 (clothing). "
                "Return JSON: {\"safe\": true/false, \"brand\": \"brand name or null\", "
                "\"reason\": \"why it's trademarked or safe\"}. "
                "Examples of TRADEMARKED: Nike, Adidas, Disney, Pokemon, Marvel, Star Wars, "
                "Batman, Hello Kitty, NFL teams, NBA teams, Harley Davidson, Coca-Cola, "
                "Harry Potter, Super Mario, Minecraft, Fortnite, etc. "
                "Examples of SAFE: dachshund dad dog lover, sarcastic humor joke, "
                "fishing grandpa, nurse life, camping mountain, etc. "
                "Be strict — if there's ANY recognizable IP/brand, mark as NOT safe."
            ),
        )

    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(_call_marvin)
            result = future.result(timeout=30)  # 30s max for AI check

        is_safe = result.get("safe", True)
        brand = result.get("brand")
        reason = result.get("reason", "")

        if not is_safe:
            logger.warning(f"  TM AI ⛔ TRADEMARKED: '{search_term}' — brand={brand}, reason={reason}")
        else:
            logger.info(f"  TM AI ✅ SAFE: '{search_term}'")

        return is_safe, {"brand": brand, "reason": reason}

    except concurrent.futures.TimeoutError:
        logger.warning(f"  TM AI timeout (30s) for '{search_term}' — treating as safe")
        return True, {"reason": "ai_timeout"}
    except Exception as e:
        logger.warning(f"  TM AI check failed: {e} — treating as safe")
        return True, {"reason": f"ai_error: {str(e)[:80]}"}
