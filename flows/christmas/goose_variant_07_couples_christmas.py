"""
Goose Variant 07: Couples Christmas
Discovers 500-1000 unique t-shirt keywords from 50 Christmas seed terms.
"""

import os
import time
from typing import List, Set
from datetime import timedelta
from prefect import flow, task
from prefect.tasks import task_input_hash
from prefect.logging import get_run_logger
from apify_client import ApifyClient

# 50 Christmas seed terms (max 2-word combinations)
CHRISTMAS_TERMS = [
    # Single words (14)
    "couples", "t-shirt", "holiday", "festive", "santa", "elf", "reindeer",
    "snowman", "grinch", "noel", "jolly", "merry", "winter", "sleigh",
    
    # 2-word combinations (36)
    "christmas tree", "santa claus", "jingle bells", "candy cane", 
    "ugly sweater", "secret santa", "christmas eve", "christmas day",
    "christmas party", "christmas gift", "christmas lights", "christmas carol",
    "santa hat", "elf costume", "reindeer antlers", "snowman nose",
    "christmas stocking", "christmas wreath", "christmas ornament", "gingerbread man",
    "christmas miracle", "christmas spirit", "christmas cheer", "christmas magic",
    "christmas cookie", "christmas tradition", "christmas family", "christmas joy",
    "christmas wishes", "christmas blessing", "christmas season", "christmas time",
    "christmas love", "christmas peace", "christmas hope", "christmas faith",
    "christmas star", "christmas angel", "christmas bell", "christmas bow"
]

PRODUCT_TYPES = ["t-shirt", "tee", "tshirt"]


@task(name="generate-seed-queries")
def generate_seed_queries() -> List[str]:
    """
    Generate 150 seed queries (50 terms × 3 product types).
    
    Returns:
        List of 150 seed queries like "christmas t-shirt", "santa tee", etc.
    """
    logger = get_run_logger()
    seeds = []
    
    for term in CHRISTMAS_TERMS:
        for product_type in PRODUCT_TYPES:
            seeds.append(f"{term} {product_type}")
    
    logger.info(f"Generated {len(seeds)} seed queries from {len(CHRISTMAS_TERMS)} terms × {len(PRODUCT_TYPES)} types")
    return seeds


@task(
    name="call-autocomplete-api",
    retries=5,
    retry_delay_seconds=[3, 9, 27, 81, 243],
    cache_key_fn=task_input_hash,
    cache_expiration=timedelta(hours=6)
)
def call_autocomplete_api(seed: str) -> List[str]:
    """
    Call Apify autocomplete API for a single seed keyword.
    
    Args:
        seed: Seed query like "christmas t-shirt"
    
    Returns:
        List of autocomplete suggestions
    """
    logger = get_run_logger()
    
    try:
        apify_token = os.getenv("APIFY_TOKEN")
        if not apify_token:
            logger.error("APIFY_TOKEN not set in environment!")
            return []
        
        client = ApifyClient(apify_token)
        
        logger.info(f"Calling autocomplete API for: {seed}")
        
        run = client.actor("pintostudio/amazon-search-autocomplete-scraper").call(
            run_input={
                "query": seed,
                "countryIso": "us"
            }
        )
        
        dataset = client.dataset(run["defaultDatasetId"])
        items = list(dataset.iterate_items())
        
        suggestions = []
        for item in items:
            if isinstance(item, dict) and "suggestion" in item:
                suggestions.append(item["suggestion"])
            elif isinstance(item, str):
                suggestions.append(item)
        
        logger.info(f"Got {len(suggestions)} suggestions for '{seed}'")
        return suggestions
        
    except Exception as e:
        logger.error(f"Failed to get autocomplete for '{seed}': {e}")
        return []


@task(name="call-autocomplete-batch")
def call_autocomplete_api_batch(seeds: List[str], rate_limit_seconds: int = 2) -> List[str]:
    """
    Call autocomplete API for all seeds with rate limiting.
    
    Args:
        seeds: List of seed queries
        rate_limit_seconds: Delay between API calls
    
    Returns:
        Flattened list of all suggestions
    """
    logger = get_run_logger()
    all_suggestions = []
    
    for i, seed in enumerate(seeds):
        suggestions = call_autocomplete_api(seed)
        all_suggestions.extend(suggestions)
        
        # Rate limiting (except for last call)
        if i < len(seeds) - 1:
            time.sleep(rate_limit_seconds)
    
    logger.info(f"Batch complete: {len(seeds)} seeds → {len(all_suggestions)} total suggestions")
    return all_suggestions


@task(name="deduplicate-and-filter")
def deduplicate_and_filter(suggestions: List[str]) -> List[str]:
    """
    Remove duplicates and filter to t-shirt related keywords only.
    
    Args:
        suggestions: Raw autocomplete suggestions
    
    Returns:
        Unique, filtered keywords
    """
    logger = get_run_logger()
    
    initial_count = len(suggestions)
    
    # Deduplicate
    unique: Set[str] = set()
    for suggestion in suggestions:
        cleaned = suggestion.lower().strip()
        unique.add(cleaned)
    
    # Filter to t-shirt related only
    filtered = []
    for keyword in unique:
        if any(ptype in keyword for ptype in ["t-shirt", "tee", "tshirt", "shirt"]):
            filtered.append(keyword)
    
    logger.info(f"Deduplication: {initial_count} → {len(unique)} unique")
    logger.info(f"Filtering: {len(unique)} → {len(filtered)} t-shirt related")
    
    return sorted(filtered)


@task(name="save-keywords-cache")
def save_keywords_cache(keywords: List[str], cache_file: str = "/tmp/christmas_keywords_cache.txt") -> None:
    """
    Save keywords to cache file.
    
    Args:
        keywords: List of keywords
        cache_file: Path to cache file
    """
    logger = get_run_logger()
    
    try:
        with open(cache_file, 'w') as f:
            f.write('\n'.join(keywords))
        logger.info(f"Saved {len(keywords)} keywords to {cache_file}")
    except Exception as e:
        logger.error(f"Failed to save cache: {e}")


@flow(name="christmas-keyword-discovery", log_prints=True)
def christmas_keyword_discovery() -> List[str]:
    """
    Main keyword discovery flow.
    
    Returns:
        List of 500-1000 unique t-shirt related keywords
    """
    print("=" * 80)
    print("🎄 CHRISTMAS KEYWORD DISCOVERY")
    print("=" * 80)
    
    # Step 1: Generate seed queries
    print(f"\n📝 Generating seed queries from {len(CHRISTMAS_TERMS)} terms × {len(PRODUCT_TYPES)} types...")
    seeds = generate_seed_queries()
    print(f"✅ Generated {len(seeds)} seed queries")
    
    # Step 2: Call autocomplete API
    print(f"\n🔍 Calling Apify Autocomplete API ({len(seeds)} seeds)...")
    print(f"⏱️  Estimated time: {len(seeds) * 2 / 60:.1f} minutes (with 2s rate limiting)")
    suggestions = call_autocomplete_api_batch(seeds, rate_limit_seconds=2)
    print(f"✅ Received {len(suggestions)} total suggestions")
    
    # Step 3: Deduplicate and filter
    print(f"\n🧹 Deduplicating and filtering to t-shirt keywords...")
    keywords = deduplicate_and_filter(suggestions)
    print(f"✅ Final result: {len(keywords)} unique keywords")
    
    # Step 4: Save to cache
    print(f"\n💾 Saving to cache...")
    save_keywords_cache(keywords)
    
    # Step 5: Show sample
    print(f"\n📊 Sample keywords (first 20):")
    for i, kw in enumerate(keywords[:20], 1):
        print(f"  {i:2d}. {kw}")
    
    print(f"\n" + "=" * 80)
    print(f"🎉 KEYWORD DISCOVERY COMPLETE: {len(keywords)} keywords discovered!")
    print("=" * 80)
    
    return keywords


if __name__ == "__main__":
    # Test locally
    result = christmas_keyword_discovery()
    print(f"\n✅ SUCCESS: {len(result)} keywords discovered")
