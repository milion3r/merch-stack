"""Flow: Intelligent Scrape Orchestrator — 24/7 autonomous scraping decisions."""
import time
import logging
from datetime import datetime, timedelta
from typing import Optional
from prefect import flow, task, get_run_logger
from prefect.states import Completed

from ..db import get_connection
from ..config import SEED_KEYWORDS, MARKETPLACES, RATE_LIMITS
from ..models_marvin import ScrapeDecision, ScrapingState
from ..tasks.marvin_helpers import init_marvin_model, marvin_cast_safe
from ..tasks.search_scraper import scrape_search_results
from ..tasks.competition_analyzer import analyze_keyword_competition
from ..tasks.bsr_tracker import snapshot_daily_bsr
from ..tasks.db_sync import sync_products, sync_keyword_competition, calculate_niche_scores
from ..tasks.orchestrator_utils import (
    orchestrator_lock, log_orchestrator_cycle, finish_orchestrator_cycle,
    interruptible_sleep, check_quality_flag,
)

logger = logging.getLogger(__name__)

# Rate limiting
MAX_SCRAPES_PER_HOUR = 10
WAIT_BETWEEN_KEYWORDS_SEC = 15


@task(name="gather-scraping-state")
def gather_scraping_state() -> ScrapingState:
    """Zbierz aktualny stan systemu dla decyzji AI."""
    log = get_run_logger()
    with get_connection() as conn:
        cur = conn.cursor()

        # Total products per marketplace
        cur.execute("""
            SELECT marketplace, COUNT(*) FROM amazon_products 
            GROUP BY marketplace
        """)
        by_mkt = {r[0]: r[1] for r in cur.fetchall()}

        # Keywords scraped vs pending
        cur.execute("SELECT COUNT(*) FROM keyword_competition WHERE total_results > 0")
        kw_scraped = cur.fetchone()[0]

        cur.execute("SELECT COUNT(*) FROM keyword_competition WHERE total_results = 0")
        kw_pending = cur.fetchone()[0]

        # Last scrape timing
        cur.execute("""
            SELECT run_type, MAX(started_at) 
            FROM scrape_runs 
            WHERE status = 'completed'
            GROUP BY run_type
        """)
        last_runs = {r[0]: r[1] for r in cur.fetchall()}

        now = datetime.utcnow()

        def hours_ago(dt):
            if not dt:
                return 999
            diff = now - dt.replace(tzinfo=None) if dt.tzinfo else now - dt
            return max(0, diff.total_seconds() / 3600)

        last_scrape = hours_ago(last_runs.get("daily_scrape"))
        last_bsr = hours_ago(last_runs.get("bsr_snapshot", last_runs.get("daily_scrape")))
        last_comp = hours_ago(last_runs.get("competition"))

        # Error rate
        cur.execute("""
            SELECT COUNT(*) FROM scrape_runs 
            WHERE started_at > NOW() - INTERVAL '1 hour' AND status = 'failed'
        """)
        errors_last_hour = cur.fetchone()[0]
        cur.execute("""
            SELECT COUNT(*) FROM scrape_runs 
            WHERE started_at > NOW() - INTERVAL '1 hour'
        """)
        total_last_hour = cur.fetchone()[0]

    state = ScrapingState(
        total_products=sum(by_mkt.values()),
        products_by_marketplace=by_mkt,
        keywords_scraped=kw_scraped,
        keywords_pending=kw_pending,
        last_scrape_hours_ago=round(last_scrape, 1),
        last_bsr_update_hours_ago=round(last_bsr, 1),
        last_competition_hours_ago=round(last_comp, 1),
        openclaw_status="ok",
        error_rate_last_hour=round(errors_last_hour / max(total_last_hour, 1), 2),
        rate_limit_remaining=max(0, MAX_SCRAPES_PER_HOUR - total_last_hour),
    )
    log.info(f"Scraping state: products={state.total_products}, pending_kw={state.keywords_pending}, "
             f"last_scrape={state.last_scrape_hours_ago}h ago, errors={state.error_rate_last_hour}")
    return state


@task(name="check-openclaw-health")
def check_openclaw_health() -> str:
    """Sprawdź czy OpenClaw działa."""
    from ..openclaw_client import OpenClawClient
    from ..config import PYINVOKE_API_URL, PYINVOKE_API_TOKEN
    try:
        client = OpenClawClient(api_url=PYINVOKE_API_URL, api_token=PYINVOKE_API_TOKEN)
        status = client._api_call("status", {})
        return "ok" if status else "degraded"
    except Exception as e:
        logger.warning(f"OpenClaw health check failed: {e}")
        return "down"


@task(name="get-pending-keywords")
def get_pending_keywords(limit: int = 5) -> list[str]:
    """Pobierz keywords które nie zostały jeszcze zescrapowane."""
    with get_connection() as conn:
        cur = conn.cursor()
        # Keywords z keyword_competition z total_results = 0 (nowe, od Marvin discovery)
        cur.execute("""
            SELECT keyword FROM keyword_competition 
            WHERE total_results = 0
            ORDER BY opportunity_score DESC
            LIMIT %s
        """, (limit,))
        pending = [r[0] for r in cur.fetchall()]

        if not pending:
            # Fallback: seed keywords które nie mają competition
            all_seeds = []
            for mkt, kws in SEED_KEYWORDS.items():
                all_seeds.extend(kws)
            cur.execute("""
                SELECT keyword FROM keyword_competition 
                WHERE analyzed_at < NOW() - INTERVAL '7 days'
                ORDER BY analyzed_at ASC
                LIMIT %s
            """, (limit,))
            pending = [r[0] for r in cur.fetchall()]

    return pending


@task(name="marvin-decide-action", retries=2, retry_delay_seconds=30)
def marvin_decide_next_action(state: ScrapingState) -> ScrapeDecision:
    """Marvin AI decyduje co scrpować następnie."""
    log = get_run_logger()
    init_marvin_model()

    context = f"""Amazon T-shirt scraping system state:

Products: {state.total_products} total ({state.products_by_marketplace})
Keywords: {state.keywords_scraped} scraped, {state.keywords_pending} pending (not yet scraped)
Last scrape: {state.last_scrape_hours_ago}h ago
Last BSR update: {state.last_bsr_update_hours_ago}h ago
Last competition analysis: {state.last_competition_hours_ago}h ago
OpenClaw status: {state.openclaw_status}
Error rate (last hour): {state.error_rate_last_hour}
Rate limit remaining (this hour): {state.rate_limit_remaining} scrapes

Rules:
- If openclaw_status is 'down', action MUST be 'wait'
- If rate_limit_remaining <= 0, action MUST be 'wait'
- If error_rate > 0.5, prefer 'wait' (system unstable)
- If keywords_pending > 0, prefer 'scrape_new' (scrape pending keywords)
- If last_bsr > 24h, consider 'refresh_bsr'
- If last_competition > 168h (1 week), consider 'refresh_competition'
- If keywords_scraped < 10, consider 'discover_keywords' (need more data)
- Default: 'scrape_new' with seed keywords
"""

    decision = marvin_cast_safe(
        context,
        target=ScrapeDecision,
        instructions=(
            "Based on the system state and rules, decide the best next scraping action. "
            "Priority: availability > rate limits > data freshness > coverage expansion. "
            "Be conservative — prefer waiting if system is degraded."
        ),
    )

    if decision is None:
        # Rule-based fallback
        if state.openclaw_status == "down" or state.rate_limit_remaining <= 0:
            decision = ScrapeDecision(action="wait", reasoning="System unavailable or rate limited")
        elif state.keywords_pending > 0:
            decision = ScrapeDecision(action="scrape_new", target_keywords=[], reasoning="Pending keywords to scrape")
        elif state.last_bsr_update_hours_ago > 24:
            decision = ScrapeDecision(action="refresh_bsr", reasoning="BSR data stale (>24h)")
        else:
            decision = ScrapeDecision(action="wait", reasoning="Marvin unavailable, no urgent action")

    log.info(f"Marvin decision: {decision.action} | priority={decision.priority} | {decision.reasoning[:80]}")
    return decision


@task(name="execute-scrape-action")
def execute_scrape_action(decision: ScrapeDecision, pending_keywords: list[str]) -> dict:
    """Wykonaj decyzję scrapingową."""
    log = get_run_logger()
    result = {"action": decision.action, "success": False, "details": ""}

    if decision.action == "wait":
        wait_min = max(5, decision.estimated_duration_minutes)
        log.info(f"⏸️ Czekam {wait_min} minut — {decision.reasoning}")
        result["success"] = True
        result["details"] = f"Waited (reason: {decision.reasoning})"
        return result

    marketplace = decision.target_marketplace or "com"

    if decision.action == "scrape_new":
        keywords = decision.target_keywords or pending_keywords[:3]
        if not keywords:
            # Use first few seed keywords
            keywords = list(SEED_KEYWORDS.get(marketplace, {}).keys())[:2]

        log.info(f"🔍 Scraping {len(keywords)} keywords: {keywords}")
        all_products = []
        for kw in keywords:
            products = scrape_search_results.fn(
                keyword=kw,
                marketplace=marketplace,
                max_pages=decision.max_pages or 1,
            )
            if products:
                all_products.extend(products)
            time.sleep(WAIT_BETWEEN_KEYWORDS_SEC)

        if all_products:
            stats = sync_products.fn(all_products)
            result["success"] = True
            result["details"] = f"Scraped {len(all_products)} products from {len(keywords)} keywords"
        else:
            result["details"] = "No products found"

    elif decision.action == "refresh_bsr":
        log.info(f"📊 Refreshing BSR for {marketplace}")
        count = snapshot_daily_bsr.fn(marketplace=marketplace, limit=50)
        result["success"] = True
        result["details"] = f"Updated {count} BSR snapshots"

    elif decision.action == "refresh_competition":
        keywords = pending_keywords[:3] if pending_keywords else list(SEED_KEYWORDS.get(marketplace, {}).keys())[:3]
        log.info(f"🏆 Analyzing competition for {keywords}")
        for kw in keywords:
            analyze_keyword_competition.fn(keyword=kw, marketplace=marketplace)
            time.sleep(WAIT_BETWEEN_KEYWORDS_SEC)
        result["success"] = True
        result["details"] = f"Analyzed competition for {len(keywords)} keywords"

    elif decision.action == "discover_keywords":
        log.info("🧠 Delegating to Marvin keyword discovery...")
        from .marvin_keyword_discovery import marvin_keyword_discovery_flow
        stats = marvin_keyword_discovery_flow(max_new_keywords=15)
        result["success"] = True
        result["details"] = f"Discovered {stats.get('saved', 0)} new keywords"

    elif decision.action == "deep_scrape":
        keywords = decision.target_keywords[:2] if decision.target_keywords else pending_keywords[:2]
        log.info(f"🔬 Deep scrape: {keywords} (3 pages)")
        all_products = []
        for kw in keywords:
            products = scrape_search_results.fn(keyword=kw, marketplace=marketplace, max_pages=3)
            if products:
                all_products.extend(products)
            time.sleep(WAIT_BETWEEN_KEYWORDS_SEC)
        if all_products:
            sync_products.fn(all_products)
        result["success"] = True
        result["details"] = f"Deep scraped {len(all_products)} products"

    return result


@flow(name="intelligent-scrape-orchestrator", log_prints=True)
def intelligent_scrape_orchestrator(
    max_iterations: int = 6,
    wait_between_iterations_sec: int = 300,
):
    """24/7 Orchestrator: Marvin AI decyduje co scrpować, OpenClaw wykonuje.

    Domyślnie: 6 iteracji × 5 min = 30 minut pracy.
    Dla 24/7: ustaw max_iterations=288 (24h) lub uruchom w pętli cron.
    """
    print(f"🤖 Intelligent Scrape Orchestrator — {max_iterations} iteracji")

    for i in range(max_iterations):
        print(f"\n{'='*60}")
        print(f"📍 Iteracja {i+1}/{max_iterations}")

        # ── Distributed lock ──
        with orchestrator_lock("marvin-orchestrator") as acquired:
            if not acquired:
                print("⏭️ Lock zajęty — inny orchestrator działa, pomijam")
                interruptible_sleep(60)
                continue

            cycle_start = time.time()

            # 1. Zbierz stan systemu
            state = gather_scraping_state()

            # 2. Sprawdź health OpenClaw
            openclaw_health = check_openclaw_health()
            state.openclaw_status = openclaw_health
            print(f"🔧 OpenClaw: {openclaw_health}")

            if openclaw_health == "down":
                print("❌ OpenClaw niedostępny — czekam 5 minut")
                interruptible_sleep(300)
                continue

            # 2b. Check quality flag
            if check_quality_flag():
                print("⚠️ Quality gate wymaga rescrape")

            # 3. Pobierz pending keywords
            pending = get_pending_keywords(limit=5)
            print(f"📋 Pending keywords: {len(pending)} — {pending[:3]}...")

            # 4. Marvin decyduje
            decision = marvin_decide_next_action(state)
            print(f"🧠 Decyzja: {decision.action} | {decision.reasoning[:60]}")

            # 5. Log + Execute
            run_id = log_orchestrator_cycle("marvin-orch", decision.action, decision.target_marketplace)
            try:
                if decision.action != "wait":
                    result = execute_scrape_action(decision, pending)
                    print(f"{'✅' if result['success'] else '❌'} {result['details']}")
                    duration = int(time.time() - cycle_start)
                    finish_orchestrator_cycle(
                        run_id, products=0, keywords=0, duration_sec=duration,
                        success=result.get("success", False),
                    )
                else:
                    print(f"⏸️ Oczekiwanie — {decision.reasoning[:60]}")
                    duration = int(time.time() - cycle_start)
                    finish_orchestrator_cycle(run_id, success=True, duration_sec=duration)
            except Exception as e:
                duration = int(time.time() - cycle_start)
                finish_orchestrator_cycle(run_id, success=False, error=str(e)[:500], duration_sec=duration)
                print(f"❌ Błąd: {e}")

        # 6. Niche scores refresh (co 3 iterację)
        if i > 0 and i % 3 == 0:
            print("📊 Odświeżam niche scores...")
            for mkt in ["com", "co.uk"]:
                calculate_niche_scores.fn(marketplace=mkt)

        # Czekaj (interruptible)
        if i < max_iterations - 1:
            wait = wait_between_iterations_sec if decision.action != "wait" else max(60, decision.estimated_duration_minutes * 60)
            print(f"⏰ Następna iteracja za {wait//60} min")
            interruptible_sleep(wait)

    print(f"\n🏁 Orchestrator zakończony po {max_iterations} iteracjach")
    return {"iterations": max_iterations, "status": "completed"}


if __name__ == "__main__":
    intelligent_scrape_orchestrator(max_iterations=3, wait_between_iterations_sec=60)
