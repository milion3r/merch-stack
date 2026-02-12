"""Flow: Marvin Keyword Discovery — AI generuje nowe keywords z istniejących danych."""
import logging
from typing import Optional
from prefect import flow, task, get_run_logger

from ..db import get_connection
from ..models_marvin import KeywordCandidate, NicheEvaluation
from ..tasks.marvin_helpers import init_marvin_model, marvin_extract_safe, marvin_cast_safe

logger = logging.getLogger(__name__)


@task(name="load-top-niches", retries=1)
def load_top_niches(limit: int = 20) -> list[dict]:
    """Wczytaj top nisze z DB do analizy Marvin."""
    log = get_run_logger()
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT niche, marketplace, avg_bsr, product_count, saturation, opportunity,
                   top_keywords::text
            FROM niche_scores
            ORDER BY opportunity DESC NULLS LAST
            LIMIT %s
        """, (limit,))
        cols = [d[0] for d in cur.description]
        rows = [dict(zip(cols, r)) for r in cur.fetchall()]
    log.info(f"Załadowano {len(rows)} nisz z DB")
    return rows


@task(name="load-top-products", retries=1)
def load_top_products(limit: int = 50) -> list[dict]:
    """Wczytaj top produkty (najniższy BSR) do analizy."""
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("""
            SELECT DISTINCT title, keywords::text, bsr_overall, marketplace
            FROM amazon_products
            WHERE bsr_overall IS NOT NULL
            ORDER BY bsr_overall ASC
            LIMIT %s
        """, (limit,))
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, r)) for r in cur.fetchall()]


@task(name="load-existing-keywords", retries=1)
def load_existing_keywords() -> set[str]:
    """Wczytaj keywords które już mamy w DB (żeby nie duplikować)."""
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT DISTINCT keyword FROM keyword_competition")
        existing = {r[0] for r in cur.fetchall()}

        # Też z seed keywords w products
        cur.execute("""
            SELECT DISTINCT jsonb_array_elements_text(keywords) 
            FROM amazon_products
        """)
        for r in cur.fetchall():
            existing.add(r[0])
    return existing


@task(name="marvin-expand-keywords", retries=2, retry_delay_seconds=30)
def marvin_expand_keywords(
    niches: list[dict],
    products: list[dict],
    existing: set[str],
    max_new: int = 30,
) -> list[KeywordCandidate]:
    """Marvin AI generuje nowe keywords na podstawie danych."""
    log = get_run_logger()
    init_marvin_model()

    # Przygotuj kontekst dla Marvina
    niche_summary = "\n".join([
        f"- {n['niche']} (opportunity={n.get('opportunity',0):.2f}, products={n.get('product_count',0)})"
        for n in niches[:10]
    ])
    product_titles = "\n".join([
        f"- [{p.get('marketplace','com')}] BSR={p.get('bsr_overall','?')}: {p.get('title','')[:80]}"
        for p in products[:20]
    ])
    existing_kw = ", ".join(list(existing)[:30])

    context = f"""Top performing niches:
{niche_summary}

Best selling products (lowest BSR):
{product_titles}

Keywords already in database (DO NOT repeat these): {existing_kw}
"""

    candidates_raw = marvin_extract_safe(
        context,
        target=str,
        instructions=(
            f"Generate up to {max_new} NEW Amazon t-shirt search keywords that are NOT already in the database. "
            "Focus on high-demand, low-competition niches. Include variations: funny, sarcastic, hobby, profession, "
            "gift-for-X patterns. Each keyword should be a realistic Amazon search term."
        ),
    )

    candidates = []
    for kw in candidates_raw:
        kw_clean = kw.strip().lower()
        if kw_clean and kw_clean not in existing and len(kw_clean) > 3 and len(kw_clean) < 80:
            # Odrzuć potencjalnie trademarked/invalid terms
            if any(c in kw_clean for c in ['©', '®', '™', '<', '>', '{', '}']):
                continue
            # Odrzuć jeśli nie wygląda jak search term (np. pełne zdania)
            if kw_clean.count(' ') > 8:
                continue
            candidates.append(KeywordCandidate(keyword=kw_clean, source_niche="marvin-discovery"))
            existing.add(kw_clean)

    log.info(f"Marvin wygenerował {len(candidates)} nowych keywords (z {len(candidates_raw)} propozycji)")
    return candidates


@task(name="marvin-score-keywords", retries=2, retry_delay_seconds=30)
def marvin_score_keywords(candidates: list[KeywordCandidate]) -> list[NicheEvaluation]:
    """Marvin ocenia potencjał każdego keyword."""
    log = get_run_logger()
    init_marvin_model()

    if not candidates:
        return []

    # Batch — podaj wszystkie keywords naraz dla efektywności
    kw_list = "\n".join([f"- {c.keyword}" for c in candidates])

    evaluations = marvin_cast_safe(
        f"Evaluate these Amazon t-shirt keywords for Merch by Amazon potential:\n{kw_list}",
        target=list[NicheEvaluation],
        instructions=(
            "For each keyword, evaluate: demand level (low/medium/high), competition level (low/medium/high), "
            "profit potential (0.0-1.0), and suggest 2-3 related keywords. "
            "Focus on realistic Merch by Amazon assessment."
        ),
    )

    if evaluations:
        log.info(f"Marvin ocenił {len(evaluations)} keywords")
    else:
        log.warning("Marvin nie zwrócił ocen — fallback do default")
        evaluations = [
            NicheEvaluation(niche_name=c.keyword, demand_level="medium", profit_potential=0.5)
            for c in candidates
        ]
    return evaluations


@task(name="save-discovered-keywords")
def save_discovered_keywords(evaluations: list[NicheEvaluation]) -> dict:
    """Zapisz odkryte keywords i ich oceny do DB."""
    log = get_run_logger()
    saved = 0
    with get_connection() as conn:
        cur = conn.cursor()
        for ev in evaluations:
            # Zapisz do keyword_competition z zerową competition (do zescrapowania)
            cur.execute("""
                INSERT INTO keyword_competition 
                    (keyword, marketplace, total_results, opportunity_score, analyzed_at)
                VALUES (%s, 'com', 0, %s, NOW())
                ON CONFLICT (keyword, marketplace) DO NOTHING
            """, (ev.niche_name, ev.profit_potential))
            if cur.rowcount > 0:
                saved += 1
    log.info(f"Zapisano {saved} nowych keywords do DB")
    return {"saved": saved, "total_evaluated": len(evaluations)}


@flow(name="marvin-keyword-discovery", log_prints=True)
def marvin_keyword_discovery_flow(
    niche_limit: int = 20,
    product_limit: int = 50,
    max_new_keywords: int = 30,
):
    """Flow: Marvin AI odkrywa nowe keywords na podstawie istniejących danych.

    1. Wczytaj top nisze + top produkty z DB
    2. Marvin extract() — nowe keywords
    3. Marvin cast() — ocena potencjału
    4. Zapis do DB
    """
    niches = load_top_niches(niche_limit)
    products = load_top_products(product_limit)
    existing = load_existing_keywords()

    print(f"📊 Załadowano: {len(niches)} nisz, {len(products)} produktów, {len(existing)} istniejących keywords")

    candidates = marvin_expand_keywords(niches, products, existing, max_new_keywords)
    print(f"🧠 Marvin zaproponował: {len(candidates)} nowych keywords")

    evaluations = marvin_score_keywords(candidates)
    print(f"⭐ Oceniono: {len(evaluations)} keywords")

    stats = save_discovered_keywords(evaluations)
    print(f"💾 Zapisano {stats['saved']} nowych keywords do bazy")

    return stats


if __name__ == "__main__":
    marvin_keyword_discovery_flow()
