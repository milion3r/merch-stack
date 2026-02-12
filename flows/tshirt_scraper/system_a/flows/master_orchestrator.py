"""
Master Orchestrator Flow for System A.

24/7 self-healing Amazon Merch scraping system.

Phases:
1. Keyword Discovery (AI + Google Trends)
2. Filter Discovery & Systematic Scraping
3. Product Enrichment (BSR, date, seller, merch detection)
4. Trademark Check
5. Niche Scoring
6. Quality Gate & Report
"""

import asyncio
import uuid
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


# Lock ID for distributed coordination (hash of "tshirt-scraper-system-a")
SCRAPER_LOCK_ID = 12345678


@task(name="Initialize Database", retries=3, retry_delay_seconds=10)
async def init_database_task():
    """Initialize database schema."""
    logger = get_run_logger()
    logger.info("Initializing database schema...")
    
    await db.init_schema()
    logger.info("✓ Database initialized")


@task(name="Discover Keywords", retries=2, retry_delay_seconds=30)
async def discover_keywords_task() -> int:
    """
    Phase 1: Keyword Discovery.
    
    Uses:
    - Google Trends via trendspyg
    - Seasonal keywords
    - Evergreen keywords
    
    Returns number of new keywords discovered.
    """
    logger = get_run_logger()
    logger.info("Phase 1: Keyword Discovery")
    
    trends = TrendsDiscovery()
    
    # Discover all keywords
    keywords = await trends.discover_all()
    logger.info(f"Discovered {len(keywords)} keywords")
    
    # Insert into database
    inserted = 0
    for keyword in keywords:
        success = await db.insert_keyword(keyword)
        if success:
            inserted += 1
    
    logger.info(f"✓ Inserted {inserted} new keywords")
    return inserted


@task(name="Discover Filters", retries=2, retry_delay_seconds=30)
async def discover_filters_task(sample_keyword: str = "t-shirt") -> int:
    """
    Phase 2a: Filter Discovery.
    
    Discovers Amazon sidebar filters (Theme, Pattern, Occasion, etc.)
    Returns number of filters found.
    """
    logger = get_run_logger()
    logger.info("Phase 2a: Filter Discovery")
    
    # Build search URL
    search_url = config.scraper.search_base.format(keyword=sample_keyword)
    
    async with OpenClawScraper() as scraper:
        try:
            filters = await retry_with_backoff(
                lambda: scraper.discover_filters(search_url),
                max_attempts=3
            )
            
            logger.info(f"Discovered {len(filters)} filters")
            
            # Store in database
            await db.connect()
            for filter_obj in filters:
                async with db.pool.acquire() as conn:
                    await conn.execute("""
                        INSERT INTO filters (category, value, url_fragment)
                        VALUES ($1, $2, $3)
                        ON CONFLICT (category, value) DO NOTHING
                    """, filter_obj.category, filter_obj.value, filter_obj.url_fragment)
            
            health_check.record_success()
            logger.info(f"✓ Stored {len(filters)} filters")
            return len(filters)
        
        except Exception as e:
            logger.error(f"Filter discovery failed: {e}")
            health_check.record_error()
            if "CAPTCHA" in str(e):
                scraper_circuit.force_open()
            raise


@task(name="Scrape Keyword", retries=2, retry_delay_seconds=60)
async def scrape_keyword_task(keyword: Keyword) -> int:
    """
    Phase 2b: Scrape products for a keyword.
    
    Returns number of products found.
    """
    logger = get_run_logger()
    logger.info(f"Scraping keyword: '{keyword.keyword}'")
    
    async with OpenClawScraper() as scraper:
        try:
            products = await scraper_circuit.call(
                scraper.search_newest_arrivals,
                keyword.keyword,
                max_products=50
            )
            
            logger.info(f"Found {len(products)} products for '{keyword.keyword}'")
            
            # Store products
            for product in products:
                await db.insert_product(product)
            
            # Mark keyword as searched
            await db.mark_keyword_searched(keyword.keyword, len(products))
            
            health_check.record_success()
            return len(products)
        
        except Exception as e:
            logger.error(f"Scraping failed for '{keyword.keyword}': {e}")
            health_check.record_error()
            if "CAPTCHA" in str(e):
                scraper_circuit.force_open()
            raise


@task(name="Scrape Keywords Batch")
async def scrape_keywords_batch_task(batch_size: int = 10) -> Dict[str, int]:
    """
    Scrape multiple keywords in batch.
    
    Returns stats about scraping.
    """
    logger = get_run_logger()
    logger.info(f"Phase 2b: Systematic Keyword Scraping (batch={batch_size})")
    
    # Get unsearched keywords
    keywords = await db.get_unsearched_keywords(limit=batch_size)
    logger.info(f"Processing {len(keywords)} keywords")
    
    if not keywords:
        logger.info("No keywords to scrape")
        return {"keywords_processed": 0, "products_found": 0}
    
    total_products = 0
    
    for keyword in keywords:
        try:
            product_count = await scrape_keyword_task(keyword)
            total_products += product_count
            
            # Delay between keywords
            await interruptible_sleep(5)
        
        except Exception as e:
            logger.error(f"Failed to scrape '{keyword.keyword}': {e}")
            continue
    
    logger.info(f"✓ Scraped {len(keywords)} keywords, found {total_products} products")
    return {
        "keywords_processed": len(keywords),
        "products_found": total_products
    }


@task(name="Enrich Product", retries=2, retry_delay_seconds=30)
async def enrich_product_task(product: Product) -> bool:
    """
    Phase 3: Enrich product with detailed data.
    
    Gets BSR, date first available, seller, brand, merch detection.
    """
    logger = get_run_logger()
    
    async with OpenClawScraper() as scraper:
        try:
            enriched = await scraper_circuit.call(
                scraper.enrich_product,
                product
            )
            
            # Update in database
            await db.insert_product(enriched)
            
            health_check.record_success()
            return True
        
        except Exception as e:
            logger.error(f"Enrichment failed for {product.asin}: {e}")
            health_check.record_error()
            return False


@task(name="Enrich Products Batch")
async def enrich_products_batch_task(batch_size: int = 10) -> int:
    """
    Enrich multiple products in batch.
    
    Returns number of products enriched.
    """
    logger = get_run_logger()
    logger.info(f"Phase 3: Product Enrichment (batch={batch_size})")
    
    # Get products needing enrichment
    products = await db.get_products_needing_enrichment(limit=batch_size)
    logger.info(f"Enriching {len(products)} products")
    
    if not products:
        logger.info("No products to enrich")
        return 0
    
    enriched_count = 0
    
    for product in products:
        try:
            success = await enrich_product_task(product)
            if success:
                enriched_count += 1
            
            # Delay between products
            await interruptible_sleep(3)
        
        except Exception as e:
            logger.error(f"Failed to enrich {product.asin}: {e}")
            continue
    
    logger.info(f"✓ Enriched {enriched_count}/{len(products)} products")
    return enriched_count


@task(name="Check Trademarks", retries=2, retry_delay_seconds=30)
async def check_trademarks_task(limit: int = 50) -> int:
    """
    Phase 4: Trademark Checking.
    
    Checks product titles/brands for active trademarks.
    Returns number of products checked.
    """
    logger = get_run_logger()
    logger.info(f"Phase 4: Trademark Checking (limit={limit})")
    
    # Get products without trademark check
    await db.connect()
    async with db.pool.acquire() as conn:
        rows = await conn.fetch("""
            SELECT * FROM products
            WHERE trademark_status = 'not_checked'
            AND brand IS NOT NULL
            LIMIT $1
        """, limit)
    
    products = [db._row_to_product(dict(row)) for row in rows]
    logger.info(f"Checking {len(products)} products")
    
    if not products:
        logger.info("No products to check")
        return 0
    
    checked = 0
    
    async with TrademarkChecker() as checker:
        if not checker.is_enabled():
            logger.warning("Trademark checking not enabled (missing credentials)")
            return 0
        
        for product in products:
            try:
                # Check brand
                status = await checker.check_brand(product.brand)
                product.trademark_status = status
                
                # Update in database
                await db.insert_product(product)
                checked += 1
                
                # Delay between checks (API rate limit)
                await asyncio.sleep(1)
            
            except Exception as e:
                logger.error(f"Trademark check failed for {product.asin}: {e}")
                continue
    
    logger.info(f"✓ Checked {checked} products")
    return checked


@task(name="Score Niches")
async def score_niches_task() -> List[Niche]:
    """
    Phase 5: Niche Scoring.
    
    Analyzes all keywords and scores them for profitability.
    Returns top niches.
    """
    logger = get_run_logger()
    logger.info("Phase 5: Niche Scoring")
    
    scorer = NicheScorer()
    
    # Score all keywords
    niches = await scorer.score_all_keywords()
    logger.info(f"Scored {len(niches)} niches")
    
    # Store in database
    for niche in niches:
        await db.insert_niche(niche)
    
    # Get top opportunities
    top_niches = niches[:20]
    
    for i, niche in enumerate(top_niches[:10], 1):
        logger.info(
            f"{i}. {niche.keyword}: score={niche.opportunity_score:.1f}, "
            f"BSR={niche.avg_bsr:.0f if niche.avg_bsr else 'N/A'}, "
            f"comp={niche.competition_count}"
        )
    
    logger.info(f"✓ Identified {len(top_niches)} top opportunities")
    return top_niches


@task(name="Generate Report")
async def generate_report_task() -> Dict[str, Any]:
    """
    Phase 6: Quality Gate & Report.
    
    Generates comprehensive report on findings.
    """
    logger = get_run_logger()
    logger.info("Phase 6: Generating Report")
    
    scorer = NicheScorer()
    report = await scorer.generate_report()
    
    # Log summary
    summary = report['summary']
    logger.info(f"Total products: {summary['total_products']}")
    logger.info(f"Merch products: {summary['merch_products']}")
    logger.info(f"Avg BSR: {summary['avg_bsr']:.0f if summary['avg_bsr'] else 'N/A'}")
    logger.info(f"Avg Price: ${summary['avg_price']:.2f if summary['avg_price'] else 'N/A'}")
    
    # Log recommendations
    logger.info("\nRecommendations:")
    for rec in report['recommendations']:
        logger.info(f"  • {rec}")
    
    logger.info("✓ Report generated")
    return report


@flow(name="System A: Master Orchestrator", log_prints=True)
async def master_orchestrator_flow():
    """
    Master 24/7 orchestrator for System A.
    
    Runs continuously with self-healing capabilities:
    - Circuit breaker for CAPTCHA/failures
    - Distributed locking for single-instance operation
    - Interruptible sleep for graceful shutdown
    - Health monitoring
    """
    logger = get_run_logger()
    logger.info("="*60)
    logger.info("System A: Amazon Merch Scraper - Master Orchestrator")
    logger.info("="*60)
    
    session_id = f"session-{uuid.uuid4().hex[:8]}"
    logger.info(f"Session ID: {session_id}")
    
    # Acquire distributed lock
    try:
        with DistributedLock(SCRAPER_LOCK_ID):
            logger.info("✓ Acquired distributed lock")
            
            # Initialize database
            await init_database_task()
            
            # Run continuously if 24x7 enabled
            cycle = 0
            while config.enable_24x7:
                cycle += 1
                logger.info(f"\n{'='*60}")
                logger.info(f"Cycle {cycle} - {datetime.utcnow().isoformat()}")
                logger.info(f"{'='*60}")
                
                # Check health
                health_status = await health_check.get_status()
                logger.info(f"Health: {health_status}")
                
                # Check circuit breaker
                if scraper_circuit.state.value == "open":
                    logger.warning("Circuit breaker is OPEN - waiting for recovery...")
                    await interruptible_sleep(scraper_circuit.recovery_timeout)
                    continue
                
                try:
                    # Phase 1: Keyword Discovery
                    keywords_count = await discover_keywords_task()
                    
                    # Phase 2a: Filter Discovery
                    filters_count = await discover_filters_task()
                    
                    # Phase 2b: Keyword Scraping
                    scrape_stats = await scrape_keywords_batch_task(batch_size=10)
                    
                    # Phase 3: Product Enrichment
                    enriched_count = await enrich_products_batch_task(batch_size=10)
                    
                    # Phase 4: Trademark Checking
                    trademark_count = await check_trademarks_task(limit=50)
                    
                    # Phase 5: Niche Scoring
                    top_niches = await score_niches_task()
                    
                    # Phase 6: Generate Report
                    report = await generate_report_task()
                    
                    logger.info("\n" + "="*60)
                    logger.info(f"Cycle {cycle} Complete")
                    logger.info("="*60)
                    logger.info(f"Keywords discovered: {keywords_count}")
                    logger.info(f"Filters discovered: {filters_count}")
                    logger.info(f"Products scraped: {scrape_stats['products_found']}")
                    logger.info(f"Products enriched: {enriched_count}")
                    logger.info(f"Trademarks checked: {trademark_count}")
                    logger.info(f"Top niches: {len(top_niches)}")
                    
                    # Wait before next cycle
                    logger.info(f"\nWaiting {config.run_interval}s before next cycle...")
                    await interruptible_sleep(config.run_interval)
                
                except Exception as e:
                    logger.error(f"Cycle {cycle} failed: {e}")
                    health_check.record_error()
                    
                    # Wait before retry
                    await interruptible_sleep(300)  # 5 minutes
            
            # Single run mode (24x7 disabled)
            if not config.enable_24x7:
                logger.info("Running single cycle (24x7 disabled)")
                
                await discover_keywords_task()
                await discover_filters_task()
                await scrape_keywords_batch_task(batch_size=20)
                await enrich_products_batch_task(batch_size=20)
                await check_trademarks_task(limit=100)
                await score_niches_task()
                await generate_report_task()
                
                logger.info("✓ Single cycle complete")
    
    except Exception as e:
        logger.error(f"Failed to acquire lock or fatal error: {e}")
        raise
    
    finally:
        # Cleanup
        await db.disconnect()
        logger.info("System shutdown")


if __name__ == "__main__":
    # Run flow locally for testing
    asyncio.run(master_orchestrator_flow())
