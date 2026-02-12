"""System B — Master Orchestrator: 24/7 autonomous scraping pipeline.

6-phase pipeline per cycle:
  1. Keyword Discovery (seed + AI + Google Trends)
  2. Filter Discovery & Systematic Scraping
  3. Product Enrichment (BSR, date, seller, Merch detection)
  4. Trademark Check
  5. Niche Scoring & Analysis
  6. Quality Gate & Report

Self-healing: circuit breaker, distributed lock, health checks, auto-retry.
"""
import time
import logging
from datetime import datetime
from prefect import flow, task, get_run_logger

from ..config import (
    MARKETPLACES, SEED_KEYWORDS, PRIORITY_SECTIONS,
    MAX_PAGES_PER_FILTER, MAX_FILTERS_PER_RUN,
    FILTER_DELAY, KEYWORD_DELAY, ENRICHMENT_DELAY,
    ORCHESTRATOR_CYCLE_PAUSE,
)
from ..db import (
    init_schema, upsert_products, upsert_niche, log_run, finish_run,
    get_products_needing_enrichment, get_products_needing_trademark, get_stats,
    get_conn,
)
from ..scraper import ScraperEngine, ScraperError, CaptchaError
from ..trademark import get_checker
from ..trends import discover_trend_keywords
from ..niche_scorer import score_niche, score_all_niches
from ..tasks.self_healing import (
    circuit, health_check, acquire_lock, release_lock, interruptible_sleep,
)

logger = logging.getLogger(__name__)


# ── Phase Tasks ───────────────────────────────────────────────

@task(name="sb-phase1-keywords", retries=1, retry_delay_seconds=30)
def phase1_keyword_discovery(marketplace: str = "com") -> list[str]:
    """Phase 1: Discover keywords from seeds + Google Trends."""
    log = get_run_logger()
    keywords = list(SEED_KEYWORDS)

    # Google Trends enrichment
    log.info("📊 Phase 1: Keyword Discovery (seeds + Google Trends)")
    try:
        geo = "US" if marketplace == "com" else "GB"
        trend_kws = discover_trend_keywords(geo)
        if trend_kws:
            keywords.extend(trend_kws[:10])
            log.info(f"  📈 +{min(10, len(trend_kws))} trend keywords")
    except Exception as e:
        log.warning(f"  ⚠️ Trends error: {e}")

    # Dedup
    seen = set()
    unique = [k for k in keywords if k.lower() not in seen and not seen.add(k.lower())]
    log.info(f"  📋 Total keywords: {len(unique)}")
    return unique


@task(name="sb-phase2-filter-scrape", retries=1, retry_delay_seconds=60)
def phase2_filter_scraping(
    marketplace: str = "com",
    sections: list[str] = None,
    max_filters: int = None,
) -> dict:
    """Phase 2: Discover sidebar filters and systematically scrape each one."""
    log = get_run_logger()
    sections = sections or PRIORITY_SECTIONS
    max_filters = max_filters or MAX_FILTERS_PER_RUN
    engine = ScraperEngine()

    log.info(f"🏷️ Phase 2: Filter Discovery & Scraping (max {max_filters})")

    # Discover filters
    all_filters = engine.discover_filters(
        "graphic t shirt", marketplace, sort_newest=True, seller_filter=True,
    )

    # Filter to requested sections
    selected = {}
    for wanted in sections:
        wl = wanted.lower()
        for sec, items in all_filters.items():
            if wl in sec.lower() or sec.lower() in wl:
                selected[sec] = items
                break

    total_available = sum(len(v) for v in selected.values())
    log.info(f"  📂 {total_available} filters in {len(selected)} sections")

    all_products = []
    filter_stats = {}
    count = 0

    for section, items in selected.items():
        if count >= max_filters:
            break
        for f in items:
            if count >= max_filters:
                break

            fname = f"{section}/{f['name']}"
            log.info(f"  🏷️ [{count+1}/{min(total_available, max_filters)}] {fname}")

            try:
                products = engine.scrape_filter(
                    f["url"], marketplace, MAX_PAGES_PER_FILTER,
                    f["name"], section,
                )
                filter_stats[fname] = len(products)
                all_products.extend(products)
                log.info(f"    → {len(products)} products")
            except Exception as e:
                filter_stats[fname] = 0
                log.warning(f"    ❌ {e}")

            count += 1
            if count < min(total_available, max_filters):
                time.sleep(FILTER_DELAY)

    # Dedup and save
    seen = set()
    unique = [p for p in all_products if p.asin not in seen and not seen.add(p.asin)]

    if unique:
        stats = upsert_products(unique)
    else:
        stats = {"inserted": 0, "updated": 0, "merch_count": 0}

    result = {
        "filters_scraped": count,
        "products_found": len(all_products),
        "unique": len(unique),
        **stats,
    }
    log.info(f"  💾 {stats['inserted']} new, {stats['updated']} updated, {len(unique)} unique")
    return result


@task(name="sb-phase2b-keyword-scrape", retries=1, retry_delay_seconds=30)
def phase2b_keyword_scraping(
    keywords: list[str], marketplace: str = "com", max_keywords: int = 10,
) -> dict:
    """Phase 2b: Scrape newest arrivals for discovered keywords."""
    log = get_run_logger()
    engine = ScraperEngine()
    all_products = []
    kw_used = keywords[:max_keywords]

    log.info(f"🔍 Phase 2b: Keyword scraping ({len(kw_used)} keywords, newest)")

    for kw in kw_used:
        try:
            products, comp = engine.search_products(
                kw, marketplace, max_pages=2, sort_newest=True, seller_filter=True,
            )
            all_products.extend(products)
            log.info(f"  '{kw}': {len(products)} products, competition={comp}")
        except Exception as e:
            log.warning(f"  '{kw}' failed: {e}")
        time.sleep(KEYWORD_DELAY)

    if all_products:
        seen = set()
        unique = [p for p in all_products if p.asin not in seen and not seen.add(p.asin)]
        stats = upsert_products(unique)
        return {"keywords_scraped": len(kw_used), "unique": len(unique), **stats}
    return {"keywords_scraped": len(kw_used), "unique": 0, "inserted": 0, "updated": 0}


@task(name="sb-phase3-enrichment", retries=1, retry_delay_seconds=30)
def phase3_enrichment(marketplace: str = "com", limit: int = 25) -> dict:
    """Phase 3: Enrich products with BSR, Date, Seller, Merch detection."""
    log = get_run_logger()
    engine = ScraperEngine()

    targets = get_products_needing_enrichment(marketplace, limit)
    log.info(f"🔬 Phase 3: Enriching {len(targets)} products")

    enriched = merch_found = errors = 0

    for t in targets:
        try:
            details = engine.enrich_product(t["asin"], t["marketplace"])
            if not details:
                continue

            with get_conn() as conn:
                cur = conn.cursor()
                updates = []
                params = []

                if details.get("date_first_available"):
                    updates.append("date_first_available = %s")
                    params.append(details["date_first_available"])
                if details.get("bsr"):
                    updates.append("bsr = %s")
                    params.append(details["bsr"])
                if details.get("bsr_category"):
                    updates.append("bsr_category = %s")
                    params.append(details["bsr_category"])
                if details.get("seller"):
                    updates.append("seller = %s")
                    params.append(details["seller"])
                if details.get("brand"):
                    updates.append("brand = %s")
                    params.append(details["brand"])
                if details.get("is_merch"):
                    updates.append("is_merch = TRUE")
                    updates.append("merch_signals = %s::jsonb")
                    params.append(__import__("json").dumps(details.get("merch_signals", [])))
                    merch_found += 1

                if updates:
                    updates.append("last_updated_at = NOW()")
                    sql = f"UPDATE sb_products SET {', '.join(updates)} WHERE asin=%s AND marketplace=%s"
                    params.extend([t["asin"], t["marketplace"]])
                    cur.execute(sql, params)
                    enriched += 1

            log.info(f"  ✅ {t['asin']}: bsr={details.get('bsr')}, "
                     f"merch={details.get('is_merch')}, date={details.get('date_first_available')}")
        except Exception as e:
            errors += 1
            log.warning(f"  ❌ {t['asin']}: {e}")
        time.sleep(ENRICHMENT_DELAY)

    result = {"enriched": enriched, "merch_found": merch_found, "errors": errors, "targets": len(targets)}
    log.info(f"  📊 Enriched: {enriched}/{len(targets)}, Merch: {merch_found}")
    return result


@task(name="sb-phase4-trademark", retries=1, retry_delay_seconds=10)
def phase4_trademark_check(marketplace: str = "com", limit: int = 40) -> dict:
    """Phase 4: Check product titles for trademark conflicts."""
    log = get_run_logger()
    checker = get_checker()

    if not checker.is_configured:
        log.info("⚖️ Phase 4: Trademark check SKIPPED (no API credentials)")
        return {"checked": 0, "risky": 0, "clear": 0, "skipped": True}

    targets = get_products_needing_trademark(marketplace, limit)
    log.info(f"⚖️ Phase 4: Checking {len(targets)} products for trademarks")

    checked = risky = clear = errors = 0
    import json

    for t in targets:
        search_text = t.get("brand") or t.get("title", "")
        if not search_text:
            continue

        try:
            result = checker.check(search_text)
            status = result["status"]
            matches = result.get("matches", [])

            with get_conn() as conn:
                cur = conn.cursor()
                cur.execute("""
                    UPDATE sb_products SET
                        trademark_status = %s,
                        trademark_matches = %s::jsonb,
                        last_updated_at = NOW()
                    WHERE asin = %s AND marketplace = %s
                """, (status, json.dumps(matches), t["asin"], t["marketplace"]))

            checked += 1
            if status == "risky":
                risky += 1
                log.info(f"  ⚠️ {t['asin']}: TM RISKY — {matches[0]['term'] if matches else '?'}")
            else:
                clear += 1

            time.sleep(0.5)  # rate limit
        except Exception as e:
            errors += 1
            log.warning(f"  ❌ TM check {t['asin']}: {e}")

    result = {"checked": checked, "risky": risky, "clear": clear, "errors": errors}
    log.info(f"  📊 Checked: {checked}, Risky: {risky}, Clear: {clear}")
    return result


@task(name="sb-phase5-niche-scoring")
def phase5_niche_scoring(marketplace: str = "com") -> dict:
    """Phase 5: Score all niches and find best opportunities."""
    log = get_run_logger()
    log.info("🎯 Phase 5: Niche Scoring")

    niches = score_all_niches(marketplace, min_products=2)

    # Save top niches to DB
    for n in niches:
        upsert_niche({
            "keyword": n.keyword, "marketplace": n.marketplace,
            "competition_count": n.competition_count,
            "avg_bsr": n.avg_bsr, "min_bsr": n.min_bsr,
            "avg_price": n.avg_price, "avg_reviews": n.avg_reviews,
            "merch_ratio": n.merch_ratio,
            "trademark_risk_count": n.trademark_risk_count,
            "trend_score": n.trend_score,
            "opportunity_score": n.opportunity_score,
        })

    # Report top 10
    log.info(f"  📊 Scored {len(niches)} niches")
    for i, n in enumerate(niches[:10], 1):
        log.info(f"  {i:2d}. [{n.opportunity_score:.0f}] {n.keyword} — "
                 f"BSR avg={n.avg_bsr}, comp={n.competition_count}, "
                 f"merch={n.merch_ratio:.0%}, TM risk={n.trademark_risk_count}")

    return {"niches_scored": len(niches), "top_score": niches[0].opportunity_score if niches else 0}


@task(name="sb-phase6-report")
def phase6_report(
    marketplace: str, cycle_stats: dict, start_time: float,
) -> dict:
    """Phase 6: Final report and quality gate."""
    log = get_run_logger()
    duration = int(time.time() - start_time)
    stats = get_stats(marketplace)

    log.info(f"\n{'═'*60}")
    log.info(f"📊 SYSTEM B — CYCLE REPORT")
    log.info(f"{'═'*60}")
    log.info(f"  ⏱️ Duration: {duration // 60}m {duration % 60}s")
    log.info(f"  💾 DB Total: {stats['total']} products")
    log.info(f"  👕 Merch: {stats['merch']}")
    log.info(f"  📈 With BSR: {stats['with_bsr']}")
    log.info(f"  ⚖️ TM Checked: {stats['tm_checked']}")

    for phase, data in cycle_stats.items():
        if isinstance(data, dict):
            summary = ", ".join(f"{k}={v}" for k, v in data.items() if not isinstance(v, (dict, list)))
            log.info(f"  {phase}: {summary}")

    # Health check
    health = health_check()
    log.info(f"\n  🏥 Health: OC={'✅' if health['openclaw_ok'] else '❌'} "
             f"DB={'✅' if health['db_ok'] else '❌'} "
             f"AI={'✅' if health['ai_ok'] else '❌'} "
             f"CB={health['circuit_breaker_state']}")

    return {
        "duration_seconds": duration,
        "db_stats": stats,
        "health": health,
        "cycle_stats": cycle_stats,
    }


# ── Main Orchestrator Flow ────────────────────────────────────

@flow(name="sb-master-orchestrator", log_prints=True)
def master_orchestrator(
    marketplace: str = "com",
    max_filters: int = 30,
    max_keywords: int = 8,
    enrich_limit: int = 20,
    trademark_limit: int = 30,
    cycles: int = 1,
):
    """System B Master Orchestrator — single 24/7 flow.
    
    Each cycle runs all 6 phases in sequence.
    Self-healing: lock, circuit breaker, health checks.
    """
    start = time.time()
    print(f"🚀 SYSTEM B Master Orchestrator — amazon.{marketplace}")
    print(f"   cycles={cycles}, filters={max_filters}, keywords={max_keywords}")

    # Initialize schema
    init_schema()

    for cycle_num in range(1, cycles + 1):
        cycle_start = time.time()
        print(f"\n{'━'*60}")
        print(f"🔄 CYCLE {cycle_num}/{cycles}")
        print(f"{'━'*60}")

        # Acquire distributed lock
        lock_conn, acquired = acquire_lock()
        if not acquired:
            print("⏳ Another orchestrator running, skipping cycle")
            interruptible_sleep(ORCHESTRATOR_CYCLE_PAUSE)
            continue

        run_id = log_run("sb_master", marketplace=marketplace, phase="full_cycle")
        cycle_stats = {}

        try:
            # Health check before starting
            health = health_check()
            if not health["openclaw_ok"]:
                print("❌ OpenClaw down — waiting for recovery")
                interruptible_sleep(120)
                health = health_check()
                if not health["openclaw_ok"]:
                    raise ScraperError("OpenClaw not responding after wait")

            # Phase 1: Keywords
            keywords = phase1_keyword_discovery(marketplace)
            cycle_stats["phase1"] = {"keywords": len(keywords)}

            # Phase 2: Filter scraping
            filter_result = phase2_filter_scraping(marketplace, max_filters=max_filters)
            cycle_stats["phase2_filters"] = filter_result

            # Phase 2b: Keyword scraping (trend-based)
            trend_kws = [k for k in keywords if k not in SEED_KEYWORDS]
            if trend_kws:
                kw_result = phase2b_keyword_scraping(trend_kws, marketplace, max_keywords)
                cycle_stats["phase2b_keywords"] = kw_result

            # Phase 3: Enrichment
            enrich_result = phase3_enrichment(marketplace, enrich_limit)
            cycle_stats["phase3"] = enrich_result

            # Phase 4: Trademark
            tm_result = phase4_trademark_check(marketplace, trademark_limit)
            cycle_stats["phase4"] = tm_result

            # Phase 5: Niche scoring
            niche_result = phase5_niche_scoring(marketplace)
            cycle_stats["phase5"] = niche_result

            # Phase 6: Report
            report = phase6_report(marketplace, cycle_stats, cycle_start)

            finish_run(
                run_id,
                products_found=filter_result.get("products_found", 0),
                products_new=filter_result.get("inserted", 0),
                merch_detected=enrich_result.get("merch_found", 0),
                trademarks_checked=tm_result.get("checked", 0),
                duration_seconds=int(time.time() - cycle_start),
                status="completed",
            )

        except Exception as e:
            logger.error(f"Cycle {cycle_num} failed: {e}")
            finish_run(
                run_id,
                duration_seconds=int(time.time() - cycle_start),
                status="failed", error=str(e)[:500],
            )
            cycle_stats["error"] = str(e)

        finally:
            release_lock(lock_conn)

        # Wait between cycles
        if cycle_num < cycles:
            print(f"\n⏳ Waiting {ORCHESTRATOR_CYCLE_PAUSE}s before next cycle...")
            interruptible_sleep(ORCHESTRATOR_CYCLE_PAUSE)

    total_duration = int(time.time() - start)
    print(f"\n🏁 SYSTEM B completed {cycles} cycles in {total_duration // 60}m {total_duration % 60}s")
    return cycle_stats


# ── Quick Test Flow ───────────────────────────────────────────

@flow(name="sb-quick-test", log_prints=True)
def quick_test(marketplace: str = "com"):
    """Quick test — 1 cycle, 5 filters, 3 keywords, 5 enrichments."""
    return master_orchestrator(
        marketplace=marketplace,
        max_filters=5,
        max_keywords=3,
        enrich_limit=5,
        trademark_limit=10,
        cycles=1,
    )


if __name__ == "__main__":
    quick_test()
