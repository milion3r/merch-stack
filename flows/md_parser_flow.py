"""
MerchDominator Parser Flow

This flow interacts with the MD-Parser service (TypeScript) to parse product data from HTML.
It can accept either raw HTML or a URL (which it will fetch first).
"""

from prefect import flow, task, get_run_logger
import httpx
import os
from typing import Optional, Dict, Any

# Parser Service URL (internal docker network)
PARSER_SERVICE_URL = os.getenv("PARSER_SERVICE_URL", "http://md-parser:8091")

@task
async def fetch_html(url: str) -> str:
    """Fetch HTML from a URL."""
    logger = get_run_logger()
    logger.info(f"Fetching HTML from {url}")
    
    async with httpx.AsyncClient(follow_redirects=True) as client:
        response = await client.get(url)
        response.raise_for_status()
        return response.text

@task
async def parse_html_task(html: str, marketplace_id: int = 1, dry_run: bool = False) -> Dict[str, Any]:
    """
    Send HTML to MD-Parser service for parsing.
    
    Args:
        html: Raw HTML string
        marketplace_id: 1=US, 2=UK, 3=DE
        dry_run: If True, don't save to Supabase (even if credentials are present)
    """
    logger = get_run_logger()
    logger.info(f"Sending HTML to parser service at {PARSER_SERVICE_URL}")
    
    # Get Supabase credentials from environment (Prefect secrets)
    supabase_url = os.getenv("SUPABASE_URL")
    supabase_key = os.getenv("SUPABASE_SERVICE_ROLE_KEY")
    
    payload = {
        "html": html,
        "marketplace_id": marketplace_id,
        "dry_run": dry_run,
        "supabase": {
            "url": supabase_url,
            "key": supabase_key
        } if supabase_url and supabase_key else None
    }
    
    async with httpx.AsyncClient(timeout=60.0) as client:
        try:
            response = await client.post(
                f"{PARSER_SERVICE_URL}/api/parse",
                json=payload
            )
            response.raise_for_status()
            result = response.json()
            
            logger.info(f"Parse success: {result.get('success')}")
            logger.info(f"Products found: {result.get('products', 0)}")
            logger.info(f"Products saved: {result.get('saved', 0)}")
            
            if result.get('errors'):
                logger.warning(f"Parse errors: {result['errors']}")
                
            return result
            
        except httpx.RequestError as e:
            logger.error(f"Failed to connect to parser service: {e}")
            raise
        except httpx.HTTPStatusError as e:
            logger.error(f"Parser service returned error: {e.response.text}")
            raise

@flow(name="MD-Parser Flow")
async def md_parser_flow(
    html: Optional[str] = None,
    url: Optional[str] = None,
    marketplace_id: int = 1,
    dry_run: bool = False
):
    """
    Main flow to parse MerchDominator HTML.
    Provide either `html` or `url`.
    """
    logger = get_run_logger()
    
    if not html and not url:
        raise ValueError("Must provide either 'html' or 'url'")
        
    if url and not html:
        html = await fetch_html(url)
        
    return await parse_html_task(html, marketplace_id, dry_run)

if __name__ == "__main__":
    # Test run with sample HTML
    import asyncio
    
    sample_html = """
    <div class="card ecommerce-card" data-asin="B0TEST123">
        <div title="Price"><span>$19.99</span></div>
        <h6 class="item-name"><a>Test Product</a></h6>
    </div>
    """
    
    asyncio.run(md_parser_flow(html=sample_html, dry_run=True))
