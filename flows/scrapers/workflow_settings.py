"""Dynamic workflow settings stored in PostgreSQL.

Flows read settings from DB instead of hardcoded values.
Dashboard at :5558 provides UI to change them.
"""
import logging
from contextlib import contextmanager

import psycopg2
import psycopg2.extras

from .config import DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD

logger = logging.getLogger(__name__)

_conn_cache = None


def _get_conn():
    global _conn_cache
    if _conn_cache is None or _conn_cache.closed:
        _conn_cache = psycopg2.connect(
            host=DB_HOST, port=DB_PORT, dbname=DB_NAME,
            user=DB_USER, password=DB_PASSWORD,
        )
        _conn_cache.autocommit = True
    return _conn_cache


def init_settings_table():
    """Create workflow_settings table if not exists and seed defaults."""
    conn = _get_conn()
    with conn.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS workflow_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL,
                description TEXT,
                category TEXT DEFAULT 'general',
                updated_at TIMESTAMPTZ DEFAULT NOW()
            );
        """)

        # Seed defaults (ON CONFLICT DO NOTHING — don't overwrite user changes)
        defaults = [
            # MD Enrichment — data sources
            ("enrichment_md_enabled", "false", "Enable MerchDominator as BSR data source", "enrichment"),
            ("enrichment_oxylabs_enabled", "true", "Enable Oxylabs/RapidAPI as BSR data source", "enrichment"),
            # MD Enrichment — thresholds
            ("bsr_skip_threshold", "1200000", "Skip products with BSR above this value", "enrichment"),
            ("bsr_skip_consecutive", "3", "Skip rest of BKW after N consecutive high-BSR products", "enrichment"),
            ("stale_days", "4", "MD data older than this triggers Oxylabs fallback", "enrichment"),
            ("md_batch_concurrency", "10", "Concurrent MD API requests per batch", "enrichment"),
            ("enrichment_pause_seconds", "180", "Pause between enrichment cycles (seconds)", "enrichment"),
            ("process_mode", "skip_high_bsr", "Processing mode: 'all' or 'skip_high_bsr'", "enrichment"),

            # Auto-research rule
            ("auto_research_enabled", "true", "Auto-queue keyword research for low-BSR products", "auto_research"),
            ("auto_research_bsr_threshold", "500000", "BSR threshold for auto keyword research", "auto_research"),

            # Keyword Research
            ("keyword_pause_seconds", "120", "Pause between keyword research cycles (seconds)", "keyword"),
            ("min_quota_to_continue", "500", "Stop if monthly API quota drops below this", "keyword"),
            ("price_min", "13.39", "Amazon search price filter minimum", "keyword"),
            ("price_max", "23.00", "Amazon search price filter maximum", "keyword"),
            ("bestseller_pages", "3", "Number of bestseller pages to scrape per keyword", "keyword"),
            ("auto_approve_threshold", "1000", "Auto-approve keywords with fewer results than this", "keyword"),

            # Snowball
            ("snowball_min_words", "3", "Minimum words in snowball phrases", "snowball"),
            ("snowball_max_words", "5", "Maximum words in snowball phrases", "snowball"),
            ("snowball_tier_a_max_bsr", "100000", "BSR ceiling for Tier A (proven sellers)", "snowball"),
            ("snowball_tier_b_max_bsr", "500000", "BSR ceiling for Tier B", "snowball"),
            ("snowball_tier_c_max_bsr", "800000", "BSR ceiling for Tier C", "snowball"),
        ]

        for key, value, desc, cat in defaults:
            cur.execute("""
                INSERT INTO workflow_settings (key, value, description, category)
                VALUES (%s, %s, %s, %s)
                ON CONFLICT (key) DO NOTHING
            """, (key, value, desc, cat))

    logger.info("workflow_settings table initialized with defaults")


def get_setting(key: str, default=None):
    """Get a setting value. Returns string, caller converts type."""
    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute("SELECT value FROM workflow_settings WHERE key = %s", (key,))
            row = cur.fetchone()
            return row[0] if row else default
    except Exception as e:
        logger.warning(f"Failed to read setting '{key}': {e}")
        return default


def get_setting_int(key: str, default: int = 0) -> int:
    """Get setting as integer."""
    val = get_setting(key)
    if val is None:
        return default
    try:
        return int(val)
    except (ValueError, TypeError):
        return default


def get_setting_float(key: str, default: float = 0.0) -> float:
    """Get setting as float."""
    val = get_setting(key)
    if val is None:
        return default
    try:
        return float(val)
    except (ValueError, TypeError):
        return default


def get_setting_bool(key: str, default: bool = False) -> bool:
    """Get setting as boolean."""
    val = get_setting(key)
    if val is None:
        return default
    return val.lower() in ("true", "1", "yes", "on")


def get_all_settings() -> list[dict]:
    """Get all settings for dashboard display."""
    try:
        conn = _get_conn()
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("""
                SELECT key, value, description, category, updated_at
                FROM workflow_settings
                ORDER BY category, key
            """)
            return [dict(r) for r in cur.fetchall()]
    except Exception as e:
        logger.warning(f"Failed to read all settings: {e}")
        return []


def set_setting(key: str, value: str) -> bool:
    """Update a setting value."""
    try:
        conn = _get_conn()
        with conn.cursor() as cur:
            cur.execute("""
                UPDATE workflow_settings
                SET value = %s, updated_at = NOW()
                WHERE key = %s
            """, (value, key))
            return cur.rowcount > 0
    except Exception as e:
        logger.warning(f"Failed to set setting '{key}': {e}")
        return False


# ---------------------------------------------------------------------------
# Search Profiles + Snowball Tiers — tables, seeds, CRUD
# ---------------------------------------------------------------------------

def init_search_profiles_tables():
    """Create search_profiles and snowball_tiers tables if not exists, seed defaults."""
    conn = _get_conn()
    with conn.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS search_profiles (
                id SERIAL PRIMARY KEY,
                name TEXT NOT NULL UNIQUE,
                department TEXT,
                gender TEXT,
                themes TEXT[] DEFAULT '{}',
                occasions TEXT[] DEFAULT '{}',
                seller TEXT DEFAULT 'ATVPDKIKX0DER',
                price_min FLOAT DEFAULT 13.39,
                price_max FLOAT DEFAULT 23.00,
                sort_types TEXT[] DEFAULT '{bestsellers,featured,most_recent}',
                bestseller_pages INT DEFAULT 3,
                customer_reviews TEXT,
                deals TEXT,
                active BOOLEAN DEFAULT true,
                created_at TIMESTAMPTZ DEFAULT NOW()
            );
            CREATE TABLE IF NOT EXISTS snowball_tiers (
                id SERIAL PRIMARY KEY,
                name TEXT NOT NULL,
                position INT NOT NULL DEFAULT 0,
                bsr_min INT DEFAULT 0,
                bsr_max INT DEFAULT 100000,
                min_phrase_count INT DEFAULT 1,
                min_words INT DEFAULT 3,
                max_words INT DEFAULT 5,
                min_date_added DATE,
                source TEXT DEFAULT 'bsr',
                action TEXT DEFAULT 'keyword_research',
                action_sort TEXT DEFAULT 'bestsellers',
                action_pages INT DEFAULT 3,
                max_keywords_per_tier INT DEFAULT 50,
                active BOOLEAN DEFAULT true,
                created_at TIMESTAMPTZ DEFAULT NOW()
            );
        """)
        # Seed default profile (matches current hardcoded config)
        cur.execute("""
            INSERT INTO search_profiles (name, seller, price_min, price_max, sort_types, bestseller_pages)
            VALUES ('Default Profile', 'ATVPDKIKX0DER', 13.39, 23.00, '{bestsellers,featured,most_recent}', 3)
            ON CONFLICT (name) DO NOTHING
        """)
        # Seed default tiers (matches current A/B/C + N)
        for tier_data in [
            ('Tier A - Proven Sellers', 0, 0, 100000, 1, 'bsr', 'keyword_research'),
            ('Tier B - Good Sellers', 1, 100000, 500000, 2, 'bsr', 'keyword_research'),
            ('Tier C - Mid Range', 2, 500000, 800000, 2, 'bsr', 'keyword_research'),
            ('Tier N - Newest', 3, 0, 0, 3, 'newest', 'keyword_research'),
        ]:
            cur.execute("""
                INSERT INTO snowball_tiers (name, position, bsr_min, bsr_max, min_phrase_count, source, action)
                SELECT %s, %s, %s, %s, %s, %s, %s
                WHERE NOT EXISTS (SELECT 1 FROM snowball_tiers WHERE name = %s)
            """, (*tier_data, tier_data[0]))
    logger.info("search_profiles + snowball_tiers tables initialized")


# --- Profile CRUD ---

def get_all_profiles() -> list[dict]:
    """Get all search profiles."""
    conn = _get_conn()
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("SELECT * FROM search_profiles ORDER BY id")
        return [dict(r) for r in cur.fetchall()]


def get_profile(profile_id: int) -> dict:
    """Get single profile by ID."""
    conn = _get_conn()
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("SELECT * FROM search_profiles WHERE id = %s", (profile_id,))
        row = cur.fetchone()
        return dict(row) if row else None


def get_active_profiles() -> list[dict]:
    """Get only active search profiles."""
    conn = _get_conn()
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("SELECT * FROM search_profiles WHERE active = true ORDER BY id")
        return [dict(r) for r in cur.fetchall()]


def create_profile(data: dict) -> int:
    """Create a new search profile. Returns new ID."""
    conn = _get_conn()
    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO search_profiles (name, department, gender, themes, occasions,
                seller, price_min, price_max, sort_types, bestseller_pages,
                customer_reviews, deals, active)
            VALUES (%(name)s, %(department)s, %(gender)s, %(themes)s, %(occasions)s,
                %(seller)s, %(price_min)s, %(price_max)s, %(sort_types)s, %(bestseller_pages)s,
                %(customer_reviews)s, %(deals)s, %(active)s)
            RETURNING id
        """, data)
        return cur.fetchone()[0]


def update_profile(profile_id: int, data: dict) -> bool:
    """Update an existing search profile."""
    conn = _get_conn()
    sets = []
    params = []
    for key in ('name','department','gender','themes','occasions','seller',
                'price_min','price_max','sort_types','bestseller_pages',
                'customer_reviews','deals','active'):
        if key in data:
            sets.append(f"{key} = %s")
            params.append(data[key])
    if not sets:
        return False
    params.append(profile_id)
    with conn.cursor() as cur:
        cur.execute(f"UPDATE search_profiles SET {', '.join(sets)} WHERE id = %s", params)
        return cur.rowcount > 0


def delete_profile(profile_id: int) -> bool:
    """Delete a search profile."""
    conn = _get_conn()
    with conn.cursor() as cur:
        cur.execute("DELETE FROM search_profiles WHERE id = %s", (profile_id,))
        return cur.rowcount > 0


# --- Tier CRUD ---

def get_all_tiers() -> list[dict]:
    """Get all snowball tiers."""
    conn = _get_conn()
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("SELECT * FROM snowball_tiers ORDER BY position, id")
        return [dict(r) for r in cur.fetchall()]


def get_active_tiers() -> list[dict]:
    """Get only active snowball tiers."""
    conn = _get_conn()
    with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
        cur.execute("SELECT * FROM snowball_tiers WHERE active = true ORDER BY position, id")
        return [dict(r) for r in cur.fetchall()]


def create_tier(data: dict) -> int:
    """Create a new snowball tier. Returns new ID."""
    conn = _get_conn()
    with conn.cursor() as cur:
        cur.execute("""
            INSERT INTO snowball_tiers (name, position, bsr_min, bsr_max, min_phrase_count,
                min_words, max_words, min_date_added, source, action, action_sort,
                action_pages, max_keywords_per_tier, active)
            VALUES (%(name)s, %(position)s, %(bsr_min)s, %(bsr_max)s, %(min_phrase_count)s,
                %(min_words)s, %(max_words)s, %(min_date_added)s, %(source)s, %(action)s,
                %(action_sort)s, %(action_pages)s, %(max_keywords_per_tier)s, %(active)s)
            RETURNING id
        """, data)
        return cur.fetchone()[0]


def update_tier(tier_id: int, data: dict) -> bool:
    """Update an existing snowball tier."""
    conn = _get_conn()
    sets = []
    params = []
    for key in ('name','position','bsr_min','bsr_max','min_phrase_count',
                'min_words','max_words','min_date_added','source','action',
                'action_sort','action_pages','max_keywords_per_tier','active'):
        if key in data:
            sets.append(f"{key} = %s")
            params.append(data[key])
    if not sets:
        return False
    params.append(tier_id)
    with conn.cursor() as cur:
        cur.execute(f"UPDATE snowball_tiers SET {', '.join(sets)} WHERE id = %s", params)
        return cur.rowcount > 0


def delete_tier(tier_id: int) -> bool:
    """Delete a snowball tier."""
    conn = _get_conn()
    with conn.cursor() as cur:
        cur.execute("DELETE FROM snowball_tiers WHERE id = %s", (tier_id,))
        return cur.rowcount > 0
