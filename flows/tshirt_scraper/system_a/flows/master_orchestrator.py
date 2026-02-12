"""
Master Orchestrator Flow for System A.

24/7 self-healing Amazon Merch scraping system.

Phases:
1. Keyword Discovery (AI + Google Trends)
2. Filter Discovery & Systematic Scraping
3. Product Enrichment (BSR, date, seller, merch detection)
4. Trademark Check (free blacklist)
5. Niche Scoring
6. Quality Gate & Report
"""

import asyncio
import uuid
import random
from datetime import datetime
from typing import List, Dict, Any
from prefect import flow, task, get_run_logger

from ..config import config
from ..models import (
    Product, Keyword, Filter, Niche,
    ScrapeSession, DiscoverySource, TrademarkStatus
)
from ..db import db
from ..scraper import OpenClawScraper
from ..trademark import TrademarkChecker
from ..trends import TrendsDiscovery
from ..niche_scorer import NicheScorer
from ..tasks.self_healing import (
    DistributedLock,
    scraper_circuit,
    health_check,
    interruptible_sleep,
    retry_with_backoff,
    with_circuit_breaker
)


SCRAPER_LOCK_ID = 12345678


@task(name="SA: Init Database", retries=3, retry_delay_seconds=10)
async def init_database_task():
    logger = get_run_logger()
    logger.info("Initializing database schema...")
    await db.init_schema()
    logger.info("✓ Database initialized")


@task(name="SA: Discover Keywords", retries=2, retry_delay_seconds=30)
async def discover_keywords_task() -> int:
    """Phase 1: Keyword Discovery via trends + seasonal + evergreen."""
    logger = get_run_logger()
    logger.info("Phase 1: Keyword Discovery")

    trends = TrendsDiscovery()
    keywords = await trends.discover_all()
    logger.info(f"Discovered {len(keywords)} keywords")

    inserted = 0
    for keyword in keywords:
        success = await db.insert_keyword(keyword)
        if success:
            inserted += 1

    logger.info(f"✓ Inserted {inserted} new keywords")
    return inserted


@task(name="SA: Discover Filters", retries=2, retry_delay_seconds=30)
async def discover_filters_task(sample_keyword: str = "graphic t shirt") -> int:
    """Phase 2a: Filter Discovery from Amazon sidebar."""
    logger = get_run_logger()
    logger.info("Phase 2a: Filter Discovery")

    search_url = config.scraper.search_base.format(keyword=sample_keyword)
    search_url += config.scraper.newest_sort
    search_url += config.scraper.seller_amazon_filter

    async with OpenClawScraper() as scraper:
        try:
            filters = await scraper.discover_filters(search_url)
            logger.info(f"Discovered {len(filters)} filters")

            if not filters:
                logger.warning("No filters found — check OpenClaw connectivity")
                return 0

            await db.connect()
            for f in filters:
                async with db.pool.acquire() as conn:
                    await conn.execute("""
                        INSERT INTO filters (category, value, url_fragment)
                        VALUES ($1, $2, $3)
                        ON CONFLICT (category, value) DO NOTHING
                    """, f.category, f.value, f.url_fragment)

            health_check.record_success()
            logger.info(f"✓ Stored {len(filters)} filters")
            return len(filters)

        except Exception as e:
            logger.error(f"Filter discovery failed: {e}")
            health_check.record_error()
            if "CAPTCHA" in str(e):
                scraper_circuit.force_open()
            raise


@task(name="SA: Scrape Filters Batch")
async def scrape_filters_batch_task(max_filters: int = 10) -> Dict[str, int]:
    """Phase 2b: Scrape products from discovered filters."""
    logger = get_run_logger()
    logger.info(f"Phase 2b: Filter-Based Scraping (max={max_filters})")

    await db.connect()
    async with db.pool.acquire() as conn:
        rows = await conn.fetch("""
            SELECT category, value, url_fragment FROM filters
            ORDER BY random()
            LIMIT $1
        """, max_filters)

    if not rows:
        logger.info("No filters to scrape")
        return {"filters_scraped": 0, "products_found": 0}

    total_products = 0
    filters_scraped = 0

    async with OpenClawScraper() as scraper:
        for row in rows:
            category = row['category']
            value = row['value']
            url = row['url_fragment']

            if scraper_circuit.state.value == "open":
                logger.warning("Circuit breaker OPEN — stopping filter scraping")
                break

            try:
                logger.info(f"Scraping filter: {category}/{value}")
                products = await scraper.scrape_filter(
                    filter_url=url, max_pages=2,
                    filter_name=value, filter_section=category
                )

                for product in products:
                    await db.insert_product(product)

                total_products += len(products)
                filters_scraped += 1
                health_check.record_success()
                logger.info(f"  → {len(products)} products from {category}/{value}")

                await asyncio.sleep(random.uniform(3, 6))

            except Exception as e:
                logger.error(f"Filter scrape failed ({category}/{value}): {e}")
                health_check.record_error()
                if "CAPTCHA" in str(e):
                    scraper_circuit.force_open()
                    break
                continue

    logger.info(f"✓ Scraped {filters_scraped} filters, found {total_products} products")
    return {"filters_scraped": filters_scraped, "products_found": total_products}


@task(name="SA: Scrape Keywords Batch")
async def scrape_keywords_batch_task(batch_size: int = 10) -> Dict[str, int]:
    """Phase 2c: Scrape products via keyword search."""
    logger = get_run_logger()
    logger.info(f"Phase 2c: Keyword Scraping (batch={batch_size})")

    keywords = await db.get_unsearched_keywords(limit=batch_size)
    logger.info(f"Processing {len(keywords)} keywords")

    if not keywords:
        logger.info("No keywords to scrape")
        return {"keywords_processed": 0, "products_found": 0}

    total_products = 0

    async with OpenClawScraper() as scraper:
        for keyword in keywords:
            if scraper_circuit.state.value == "open":
                logger.warning("Circuit breaker OPEN — stopping keyword scraping")
                break

            try:
                products = await scraper.search_newest_arrivals(
                    keyword.keyword, max_products=50
                )
                logger.info(f"Found {len(products)} products for '{keyword.keyword}'")

                for product in products:
                    await db.insert_product(product)

                await db.mark_keyword_searched(keyword.keyword, len(products))
                total_products += len(products)
                health_check.record_success()

                await asyncio.sleep(random.uniform(3, 6))

            except Exception as e:
                logger.error(f"Scraping failed for '{keyword.keyword}': {e}")
                health_check.record_error()
                if "CAPTCHA" in str(e):
                    scraper_circuit.force_open()
                    break
                continue

    logger.info(f"✓ Scraped {len(keywords)} keywords, found {total_products} products")
    return {"keywords_processed": len(keywords), "products_found": total_products}


@task(name="SA: Enrich Products Batch")
async def enrich_products_batch_task(batch_size: int = 10) -> int:
    """Phase 3: Enrich products with BSR, date, seller, merch detection."""
    logger = get_run_logger()
    logger.info(f"Phase 3: Product Enrichment (batch={batch_size})")

    products = await db.get_products_needing_enrichment(limit=batch_size)
    logger.info(f"Enriching {len(products)} products")

    if not products:
        logger.info("No products to enrich")
        return 0

    enriched_count = 0

    async with OpenClawScraper() as scraper:
        for product in products:
            if scraper_circuit.state.value == "open":
                logger.warning("Circuit breaker OPEN — stopping enrichment")
                break

            try:
                enriched = await scraper.enrich_product(product)
                await db.insert_product(enriched)
                enriched_count += 1
                health_check.record_success()

                await asyncio.sleep(random.uniform(2, 4))

            except Exception as e:
                logger.error(f"Enrichment failed for {product.asin}: {e}")
                health_check.record_error()
                if "CAPTCHA" in str(e):
                    scraper_circuit.force_open()
                    break
                continue

    logger.info(f"✓ Enriched {enriched_count}/{len(products)} products")
    return enriched_count


@task(name="SA: Check Trademarks")
async def check_trademarks_task(limit: int = 50) -> int:
    """Phase 4: Free trademark checking (blacklist + heuristics)."""
    logger = get_run_logger()
    logger.info(f"Phase 4: Trademark Checking (limit={limit})")

    await db.connect()
    async with db.pool.acquire() as conn:
        rows = await conn.fetch("""
            SELECT * FROM products
            WHERE trademark_status = 'not_checked'
            AND (title IS NOT NULL OR brand IS NOT NULL)
            LIMIT $1
        """, limit)

    if not rows:
        logger.info("No products to check")
        return 0

    checker = TrademarkChecker()
    checked = 0

    for row in rows:
        try:
            product = db._row_to_product(dict(row))
            # Check title first, then brand
            text = product.title or ""
            if product.brand:
                text += " " + product.brand
            status = checker.check_brand(text) if text else TrademarkStatus.NOT_CHECKED
            product.trademark_status = status
            await db.insert_product(product)
            checked += 1
        except Exception as e:
            logger.error(f"TM check failed: {e}")
            continue

    logger.info(f"✓ Checked {checked} products")
    return checked


@task(name="SA: Score Niches")
async def score_niches_task() -> List[Niche]:
    """Phase 5: Niche Scoring."""
    logger = get_run_logger()
    logger.info("Phase 5: Niche Scoring")

    scorer = NicheScorer()
    niches = await scorer.score_all_keywords()
    logger.info(f"Scored {len(niches)} niches")

    for niche in niches:
        await db.insert_niche(niche)

    top_niches = niches[:20]
    for i, niche in enumerate(top_niches[:10], 1):
        bsr_s = f"{niche.avg_bsr:.0f}" if niche.avg_bsr else "N/A"
        logger.info(f"{i}. {niche.keyword}: score={niche.opportunity_score:.1f}, BSR={bsr_s}")

    logger.info(f"✓ Identified {len(top_niches)} top opportunities")
    return top_niches


@task(name="SA: Generate Report")
async def generate_report_task() -> Dict[str, Any]:
    """Phase 6: Quality Gate & Report."""
    logger = get_run_logger()
    logger.info("Phase 6: Generating Report")

    scorer = NicheScorer()
    report = await scorer.generate_report()

    summary = report['summary']
    logger.info(f"Total products: {summary['total_products']}")
    logger.info(f"Merch products: {summary['merch_products']}")

    for rec in report.get('recommendations', []):
        logger.info(f"  • {rec}")

    logger.info("✓ Report generated")
    return report


@flow(name="System A: Master Orchestrator", log_prints=True)
async def master_orchestrator_flow(
    max_filters: int = 10,
    max_keywords: int = 10,
    enrich_limit: int = 10,
    trademark_limit: int = 50,
    cycles: int = 0,
):
    """
    Master 24/7 orchestrator for System A.

    Args:
        max_filters: Filters to scrape per cycle
        max_keywords: Keywords to scrape per cycle
        enrich_limit: Products to enrich per cycle
        trademark_limit: Products to TM-check per cycle
        cycles: 0 = infinite (24/7), N = run N cycles
    """
    logger = get_run_logger()
    logger.info("=" * 60)
    logger.info("System A: Amazon Merch Scraper - Master Orchestrator")
    logger.info("=" * 60)

    session_id = f"sa-{uuid.uuid4().hex[:8]}"
    logger.info(f"Session: {session_id}")

    try:
        with DistributedLock(SCRAPER_LOCK_ID):
            logger.info("✓ Acquired distributed lock")

            await init_database_task()

            cycle = 0
            run_forever = cycles == 0

            while run_forever or cycle < cycles:
                cycle += 1
                logger.info(f"\n{'=' * 60}")
                logger.info(f"Cycle {cycle} — {datetime.utcnow().isoformat()}")
                logger.info(f"{'=' * 60}")

                health_status = await health_check.get_status()
                logger.info(f"Health: {health_status}")

                if scraper_circuit.state.value == "open":
                    logger.warning("Circuit breaker OPEN — waiting for recovery...")
                    await interruptible_sleep(scraper_circuit.recovery_timeout)
                    continue

                try:
                    # Phase 1: Keywords
                    kw_count = await discover_keywords_task()

                    # Phase 2a: Filters
                    filter_count = await discover_filters_task()

                    # Phase 2b: Scrape filters (main source of products)
                    filter_stats = await scrape_filters_batch_task(max_filters=max_filters)

                    # Phase 2c: Scrape keywords
                    kw_stats = await scrape_keywords_batch_task(batch_size=max_keywords)

                    # Phase 3: Enrichment
                    enriched = await enrich_products_batch_task(batch_size=enrich_limit)

                    # Phase 4: Trademark
                    tm_checked = await check_trademarks_task(limit=trademark_limit)

                    # Phase 5: Niche Scoring
                    top_niches = await score_niches_task()

                    # Phase 6: Report
                    report = await generate_report_task()

                    total_products = (filter_stats.get('products_found', 0) +
                                      kw_stats.get('products_found', 0))

                    logger.info(f"\n{'=' * 60}")
                    logger.info(f"Cycle {cycle} Complete")
                    logger.info(f"  Keywords: {kw_count}")
                    logger.info(f"  Filters: {filter_count}")
                    logger.info(f"  Products (filters): {filter_stats.get('products_found', 0)}")
                    logger.info(f"  Products (keywords): {kw_stats.get('products_found', 0)}")
                    logger.info(f"  Enriched: {enriched}")
                    logger.info(f"  TM checked: {tm_checked}")
                    logger.info(f"  Niches: {len(top_niches)}")
                    logger.info(f"{'=' * 60}")

                    if run_forever:
                        logger.info(f"Waiting {config.run_interval}s before next cycle...")
                        await interruptible_sleep(config.run_interval)

                except Exception as e:
                    logger.error(f"Cycle {cycle} failed: {e}")
                    health_check.record_error()
                    await interruptible_sleep(300)

    except Exception as e:
        logger.error(f"Fatal error: {e}")
        raise

    finally:
        await db.disconnect()
        logger.info("System A shutdown")


if __name__ == "__main__":
    asyncio.run(master_orchestrator_flow(cycles=1))
