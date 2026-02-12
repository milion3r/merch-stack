"""ControlFlow Scraping Workflow — schematyczny multi-agent pipeline.

Pipeline DAG (cf.Task + depends_on):

  [gather_state] → [health_check] → [plan_action] → [execute_action] → [audit_quality]
       ↑                                                                        │
       └────────────────────────── loop (24/7) ──────────────────────────────────┘

Agenci:
  - ScrapingPlanner  → plan_action (decyduje CO robić)
  - TrendResearcher  → discover keywords (jeśli action=discover)
  - MarketAnalyst    → score keywords (jeśli action=discover)
  - QualityAuditor   → audit_quality (po każdej akcji)
"""
import os
import time
import json
import logging
from typing import Optional
from pydantic import BaseModel, Field
from prefect import flow, task, get_run_logger

from ..db import get_connection
from ..config import SEED_KEYWORDS, PYINVOKE_API_URL, PYINVOKE_API_TOKEN
from ..models_marvin import ScrapeDecision, ScrapingState, ProductQualityReport
from ..tasks.orchestrator_utils import (
    orchestrator_lock, log_orchestrator_cycle, finish_orchestrator_cycle,
    interruptible_sleep, check_quality_flag,
)

logger = logging.getLogger(__name__)

# ── Pydantic models specyficzne dla CF workflow ───────────────

class CycleReport(BaseModel):
    """Raport z jednego cyklu orchestratora."""
    cycle: int = 0
    action: str = "none"
    success: bool = False
    products_affected: int = 0
    keywords_affected: int = 0
    quality: str = "unknown"
    notes: str = ""


# ── Prefect tasks (data loading / execution — deterministic) ──

@task(name="cf-gather-state")
def gather_state() -> dict:
    """Zbierz stan systemu — pure data, bez AI."""
    log = get_run_logger()
    with get_connection() as conn:
        cur = conn.cursor()

        cur.execute("SELECT marketplace, COUNT(*) FROM amazon_products GROUP BY marketplace")
        products_by_mkt = {r[0]: r[1] for r in cur.fetchall()}

        cur.execute("SELECT COUNT(*) FROM keyword_competition WHERE total_results > 0")
        kw_scraped = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM keyword_competition WHERE total_results = 0")
        kw_pending = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM amazon_products WHERE bsr_overall IS NOT NULL")
        with_bsr = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM amazon_products")
        total = cur.fetchone()[0]

        cur.execute("""
            SELECT EXTRACT(EPOCH FROM NOW() - MAX(started_at))/3600 
            FROM scrape_runs WHERE status='completed'
        """)
        row = cur.fetchone()
        hours_since_scrape = round(row[0], 1) if row and row[0] else 999

        cur.execute("""
            SELECT COUNT(*) FROM scrape_runs 
            WHERE started_at > NOW() - INTERVAL '1 hour'
        """)
        scrapes_last_hour = cur.fetchone()[0]

        cur.execute("""
            SELECT keyword FROM keyword_competition 
            WHERE total_results = 0 ORDER BY opportunity_score DESC LIMIT 5
        """)
        pending_keywords = [r[0] for r in cur.fetchall()]

    state = {
        "total_products": total,
        "products_by_marketplace": products_by_mkt,
        "bsr_coverage_pct": round(with_bsr / max(total, 1) * 100, 1),
        "keywords_scraped": kw_scraped,
        "keywords_pending": kw_pending,
        "pending_keywords": pending_keywords,
        "hours_since_scrape": hours_since_scrape,
        "scrapes_last_hour": scrapes_last_hour,
        "rate_limit_remaining": max(0, 10 - scrapes_last_hour),
    }
    log.info(f"State: {total} products, {kw_pending} pending kw, {hours_since_scrape}h since scrape")
    return state


@task(name="cf-check-openclaw")
def check_openclaw_health() -> str:
    """Sprawdź czy OpenClaw jest dostępny."""
    from ..openclaw_client import OpenClawClient
    try:
        client = OpenClawClient(api_url=PYINVOKE_API_URL, api_token=PYINVOKE_API_TOKEN)
        status = client._api_call("status", {})
        return "ok" if status else "degraded"
    except Exception as e:
        logger.warning(f"OpenClaw health: {e}")
        return "down"


@task(name="cf-execute-scrape")
def execute_scrape(keywords: list[str], marketplace: str = "com", max_pages: int = 1) -> dict:
    """Wykonaj scraping — deterministic, bez AI."""
    log = get_run_logger()
    from ..tasks.search_scraper import scrape_search_results
    from ..tasks.db_sync import sync_products

    all_products = []
    for kw in keywords[:3]:
        products = scrape_search_results.fn(keyword=kw, marketplace=marketplace, max_pages=max_pages)
        if products:
            all_products.extend(products)
        time.sleep(15)

    if all_products:
        stats = sync_products.fn(all_products)
        log.info(f"Scraped {len(all_products)} products from {len(keywords)} keywords")
        return {"success": True, "products": len(all_products), "stats": stats}
    return {"success": False, "products": 0}


@task(name="cf-execute-bsr")
def execute_bsr_refresh(marketplace: str = "com", limit: int = 50) -> dict:
    """Odśwież BSR snapshoty."""
    from ..tasks.bsr_tracker import snapshot_daily_bsr
    count = snapshot_daily_bsr.fn(marketplace=marketplace, limit=limit)
    return {"success": True, "snapshots": count}


@task(name="cf-execute-competition")
def execute_competition_analysis(keywords: list[str], marketplace: str = "com") -> dict:
    """Analiza konkurencji."""
    from ..tasks.competition_analyzer import analyze_keyword_competition
    for kw in keywords[:3]:
        analyze_keyword_competition.fn(keyword=kw, marketplace=marketplace)
        time.sleep(15)
    return {"success": True, "keywords_analyzed": len(keywords[:3])}


@task(name="cf-get-quality-metrics")
def get_quality_metrics() -> dict:
    """Metryki jakości — pure data."""
    with get_connection() as conn:
        cur = conn.cursor()
        cur.execute("SELECT COUNT(*) FROM amazon_products")
        total = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM amazon_products WHERE bsr_overall IS NOT NULL")
        with_bsr = cur.fetchone()[0]
        cur.execute("""
            SELECT COUNT(*) FROM (
                SELECT title, COUNT(*) FROM amazon_products GROUP BY title HAVING COUNT(*) > 1
            ) d
        """)
        dupes = cur.fetchone()[0]
        cur.execute("SELECT COUNT(*) FROM amazon_products WHERE price IS NOT NULL AND (price <= 0 OR price > 100)")
        bad_price = cur.fetchone()[0]

    return {
        "total": total,
        "with_bsr": with_bsr,
        "bsr_pct": round(with_bsr / max(total, 1) * 100, 1),
        "duplicates": dupes,
        "bad_price": bad_price,
    }


# ── ControlFlow agentic tasks (AI decision-making) ───────────

def cf_plan_action(state: dict, openclaw_status: str) -> ScrapeDecision:
    """Agent ScrapingPlanner decyduje co robić."""
    from ..tasks.cf_helpers import get_cf
    from ..tasks.cf_agents import get_scraping_planner
    cf = get_cf()
    planner = get_scraping_planner()

    state_text = json.dumps(state, indent=2, default=str)

    decision = cf.run(
        f"""Based on the current scraping system state, decide the best next action.

System state:
{state_text}

OpenClaw browser status: {openclaw_status}

Return a ScrapeDecision with: action, target_marketplace, target_keywords, priority, max_pages, reasoning.
Valid actions: discover_keywords, scrape_new, refresh_bsr, refresh_competition, deep_scrape, wait
""",
        agents=[planner],
        result_type=ScrapeDecision,
    )
    return decision


def cf_discover_keywords(state: dict) -> list[str]:
    """Agents TrendResearcher + MarketAnalyst odkrywają keywords."""
    from ..tasks.cf_helpers import get_cf
    from ..tasks.cf_agents import get_trend_researcher, get_market_analyst
    cf = get_cf()

    researcher = get_trend_researcher()
    analyst = get_market_analyst()

    existing = state.get("pending_keywords", [])
    existing_text = ", ".join(existing) if existing else "none"

    @cf.flow
    def _discover():
        trends_task = cf.Task(
            f"Suggest 10 new Amazon t-shirt search keywords. "
            f"DO NOT repeat these existing keywords: {existing_text}. "
            f"Focus on low-competition, medium-to-high demand niches.",
            agents=[researcher],
            result_type=list[str],
        )
        scored_task = cf.Task(
            "From the discovered keywords, select the top 5 with highest profit potential. "
            "Return ONLY the keyword strings.",
            agents=[analyst],
            result_type=list[str],
            depends_on=[trends_task],
        )
        scored_task.run()
        return scored_task.result

    return _discover()


def cf_audit_quality(metrics: dict) -> dict:
    """Agent QualityAuditor audytuje dane."""
    from ..tasks.cf_helpers import get_cf
    from ..tasks.cf_agents import get_quality_auditor
    cf = get_cf()
    auditor = get_quality_auditor()

    report = cf.run(
        f"""Audit the quality of our Amazon t-shirt scraping data.

Metrics:
- Total products: {metrics['total']}
- Products with BSR: {metrics['with_bsr']} ({metrics['bsr_pct']}%)
- Duplicate titles: {metrics['duplicates']}
- Bad price products: {metrics['bad_price']}

Rate overall quality (poor/fair/good/excellent) and flag critical issues.
Return needs_rescrape=true if quality is unacceptable.
""",
        agents=[auditor],
        result_type=ProductQualityReport,
    )
    return report.model_dump() if report else {"overall_quality": "unknown"}


# ── Main Prefect Flow ─────────────────────────────────────────

@flow(name="cf-scraping-workflow", log_prints=True)
def cf_scraping_workflow(
    max_cycles: int = 6,
    wait_seconds: int = 300,
):
    """ControlFlow Scraping Workflow — schematyczny 24/7 pipeline.

    Każdy cykl:
      1. gather_state (Prefect task — deterministic)
      2. health_check (Prefect task — deterministic)
      3. plan_action (CF agent — AI decides)
      4. execute (Prefect task — deterministic)
      5. audit (CF agent — AI checks)

    max_cycles=6 × wait=300s = 30 min pracy.
    max_cycles=288 × wait=300s = 24h pracy.
    """
    reports = []

    for cycle in range(max_cycles):
        print(f"\n{'═'*60}")
        print(f"🔄 Cykl {cycle+1}/{max_cycles}")

        report = CycleReport(cycle=cycle + 1)

        # ── Distributed lock — skip if other orchestrator is running ──
        with orchestrator_lock("cf-workflow") as acquired:
            if not acquired:
                report.action = "skip"
                report.notes = "Lock zajęty — inny orchestrator działa"
                reports.append(report)
                interruptible_sleep(60)
                continue

            cycle_start = time.time()

            # ── Step 1: Gather state ──
            state = gather_state()
            openclaw_status = check_openclaw_health()
            print(f"📊 Produkty: {state['total_products']}, Pending KW: {state['keywords_pending']}, OpenClaw: {openclaw_status}")

            if openclaw_status == "down":
                print("❌ OpenClaw down — czekam")
                report.action = "wait"
                report.notes = "OpenClaw down"
                reports.append(report)
                interruptible_sleep(300)
                continue

            # ── Step 1b: Check quality flag ──
            if check_quality_flag():
                print("⚠️ Quality gate wymaga rescrape — priorytet refresh")

            # ── Step 2: AI plans action ──
            decision = cf_plan_action(state, openclaw_status)
            print(f"🧠 Planner: {decision.action} | {decision.reasoning[:60]}")
            report.action = decision.action

            # ── Log scrape run ──
            run_id = log_orchestrator_cycle("cf-workflow", decision.action, decision.target_marketplace)

            # ── Step 3: Execute action ──
            try:
                if decision.action == "wait":
                    print(f"⏸️ Oczekiwanie — {decision.reasoning[:50]}")
                    report.success = True
                    report.notes = decision.reasoning

                elif decision.action == "discover_keywords":
                    print("🔍 Odkrywanie nowych keywords (TrendResearcher + MarketAnalyst)...")
                    new_kws = cf_discover_keywords(state)
                    print(f"💡 Odkryto: {new_kws}")
                    # Zapisz do DB z walidacją
                    with get_connection() as conn:
                        cur = conn.cursor()
                        saved = 0
                        for kw in new_kws:
                            kw_clean = kw.strip().lower()
                            # Walidacja: 3-80 znaków, bez znaków specjalnych
                            if len(kw_clean) < 3 or len(kw_clean) > 80:
                                continue
                            if any(c in kw_clean for c in ['©', '®', '™', '<', '>']):
                                continue
                            cur.execute("""
                                INSERT INTO keyword_competition (keyword, marketplace, total_results, opportunity_score, analyzed_at)
                                VALUES (%s, 'com', 0, 0.5, NOW())
                                ON CONFLICT (keyword, marketplace) DO NOTHING
                            """, (kw_clean,))
                            saved += cur.rowcount
                    report.success = True
                    report.keywords_affected = saved
                    report.notes = f"Discovered {saved} new keywords"

                elif decision.action == "scrape_new":
                    keywords = decision.target_keywords or state.get("pending_keywords", [])[:3]
                    if not keywords:
                        keywords = list(SEED_KEYWORDS.get(decision.target_marketplace or "com", {}).keys())[:2]
                    print(f"🛒 Scraping: {keywords}")
                    result = execute_scrape(keywords, decision.target_marketplace or "com", decision.max_pages or 1)
                    report.success = result["success"]
                    report.products_affected = result["products"]
                    report.notes = f"Scraped {result['products']} products"

                elif decision.action == "refresh_bsr":
                    print("📊 Odświeżam BSR...")
                    result = execute_bsr_refresh(decision.target_marketplace or "com")
                    report.success = result["success"]
                    report.notes = f"{result['snapshots']} BSR snapshots"

                elif decision.action == "refresh_competition":
                    keywords = decision.target_keywords or state.get("pending_keywords", [])[:3]
                    print(f"🏆 Analiza konkurencji: {keywords}")
                    result = execute_competition_analysis(keywords, decision.target_marketplace or "com")
                    report.success = result["success"]
                    report.keywords_affected = result["keywords_analyzed"]
                    report.notes = f"Analyzed {result['keywords_analyzed']} keywords"

                elif decision.action == "deep_scrape":
                    keywords = decision.target_keywords[:2] if decision.target_keywords else state.get("pending_keywords", [])[:2]
                    print(f"🔬 Deep scrape (3 pages): {keywords}")
                    result = execute_scrape(keywords, decision.target_marketplace or "com", max_pages=3)
                    report.success = result["success"]
                    report.products_affected = result["products"]
                    report.notes = f"Deep scraped {result['products']} products"

                # ── Finish scrape run ──
                duration = int(time.time() - cycle_start)
                finish_orchestrator_cycle(
                    run_id, products=report.products_affected,
                    keywords=report.keywords_affected, duration_sec=duration,
                    success=report.success,
                )

            except Exception as e:
                duration = int(time.time() - cycle_start)
                finish_orchestrator_cycle(run_id, success=False, error=str(e)[:500], duration_sec=duration)
                print(f"❌ Błąd: {e}")
                report.notes = f"Error: {str(e)[:100]}"

        # ── Step 4: Quality audit (co 3 cykl) ──
        if cycle > 0 and cycle % 3 == 0:
            print("🔍 Quality audit (QualityAuditor)...")
            metrics = get_quality_metrics()
            audit = cf_audit_quality(metrics)
            report.quality = audit.get("overall_quality", "unknown")
            print(f"📋 Jakość: {report.quality}")

            from ..tasks.db_sync import calculate_niche_scores
            for mkt in ["com", "co.uk"]:
                calculate_niche_scores.fn(marketplace=mkt)

        reports.append(report)
        print(f"{'✅' if report.success else '⏸️'} {report.notes}")

        # Wait — interruptible (nie blokuje workera na minuty)
        if cycle < max_cycles - 1:
            wait = wait_seconds if decision.action != "wait" else max(60, wait_seconds // 2)
            print(f"⏰ Następny cykl za {wait//60}m {wait%60}s")
            interruptible_sleep(wait)

    # ── Summary ──
    print(f"\n{'═'*60}")
    print(f"🏁 Workflow zakończony: {max_cycles} cykli")
    actions = {}
    for r in reports:
        actions[r.action] = actions.get(r.action, 0) + 1
    print(f"📊 Akcje: {actions}")
    total_products = sum(r.products_affected for r in reports)
    total_keywords = sum(r.keywords_affected for r in reports)
    print(f"📦 Produkty: {total_products}, Keywords: {total_keywords}")

    return {"cycles": max_cycles, "actions": actions, "products": total_products, "keywords": total_keywords}


if __name__ == "__main__":
    cf_scraping_workflow(max_cycles=2, wait_seconds=30)
