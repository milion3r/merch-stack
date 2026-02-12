"""Prefect tasks: Search Scraper (dual-path: OpenClaw + Apify fallback)."""
import time
import json
import logging
from typing import Optional
from prefect import task

from ..config import RATE_LIMITS, MARKETPLACES
from ..models import Product
from ..openclaw_client import OpenClawClient, OpenClawError, CaptchaError

logger = logging.getLogger(__name__)


@task(name="scrape-search-results", retries=2, retry_delay_seconds=30)
def scrape_search_results(
    keyword: str,
    marketplace: str = "com",
    source: str = "auto",
    max_pages: int = 3,
) -> list[Product]:
    """Scrape Amazon search results.
    
    source="auto": OpenClaw first, Apify fallback
    source="openclaw": Only OpenClaw
    source="apify": Only Apify
    """
    products = []

    if source in ("auto", "openclaw"):
        try:
            client = OpenClawClient()
            products = client.search_products(keyword, marketplace, max_pages)
            logger.info(f"[OpenClaw] {keyword}@{marketplace}: {len(products)} products")
            if products:
                return products
        except (OpenClawError, CaptchaError, Exception) as e:
            logger.warning(f"[OpenClaw] failed for '{keyword}': {e}")
            if source == "openclaw":
                raise

    if source in ("auto", "apify") and not products:
        try:
            products = _scrape_via_apify(keyword, marketplace, max_pages)
            logger.info(f"[Apify] {keyword}@{marketplace}: {len(products)} products")
        except Exception as e:
            logger.warning(f"[Apify] failed for '{keyword}': {e}")

    return products


def _scrape_via_apify(keyword: str, marketplace: str, max_pages: int) -> list[Product]:
    """Fallback: Apify Amazon scraper (re-use christmas pattern)."""
    import httpx
    import os

    apify_token = os.getenv("APIFY_API_TOKEN", "")
    if not apify_token:
        logger.warning("No APIFY_API_TOKEN, skipping Apify")
        return []

    domain = MARKETPLACES.get(marketplace, MARKETPLACES["com"])["domain"]
    currency = MARKETPLACES.get(marketplace, MARKETPLACES["com"])["currency"]

    url = f"https://api.apify.com/v2/acts/junglee~amazon-crawler/run-sync-get-dataset-items"
    payload = {
        "search": keyword,
        "domain": domain,
        "maxPagesToSearch": max_pages,
        "proxy": {"useApifyProxy": True},
    }

    try:
        resp = httpx.post(
            url,
            json=payload,
            params={"token": apify_token},
            timeout=120,
        )
        resp.raise_for_status()
        items = resp.json()

        products = []
        for item in items:
            asin = item.get("asin")
            if not asin:
                continue
            products.append(Product(
                asin=asin,
                marketplace=marketplace,
                title=item.get("title", ""),
                price=item.get("price"),
                currency=currency,
                bsr_overall=item.get("bsr"),
                bsr_category=item.get("bsrCategory"),
                rating=item.get("rating"),
                review_count=item.get("reviewCount"),
                image_url=item.get("thumbnailImage"),
                product_url=item.get("url"),
                source="apify",
                keywords=[keyword],
            ))
        return products
    except Exception as e:
        logger.error(f"Apify error: {e}")
        return []
