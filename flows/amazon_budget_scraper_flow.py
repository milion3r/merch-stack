import asyncio
import random
import csv
import urllib.parse
import time
from typing import List, Dict, Any
import re

from prefect import flow, task, get_run_logger
from prefect.blocks.system import Secret
from prefect.artifacts import create_markdown_artifact
import requests
from bs4 import BeautifulSoup
from supabase import create_client, Client

# --- Constants ---
BASE_URL = 'https://www.amazon.com'
OUTPUT_FILE = 'amazon_bsr_results_scrapedo.csv'

# Supabase Configuration (Should ideally be in Secrets/Env)
SUPABASE_URL = "https://mlqltnfqzjovjwpvjpbi.supabase.co"
# Using Service Role Key to bypass RLS
SUPABASE_KEY = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6Im1scWx0bmZxempvdmp3cHZqcGJpIiwicm9sZSI6InNlcnZpY2Vfcm9sZSIsImlhdCI6MTc1NTMwOTc2MCwiZXhwIjoyMDcwODg1NzYwfQ.GXQSGsMQOGkyQGaRKri7iDBFvlr7VHu0NURftITIzY8"

@task(name="Get API Key", retries=0)
def get_api_key() -> str:
    """Retrieves the Scrape.do API key from Prefect Secrets or env."""
    try:
        secret_block = Secret.load("scrape-do-api-key")
        return secret_block.get()
    except ValueError:
        logger = get_run_logger()
        logger.warning("Secret 'scrape-do-api-key' not found. Using placeholder/env var if available.")
        import os
        return os.getenv("SCRAPE_DO_API_KEY", "YOUR_API_KEY_HERE")

def create_scrape_do_url(target_url: str, api_key: str) -> str:
    """Creates a Scrape.do API URL."""
    params = {
        'token': api_key.strip(),
        'url': target_url
    }
    return f"http://api.scrape.do/?{urllib.parse.urlencode(params)}"

def parse_search_page(html_content: bytes) -> List[str]:
    """Extracts product links from search page HTML."""
    soup = BeautifulSoup(html_content, 'html.parser')
    product_links = []
    
    # Find organic results
    results = soup.select('div[data-component-type="s-search-result"] a.a-link-normal.s-no-outline')
    for a in results:
        href = a.get('href')
        if href and '/dp/' in href:
            if not href.startswith('http'):
                href = BASE_URL + href
            product_links.append(href)
            
    return product_links

def parse_product_page(html_content: bytes, url: str) -> Dict[str, Any]:
    """Parses product page HTML to extract details including BSR."""
    soup = BeautifulSoup(html_content, 'html.parser')
    bsr_cleaned = 'N/A'
    
    # Method 1: detailBullets
    detail_bullets = soup.select_one('#detailBullets_feature_div')
    if detail_bullets:
        bsr_item = detail_bullets.find('span', string=re.compile(r'Best Sellers Rank'))
        if bsr_item:
            sibling = bsr_item.find_next_sibling('span')
            if sibling:
                bsr_text = sibling.get_text(strip=True)
                match = re.search(r'#([\d,]+)', bsr_text)
                if match: bsr_cleaned = f"#{match.group(1)}"

    # Method 2: Table
    if bsr_cleaned == 'N/A':
        bsr_header = soup.find('th', string=re.compile(r'Best Sellers Rank'))
        if bsr_header:
            sibling = bsr_header.find_next_sibling('td')
            if sibling:
                bsr_text = sibling.get_text(strip=True)
                match = re.search(r'#([\d,]+)', bsr_text)
                if match: bsr_cleaned = f"#{match.group(1)}"
            
    # Method 3: List items
    if bsr_cleaned == 'N/A':
        for item in soup.find_all('li'):
            if 'Best Sellers Rank' in item.text:
                match = re.search(r'#([\d,]+)', item.get_text(strip=True))
                if match: 
                    bsr_cleaned = f"#{match.group(1)}"
                    break

    title_node = soup.select_one('span#productTitle')
    title = title_node.get_text(strip=True) if title_node else 'N/A'
    
    price_node = soup.select_one('.a-price .a-offscreen')
    price = price_node.get_text(strip=True) if price_node else 'N/A'
    
    rating_node = soup.select_one('span.a-icon-alt')
    rating = rating_node.get_text(strip=True) if rating_node else 'N/A'
    
    reviews_node = soup.select_one('span#acrCustomerReviewText')
    reviews_count = reviews_node.get_text(strip=True) if reviews_node else 'N/A'

    # Extract ASIN from URL
    asin = 'N/A'
    asin_match = re.search(r'/dp/([A-Z0-9]{10})', url)
    if asin_match:
        asin = asin_match.group(1)

    return {
        'title': title,
        'price': price,
        'rating': rating,
        'reviews_count': reviews_count,
        'bsr': bsr_cleaned,
        'url': url,
        'asin': asin
    }

@task(name="Search Products", retries=3, retry_delay_seconds=5)
def search_products_task(keyword: str, api_key: str) -> List[str]:
    """Searches for products and returns a list of URLs."""
    logger = get_run_logger()
    encoded_keyword = urllib.parse.quote_plus(keyword)
    amazon_search_url = f"{BASE_URL}/s?k={encoded_keyword}"
    
    api_url = create_scrape_do_url(amazon_search_url, api_key)
    
    logger.info(f"Searching for '{keyword}' via Scrape.do API Mode...")
    response = requests.get(api_url, timeout=120)
    
    if response.status_code != 200:
        raise Exception(f"Search failed with status {response.status_code}: {response.text[:200]}")
        
    links = parse_search_page(response.content)
    logger.info(f"Found {len(links)} products.")
    return links

@task(name="Scrape Product", retries=3, retry_delay_seconds=5)
async def scrape_product_task(url: str, api_key: str) -> Dict[str, Any]:
    """Scrapes a single product page."""
    logger = get_run_logger()
    
    api_url = create_scrape_do_url(url, api_key)
    
    # Simulate human delay slightly even in async to avoid overwhelming if concurrency is high
    await asyncio.sleep(random.uniform(0.5, 2.0))
    
    # Use run_in_executor for blocking requests call
    loop = asyncio.get_event_loop()
    response = await loop.run_in_executor(None, lambda: requests.get(api_url, timeout=120))
    
    if response.status_code != 200:
        raise Exception(f"Product scrape failed: {response.status_code}")
        
    data = parse_product_page(response.content, url)
    logger.info(f"Scraped: {data['title'][:30]}... BSR: {data['bsr']}")
    return data

@task(name="Save Results")
def save_results_task(results: List[Dict[str, Any]]):
    """Saves results to CSV and creates a Prefect Artifact."""
    if not results:
        return

    # Save to CSV
    keys = results[0].keys()
    with open(OUTPUT_FILE, 'w', newline='', encoding='utf-8') as f:
        writer = csv.DictWriter(f, fieldnames=keys)
        writer.writeheader()
        writer.writerows(results)
        
    # Create Markdown Artifact
    markdown_rows = []
    markdown_rows.append("| Title | Price | BSR | Rating |")
    markdown_rows.append("|---|---|---|---|")
    for r in results:
        title = r['title'][:50] + "..." if len(r['title']) > 50 else r['title']
        markdown_rows.append(f"| [{title}]({r['url']}) | {r['price']} | {r['bsr']} | {r['rating']} |")
        
    create_markdown_artifact(
        key="amazon-scraper-results-scrapedo",
        markdown="\n".join(markdown_rows),
        description="Amazon Scraper Results (Scrape.do)"
    )

@task(name="Sync to Supabase")
def sync_to_supabase_task(results: List[Dict[str, Any]]):
    """Syncs scraped data to Supabase (Upsert logic)."""
    logger = get_run_logger()
    
    try:
        supabase: Client = create_client(SUPABASE_URL, SUPABASE_KEY)
    except Exception as e:
        logger.error(f"Failed to initialize Supabase client: {e}")
        return

    for product in results:
        asin = product.get('asin')
        if not asin or asin == 'N/A':
            logger.warning(f"Skipping product without ASIN: {product.get('title')}")
            continue

        # Prepare data payload
        # Clean price (remove currency symbol and convert to float if possible)
        price_raw = product.get('price', '0')
        price_val = None
        try:
            price_clean = re.sub(r'[^\d.]', '', price_raw)
            if price_clean:
                price_val = float(price_clean)
        except:
            pass

        # Clean BSR (remove # and commas)
        bsr_raw = product.get('bsr', '0')
        bsr_val = None
        try:
            bsr_clean = re.sub(r'[^\d]', '', bsr_raw)
            if bsr_clean:
                bsr_val = int(bsr_clean)
        except:
            pass
            
        # Clean Rating
        rating_raw = product.get('rating', '0')
        rating_val = None
        try:
            rating_clean = re.sub(r'[^\d.]', '', rating_raw.split(' ')[0]) # "4.5 out of 5" -> "4.5"
            if rating_clean:
                rating_val = float(rating_clean)
        except:
            pass
            
        # Clean Reviews
        reviews_raw = product.get('reviews_count', '0')
        reviews_val = None
        try:
            reviews_clean = re.sub(r'[^\d]', '', reviews_raw)
            if reviews_clean:
                reviews_val = int(reviews_clean)
        except:
            pass

        payload = {
            'asin': asin,
            'marketplace_id': 1, # US Marketplace
            'title': product.get('title'),
            'price': price_val,
            'bsr': bsr_val,
            'rating': rating_val,
            'reviews_count': reviews_val,
            'product_url': product.get('url'),
            'last_scraped_at': 'now()'
        }

        try:
            # Check if exists
            existing = supabase.table('products').select('id').eq('asin', asin).execute()
            
            if existing.data:
                # Update
                logger.info(f"Updating existing product: {asin}")
                supabase.table('products').update(payload).eq('asin', asin).execute()
            else:
                # Insert
                logger.info(f"Inserting new product: {asin}")
                supabase.table('products').insert(payload).execute()
                
        except Exception as e:
            logger.error(f"Failed to sync product {asin}: {e}")

@flow(name="Amazon Budget Scraper (Scrape.do)", log_prints=True)
async def amazon_scraper_flow(keyword: str = "t-shirt for dad", limit: int = 5):
    """
    Main flow to scrape Amazon products using Scrape.do.
    
    Args:
        keyword: Search term.
        limit: Max number of products to scrape.
    """
    logger = get_run_logger()
    api_key = get_api_key()
    
    logger.info(f"Starting scrape for '{keyword}' with limit {limit}")
    
    # 1. Search
    links = search_products_task(keyword, api_key)
    links = links[:limit]
    
    # 2. Scrape Details (Concurrent)
    product_futures = []
    for link in links:
        product_futures.append(scrape_product_task.submit(link, api_key))
        
    results = [f.result() for f in product_futures]
    
    # 3. Save & Report
    save_results_task(results)
    
    # 4. Sync to Supabase
    sync_to_supabase_task(results)
    
    logger.info("Flow completed successfully!")

if __name__ == "__main__":
    asyncio.run(amazon_scraper_flow())
