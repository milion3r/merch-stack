"""
Example 2: Web Scraping Pipeline with Rate Limiting
Demonstrates: retry with backoff, rate limiting, BeautifulSoup, error recovery
"""

import time
import requests
from bs4 import BeautifulSoup
from datetime import datetime, timedelta
from prefect import flow, task
from prefect.tasks import exponential_backoff, task_input_hash
from prefect.logging import get_run_logger
from prefect.schedules import Cron
from typing import List, Dict, Optional
import pandas as pd


@task(
    retries=5,
    retry_delay_seconds=exponential_backoff(backoff_factor=3),
    cache_key_fn=task_input_hash,
    cache_expiration=timedelta(hours=6)
)
def scrape_page(url: str, page_num: int) -> Optional[List[Dict]]:
    """
    Scrape single page with caching and exponential backoff.
    
    Args:
        url: Base URL to scrape
        page_num: Page number
    
    Returns:
        List of scraped items or None
    """
    logger = get_run_logger()
    
    try:
        full_url = f"{url}?page={page_num}"
        logger.info(f"Scraping page {page_num}: {full_url}")
        
        headers = {
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36'
        }
        
        response = requests.get(full_url, headers=headers, timeout=30)
        response.raise_for_status()
        
        soup = BeautifulSoup(response.content, 'html.parser')
        
        # Generic scraping logic (adjust selectors for target site)
        items = []
        for item in soup.find_all('div', class_='item'):
            try:
                items.append({
                    'title': item.find('h2').text.strip() if item.find('h2') else 'N/A',
                    'price': item.find('span', class_='price').text.strip() if item.find('span', class_='price') else 'N/A',
                    'url': item.find('a')['href'] if item.find('a') else 'N/A',
                    'scraped_at': datetime.now().isoformat(),
                    'page': page_num
                })
            except Exception as e:
                logger.warning(f"Failed to parse item: {e}")
                continue
        
        logger.info(f"Scraped {len(items)} items from page {page_num}")
        return items
        
    except Exception as e:
        logger.error(f"Failed to scrape page {page_num}: {e}")
        return None


@task
def rate_limit_delay(delay_seconds: int = 2):
    """
    Introduce delay for rate limiting.
    
    Args:
        delay_seconds: Seconds to wait
    """
    logger = get_run_logger()
    logger.debug(f"Rate limiting: waiting {delay_seconds}s")
    time.sleep(delay_seconds)


@task
def filter_duplicates(all_items: List[List[Dict]]) -> List[Dict]:
    """
    Remove duplicate items based on URL.
    
    Args:
        all_items: Nested list of scraped items
    
    Returns:
        Deduplicated flat list
    """
    logger = get_run_logger()
    
    # Flatten list
    flat_items = [item for sublist in all_items if sublist for item in sublist]
    
    initial_count = len(flat_items)
    
    # Deduplicate by URL
    seen_urls = set()
    unique_items = []
    for item in flat_items:
        url = item.get('url')
        if url and url not in seen_urls:
            seen_urls.add(url)
            unique_items.append(item)
    
    removed = initial_count - len(unique_items)
    logger.info(f"Removed {removed} duplicates, {len(unique_items)} unique items remain")
    
    return unique_items


@task
def enrich_items(items: List[Dict]) -> pd.DataFrame:
    """
    Enrich scraped data with additional fields.
    
    Args:
        items: List of scraped items
    
    Returns:
        Enriched DataFrame
    """
    logger = get_run_logger()
    
    df = pd.DataFrame(items)
    
    # Enrichment logic
    df['price_numeric'] = df['price'].str.extract(r'(\d+\.?\d*)').astype(float)
    df['has_discount'] = df['price'].str.contains('sale|discount', case=False, na=False)
    df['scrape_date'] = pd.to_datetime(df['scraped_at']).dt.date
    
    logger.info(f"Enriched {len(df)} items with additional fields")
    
    return df


@task
def save_to_csv(df: pd.DataFrame, filename_prefix: str = "scraped_data"):
    """
    Save DataFrame to timestamped CSV.
    
    Args:
        df: DataFrame to save
        filename_prefix: Prefix for filename
    """
    import os
    
    logger = get_run_logger()
    os.makedirs("./data/scraping", exist_ok=True)
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    filepath = f"./data/scraping/{filename_prefix}_{timestamp}.csv"
    
    df.to_csv(filepath, index=False)
    logger.info(f"Saved {len(df)} items to {filepath}")


@task
def generate_summary_report(df: pd.DataFrame) -> Dict:
    """
    Generate summary statistics.
    
    Args:
        df: Scraped data DataFrame
    
    Returns:
        Summary dictionary
    """
    logger = get_run_logger()
    
    summary = {
        "total_items": len(df),
        "pages_scraped": df['page'].nunique(),
        "avg_price": df['price_numeric'].mean(),
        "median_price": df['price_numeric'].median(),
        "items_on_sale": df['has_discount'].sum(),
        "scrape_timestamp": datetime.now().isoformat()
    }
    
    logger.info(f"Generated summary: {summary['total_items']} items, avg price ${summary['avg_price']:.2f}")
    
    return summary


@flow(name="web-scraping-pipeline", log_prints=True)
def web_scraping_pipeline(
    base_url: str = "https://example.com/products",
    num_pages: int = 5,
    rate_limit_seconds: int = 2
):
    """
    Scrape multiple pages with rate limiting and error handling.
    
    Args:
        base_url: Base URL to scrape
        num_pages: Number of pages to scrape
        rate_limit_seconds: Delay between requests
    """
    print(f"Starting scraping pipeline: {num_pages} pages from {base_url}")
    
    all_items = []
    
    # Scrape pages sequentially with rate limiting
    for page in range(1, num_pages + 1):
        items = scrape_page(base_url, page)
        all_items.append(items)
        
        # Rate limiting (except for last page)
        if page < num_pages:
            rate_limit_delay(rate_limit_seconds)
    
    # Filter duplicates
    unique_items = filter_duplicates(all_items)
    
    if not unique_items:
        print("No items scraped!")
        return {"error": "No items scraped"}
    
    # Enrich data
    enriched_df = enrich_items(unique_items)
    
    # Save results
    save_to_csv(enriched_df)
    
    # Generate summary
    summary = generate_summary_report(enriched_df)
    
    print(f"Scraping complete: {summary['total_items']} unique items from {summary['pages_scraped']} pages")
    
    return summary


if __name__ == "__main__":
    # Local testing
    # web_scraping_pipeline(num_pages=2)
    
    # Deploy with daily schedule
    web_scraping_pipeline.serve(
        name="daily-web-scraper",
        schedules=[
            Cron("0 1 * * *", timezone="UTC")  # 1:00 AM UTC daily
        ],
        parameters={
            "num_pages": 10,
            "rate_limit_seconds": 3
        }
    )
