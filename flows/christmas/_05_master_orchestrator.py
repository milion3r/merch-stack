"""
Workflow 5: Continuous Master Orchestrator
Orchestrates all 4 workflows in continuous 24/7 mode.
"""

import time
from datetime import datetime
from typing import List, Dict
from prefect import flow
from prefect.logging import get_run_logger

# Import sub-workflows
from flows.christmas._01_keyword_discovery import christmas_keyword_discovery
from flows.christmas._02_search_collect_asins import amazon_search_collect_asins
from flows.christmas._03_product_details import amazon_product_details_scraper
from flows.christmas._04_supabase_sync import supabase_product_sync


def select_next_keyword_batch(all_keywords: List[str], iteration: int, batch_size: int = 50) -> List[str]:
    """
    Select next batch of keywords in round-robin fashion.
    
    Args:
        all_keywords: Full list of keywords
        iteration: Current iteration number
        batch_size: Keywords per batch
    
    Returns:
        Next batch of keywords
    """
    start_idx = ((iteration - 1) * batch_size) % len(all_keywords)
    end_idx = start_idx + batch_size
    
    if end_idx <= len(all_keywords):
        return all_keywords[start_idx:end_idx]
    else:
        # Wrap around
        return all_keywords[start_idx:] + all_keywords[:end_idx - len(all_keywords)]


def calculate_adaptive_delay(stats: Dict) -> int:
    """
    Calculate adaptive delay based on success rate.
    
    Args:
        stats: Sync stats dict
    
    Returns:
        Delay in seconds (30-60)
    """
    success_rate = 1.0 - (stats.get("errors", 0) / max(stats.get("inserted", 1) + stats.get("updated", 1), 1))
    
    if success_rate > 0.95:
        return 30  # Fast (high success)
    elif success_rate > 0.80:
        return 45  # Medium
    else:
        return 60  # Slow (many errors)


@flow(name="christmas-tshirt-master-scraper-continuous", log_prints=True)
def christmas_tshirt_master_scraper_continuous(max_iterations: int = None):
    """
    Continuous scraping workflow - runs 24/7 until manually stopped.
    
    Args:
        max_iterations: Maximum iterations to run (None = infinite)
    """
    logger = get_run_logger()
    
    print("\n" + "=" * 80)
    print("🎄🎁 CHRISTMAS T-SHIRT MASTER SCRAPER - CONTINUOUS MODE 🎁🎄")
    print("=" * 80)
    print(f"Start Time: {datetime.now().strftime('%Y-%m-%d %H:%M:%S')}")
    print(f"Mode: CONTINUOUS 24/7")
    print(f"Max Iterations: {max_iterations or 'INFINITE'}")
    print("=" * 80 + "\n")
    
    iteration = 0
    all_keywords = []
    total_products_scraped = 0
    total_products_inserted = 0
    total_products_updated = 0
    
    while True:
        try:
            iteration += 1
            iteration_start = time.time()
            
            print("\n" + "█" * 80)
            print(f"🔄 ITERATION {iteration} - {datetime.now().strftime('%H:%M:%S')}")
            print("█" * 80)
            
            # === PHASE 1: Keyword Discovery (every 10 iterations) ===
            if iteration % 10 == 1:
                print(f"\n🔍 PHASE 1: Refreshing keyword pool...")
                try:
                    all_keywords = christmas_keyword_discovery()
                    logger.info(f"✅ Keyword pool refreshed: {len(all_keywords)} keywords")
                except Exception as e:
                    logger.error(f"❌ Keyword discovery failed: {e}")
                    if not all_keywords:
                        print("⚠️  No keywords available, waiting 60s before retry...")
                        time.sleep(60)
                        continue
            
            if not all_keywords:
                logger.error("❌ No keywords available! Skipping iteration...")
                time.sleep(60)
                continue
            
            # === PHASE 2: Select Keyword Batch ===
            print(f"\n📋 PHASE 2: Selecting keyword batch...")
            keyword_batch = select_next_keyword_batch(all_keywords, iteration, batch_size=50)
            logger.info(f"✅ Selected {len(keyword_batch)} keywords (batch {iteration})")
            
            # === PHASE 3: Search & Collect ASINs ===
            print(f"\n🔍 PHASE 3: Searching Amazon for ASINs...")
            try:
                asins = amazon_search_collect_asins(keyword_batch, max_products_per_keyword=15)
                logger.info(f"✅ Collected {len(asins)} ASINs")
            except Exception as e:
                logger.error(f"❌ ASIN collection failed: {e}")
                time.sleep(60)
                continue
            
            if not asins:
                logger.warning("⚠️  No ASINs found, skipping to next iteration...")
                time.sleep(30)
                continue
            
            # === PHASE 4: Product Details ===
            print(f"\n📦 PHASE 4: Scraping product details...")
            try:
                products = amazon_product_details_scraper(asins, batch_size=50)
                logger.info(f"✅ Scraped {len(products)} products")
            except Exception as e:
                logger.error(f"❌ Product scraping failed: {e}")
                time.sleep(60)
                continue
            
            if not products:
                logger.warning("⚠️  No products scraped, skipping to next iteration...")
                time.sleep(30)
                continue
            
            # === PHASE 5: Supabase Sync ===
            print(f"\n💾 PHASE 5: Syncing to Supabase...")
            try:
                sync_stats = supabase_product_sync(products)
                logger.info(f"✅ Synced: {sync_stats['inserted']} inserted, {sync_stats['updated']} updated")
                
                # Update totals
                total_products_scraped += len(products)
                total_products_inserted += sync_stats['inserted']
                total_products_updated += sync_stats['updated']
            except Exception as e:
                logger.error(f"❌ Supabase sync failed: {e}")
                sync_stats = {"inserted": 0, "updated": 0, "errors": 1}
            
            # === Iteration Summary ===
            iteration_duration = time.time() - iteration_start
            
            print(f"\n" + "=" * 80)
            print(f"✅ ITERATION {iteration} COMPLETE")
            print(f"   Duration: {iteration_duration/60:.1f} minutes")
            print(f"   Keywords: {len(keyword_batch)}")
            print(f"   ASINs: {len(asins)}")
            print(f"   Products Scraped: {len(products)}")
            print(f"   DB Inserted: {sync_stats['inserted']}")
            print(f"   DB Updated: {sync_stats['updated']}")
            print(f"   Errors: {sync_stats.get('errors', 0)}")
            print(f"\n📊 CUMULATIVE TOTALS:")
            print(f"   Total Iterations: {iteration}")
            print(f"   Total Products Scraped: {total_products_scraped}")
            print(f"   Total Inserted: {total_products_inserted}")
            print(f"   Total Updated: {total_products_updated}")
            print("=" * 80)
            
            # === Check if max iterations reached ===
            if max_iterations and iteration >= max_iterations:
                print(f"\n🎉 Reached max iterations ({max_iterations}), stopping...")
                break
            
            # === PHASE 6: Adaptive Delay ===
            delay = calculate_adaptive_delay(sync_stats)
            print(f"\n⏸️  Sleeping {delay}s before next iteration...")
            time.sleep(delay)
            
        except KeyboardInterrupt:
            print("\n\n⚠️  Received KeyboardInterrupt, stopping gracefully...")
            break
        except Exception as e:
            logger.error(f"❌ Iteration {iteration} failed with unexpected error: {e}")
            print(f"⚠️  Continuing after 60s cooldown...")
            time.sleep(60)
            continue
    
    # === Final Summary ===
    print("\n" + "=" * 80)
    print("🎄 CONTINUOUS SCRAPER STOPPED")
    print("=" * 80)
    print(f"Total Runtime: {datetime.now()}")
    print(f"Total Iterations: {iteration}")
    print(f"Total Products Scraped: {total_products_scraped}")
    print(f"Total Products Inserted: {total_products_inserted}")
    print(f"Total Products Updated: {total_products_updated}")
    print("=" * 80 + "\n")


@flow(name="christmas-tshirt-scraper-single-run", log_prints=True)
def christmas_tshirt_master_scraper_single():
    """
    Single-run version for testing (1 iteration only).
    """
    print("\n" + "=" * 80)
    print("🎄 CHRISTMAS T-SHIRT SCRAPER - SINGLE RUN TEST")
    print("=" * 80 + "\n")
    
    # Phase 1: Keywords
    print("🔍 Phase 1: Discovering keywords...")
    keywords = christmas_keyword_discovery()
    print(f"✅ Found {len(keywords)} keywords\n")
    
    # Phase 2: Select batch
    keyword_batch = keywords[:50] if len(keywords) >= 50 else keywords
    print(f"📋 Phase 2: Selected {len(keyword_batch)} keywords\n")
    
    # Phase 3: ASINs
    print("🔍 Phase 3: Collecting ASINs...")
    asins = amazon_search_collect_asins(keyword_batch, max_products_per_keyword=15)
    print(f"✅ Collected {len(asins)} ASINs\n")
    
    # Phase 4: Products
    print("📦 Phase 4: Scraping products...")
    products = amazon_product_details_scraper(asins, batch_size=50)
    print(f"✅ Scraped {len(products)} products\n")
    
    # Phase 5: Sync
    print("💾 Phase 5: Syncing to Supabase...")
    stats = supabase_product_sync(products)
    print(f"✅ Synced: {stats['inserted']} inserted, {stats['updated']} updated\n")
    
    print("=" * 80)
    print("🎉 SINGLE RUN COMPLETE!")
    print("=" * 80)
    
    return {
        "keywords_found": len(keywords),
        "asins_collected": len(asins),
        "products_scraped": len(products),
        "products_inserted": stats['inserted'],
        "products_updated": stats['updated']
    }


if __name__ == "__main__":
    # Test with single run (1 iteration)
    print("🧪 TESTING: Single iteration mode...")
    result = christmas_tshirt_master_scraper_single()
    print(f"\n✅ TEST COMPLETE: {result}")
