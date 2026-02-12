"""System B — Database client (PostgreSQL)."""
import json
import psycopg2
import logging
from datetime import date
from contextlib import contextmanager
from typing import Optional

from .config import DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD
from .models import Product

logger = logging.getLogger(__name__)

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS sb_products (
    id SERIAL PRIMARY KEY,
    asin TEXT NOT NULL,
    marketplace TEXT NOT NULL DEFAULT 'com',
    title TEXT,
    brand TEXT,
    seller TEXT,
    date_first_available DATE,
    bsr INTEGER,
    bsr_category TEXT,
    price NUMERIC(10,2),
    currency TEXT DEFAULT 'USD',
    product_url TEXT,
    image_url TEXT,
    rating NUMERIC(3,1),
    review_count INTEGER,
    bought_past_month INTEGER,
    is_merch BOOLEAN DEFAULT FALSE,
    merch_signals JSONB DEFAULT '[]',
    trademark_status TEXT DEFAULT 'unchecked',
    trademark_matches JSONB DEFAULT '[]',
    discovery_source TEXT,
    keywords JSONB DEFAULT '[]',
    competition_count INTEGER DEFAULT 0,
    niche_score NUMERIC(6,2) DEFAULT 0,
    first_seen_at TIMESTAMPTZ DEFAULT NOW(),
    last_updated_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(asin, marketplace)
);

CREATE INDEX IF NOT EXISTS idx_sb_bsr ON sb_products(bsr) WHERE bsr IS NOT NULL;
CREATE INDEX IF NOT EXISTS idx_sb_merch ON sb_products(is_merch) WHERE is_merch = TRUE;
CREATE INDEX IF NOT EXISTS idx_sb_tm ON sb_products(trademark_status);
CREATE INDEX IF NOT EXISTS idx_sb_niche ON sb_products(niche_score DESC);
CREATE INDEX IF NOT EXISTS idx_sb_disc ON sb_products(discovery_source);
CREATE INDEX IF NOT EXISTS idx_sb_fresh ON sb_products(date_first_available DESC NULLS LAST);

CREATE TABLE IF NOT EXISTS sb_niches (
    id SERIAL PRIMARY KEY,
    keyword TEXT NOT NULL,
    marketplace TEXT NOT NULL DEFAULT 'com',
    competition_count INTEGER DEFAULT 0,
    avg_bsr INTEGER,
    min_bsr INTEGER,
    avg_price NUMERIC(10,2),
    avg_reviews INTEGER,
    merch_ratio NUMERIC(5,2) DEFAULT 0,
    trademark_risk_count INTEGER DEFAULT 0,
    trend_score NUMERIC(5,1) DEFAULT 0,
    opportunity_score NUMERIC(6,2) DEFAULT 0,
    analyzed_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE(keyword, marketplace)
);

CREATE TABLE IF NOT EXISTS sb_runs (
    id SERIAL PRIMARY KEY,
    run_type TEXT NOT NULL,
    marketplace TEXT,
    phase TEXT,
    products_found INTEGER DEFAULT 0,
    products_new INTEGER DEFAULT 0,
    merch_detected INTEGER DEFAULT 0,
    trademarks_checked INTEGER DEFAULT 0,
    errors INTEGER DEFAULT 0,
    duration_seconds INTEGER DEFAULT 0,
    status TEXT DEFAULT 'running',
    error_message TEXT,
    started_at TIMESTAMPTZ DEFAULT NOW(),
    finished_at TIMESTAMPTZ
);
"""


@contextmanager
def get_conn():
    """Connection context manager."""
    conn = psycopg2.connect(
        host=DB_HOST, port=DB_PORT, dbname=DB_NAME,
        user=DB_USER, password=DB_PASSWORD,
    )
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_schema():
    """Create tables if they don't exist."""
    with get_conn() as conn:
        conn.cursor().execute(SCHEMA_SQL)
    logger.info("System B schema initialized")


def upsert_products(products: list[Product]) -> dict:
    """Upsert products. Returns {inserted, updated, merch_count}."""
    if not products:
        return {"inserted": 0, "updated": 0, "merch_count": 0}

    inserted = updated = merch_count = 0
    with get_conn() as conn:
        cur = conn.cursor()
        for p in products:
            cur.execute("""
                INSERT INTO sb_products
                    (asin, marketplace, title, brand, seller, date_first_available,
                     bsr, bsr_category, price, currency, product_url, image_url,
                     rating, review_count, bought_past_month,
                     is_merch, merch_signals,
                     trademark_status, trademark_matches,
                     discovery_source, keywords, competition_count, niche_score)
                VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s::jsonb,%s,%s::jsonb,%s,%s::jsonb,%s,%s)
                ON CONFLICT (asin, marketplace) DO UPDATE SET
                    title = EXCLUDED.title,
                    brand = COALESCE(EXCLUDED.brand, sb_products.brand),
                    seller = COALESCE(EXCLUDED.seller, sb_products.seller),
                    date_first_available = COALESCE(EXCLUDED.date_first_available, sb_products.date_first_available),
                    bsr = COALESCE(EXCLUDED.bsr, sb_products.bsr),
                    bsr_category = COALESCE(EXCLUDED.bsr_category, sb_products.bsr_category),
                    price = EXCLUDED.price,
                    image_url = COALESCE(EXCLUDED.image_url, sb_products.image_url),
                    rating = COALESCE(EXCLUDED.rating, sb_products.rating),
                    review_count = COALESCE(EXCLUDED.review_count, sb_products.review_count),
                    bought_past_month = COALESCE(EXCLUDED.bought_past_month, sb_products.bought_past_month),
                    is_merch = EXCLUDED.is_merch OR sb_products.is_merch,
                    merch_signals = CASE
                        WHEN EXCLUDED.is_merch THEN EXCLUDED.merch_signals
                        ELSE sb_products.merch_signals
                    END,
                    trademark_status = CASE
                        WHEN EXCLUDED.trademark_status != 'unchecked' THEN EXCLUDED.trademark_status
                        ELSE sb_products.trademark_status
                    END,
                    trademark_matches = CASE
                        WHEN EXCLUDED.trademark_status != 'unchecked' THEN EXCLUDED.trademark_matches
                        ELSE sb_products.trademark_matches
                    END,
                    discovery_source = COALESCE(EXCLUDED.discovery_source, sb_products.discovery_source),
                    keywords = (
                        SELECT COALESCE(jsonb_agg(DISTINCT val), '[]'::jsonb)
                        FROM jsonb_array_elements(sb_products.keywords || EXCLUDED.keywords) val
                    ),
                    competition_count = GREATEST(EXCLUDED.competition_count, sb_products.competition_count),
                    niche_score = GREATEST(EXCLUDED.niche_score, sb_products.niche_score),
                    last_updated_at = NOW()
                RETURNING (xmax = 0) as is_insert
            """, (
                p.asin, p.marketplace, p.title, p.brand, p.seller,
                p.date_first_available, p.bsr, p.bsr_category,
                p.price, p.currency, p.product_url, p.image_url,
                p.rating, p.review_count, p.bought_past_month,
                p.is_merch, json.dumps(p.merch_signals),
                p.trademark_status, json.dumps(p.trademark_matches),
                p.discovery_source, json.dumps(p.keywords),
                p.competition_count, p.niche_score,
            ))
            row = cur.fetchone()
            if row and row[0]:
                inserted += 1
            else:
                updated += 1
            if p.is_merch:
                merch_count += 1

    return {"inserted": inserted, "updated": updated, "merch_count": merch_count}


def upsert_niche(niche: dict) -> None:
    """Upsert niche analysis."""
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO sb_niches
                (keyword, marketplace, competition_count, avg_bsr, min_bsr,
                 avg_price, avg_reviews, merch_ratio, trademark_risk_count,
                 trend_score, opportunity_score)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)
            ON CONFLICT (keyword, marketplace) DO UPDATE SET
                competition_count = EXCLUDED.competition_count,
                avg_bsr = EXCLUDED.avg_bsr,
                min_bsr = EXCLUDED.min_bsr,
                avg_price = EXCLUDED.avg_price,
                avg_reviews = EXCLUDED.avg_reviews,
                merch_ratio = EXCLUDED.merch_ratio,
                trademark_risk_count = EXCLUDED.trademark_risk_count,
                trend_score = EXCLUDED.trend_score,
                opportunity_score = EXCLUDED.opportunity_score,
                analyzed_at = NOW()
        """, (
            niche["keyword"], niche.get("marketplace", "com"),
            niche.get("competition_count", 0), niche.get("avg_bsr"),
            niche.get("min_bsr"), niche.get("avg_price"),
            niche.get("avg_reviews"), niche.get("merch_ratio", 0),
            niche.get("trademark_risk_count", 0),
            niche.get("trend_score", 0), niche.get("opportunity_score", 0),
        ))


def log_run(run_type: str, **kw) -> int:
    """Start a run log. Returns run ID."""
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            INSERT INTO sb_runs (run_type, marketplace, phase, status)
            VALUES (%s, %s, %s, 'running') RETURNING id
        """, (run_type, kw.get("marketplace"), kw.get("phase", "")))
        return cur.fetchone()[0]


def finish_run(run_id: int, **kw):
    """Complete a run log."""
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            UPDATE sb_runs SET
                products_found=%s, products_new=%s, merch_detected=%s,
                trademarks_checked=%s, errors=%s, duration_seconds=%s,
                status=%s, error_message=%s, finished_at=NOW()
            WHERE id=%s
        """, (
            kw.get("products_found", 0), kw.get("products_new", 0),
            kw.get("merch_detected", 0), kw.get("trademarks_checked", 0),
            kw.get("errors", 0), kw.get("duration_seconds", 0),
            kw.get("status", "completed"), kw.get("error"),
            run_id,
        ))


def get_products_needing_enrichment(marketplace: str, limit: int = 30) -> list[dict]:
    """Products missing BSR or date_first_available."""
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT asin, marketplace FROM sb_products
            WHERE marketplace = %s AND (bsr IS NULL OR date_first_available IS NULL)
            ORDER BY last_updated_at ASC LIMIT %s
        """, (marketplace, limit))
        return [{"asin": r[0], "marketplace": r[1]} for r in cur.fetchall()]


def get_products_needing_trademark(marketplace: str, limit: int = 50) -> list[dict]:
    """Products with unchecked trademark status."""
    with get_conn() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT asin, marketplace, title, brand FROM sb_products
            WHERE marketplace = %s AND trademark_status = 'unchecked'
            ORDER BY niche_score DESC, last_updated_at ASC LIMIT %s
        """, (marketplace, limit))
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]


def get_stats(marketplace: str = None) -> dict:
    """Get DB statistics."""
    with get_conn() as conn:
        cur = conn.cursor()
        if marketplace:
            cur.execute("SELECT COUNT(*) FROM sb_products WHERE marketplace = %s", (marketplace,))
            total = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM sb_products WHERE marketplace = %s AND is_merch = TRUE", (marketplace,))
            merch = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM sb_products WHERE marketplace = %s AND bsr IS NOT NULL", (marketplace,))
            with_bsr = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM sb_products WHERE marketplace = %s AND trademark_status != 'unchecked'", (marketplace,))
            tm_checked = cur.fetchone()[0]
        else:
            cur.execute("SELECT COUNT(*) FROM sb_products")
            total = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM sb_products WHERE is_merch = TRUE")
            merch = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM sb_products WHERE bsr IS NOT NULL")
            with_bsr = cur.fetchone()[0]
            cur.execute("SELECT COUNT(*) FROM sb_products WHERE trademark_status != 'unchecked'")
            tm_checked = cur.fetchone()[0]
        return {"total": total, "merch": merch, "with_bsr": with_bsr, "tm_checked": tm_checked}
