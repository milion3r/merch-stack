"""
OpenClaw browser automation scraper for Amazon.

Uses PyInvoke HTTP API for browser control.
Interface stability: STABLE - OpenClaw API is versioned.
"""

import asyncio
import aiohttp
import random
import re
from typing import List, Optional, Dict, Any, Tuple
from datetime import datetime

from .config import config
from .models import Product, Filter, DiscoverySource


class OpenClawScraper:
    """Browser automation scraper using OpenClaw."""
    
    def __init__(self, profile: str = "openclaw-a"):
        self.config = config.openclaw
        self.scraper_config = config.scraper
        self.profile = profile
        self.session: Optional[aiohttp.ClientSession] = None
    
    async def __aenter__(self):
        """Context manager entry."""
        self.session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=self.config.timeout),
            headers={"Authorization": f"Bearer {self.config.api_token}"}
        )
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit."""
        if self.session:
            await self.session.close()
    
    async def _call_openclaw(self, action: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Call OpenClaw API."""
        url = self.config.get_endpoint(action)
        payload["profile"] = self.profile
        
        async with self.session.post(url, json=payload) as resp:
            resp.raise_for_status()
            return await resp.json()
    
    async def navigate(self, url: str) -> bool:
        """Navigate to URL."""
        try:
            result = await self._call_openclaw("navigate", {"url": url})
            return result.get("success", False)
        except Exception as e:
            print(f"Navigation error: {e}")
            return False
    
    async def evaluate(self, js_function: str) -> Any:
        """Execute JavaScript in browser."""
        try:
            result = await self._call_openclaw("evaluate", {"fn": js_function})
            return result.get("result")
        except Exception as e:
            print(f"Evaluation error: {e}")
            return None
    
    async def get_page_content(self) -> str:
        """Get full page HTML."""
        js = "() => document.documentElement.outerHTML"
        return await self.evaluate(js) or ""
    
    async def check_captcha(self) -> bool:
        """Check if CAPTCHA is present."""
        js = """() => {
            const body = document.body.innerText.toLowerCase();
            return body.includes('enter the characters you see below') ||
                   body.includes('robot check') ||
                   document.querySelector('form[action*="validateCaptcha"]') !== null;
        }"""
        return await self.evaluate(js) or False
    
    async def discover_filters(self, search_url: str) -> List[Filter]:
        """
        Discover Amazon sidebar filters.
        
        Structure:
        - Headings have class 'puis-bold-weigh*'
        - Filter links are <a> tags under each heading
        """
        await self.navigate(search_url)
        await asyncio.sleep(2)
        
        # Check for CAPTCHA
        if await self.check_captcha():
            raise Exception("CAPTCHA detected")
        
        js = """() => {
            const filters = [];
            
            // Find all filter sections
            const headings = document.querySelectorAll('[class*="puis-bold-weight"]');
            
            headings.forEach(heading => {
                const category = heading.innerText.trim();
                
                // Get all filter links in this section
                let parent = heading.parentElement;
                while (parent && !parent.querySelector('a')) {
                    parent = parent.parentElement;
                }
                
                if (parent) {
                    const links = parent.querySelectorAll('a[href*="/s?"]');
                    links.forEach(link => {
                        const value = link.innerText.trim();
                        const href = link.getAttribute('href');
                        
                        if (value && href && !value.includes('See more')) {
                            filters.push({
                                category: category,
                                value: value,
                                url_fragment: href
                            });
                        }
                    });
                }
            });
            
            return filters;
        }"""
        
        result = await self.evaluate(js)
        
        if not result:
            return []
        
        filters = []
        for item in result:
            filters.append(Filter(
                category=item['category'],
                value=item['value'],
                url_fragment=item['url_fragment']
            ))
        
        return filters
    
    async def scrape_search_results(self, search_url: str, max_pages: int = 5) -> List[Product]:
        """
        Scrape products from Amazon search results.
        
        Returns list of basic Product objects (need enrichment).
        """
        products = []
        page = 1
        
        while page <= max_pages:
            # Navigate with pagination
            url = search_url
            if page > 1:
                url += f"&page={page}"
            
            success = await self.navigate(url)
            if not success:
                break
            
            await asyncio.sleep(random.uniform(
                self.scraper_config.request_delay_min,
                self.scraper_config.request_delay_max
            ))
            
            # Check for CAPTCHA
            if await self.check_captcha():
                raise Exception("CAPTCHA detected")
            
            # Extract products from page
            js = """() => {
                const products = [];
                
                // Find product cards
                const items = document.querySelectorAll('[data-asin]:not([data-asin=""])');
                
                items.forEach(item => {
                    const asin = item.getAttribute('data-asin');
                    if (!asin) return;
                    
                    // Title and link
                    const titleLink = item.querySelector('h2 a');
                    if (!titleLink) return;
                    
                    const title = titleLink.innerText.trim();
                    const productUrl = titleLink.getAttribute('href');
                    
                    // Image
                    const img = item.querySelector('img');
                    const imageUrl = img ? img.getAttribute('src') : null;
                    
                    // Price
                    const priceWhole = item.querySelector('.a-price-whole');
                    const priceFraction = item.querySelector('.a-price-fraction');
                    let price = null;
                    if (priceWhole) {
                        const whole = priceWhole.innerText.replace(/[^0-9]/g, '');
                        const frac = priceFraction ? priceFraction.innerText : '00';
                        price = parseFloat(whole + '.' + frac);
                    }
                    
                    // Rating
                    const ratingEl = item.querySelector('[aria-label*="out of 5 stars"]');
                    let rating = null;
                    if (ratingEl) {
                        const match = ratingEl.getAttribute('aria-label').match(/([0-9.]+) out of/);
                        if (match) rating = parseFloat(match[1]);
                    }
                    
                    // Review count
                    const reviewEl = item.querySelector('[aria-label*="stars"]');
                    let reviewCount = null;
                    if (reviewEl) {
                        const parent = reviewEl.parentElement;
                        const span = parent ? parent.querySelector('span:last-child') : null;
                        if (span) {
                            const match = span.innerText.match(/([0-9,]+)/);
                            if (match) reviewCount = parseInt(match[1].replace(/,/g, ''));
                        }
                    }
                    
                    products.push({
                        asin: asin,
                        title: title,
                        productUrl: productUrl,
                        imageUrl: imageUrl,
                        price: price,
                        rating: rating,
                        reviewCount: reviewCount
                    });
                });
                
                return products;
            }"""
            
            result = await self.evaluate(js)
            
            if not result or len(result) == 0:
                break
            
            # Convert to Product objects
            for item in result:
                # Build full URL
                product_url = item['productUrl']
                if product_url.startswith('/'):
                    product_url = self.scraper_config.amazon_base_url + product_url
                
                product = Product(
                    asin=item['asin'],
                    title=item['title'],
                    product_url=product_url,
                    image_url=item.get('imageUrl'),
                    price=item.get('price'),
                    rating=item.get('rating'),
                    review_count=item.get('reviewCount'),
                    discovery_source=DiscoverySource.KEYWORD_SEARCH
                )
                products.append(product)
            
            # Check for next page
            has_next = await self.evaluate("""() => {
                return document.querySelector('.s-pagination-next:not(.s-pagination-disabled)') !== null;
            }""")
            
            if not has_next:
                break
            
            page += 1
        
        return products
    
    async def enrich_product(self, product: Product) -> Product:
        """
        Enrich product with detailed data from product page.
        
        Gets:
        - BSR (Best Seller Rank)
        - Date First Available
        - Seller info
        - Brand
        - Merch by Amazon detection
        """
        await self.navigate(product.product_url)
        await asyncio.sleep(random.uniform(2, 4))
        
        # Check for CAPTCHA
        if await self.check_captcha():
            raise Exception("CAPTCHA detected during enrichment")
        
        js = """() => {
            const data = {};
            
            // Brand
            const brandLink = document.querySelector('#bylineInfo');
            if (brandLink) {
                data.brand = brandLink.innerText.replace(/^(Visit the |Brand: )/i, '').trim();
            }
            
            // Product details section
            const detailRows = document.querySelectorAll('#detailBullets_feature_div li, #productDetails_detailBullets_sections1 tr');
            
            detailRows.forEach(row => {
                const text = row.innerText || row.textContent;
                
                // Best Seller Rank
                if (text.includes('Best Sellers Rank')) {
                    const match = text.match(/#([0-9,]+) in/);
                    if (match) {
                        data.bsr = parseInt(match[1].replace(/,/g, ''));
                    }
                }
                
                // Date First Available
                if (text.includes('Date First Available')) {
                    const match = text.match(/Date First Available[:\\s]+([A-Za-z]+ [0-9]+, [0-9]{4})/);
                    if (match) {
                        data.dateFirstAvailable = match[1];
                    }
                }
            });
            
            // Seller info from buy box
            const sellerEl = document.querySelector('#sellerProfileTriggerId, #merchant-info');
            if (sellerEl) {
                data.seller = sellerEl.innerText.trim();
            }
            
            // Merch by Amazon detection
            data.isMerchByAmazon = false;
            
            // Method 1: Logo
            const merchLogo = document.querySelector('img[alt*="Amazon Merch on Demand"]');
            if (merchLogo) {
                data.isMerchByAmazon = true;
            }
            
            // Method 2: Buy box text
            const buyBoxText = document.body.innerText;
            if (buyBoxText.includes('Ships from and sold by Amazon Merch on Demand')) {
                data.isMerchByAmazon = true;
            }
            
            // Method 3: Description pattern
            const description = document.querySelector('#feature-bullets, #productDescription');
            if (description) {
                const descText = description.innerText;
                if (descText.includes('Lightweight, Classic fit') &&
                    descText.includes('Double-needle sleeve')) {
                    data.isMerchByAmazon = true;
                }
            }
            
            return data;
        }"""
        
        result = await self.evaluate(js)
        
        if result:
            if result.get('brand'):
                product.brand = result['brand']
            
            if result.get('bsr'):
                product.bsr = result['bsr']
            
            if result.get('dateFirstAvailable'):
                try:
                    product.date_first_available = datetime.strptime(
                        result['dateFirstAvailable'], 
                        "%B %d, %Y"
                    )
                except:
                    pass
            
            if result.get('seller'):
                product.seller = result['seller']
            
            product.is_merch_by_amazon = result.get('isMerchByAmazon', False)
            product.enriched_at = datetime.utcnow()
        
        return product
    
    async def search_newest_arrivals(self, keyword: str, max_products: int = 50) -> List[Product]:
        """
        Search for newest arrivals in a keyword niche.
        
        Uses newest sort and seller filter.
        """
        # Build search URL
        url = self.scraper_config.search_base.format(keyword=keyword)
        url += self.scraper_config.newest_sort
        url += self.scraper_config.seller_amazon_filter
        
        # Calculate pages needed
        pages = (max_products // self.scraper_config.products_per_page) + 1
        pages = min(pages, self.scraper_config.max_pages_per_search)
        
        products = await self.scrape_search_results(url, max_pages=pages)
        
        for product in products:
            product.discovery_source = DiscoverySource.NEWEST_ARRIVALS
            if keyword not in product.keywords:
                product.keywords.append(keyword)
        
        return products[:max_products]
