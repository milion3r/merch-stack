"""DB operations for niche competition analysis.

Tables:
  niche_competition_analysis  — per-product analysis summary
  niche_competition_products  — individual search result classifications
"""
import json
import logging
from contextlib import contextmanager

import psycopg2
import psycopg2.extras
import psycopg2.pool

from .config import DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD

logger = logging.getLogger(__name__)

_pool = None


def _get_pool():
    global _pool
    if _pool is None or _pool.closed:
        _pool = psycopg2.pool.SimpleConnectionPool(
            minconn=1, maxconn=3,
            host=DB_HOST, port=DB_PORT, dbname=DB_NAME,
            user=DB_USER, password=DB_PASSWORD,
        )
    return _pool


@contextmanager
def get_conn():
    pool = _get_pool()
    conn = pool.getconn()
    try:
        yield conn
    finally:
        pool.putconn(conn)


def init_niche_competition_tables():
    """Create niche competition tables if they don't exist."""
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS niche_competition_analysis (
                    id                    SERIAL PRIMARY KEY,
                    asin                  TEXT NOT NULL,
                    original_title        TEXT,
                    brand                 TEXT,
                    is_merch_source       BOOLEAN,
                    source_bsr            INTEGER,
                    extracted_keyword     TEXT NOT NULL,
                    search_keyword        TEXT NOT NULL,
                    total_search_results  INTEGER,
                    pages_analyzed        INTEGER DEFAULT 0,
                    products_scanned      INTEGER DEFAULT 0,
                    exact_competitors     INTEGER DEFAULT 0,
                    exact_merch           INTEGER DEFAULT 0,
                    exact_fba             INTEGER DEFAULT 0,
                    exact_unknown_type    INTEGER DEFAULT 0,
                    partial_competitors   INTEGER DEFAULT 0,
                    unrelated_count       INTEGER DEFAULT 0,
                    competition_ratio     NUMERIC(5,4),
                    trademark_status      TEXT DEFAULT 'unknown',
                    ai_assessment         TEXT,
                    analyzed_at           TIMESTAMPTZ DEFAULT NOW(),
                    UNIQUE(asin, search_keyword)
                );

                CREATE TABLE IF NOT EXISTS niche_competition_products (
                    id                SERIAL PRIMARY KEY,
                    analysis_id       INTEGER REFERENCES niche_competition_analysis(id) ON DELETE CASCADE,
                    asin              TEXT NOT NULL,
                    title             TEXT,
                    brand             TEXT,
                    price             NUMERIC(10,2),
                    rating            NUMERIC(3,1),
                    reviews_count     INTEGER,
                    pos               INTEGER,
                    page              INTEGER,
                    is_prime          BOOLEAN,
                    is_sponsored      BOOLEAN DEFAULT FALSE,
                    classification    TEXT NOT NULL,  -- 'exact_match', 'partial_match', 'unrelated'
                    is_merch          BOOLEAN,
                    merch_signals     JSONB,
                    UNIQUE(analysis_id, asin)
                );

                CREATE INDEX IF NOT EXISTS idx_nca_asin ON niche_competition_analysis(asin);
                CREATE INDEX IF NOT EXISTS idx_nca_keyword ON niche_competition_analysis(search_keyword);
                CREATE INDEX IF NOT EXISTS idx_nca_ratio ON niche_competition_analysis(competition_ratio);
                CREATE INDEX IF NOT EXISTS idx_ncp_analysis ON niche_competition_products(analysis_id);
                CREATE INDEX IF NOT EXISTS idx_ncp_class ON niche_competition_products(classification);
            """)

            # Add trademark_status column if it doesn't exist (for existing tables)
            # CockroachDB doesn't support ALTER TABLE inside DO $$ blocks
            try:
                cur.execute("ALTER TABLE niche_competition_analysis ADD COLUMN IF NOT EXISTS trademark_status TEXT DEFAULT 'unknown'")
            except Exception:
                conn.rollback()

            conn.commit()
    logger.info("Niche competition tables initialized")


def get_products_for_analysis(limit: int = 20) -> list[dict]:
    """Get enriched products with BSR that haven't been analyzed yet.

    Uses advisory locks to prevent concurrent runs from picking the same products.
    Prioritizes low BSR (proven demand) and unique niches.
    """
    with get_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            # First ensure lock table exists
            cur.execute("""
                CREATE TABLE IF NOT EXISTS niche_analysis_locks (
                    asin TEXT PRIMARY KEY,
                    locked_at TIMESTAMPTZ DEFAULT NOW()
                )
            """)
            # Clean stale locks older than 30 minutes
            cur.execute("DELETE FROM niche_analysis_locks WHERE locked_at < NOW() - INTERVAL '30 minutes'")
            conn.commit()

            cur.execute("""
                SELECT DISTINCT ON (ap.asin)
                    ap.asin,
                    ap.title,
                    ap.brand,
                    ap.primary_bsr,
                    ap.is_merch_by_amazon,
                    ap.price
                FROM amazon_products ap
                WHERE ap.primary_bsr IS NOT NULL
                  AND ap.primary_bsr > 100
                  AND ap.primary_bsr < 500000
                  AND ap.title IS NOT NULL
                  AND ap.title != ''
                  AND (ap.title ILIKE '%%t-shirt%%' OR ap.title ILIKE '%%tshirt%%'
                       OR ap.title ILIKE '%%shirt%%' OR ap.title ILIKE '%%tee%%')
                  AND NOT EXISTS (
                      SELECT 1 FROM niche_competition_analysis nca
                      WHERE nca.asin = ap.asin
                  )
                  AND NOT EXISTS (
                      SELECT 1 FROM niche_analysis_locks nal
                      WHERE nal.asin = ap.asin
                  )
                ORDER BY ap.asin, ap.primary_bsr ASC
            """)
            all_rows = cur.fetchall()

    # Deduplicate by rough title similarity (first 30 chars lowercase)
    # Prioritize: merch products first, then by BSR
    import random
    rows = [dict(r) for r in all_rows]
    random.shuffle(rows)  # randomize within same priority
    rows.sort(key=lambda r: (not r.get("is_merch_by_amazon", False), r.get("primary_bsr", 999999)))

    seen_prefixes = set()
    unique = []
    for r in rows:
        prefix = (r["title"] or "")[:30].lower().strip()
        if prefix not in seen_prefixes:
            seen_prefixes.add(prefix)
            unique.append(dict(r))
            if len(unique) >= limit:
                break

    # Lock selected products so concurrent runs skip them
    if unique:
        with get_conn() as conn:
            with conn.cursor() as cur:
                for r in unique:
                    cur.execute(
                        "INSERT INTO niche_analysis_locks (asin) VALUES (%s) ON CONFLICT DO NOTHING",
                        (r["asin"],)
                    )
                conn.commit()

    return unique


def save_analysis(analysis: dict) -> int:
    """Save competition analysis result. Returns analysis_id."""
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO niche_competition_analysis (
                    asin, original_title, brand, is_merch_source, source_bsr,
                    extracted_keyword, search_keyword,
                    total_search_results, pages_analyzed, products_scanned,
                    exact_competitors, exact_merch, exact_fba, exact_unknown_type,
                    partial_competitors, unrelated_count,
                    competition_ratio, trademark_status, ai_assessment
                ) VALUES (
                    %(asin)s, %(original_title)s, %(brand)s, %(is_merch_source)s, %(source_bsr)s,
                    %(extracted_keyword)s, %(search_keyword)s,
                    %(total_search_results)s, %(pages_analyzed)s, %(products_scanned)s,
                    %(exact_competitors)s, %(exact_merch)s, %(exact_fba)s, %(exact_unknown_type)s,
                    %(partial_competitors)s, %(unrelated_count)s,
                    %(competition_ratio)s, %(trademark_status)s, %(ai_assessment)s
                )
                ON CONFLICT (asin, search_keyword) DO UPDATE SET
                    total_search_results = EXCLUDED.total_search_results,
                    pages_analyzed = EXCLUDED.pages_analyzed,
                    products_scanned = EXCLUDED.products_scanned,
                    exact_competitors = EXCLUDED.exact_competitors,
                    exact_merch = EXCLUDED.exact_merch,
                    exact_fba = EXCLUDED.exact_fba,
                    exact_unknown_type = EXCLUDED.exact_unknown_type,
                    partial_competitors = EXCLUDED.partial_competitors,
                    unrelated_count = EXCLUDED.unrelated_count,
                    competition_ratio = EXCLUDED.competition_ratio,
                    trademark_status = EXCLUDED.trademark_status,
                    ai_assessment = EXCLUDED.ai_assessment,
                    analyzed_at = NOW()
                RETURNING id
            """, analysis)
            analysis_id = cur.fetchone()[0]
            conn.commit()
    return analysis_id


def save_competition_products(analysis_id: int, products: list[dict]):
    """Save individual product classifications for an analysis."""
    if not products:
        return 0
    saved = 0
    with get_conn() as conn:
        with conn.cursor() as cur:
            for p in products:
                try:
                    cur.execute("""
                        INSERT INTO niche_competition_products (
                            analysis_id, asin, title, brand, price,
                            rating, reviews_count, pos, page,
                            is_prime, is_sponsored, classification,
                            is_merch, merch_signals
                        ) VALUES (
                            %s, %s, %s, %s, %s,
                            %s, %s, %s, %s,
                            %s, %s, %s,
                            %s, %s
                        )
                        ON CONFLICT (analysis_id, asin) DO UPDATE SET
                            classification = EXCLUDED.classification,
                            is_merch = EXCLUDED.is_merch,
                            merch_signals = EXCLUDED.merch_signals
                    """, (
                        analysis_id, p["asin"], p.get("title"), p.get("brand"),
                        p.get("price"),
                        p.get("rating"), p.get("reviews_count"),
                        p.get("pos"), p.get("page"),
                        p.get("is_prime"), p.get("is_sponsored", False),
                        p["classification"],
                        p.get("is_merch"),
                        json.dumps(p["merch_signals"]) if p.get("merch_signals") else None,
                    ))
                    saved += 1
                except Exception as e:
                    logger.warning(f"Failed to save product {p.get('asin')}: {e}")
            conn.commit()
    return saved


def get_analysis_results(limit: int = 50, min_exact: int = 0) -> list[dict]:
    """Get analysis results for dashboard, ordered by competition ratio."""
    with get_conn() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            cur.execute("""
                SELECT * FROM niche_competition_analysis
                WHERE exact_competitors >= %s
                ORDER BY competition_ratio ASC, exact_competitors ASC
                LIMIT %s
            """, (min_exact, limit))
            return [dict(r) for r in cur.fetchall()]


def release_lock(asin: str):
    """Release analysis lock for a product after it's been analyzed or on error."""
    try:
        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM niche_analysis_locks WHERE asin = %s", (asin,))
                conn.commit()
    except Exception:
        pass  # Non-critical — lock will expire after 30 min anyway
