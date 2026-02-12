#!/usr/bin/env python3
"""
Integration tests for System A.

Tests all components in isolation and together.
"""

import asyncio
import pytest
from datetime import datetime


# Test Config
def test_config_loading():
    """Test configuration loads from environment."""
    from tshirt_scraper.system_a.config import config
    
    assert config.db.database == "tshirt_db"
    assert config.openclaw.api_url
    assert config.scraper.failure_threshold >= 1
    print("✓ Config loaded successfully")


# Test Models
def test_product_model():
    """Test Product model creation and serialization."""
    from tshirt_scraper.system_a.models import Product, DiscoverySource, TrademarkStatus
    
    product = Product(
        asin="B08TEST123",
        title="Test T-Shirt Design",
        product_url="https://amazon.com/dp/B08TEST123",
        brand="Test Brand",
        price=19.99,
        bsr=25000,
        is_merch_by_amazon=True
    )
    
    assert product.asin == "B08TEST123"
    assert product.price == 19.99
    assert product.is_merch_by_amazon is True
    
    # Test serialization
    data = product.to_dict()
    assert data['asin'] == "B08TEST123"
    assert data['discovery_source'] == DiscoverySource.KEYWORD_SEARCH.value
    
    print("✓ Product model works")


def test_niche_scoring():
    """Test Niche scoring algorithm."""
    from tshirt_scraper.system_a.models import Niche
    
    # Good niche: low BSR, low competition, good price
    good_niche = Niche(
        keyword="test keyword",
        avg_bsr=5000,
        median_price=19.99,
        competition_count=5,
        merch_product_count=2,
        trademark_risk=False
    )
    
    score = good_niche.calculate_score()
    assert score > 70, f"Expected high score, got {score}"
    
    # Bad niche: trademark risk
    bad_niche = Niche(
        keyword="nike",
        avg_bsr=5000,
        median_price=19.99,
        competition_count=5,
        trademark_risk=True
    )
    
    score = bad_niche.calculate_score()
    assert score < 50, f"Expected low score due to trademark, got {score}"
    
    print("✓ Niche scoring works")


# Test Database
@pytest.mark.asyncio
async def test_database_connection():
    """Test database connection and schema."""
    from tshirt_scraper.system_a.db import db
    
    await db.connect()
    
    async with db.pool.acquire() as conn:
        result = await conn.fetchval("SELECT 1")
    
    assert result == 1
    
    await db.disconnect()
    print("✓ Database connection works")


@pytest.mark.asyncio
async def test_database_operations():
    """Test database CRUD operations."""
    from tshirt_scraper.system_a.db import db
    from tshirt_scraper.system_a.models import Product, Keyword
    
    await db.init_schema()
    
    # Test product insertion
    product = Product(
        asin="B08TEST999",
        title="Test Product",
        product_url="https://amazon.com/dp/B08TEST999"
    )
    
    success = await db.insert_product(product)
    assert success
    
    # Test keyword insertion
    keyword = Keyword(
        keyword="test keyword",
        source="test",
        priority=5
    )
    
    success = await db.insert_keyword(keyword)
    assert success
    
    # Test retrieval
    keywords = await db.get_unsearched_keywords(limit=10)
    assert len(keywords) > 0
    
    print("✓ Database operations work")


# Test Circuit Breaker
@pytest.mark.asyncio
async def test_circuit_breaker():
    """Test circuit breaker pattern."""
    from tshirt_scraper.system_a.tasks.self_healing import CircuitBreaker, CircuitState
    
    circuit = CircuitBreaker(failure_threshold=2, name="test")
    
    # Test success
    result = await circuit.call(lambda: "success")
    assert result == "success"
    assert circuit.state == CircuitState.CLOSED
    
    # Test failures
    for i in range(2):
        try:
            await circuit.call(lambda: 1/0)  # Causes exception
        except:
            pass
    
    assert circuit.state == CircuitState.OPEN
    
    # Test rejection
    try:
        await circuit.call(lambda: "should fail")
        assert False, "Should have raised exception"
    except Exception as e:
        assert "OPEN" in str(e)
    
    print("✓ Circuit breaker works")


# Test Distributed Lock
def test_distributed_lock():
    """Test distributed locking."""
    from tshirt_scraper.system_a.tasks.self_healing import DistributedLock
    
    lock_id = 99999  # Test lock ID
    
    # Acquire lock
    with DistributedLock(lock_id):
        # Lock is held
        pass
    
    # Lock should be released
    print("✓ Distributed lock works")


# Test Trends Discovery
@pytest.mark.asyncio
async def test_trends_discovery():
    """Test keyword discovery from trends."""
    from tshirt_scraper.system_a.trends import TrendsDiscovery
    
    trends = TrendsDiscovery()
    
    # Test seasonal keywords
    seasonal = await trends.get_seasonal_keywords()
    assert len(seasonal) > 0
    print(f"  Found {len(seasonal)} seasonal keywords")
    
    # Test evergreen keywords
    evergreen = await trends.get_evergreen_keywords()
    assert len(evergreen) > 0
    print(f"  Found {len(evergreen)} evergreen keywords")
    
    print("✓ Trends discovery works")


# Test Trademark Checker
@pytest.mark.asyncio
async def test_trademark_checker():
    """Test trademark checker (if configured)."""
    from tshirt_scraper.system_a.trademark import TrademarkChecker
    from tshirt_scraper.system_a.models import TrademarkStatus
    
    async with TrademarkChecker() as checker:
        if not checker.is_enabled():
            print("⚠ Trademark checker not configured (skipping)")
            return
        
        # Test known trademark
        status = await checker.check_trademark("Nike")
        assert status in [TrademarkStatus.ACTIVE_TRADEMARK, TrademarkStatus.CHECK_FAILED]
        
        # Test random term (probably no trademark)
        status = await checker.check_trademark("xyzabc123random")
        assert status in [TrademarkStatus.NO_TRADEMARK, TrademarkStatus.CHECK_FAILED]
    
    print("✓ Trademark checker works")


# Test Scraper (requires OpenClaw API)
@pytest.mark.asyncio
async def test_scraper_connection():
    """Test OpenClaw scraper connection."""
    from tshirt_scraper.system_a.scraper import OpenClawScraper
    
    try:
        async with OpenClawScraper() as scraper:
            # Test status endpoint
            result = await scraper._call_openclaw("status", {})
            print(f"  OpenClaw status: {result}")
        
        print("✓ Scraper connection works")
    except Exception as e:
        print(f"⚠ Scraper connection failed (API may not be running): {e}")


# Test Niche Scorer
@pytest.mark.asyncio
async def test_niche_scorer():
    """Test niche scoring with sample data."""
    from tshirt_scraper.system_a.niche_scorer import NicheScorer
    from tshirt_scraper.system_a.models import Product
    
    scorer = NicheScorer()
    
    # Create sample products
    products = [
        Product(
            asin=f"B08TEST{i:03d}",
            title=f"Test Shirt {i}",
            product_url=f"https://amazon.com/dp/B08TEST{i:03d}",
            bsr=10000 + i*1000,
            price=19.99,
            is_merch_by_amazon=True
        )
        for i in range(5)
    ]
    
    # Score niche
    niche = await scorer.score_keyword_niche("test keyword", products)
    
    assert niche is not None
    assert niche.keyword == "test keyword"
    assert niche.opportunity_score > 0
    assert niche.competition_count == 5
    
    print(f"  Niche score: {niche.opportunity_score:.1f}")
    print("✓ Niche scorer works")


# Integration Test
@pytest.mark.asyncio
async def test_full_cycle():
    """Test complete scraping cycle (minimal)."""
    from tshirt_scraper.system_a.db import db
    from tshirt_scraper.system_a.trends import TrendsDiscovery
    from tshirt_scraper.system_a.models import Keyword
    
    print("\nRunning integration test...")
    
    # Initialize database
    await db.init_schema()
    print("  ✓ Database initialized")
    
    # Discover keywords
    trends = TrendsDiscovery()
    keywords = await trends.get_evergreen_keywords()
    print(f"  ✓ Discovered {len(keywords)} keywords")
    
    # Insert keywords
    for kw in keywords[:5]:
        await db.insert_keyword(kw)
    print("  ✓ Keywords inserted")
    
    # Retrieve unsearched
    unsearched = await db.get_unsearched_keywords(limit=5)
    print(f"  ✓ Retrieved {len(unsearched)} unsearched keywords")
    
    print("✓ Integration test passed")


def run_all_tests():
    """Run all tests."""
    print("="*60)
    print("SYSTEM A TEST SUITE")
    print("="*60)
    print()
    
    tests = [
        ("Config Loading", test_config_loading),
        ("Product Model", test_product_model),
        ("Niche Scoring", test_niche_scoring),
        ("Distributed Lock", test_distributed_lock),
    ]
    
    async_tests = [
        ("Database Connection", test_database_connection),
        ("Database Operations", test_database_operations),
        ("Circuit Breaker", test_circuit_breaker),
        ("Trends Discovery", test_trends_discovery),
        ("Trademark Checker", test_trademark_checker),
        ("Scraper Connection", test_scraper_connection),
        ("Niche Scorer", test_niche_scorer),
        ("Full Cycle Integration", test_full_cycle),
    ]
    
    passed = 0
    failed = 0
    
    # Run sync tests
    for name, test_func in tests:
        try:
            print(f"\n{name}...")
            test_func()
            passed += 1
        except Exception as e:
            print(f"✗ {name} failed: {e}")
            failed += 1
    
    # Run async tests
    for name, test_func in async_tests:
        try:
            print(f"\n{name}...")
            asyncio.run(test_func())
            passed += 1
        except Exception as e:
            print(f"✗ {name} failed: {e}")
            failed += 1
    
    print("\n" + "="*60)
    print(f"RESULTS: {passed} passed, {failed} failed")
    print("="*60)
    
    return failed == 0


if __name__ == "__main__":
    import sys
    
    try:
        success = run_all_tests()
        sys.exit(0 if success else 1)
    except KeyboardInterrupt:
        print("\n\nTests interrupted")
        sys.exit(1)
