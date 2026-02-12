"""
Simple HTML parser for Amazon products using BeautifulSoup.
No LLM required - uses CSS selectors and patterns.
"""

from typing import List, Dict, Any
from bs4 import BeautifulSoup
import logging
import json
import re

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class SimpleAmazonParser:
    """Parse Amazon HTML for products without LLM."""
    
    def __init__(self):
        logger.info("✅ Simple Amazon Parser initialized")
    
    def parse_seller_trends_card(self, card) -> Dict[str, Any]:
        """Extract product data from Seller Trends / MerchArchive card."""
        product = {}
        
        # Get all text and split by | separator
        text = card.get_text(separator=' | ', strip=True)
        parts = [p.strip() for p in text.split(' | ')]
        
        # Find ASIN from link
        link = card.select_one('a[href*="/dp/"]')
        if link:
            href = link.get('href', '')
            asin_match = re.search(r'/dp/([A-Z0-9]{10})', href)
            if asin_match:
                product['asin'] = asin_match.group(1)
                product['url'] = f"https://www.amazon.com/dp/{product['asin']}"
        
        # Parse text parts for data
        for i, part in enumerate(parts):
            # BSR (current rank)
            if part == 'Current rank' and i + 1 < len(parts):
                try:
                    bsr_text = parts[i + 1].replace(',', '')
                    product['bsr'] = int(bsr_text)
                except (ValueError, IndexError):
                    pass
            
            # BSR30 (30-day average)
            elif part == 'BSR30' and i + 1 < len(parts):
                try:
                    bsr30_text = parts[i + 1].replace(',', '')
                    product['bsr_30_days_avg'] = int(bsr30_text)
                except (ValueError, IndexError):
                    pass
            
            # Price
            elif part.startswith('$') and '.' in part:
                try:
                    price_text = part.replace('$', '').replace(',', '')
                    product['price'] = float(price_text)
                    product['currency_code'] = 'USD'
                except ValueError:
                    pass
            
            # Rating (looks like "4.3" or "4.5")
            elif re.match(r'^\d\.\d$', part):
                try:
                    product['rating'] = float(part)
                except ValueError:
                    pass
            
            # Reviews count (number after rating)
            elif part.isdigit() and 'rating' in product and 'reviews_count' not in product:
                try:
                    product['reviews_count'] = int(part)
                except ValueError:
                    pass
            
            # Date (YYYY-MM-DD format)
            elif re.match(r'^\d{4}-\d{2}-\d{2}$', part):
                if 'first_seen_at' not in product:
                    product['first_seen_at'] = part
        
        # Try to extract title from card
        # Title might be in image alt or in specific span elements
        img = card.select_one('img')
        if img and img.get('alt'):
            alt_text = img.get('alt').strip()
            if len(alt_text) > 10 and not alt_text.startswith('Open in'):
                product['title'] = alt_text
        
        # If no title from img, look for it in spans
        if 'title' not in product:
            for span in card.select('span'):
                span_text = span.get_text().strip()
                
                # Title is usually 20-150 chars long
                if len(span_text) < 20 or len(span_text) > 150:
                    continue
                
                # Skip menu items and metadata
                skip_patterns = [
                    'Open in', 'Search', 'Previous rank', 'Current rank', 
                    'BSR', 'Difference', 'Increase', 'Published', 'Bought',
                    'Average', 'Estimated'
                ]
                
                if any(pattern in span_text for pattern in skip_patterns):
                    continue
                
                # Skip if it's just a brand (starts with "By ")
                if span_text.startswith('By '):
                    product['brand'] = span_text[3:]  # Remove "By " prefix
                    continue
                
                # This is likely the title
                product['title'] = span_text
                break
        
        return product if product.get('asin') else None
    
    def parse_product(self, element) -> Dict[str, Any]:
        """Extract product data from single product element."""
        product = {}
        
        # Title
        title_selectors = [
            'h2 span.a-text-normal',
            'h2 a span',
            'div.s-title-instructions-style span',
            'h2'
        ]
        for selector in title_selectors:
            title_el = element.select_one(selector)
            if title_el:
                product['title'] = title_el.get_text().strip()
                break
        
        # URL/ASIN
        link = element.select_one('h2 a[href*="/dp/"], a[href*="/gp/"]')
        if link and 'href' in link.attrs:
            href = link['href']
            product['url'] = f"https://www.amazon.com{href}" if href.startswith('/') else href
            
            # Extract ASIN
            asin_match = re.search(r'/dp/([A-Z0-9]{10})', href)
            if asin_match:
                product['asin'] = asin_match.group(1)
        
        # Price
        price_selectors = [
            'span.a-price span.a-offscreen',
            'span.a-price-whole',
            'span[data-a-color="price"] span.a-offscreen'
        ]
        for selector in price_selectors:
            price_el = element.select_one(selector)
            if price_el:
                price_text = price_el.get_text().strip()
                product['price'] = price_text
                
                # Extract numeric price
                price_match = re.search(r'[\d,]+\.?\d*', price_text.replace(',', ''))
                if price_match:
                    try:
                        product['price_numeric'] = float(price_match.group())
                    except ValueError:
                        pass
                break
        
        # Rating
        rating_selectors = [
            'span.a-icon-alt',
            'span[aria-label*="out of 5 stars"]',
            'i.a-icon-star-small span.a-icon-alt'
        ]
        for selector in rating_selectors:
            rating_el = element.select_one(selector)
            if rating_el:
                rating_text = rating_el.get_text().strip()
                rating_match = re.search(r'([\d.]+)\s*out of', rating_text)
                if rating_match:
                    try:
                        product['rating'] = float(rating_match.group(1))
                    except ValueError:
                        pass
                break
        
        # Reviews count
        reviews_selectors = [
            'span[aria-label*="ratings"]',
            'span.a-size-base.s-underline-text'
        ]
        for selector in reviews_selectors:
            reviews_el = element.select_one(selector)
            if reviews_el:
                reviews_text = reviews_el.get_text().strip()
                reviews_match = re.search(r'([\d,]+)', reviews_text.replace(',', ''))
                if reviews_match:
                    try:
                        product['reviews_count'] = int(reviews_match.group(1))
                    except ValueError:
                        pass
                break
        
        # Image
        img = element.select_one('img.s-image')
        if img and 'src' in img.attrs:
            product['image'] = img['src']
        
        # Bestseller badge
        badge = element.select_one('span.a-badge-text')
        if badge and 'Best Seller' in badge.get_text():
            product['is_bestseller'] = True
        else:
            product['is_bestseller'] = False
        
        # Sponsored
        sponsored = element.select_one('span.s-label-popover-hover')
        if sponsored and 'Sponsored' in sponsored.get_text():
            product['is_sponsored'] = True
        else:
            product['is_sponsored'] = False
        
        return product if product.get('title') else None
    
    def parse(self, html: str) -> List[Dict[str, Any]]:
        """
        Parse Amazon HTML and extract all products.
        
        Supports multiple Amazon page types:
        - Search results (s-search-result)
        - Best Sellers / Seller Trends (links with /dp/)
        - Seller Trends dashboard (.ecommerce-card)
        
        Args:
            html: HTML content from Amazon search/listing page
            
        Returns:
            List of product dictionaries
        """
        soup = BeautifulSoup(html, 'lxml')
        products = []
        
        # Try Pattern 1: Search results with data-component-type
        product_containers = soup.select('[data-component-type="s-search-result"]')
        
        if product_containers:
            logger.info(f"Found {len(product_containers)} product containers (search results)")
            
            for container in product_containers:
                # Skip if it's an ad unit without product data
                if container.get('data-asin') == '':
                    continue
                
                product = self.parse_product(container)
                if product:
                    products.append(product)
        
        # Try Pattern 2: Seller Trends / MerchArchive cards
        elif soup.select('.ecommerce-card'):
            cards = soup.select('.ecommerce-card')
            logger.info(f"Found {len(cards)} ecommerce cards (seller trends)")
            
            for card in cards:
                product = self.parse_seller_trends_card(card)
                if product:
                    products.append(product)
        
        # Try Pattern 3: Best Sellers pages (no data-component-type, no cards)
        else:
            # Find all product links and extract their parent containers
            product_links = soup.select('a[href*="/dp/"]')
            logger.info(f"Found {len(product_links)} product links (bestsellers)")
            
            seen_asins = set()
            
            for link in product_links:
                # Extract ASIN from URL
                href = link.get('href', '')
                asin_match = re.search(r'/dp/([A-Z0-9]{10})', href)
                
                if not asin_match:
                    continue
                
                asin = asin_match.group(1)
                
                # Skip duplicates (same product can have multiple links)
                if asin in seen_asins:
                    continue
                
                seen_asins.add(asin)
                
                # Find parent container with product data
                # Usually 2-4 levels up from the link
                container = link.parent
                for _ in range(5):  # Try up to 5 levels
                    if container is None:
                        break
                    
                    # Check if this level has enough product info
                    if container.select_one('span.a-price, .a-price'):
                        break
                    
                    container = container.parent
                
                if container:
                    product = self.parse_product(container)
                    if product and product.get('asin') == asin:
                        products.append(product)
        
        logger.info(f"✅ Extracted {len(products)} products")
        return products


# Quick test
if __name__ == "__main__":
    import sys
    
    if len(sys.argv) < 2:
        print("Usage: python simple_parser.py <html_file>")
        sys.exit(1)
    
    html_file = sys.argv[1]
    
    with open(html_file, 'r', encoding='utf-8') as f:
        html = f.read()
    
    parser = SimpleAmazonParser()
    products = parser.parse(html)
    
    print(f"\n✅ Extracted {len(products)} products\n")
    
    # Print first 3 products
    for i, product in enumerate(products[:3]):
        print(f"Product {i+1}:")
        print(json.dumps(product, indent=2))
        print()
    
    # Save to JSON
    with open('products.json', 'w', encoding='utf-8') as f:
        json.dump(products, f, indent=2, ensure_ascii=False)
    
    print(f"✅ Saved all products to products.json")
