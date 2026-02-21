"""MD Enrichment Flow — Prefect workflow (optimized v2).

Takes products from keyword_research_products (bestsellers, per BKW),
calls MerchDominator batch_history for all ASINs at once (10x faster).

Logic per product:
  1. MD found=false → fallback to Oxylabs product detail
  2. MD newest_date > 4 days old → fallback to Oxylabs product detail
  3. If BSR > 1,200,000 for 3 consecutive products → skip to next BKW
  4. Save enriched data (md_bsr, md_price, md_sales, md_data_points + history)

Products with BSR too high (skipped) are NOT saved to enriched table.
"""
import asyncio
import json
import logging
import os
import time
from datetime import datetime, timedelta, timezone
from typing import Optional

from prefect import flow, task, get_run_logger

from scrapers.workflow_settings import get_setting_int, get_setting_bool, get_setting, init_settings_table
from scrapers.merchdominator_client import MerchDominatorClient
from scrapers.oxylabs_client import OxylabsClient
from scrapers.md_enrichment_db import (
    init_enrichment_tables,
    get_bestseller_products_for_keyword,
    get_all_keywords_ordered,
    save_enriched_product,
    mark_analyzed,
    mark_keyword_analyzed,
    update_workflow_progress,
    get_conn,
    try_claim_keyword,
    release_keyword_lock,
)

# Defaults — overridden by DB settings at flow start
BSR_SKIP_THRESHOLD = 1_200_000
BSR_SKIP_CONSECUTIVE = 3
STALE_DAYS = 4
MD_BATCH_CONCURRENCY = 10


def parse_bsr_from_oxylabs(product_data: dict) -> dict:
    """Extract BSR and price from Oxylabs amazon_product response."""
    results = product_data.get("results", [{}])
    content = results[0].get("content", {}) if results else {}

    bsr = None
    bsr_cat = None
    # Try sales_rank (array of dicts with ladder)
    raw_ranks = content.get("sales_rank", content.get("sales_ranks", []))
    if isinstance(raw_ranks, dict):
        raw_ranks = [raw_ranks]
    elif not isinstance(raw_ranks, list):
        raw_ranks = []
    for sr in raw_ranks:
        if not isinstance(sr, dict):
            continue
        ladder = sr.get("ladder", [])
        names = " ".join(n.get("name", "").lower() for n in ladder)
        if "clothing" in names or "fashion" in names:
            bsr = sr.get("rank")
            bsr_cat = ladder[-1].get("name") if ladder else None
            break
    # Fallback: first rank
    if bsr is None:
        if raw_ranks and isinstance(raw_ranks[0], dict):
            bsr = raw_ranks[0].get("rank")
            ladder = raw_ranks[0].get("ladder", [])
            bsr_cat = ladder[-1].get("name") if ladder else None

    price = None
    if content.get("price"):
        price = content["price"]
    elif content.get("price_upper"):
        price = content["price_upper"]

    sales_vol = content.get("sales_volume")

    return {"bsr": bsr, "bsr_category": bsr_cat, "price": price, "sales_volume": sales_vol}


@task(name="enrich_product_md", retries=1, retry_delay_seconds=5, cache_policy=None)
def enrich_single_product(
    asin: str,
    keyword: str,
    product: dict,
    md_result,
    ox_client: OxylabsClient,
    use_oxylabs: bool = False,
) -> dict:
    """Enrich single product with pre-fetched MD data + optional Oxylabs fallback."""
    logger = get_run_logger()
    logger.info(f"  Enriching {asin} (pos={product.get('pos')})")

    enriched = {
        "asin": asin,
        "keyword": keyword,
        "title": product.get("title"),
        "brand": product.get("brand"),
        "price": product.get("price"),
        "image_url": product.get("image_url"),
        "rating": product.get("rating"),
        "reviews_count": product.get("reviews_count"),
        "pos": product.get("pos"),
        "md_found": False,
        "md_bsr": None,
        "md_price": None,
        "md_sales": None,
        "md_data_points": 0,
        "md_newest_date": None,
        "md_oldest_date": None,
        "md_history": None,
        "ox_bsr": None,
        "ox_bsr_category": None,
        "ox_price": None,
        "ox_sales_volume": None,
        "data_source": "none",
    }

    if md_result and md_result.found and md_result.data_points > 0:
        enriched["md_found"] = True
        enriched["md_bsr"] = md_result.latest_bsr
        enriched["md_price"] = md_result.latest_price
        enriched["md_sales"] = md_result.latest_sales
        enriched["md_data_points"] = md_result.data_points
        enriched["md_newest_date"] = md_result.newest_date
        enriched["md_oldest_date"] = md_result.oldest_date
        enriched["data_source"] = "md"

        history_for_chart = []
        for hp in md_result.history[:90]:
            history_for_chart.append({
                "d": hp.bsr_date,
                "b": hp.rank,
                "p": hp.price,
                "s": hp.estimated_sales,
            })
        enriched["md_history"] = json.dumps(history_for_chart)

        logger.info(
            f"    MD: BSR={md_result.latest_bsr}, price=${md_result.latest_price}, "
            f"sales={md_result.latest_sales}, points={md_result.data_points}, "
            f"newest={md_result.newest_date}"
        )
    else:
        logger.info(f"    MD: not found, fallback to Oxylabs")

    # Oxylabs fallback if needed
    if use_oxylabs:
        try:
            ox_data = ox_client.get_product(asin)
            parsed = parse_bsr_from_oxylabs(ox_data)
            enriched["ox_bsr"] = parsed["bsr"]
            enriched["ox_bsr_category"] = parsed["bsr_category"]
            enriched["ox_price"] = parsed["price"]
            enriched["ox_sales_volume"] = parsed["sales_volume"]
            if not enriched["md_found"]:
                enriched["data_source"] = "oxylabs"
            else:
                enriched["data_source"] = "md+oxylabs"
            logger.info(
                f"    OX: BSR={parsed['bsr']}, price=${parsed['price']}, "
                f"vol={parsed['sales_volume']}"
            )
        except Exception as e:
            logger.warning(f"    OX failed for {asin}: {e}")

    effective_bsr = enriched["md_bsr"] or enriched["ox_bsr"]
    enriched["_effective_bsr"] = effective_bsr

    return enriched


def _queue_title_as_keyword(title: str, asin: str, logger):
    """Queue a product title as a new keyword for research (if BSR is good)."""
    if not title:
        return
    import re
    # Remove common noise patterns
    clean = re.sub(r'\b(t-?shirt|tee|tshirt|shirt)\b', '', title, flags=re.IGNORECASE)
    clean = re.sub(r'[^a-zA-Z0-9\s]', ' ', clean)
    words = clean.lower().split()
    # Take 3-5 meaningful words
    stop = {'for', 'the', 'and', 'with', 'men', 'women', 'boys', 'girls', 'kids', 'a', 'an', 'of', 'in', 'on', 'to', 'is', 'it'}
    meaningful = [w for w in words if len(w) > 2 and w not in stop][:5]
    if len(meaningful) < 3:
        return
    phrase = ' '.join(meaningful)

    try:
        from scrapers.md_enrichment_db import get_conn
        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    INSERT INTO keyword_queue (keyword, status)
                    VALUES (%s, 'auto_approved')
                    ON CONFLICT (keyword) DO NOTHING
                """, (phrase,))
                if cur.rowcount > 0:
                    logger.info(f"    🎯 Auto-research queued: '{phrase}' (from {asin})")
                conn.commit()
    except Exception as e:
        logger.warning(f"    Auto-research queue failed: {e}")


def _is_stale(newest_date: str) -> bool:
    """Check if MD data is stale (> STALE_DAYS old)."""
    if not newest_date:
        return True
    try:
        newest = datetime.strptime(newest_date, "%Y-%m-%d").replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) - newest > timedelta(days=STALE_DAYS)
    except ValueError:
        return False


def _init_test_results_table():
    """Create test_run_results table if not exists."""
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS test_run_results (
                    id SERIAL PRIMARY KEY,
                    flow_run_id TEXT,
                    keyword TEXT,
                    results JSONB,
                    log JSONB,
                    settings_used JSONB,
                    created_at TIMESTAMPTZ DEFAULT NOW()
                )
            """)
            conn.commit()


def _run_test_mode(test_keyword: str = "") -> dict:
    """Real test: process 1 keyword with full MD+OX pipeline, log rules, save to test_run_results."""
    logger = get_run_logger()
    logger.info("🧪 TEST MODE — processing 1 keyword, results to test_run_results")

    init_enrichment_tables()
    _init_test_results_table()

    # Load settings
    init_settings_table()
    bsr_skip = get_setting_int("bsr_skip_threshold", 1_200_000)
    bsr_consec = get_setting_int("bsr_skip_consecutive", 3)
    stale_days = get_setting_int("stale_days", 4)
    md_concurrency = get_setting_int("md_batch_concurrency", 10)
    process_mode = get_setting("process_mode", "skip_high_bsr")
    auto_on = get_setting_bool("auto_research_enabled", True)
    auto_bsr = get_setting_int("auto_research_bsr_threshold", 500_000)

    settings_snapshot = {
        "bsr_skip_threshold": bsr_skip,
        "bsr_skip_consecutive": bsr_consec,
        "stale_days": stale_days,
        "process_mode": process_mode,
        "auto_research_enabled": auto_on,
        "auto_research_bsr_threshold": auto_bsr,
    }
    logger.info(f"Settings: {settings_snapshot}")

    # Pick keyword with available products
    if test_keyword:
        keyword = test_keyword
    else:
        keywords = get_all_keywords_ordered()
        if not keywords:
            logger.warning("No keywords to test")
            return {"error": "No keywords available"}
        # Find first keyword that has unanalyzed products
        keyword = None
        for kw in keywords:
            prods = get_bestseller_products_for_keyword(kw)
            if prods:
                keyword = kw
                break
        if not keyword:
            logger.warning("All keywords fully analyzed, no products to test")
            return {"error": "Wszystkie keywordy przetworzone — brak produktów do testu"}

    logger.info(f"Test keyword: '{keyword}'")
    products = get_bestseller_products_for_keyword(keyword)
    if not products:
        logger.warning(f"No unanalyzed products for '{keyword}'")
        return {"error": f"No products for '{keyword}'"}

    logger.info(f"Products to process: {len(products)}")

    # MD batch fetch (real API — free)
    md_client = MerchDominatorClient()
    ox_client = OxylabsClient()
    asins = [p["asin"] for p in products]

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        md_results, batch_stats = loop.run_until_complete(
            md_client.batch_history(asins, concurrency=md_concurrency)
        )
    finally:
        loop.close()

    md_map = {r.asin: r for r in md_results}
    logger.info(f"MD batch: {batch_stats.found}/{batch_stats.total} found")

    # Process each product with full rule logging
    decision_log = []
    consecutive = 0
    skip_rest = False
    stats = {"enriched": 0, "skipped_bsr": 0, "auto_researched": 0,
             "oxylabs_fallback": 0, "skipped_rest": 0}

    for idx, product in enumerate(products):
        asin = product["asin"]
        entry = {"idx": idx + 1, "asin": asin,
                 "title": (product.get("title") or "")[:60], "rules": []}

        if skip_rest:
            entry["action"] = "skipped_rest"
            entry["rules"].append(f"⏭ SKIP — {bsr_consec} kolejnych > {bsr_skip:,}")
            stats["skipped_rest"] += 1
            decision_log.append(entry)
            continue

        md_result = md_map.get(asin)

        # Determine Oxylabs need
        needs_ox = False
        if not md_result or not md_result.found or md_result.data_points == 0:
            needs_ox = True
            entry["rules"].append("MD: not found → Oxylabs fallback")
        elif _is_stale(md_result.newest_date):
            needs_ox = True
            entry["rules"].append(f"MD stale ({md_result.newest_date}) → Oxylabs fallback")
        else:
            entry["rules"].append(f"MD found: BSR {md_result.latest_bsr:,}, Sales {md_result.latest_sales}")

        # Real enrichment (calls Oxylabs if needed)
        result = enrich_single_product(
            asin=asin, keyword=keyword, product=product,
            md_result=md_result, ox_client=ox_client, use_oxylabs=needs_ox,
        )

        if needs_ox:
            stats["oxylabs_fallback"] += 1
            ox_bsr = result.get("ox_bsr")
            if ox_bsr:
                entry["rules"].append(f"OX BSR: {ox_bsr:,}")

        effective_bsr = result.pop("_effective_bsr", None)
        entry["effective_bsr"] = effective_bsr
        entry["source"] = result.get("data_source", "unknown")

        # BSR skip logic
        if process_mode == "skip_high_bsr" and effective_bsr and effective_bsr > bsr_skip:
            consecutive += 1
            entry["action"] = "skipped_bsr"
            entry["rules"].append(
                f"⏭ BSR {effective_bsr:,} > {bsr_skip:,} (kolejny: {consecutive}/{bsr_consec})")
            stats["skipped_bsr"] += 1
            if consecutive >= bsr_consec:
                skip_rest = True
                entry["rules"].append(f"🛑 {bsr_consec} kolejnych → SKIP reszty")
        else:
            consecutive = 0
            entry["action"] = "saved"
            if effective_bsr:
                entry["rules"].append(f"✅ BSR {effective_bsr:,} ≤ {bsr_skip:,} → ZAPISZ")
            stats["enriched"] += 1

            if auto_on and effective_bsr and effective_bsr < auto_bsr:
                entry["rules"].append(f"🎯 BSR < {auto_bsr:,} → auto-research tytuł")
                stats["auto_researched"] += 1

        decision_log.append(entry)

    # Save results to test_run_results (NOT to enriched table, NOT marking analyzed)
    from prefect.context import get_run_context
    try:
        ctx = get_run_context()
        flow_run_id = str(ctx.flow_run.id) if ctx and ctx.flow_run else None
    except Exception:
        flow_run_id = None

    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO test_run_results (flow_run_id, keyword, results, log, settings_used)
                VALUES (%s, %s, %s, %s, %s)
            """, (flow_run_id, keyword, json.dumps(stats), json.dumps(decision_log),
                  json.dumps(settings_snapshot)))
            conn.commit()

    logger.info(f"🧪 TEST COMPLETE — enriched={stats['enriched']}, skipped={stats['skipped_bsr']}, "
                f"auto_research={stats['auto_researched']}, ox_fallback={stats['oxylabs_fallback']}")

    return {
        "type": "live",
        "keyword": keyword,
        "products_total": len(products),
        "settings_used": settings_snapshot,
        "results": stats,
        "log": decision_log,
    }


@flow(name="md-enrichment-flow", log_prints=True, timeout_seconds=7200)
def md_enrichment_flow(test_mode: bool = False, test_keyword: str = "") -> dict:
    """Enrich keyword research products with MD/Oxylabs BSR data (batch optimized).

    Processes BKW keywords one by one. For each keyword:
      1. Batch-fetch MD history for ALL ASINs at once (10x faster)
      2. Determine which need Oxylabs fallback (not found / stale)
      3. Process Oxylabs fallbacks sequentially (rate-limited)
      4. Apply BSR skip logic and save results in batch commit

    When test_mode=True: processes 1 keyword, logs rules, saves to test_run_results.
    """
    if test_mode:
        return _run_test_mode(test_keyword)

    logger = get_run_logger()
    logger.info("MD Enrichment Flow starting (batch optimized v2)")

    init_enrichment_tables()

    # Load dynamic settings from DB
    init_settings_table()
    BSR_SKIP_THRESHOLD = get_setting_int("bsr_skip_threshold", 1_200_000)
    BSR_SKIP_CONSECUTIVE = get_setting_int("bsr_skip_consecutive", 3)
    STALE_DAYS = get_setting_int("stale_days", 4)
    MD_BATCH_CONCURRENCY = get_setting_int("md_batch_concurrency", 10)
    process_mode = get_setting("process_mode", "skip_high_bsr")
    auto_research_enabled = get_setting_bool("auto_research_enabled", True)
    auto_research_bsr = get_setting_int("auto_research_bsr_threshold", 500_000)
    md_enabled = get_setting_bool("enrichment_md_enabled", True)
    oxylabs_enabled = get_setting_bool("enrichment_oxylabs_enabled", True)

    if not md_enabled and not oxylabs_enabled:
        logger.error("Both MD and Oxylabs are DISABLED — nothing to enrich! Enable at least one source.")
        return {"error": "no_sources_enabled", "keywords_processed": 0}

    logger.info(
        f"Settings: BSR_SKIP={BSR_SKIP_THRESHOLD:,}, CONSECUTIVE={BSR_SKIP_CONSECUTIVE}, "
        f"STALE={STALE_DAYS}d, MODE={process_mode}, AUTO_RESEARCH={'ON' if auto_research_enabled else 'OFF'} (<{auto_research_bsr:,})"
    )
    logger.info(
        f"Data sources: MD={'ON' if md_enabled else 'OFF'}, Oxylabs={'ON' if oxylabs_enabled else 'OFF'}"
    )

    md_client = MerchDominatorClient() if md_enabled else None
    ox_client = OxylabsClient()

    # Determine keyword order: cloud runner uses reverse (Z→A) to avoid overlap with local (A→Z)
    reverse_order = os.environ.get("ENRICHMENT_KEYWORD_ORDER", "asc").lower() == "reverse"
    runner_id = os.environ.get("RUNNER_ID", "local")

    keywords = get_all_keywords_ordered(reverse=reverse_order)
    if not keywords:
        logger.info("No keywords to process — exiting early")
        return {"keywords_processed": 0, "total_enriched": 0, "skipped": True}
    logger.info(f"Keywords to process: {len(keywords)} (order={'Z→A' if reverse_order else 'A→Z'}, runner={runner_id})")

    total_enriched = 0
    total_skipped = 0
    total_oxylabs_calls = 0
    keywords_completed = 0

    update_workflow_progress("md_enrichment", status="running", current_step="enriching",
                             items_total=len(keywords), items_done=0, progress_pct=0)

    for kw_idx, keyword in enumerate(keywords):
        logger.info(f"\n{'='*60}")
        logger.info(f"[{kw_idx+1}/{len(keywords)}] BKW: '{keyword[:50]}'")

        # Anti-duplicate: try to claim keyword (skip if another runner already took it)
        if not try_claim_keyword(keyword, runner_id):
            logger.info("  ⏭️ Skipped — already claimed by another runner")
            continue

        update_workflow_progress("md_enrichment", current_keyword=keyword,
                                 items_done=kw_idx,
                                 progress_pct=round(kw_idx / len(keywords) * 100, 1))

        products = get_bestseller_products_for_keyword(keyword)
        if not products:
            logger.info("  No unanalyzed bestseller products, marking complete")
            mark_keyword_analyzed(keyword)
            release_keyword_lock(keyword, runner_id)
            keywords_completed += 1
            continue

        logger.info(f"  {len(products)} products to enrich")

        # --- BATCH MD FETCH (skip entirely when MD disabled) ---
        asins = [p["asin"] for p in products]
        md_map = {}

        if md_enabled and md_client:
            batch_start = time.time()
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)
            try:
                md_results, batch_stats = loop.run_until_complete(
                    md_client.batch_history(asins, concurrency=MD_BATCH_CONCURRENCY)
                )
            except RuntimeError as e:
                if "token expired" in str(e).lower():
                    logger.error(f"MD TOKEN EXPIRED: {e}")
                    update_workflow_progress("md_enrichment", status="error",
                                             details={"error": str(e)})
                    return {"error": str(e), "keywords_processed": keywords_completed}
                raise
            finally:
                loop.close()

            batch_elapsed = time.time() - batch_start
            logger.info(
                f"  MD batch: {batch_stats.found}/{batch_stats.total} found, "
                f"{batch_stats.errors} errors, {batch_elapsed:.1f}s"
            )
            md_map = {r.asin: r for r in md_results}
        else:
            logger.info("  MD disabled — skipping MD batch fetch")

        # --- Determine which need Oxylabs ---
        consecutive_high_bsr = 0
        bkw_enriched = 0
        bkw_skipped = 0
        skip_rest = False

        # Collect enrichment results for batch commit
        enrichment_batch = []

        for p_idx, product in enumerate(products):
            asin = product["asin"]
            md_result = md_map.get(asin)

            if skip_rest:
                mark_analyzed(asin, keyword)
                bkw_skipped += 1
                continue

            # Determine if Oxylabs needed
            needs_oxylabs = False
            if not md_enabled:
                # MD off → Oxylabs is the only source
                needs_oxylabs = oxylabs_enabled
                md_result = None
            elif not md_result or not md_result.found or md_result.data_points == 0:
                needs_oxylabs = oxylabs_enabled
            elif _is_stale(md_result.newest_date):
                if oxylabs_enabled:
                    logger.info(f"    MD stale ({md_result.newest_date}), fallback to Oxylabs")
                    needs_oxylabs = True

            result = enrich_single_product(
                asin=asin,
                keyword=keyword,
                product=product,
                md_result=md_result,
                ox_client=ox_client,
                use_oxylabs=needs_oxylabs,
            )

            if needs_oxylabs:
                total_oxylabs_calls += 1

            effective_bsr = result.pop("_effective_bsr", None)

            # Check BSR skip logic
            if process_mode == "skip_high_bsr" and effective_bsr and effective_bsr > BSR_SKIP_THRESHOLD:
                consecutive_high_bsr += 1
                logger.info(
                    f"    BSR {effective_bsr:,} > {BSR_SKIP_THRESHOLD:,} "
                    f"(consecutive: {consecutive_high_bsr}/{BSR_SKIP_CONSECUTIVE})"
                )
                if consecutive_high_bsr >= BSR_SKIP_CONSECUTIVE:
                    logger.info(f"  ⏭ Skipping rest of BKW (3 consecutive high BSR)")
                    skip_rest = True
                    mark_analyzed(asin, keyword)
                    bkw_skipped += 1
                    continue
            else:
                consecutive_high_bsr = 0

            # Auto-research: queue title as keyword for low-BSR products
            if auto_research_enabled and effective_bsr and effective_bsr < auto_research_bsr:
                _queue_title_as_keyword(result.get("title"), result.get("asin"), logger)

            # Collect for batch save
            enrichment_batch.append((result, asin, keyword))
            bkw_enriched += 1

        # --- BATCH SAVE (single transaction) ---
        if enrichment_batch:
            with get_conn() as conn:
                with conn.cursor() as cur:
                    for result, asin, kw in enrichment_batch:
                        cur.execute("""
                            INSERT INTO keyword_products_enriched (
                                asin, keyword, title, brand, price, image_url,
                                rating, reviews_count, pos,
                                md_found, md_bsr, md_price, md_sales,
                                md_data_points, md_newest_date, md_oldest_date, md_history,
                                ox_bsr, ox_bsr_category, ox_price, ox_sales_volume,
                                data_source
                            ) VALUES (
                                %(asin)s, %(keyword)s, %(title)s, %(brand)s, %(price)s, %(image_url)s,
                                %(rating)s, %(reviews_count)s, %(pos)s,
                                %(md_found)s, %(md_bsr)s, %(md_price)s, %(md_sales)s,
                                %(md_data_points)s, %(md_newest_date)s, %(md_oldest_date)s,
                                %(md_history)s,
                                %(ox_bsr)s, %(ox_bsr_category)s, %(ox_price)s, %(ox_sales_volume)s,
                                %(data_source)s
                            )
                            ON CONFLICT (asin, keyword) DO UPDATE SET
                                md_found = EXCLUDED.md_found,
                                md_bsr = EXCLUDED.md_bsr,
                                md_price = EXCLUDED.md_price,
                                md_sales = EXCLUDED.md_sales,
                                md_data_points = EXCLUDED.md_data_points,
                                md_newest_date = EXCLUDED.md_newest_date,
                                md_oldest_date = EXCLUDED.md_oldest_date,
                                md_history = EXCLUDED.md_history,
                                ox_bsr = EXCLUDED.ox_bsr,
                                ox_bsr_category = EXCLUDED.ox_bsr_category,
                                ox_price = EXCLUDED.ox_price,
                                ox_sales_volume = EXCLUDED.ox_sales_volume,
                                data_source = EXCLUDED.data_source,
                                enriched_at = NOW()
                        """, result)
                        cur.execute("""
                            UPDATE keyword_research_products
                            SET md_analyzed = TRUE
                            WHERE asin = %s AND keyword = %s
                        """, (asin, kw))
                    conn.commit()
            logger.info(f"  Batch saved {len(enrichment_batch)} products in single transaction")

        total_enriched += bkw_enriched
        total_skipped += bkw_skipped
        keywords_completed += 1
        release_keyword_lock(keyword, runner_id)

        logger.info(
            f"  BKW done: enriched={bkw_enriched}, skipped={bkw_skipped}"
        )

    summary = {
        "keywords_processed": keywords_completed,
        "total_enriched": total_enriched,
        "total_skipped": total_skipped,
        "total_oxylabs_calls": total_oxylabs_calls,
        "quota_remaining": ox_client.get_quota_status(),
    }

    logger.info(f"\n{'='*60}")
    logger.info(f"MD ENRICHMENT COMPLETE")
    logger.info(
        f"Keywords: {keywords_completed}, Enriched: {total_enriched}, "
        f"Skipped: {total_skipped}, Oxylabs calls: {total_oxylabs_calls}"
    )
    logger.info(f"{'='*60}")

    update_workflow_progress("md_enrichment", status="sleeping",
                             current_keyword=None, current_step="done",
                             items_done=keywords_completed, progress_pct=100,
                             details={"enriched": total_enriched, "skipped": total_skipped})

    return summary
