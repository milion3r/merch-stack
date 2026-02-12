"""System B — Niche Scorer: find profitable niches with low BSR + low competition."""
import logging
from typing import Optional

from .db import get_conn
from .models import NicheAnalysis

logger = logging.getLogger(__name__)


def score_niche(keyword: str, marketplace: str = "com") -> Optional[NicheAnalysis]:
    """Calculate opportunity score for a keyword/niche.
    
    Formula:
        opportunity = (demand_signal * merch_signal) / (competition_penalty * tm_risk_penalty)
    
    Where:
        demand_signal = f(avg_bsr, bought_past_month, trend_score)
        merch_signal = merch_ratio (higher = validated market)
        competition_penalty = f(competition_count, avg_reviews)
        tm_risk_penalty = f(trademark_risk_count)
    """
    with get_conn() as conn:
        cur = conn.cursor()

        # Get products for this keyword
        cur.execute("""
            SELECT bsr, price, review_count, is_merch, bought_past_month,
                   trademark_status, rating
            FROM sb_products
            WHERE marketplace = %s
            AND keywords @> %s::jsonb
            AND bsr IS NOT NULL
        """, (marketplace, f'["{keyword}"]'))
        rows = cur.fetchall()

        if not rows:
            # Try fuzzy match on title
            cur.execute("""
                SELECT bsr, price, review_count, is_merch, bought_past_month,
                       trademark_status, rating
                FROM sb_products
                WHERE marketplace = %s
                AND title ILIKE %s
                AND bsr IS NOT NULL
            """, (marketplace, f"%{keyword}%"))
            rows = cur.fetchall()

        if not rows:
            return None

        bsrs = [r[0] for r in rows if r[0]]
        prices = [float(r[1]) for r in rows if r[1]]
        reviews = [r[2] for r in rows if r[2]]
        merch_flags = [r[3] for r in rows]
        bought = [r[4] for r in rows if r[4]]
        tm_statuses = [r[5] for r in rows]

        avg_bsr = int(sum(bsrs) / len(bsrs)) if bsrs else None
        min_bsr = min(bsrs) if bsrs else None
        avg_price = round(sum(prices) / len(prices), 2) if prices else None
        avg_reviews = int(sum(reviews) / len(reviews)) if reviews else None
        merch_count = sum(1 for m in merch_flags if m)
        merch_ratio = merch_count / len(rows) if rows else 0
        tm_risky = sum(1 for t in tm_statuses if t == "risky")

        # Get competition count
        cur.execute("""
            SELECT competition_count FROM sb_products
            WHERE marketplace = %s AND keywords @> %s::jsonb
            AND competition_count > 0
            ORDER BY competition_count DESC LIMIT 1
        """, (marketplace, f'["{keyword}"]'))
        comp_row = cur.fetchone()
        competition = comp_row[0] if comp_row else 0

    # ── Calculate opportunity score ──
    # Demand signal (0-100): lower BSR = higher demand
    if avg_bsr:
        if avg_bsr < 50000:
            demand = 90
        elif avg_bsr < 200000:
            demand = 70
        elif avg_bsr < 500000:
            demand = 50
        elif avg_bsr < 1000000:
            demand = 30
        else:
            demand = 10
    else:
        demand = 20  # unknown BSR = low confidence

    # Bought signal bonus (0-30)
    bought_bonus = min(30, sum(bought) / 100) if bought else 0

    # Merch validation (0-20): more merch = validated market
    merch_bonus = min(20, merch_ratio * 40)

    # Competition penalty (0-50): less competition = better
    if competition < 1000:
        comp_penalty = 0
    elif competition < 5000:
        comp_penalty = 10
    elif competition < 20000:
        comp_penalty = 25
    elif competition < 50000:
        comp_penalty = 35
    else:
        comp_penalty = 50

    # Review barrier (0-20): high avg reviews = hard to compete
    if avg_reviews and avg_reviews > 100:
        review_penalty = min(20, avg_reviews / 50)
    else:
        review_penalty = 0

    # Trademark risk (0-30)
    tm_penalty = min(30, tm_risky * 10)

    # Final score (0-100)
    opportunity = max(0, min(100,
        demand + bought_bonus + merch_bonus - comp_penalty - review_penalty - tm_penalty
    ))

    return NicheAnalysis(
        keyword=keyword,
        marketplace=marketplace,
        competition_count=competition,
        avg_bsr=avg_bsr,
        min_bsr=min_bsr,
        avg_price=avg_price,
        avg_reviews=avg_reviews,
        merch_ratio=round(merch_ratio, 2),
        trademark_risk_count=tm_risky,
        opportunity_score=round(opportunity, 1),
    )


def score_all_niches(marketplace: str = "com", min_products: int = 3) -> list[NicheAnalysis]:
    """Score all keywords that have enough products."""
    with get_conn() as conn:
        cur = conn.cursor()
        # Get all unique keywords with enough products
        cur.execute("""
            SELECT DISTINCT kw.val::text
            FROM sb_products p, jsonb_array_elements(p.keywords) kw(val)
            WHERE p.marketplace = %s AND p.bsr IS NOT NULL
            GROUP BY kw.val::text
            HAVING COUNT(*) >= %s
        """, (marketplace, min_products))
        keywords = [r[0].strip('"') for r in cur.fetchall()]

    results = []
    for kw in keywords:
        niche = score_niche(kw, marketplace)
        if niche:
            results.append(niche)

    results.sort(key=lambda n: n.opportunity_score, reverse=True)
    logger.info(f"[Niche] Scored {len(results)} niches, top: "
                f"{results[0].keyword}={results[0].opportunity_score}" if results else "[Niche] No niches")
    return results
