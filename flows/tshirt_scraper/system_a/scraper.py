"""
OpenClaw browser automation scraper for Amazon — System A.

Uses PyInvoke HTTP API for browser control.
Fixed: evaluate returns stdout, JS uses JSON.stringify, proper parsing.
"""

import asyncio
import aiohttp
import json
import random
import re
from typing import List, Optional, Dict, Any, Tuple
from datetime import datetime

from .config import config
from .models import Product, Filter, DiscoverySource


# ── Proven JS Extractors (from System B, battle-tested) ──────────

JS_EXTRACT_PRODUCTS = r"""() => {
    const items = document.querySelectorAll('div[data-component-type="s-search-result"][data-asin]');
    const products = [];
    const origin = window.location.origin;
    const seen = new Set();
    items.forEach(item => {
        const asin = item.dataset.asin;
        if (!asin || asin.length < 5 || seen.has(asin)) return;
        seen.add(asin);
        const priceEl = item.querySelector(".a-price .a-offscreen");
        const ratingEl = item.querySelector(".a-icon-alt");
        const imgEl = item.querySelector("img.s-image");
        const linkEl = item.querySelector("h2 a");
        let price = null;
        if (priceEl) {
            const m = priceEl.textContent.match(/([\d,.]+)/);
            if (m) price = parseFloat(m[1].replace(",", ""));
        }
        let rating = null;
        if (ratingEl) {
            const m = ratingEl.textContent.match(/([\d.]+)/);
            if (m) rating = parseFloat(m[1]);
        }
        let reviews = null, boughtPM = null;
        for (const sp of item.querySelectorAll("span")) {
            const t = sp.textContent.trim();
            const rm = t.match(/^\(([\d,.]+[KkMm]?)\)$/);
            if (rm) {
                let v = rm[1].replace(/,/g, "");
                if (/[Kk]$/.test(v)) v = parseFloat(v) * 1000;
                else if (/[Mm]$/.test(v)) v = parseFloat(v) * 1000000;
                reviews = parseInt(v);
            }
            const bm = t.match(/^([\d,.]+[KkMm]?)\+?\s+bought\s+in\s+past\s+month/i);
            if (bm) {
                let v = bm[1].replace(/,/g, "");
                if (/[Kk]$/i.test(v)) v = parseFloat(v) * 1000;
                boughtPM = parseInt(v);
            }
        }
        let href = linkEl ? linkEl.getAttribute("href") : null;
        if (!href) {
            const altLink = item.querySelector("a.a-link-normal.s-no-outline") ||
                            item.querySelector("a.a-link-normal[href*='/dp/']") ||
                            item.querySelector("a[href*='/dp/']");
            if (altLink) href = altLink.getAttribute("href");
        }
        if (!href && asin) href = "/dp/" + asin;
        const purl = href ? (href.startsWith("http") ? href : origin + href) : null;
        products.push({
            asin, title: item.querySelector("h2 span")?.textContent?.trim() || "",
            price, rating, review_count: reviews, bought_past_month: boughtPM,
            image_url: imgEl?.src || null, product_url: purl
        });
    });
    return JSON.stringify(products);
}"""

JS_SIDEBAR_FILTERS = r"""() => {
    const sidebar = document.getElementById("s-refinements");
    if (!sidebar) return JSON.stringify([]);
    const filters = [];
    let section = "Unknown";
    for (const el of sidebar.querySelectorAll("*")) {
        const tag = el.tagName.toLowerCase();
        const cls = (el.className || "").toString();
        if (tag === "span" && cls.includes("puis-bold-weigh")) {
            let t = "";
            for (const n of el.childNodes) { if (n.nodeType === 3) t += n.textContent.trim(); }
            if (t && t.length > 1 && t.length < 60) section = t;
            continue;
        }
        if (tag === "a") {
            const href = el.getAttribute("href");
            if (!href || (!href.includes("/s?") && !href.includes("/s/"))) continue;
            let name = "";
            const sp = el.querySelector("span:not(.a-offscreen)");
            if (sp) name = sp.textContent.trim();
            if (!name) name = el.textContent.trim();
            name = name.replace(/\s*\(\d[\d,]*\)\s*$/, "").trim();
            if (!name || name.length < 2 || name.length > 80) continue;
            if (/^(Clear|See\s+more|See\s+Less|Any\s|Cancel|Go\b)/i.test(name)) continue;
            if (/^&\s*Up$/i.test(name)) continue;
            const url = href.startsWith("http") ? href : window.location.origin + href;
            filters.push({category: section, value: name, url_fragment: url});
        }
    }
    const seen = new Set();
    return JSON.stringify(filters.filter(f => {
        const k = f.category + "|" + f.value;
        if (seen.has(k)) return false;
        seen.add(k); return true;
    }));
}"""

JS_PRODUCT_DETAILS = r"""() => {
    const r = {date_first_available: null, seller: null, brand: null,
               is_merch_logo: false, is_merch_seller: false, is_merch_desc: false,
               bsr: null};
    const imgs = document.querySelectorAll("img");
    for (const img of imgs) {
        if ((img.alt || "").toLowerCase().includes("merch on demand") ||
            (img.src || "").includes("merch_on_demand") ||
            (img.src || "").includes("amazon_merch")) {
            r.is_merch_logo = true; break;
        }
    }
    let text = "";
    for (const id of ["detailBullets_feature_div", "productDetails_detailBullets_sections1",
                       "productDetails_techSpec_section_1"]) {
        const el = document.getElementById(id);
        if (el) text += el.textContent;
    }
    if (!text) text = (document.body?.textContent || "").substring(0, 50000);
    const dp = [
        /Date\s*First\s*Available[:\s]*([A-Z][a-z]+\s+\d{1,2},?\s+\d{4})/i,
        /Date\s*First\s*Available[:\s]*(\d{1,2}\s+[A-Z][a-z.]+\s+\d{4})/i,
    ];
    for (const p of dp) { const m = text.match(p); if (m) { r.date_first_available = m[1].trim(); break; } }
    const bm = text.match(/Best\s*Sellers\s*Rank[:\s]*#?([\d,]+)/i);
    if (bm) r.bsr = parseInt(bm[1].replace(/,/g, ""));
    const byBox = document.getElementById("tabular-buybox");
    const merchant = document.getElementById("merchant-info");
    let sellerText = (byBox || merchant || {}).textContent || "";
    const sm = sellerText.match(/(?:Sold|Ships?)\s+(?:by|from)[:\s]*([^\n]+)/i);
    if (sm) {
        r.seller = sm[1].trim().substring(0, 100);
        if (/merch\s+on\s+demand/i.test(r.seller)) r.is_merch_seller = true;
    }
    const brandEl = document.getElementById("bylineInfo");
    if (brandEl) {
        const bt = brandEl.textContent.trim();
        const bm2 = bt.match(/(?:Brand|Visit the|Visit)\s*:?\s*(.+?)\s*(?:Store|$)/i);
        r.brand = bm2 ? bm2[1].trim() : bt.substring(0, 80);
    }
    if (text.includes("Lightweight, Classic fit") && text.includes("Double-needle sleeve")) {
        r.is_merch_desc = true;
    }
    return JSON.stringify(r);
}"""


class OpenClawScraper:
    """Browser automation scraper using OpenClaw."""

    def __init__(self, profile: str = "openclaw"):
        self.config = config.openclaw
        self.scraper_config = config.scraper
        self.profile = profile
        self.session: Optional[aiohttp.ClientSession] = None

    async def __aenter__(self):
        self.session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=self.config.timeout),
            headers={"Authorization": f"Bearer {self.config.api_token}"}
        )
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self.session:
            await self.session.close()

    async def _call_openclaw(self, action: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        """Call OpenClaw API."""
        url = self.config.get_endpoint(action)
        payload["profile"] = self.profile
        async with self.session.post(url, json=payload) as resp:
            resp.raise_for_status()
            return await resp.json()

    def _parse_json(self, raw: str):
        """Safely parse (potentially double-serialized) JSON from evaluate."""
        if not raw:
            return None
        try:
            data = json.loads(raw)
            if isinstance(data, str):
                data = json.loads(data)
            return data
        except (json.JSONDecodeError, TypeError):
            return None

    async def navigate(self, url: str) -> bool:
        """Navigate to URL."""
        try:
            result = await self._call_openclaw("navigate", {"url": url})
            return result.get("success", False)
        except Exception as e:
            print(f"Navigation error: {e}")
            return False

    async def evaluate(self, js_function: str) -> str:
        """Execute JavaScript in browser. Returns stdout string."""
        try:
            result = await self._call_openclaw("evaluate", {"fn": js_function})
            stdout = result.get("stdout", "")
            return stdout.strip() if isinstance(stdout, str) else str(stdout)
        except Exception as e:
            print(f"Evaluation error: {e}")
            return ""

    async def check_captcha(self) -> bool:
        """Check if CAPTCHA is present."""
        js = r"""() => {
            const body = document.body.innerText.toLowerCase();
            return JSON.stringify(
                body.includes('enter the characters you see below') ||
                body.includes('robot check') ||
                document.querySelector('form[action*="validateCaptcha"]') !== null
            );
        }"""
        raw = await self.evaluate(js)
        return self._parse_json(raw) is True

    async def discover_filters(self, search_url: str) -> List[Filter]:
        """Discover Amazon sidebar filters using proven extractor."""
        await self.navigate(search_url)
        await asyncio.sleep(3)

        if await self.check_captcha():
            raise Exception("CAPTCHA detected")

        raw = await self.evaluate(JS_SIDEBAR_FILTERS)
        result = self._parse_json(raw)

        if not result or not isinstance(result, list):
            return []

        filters = []
        for item in result:
            filters.append(Filter(
                category=item.get('category', 'Unknown'),
                value=item.get('value', ''),
                url_fragment=item.get('url_fragment', '')
            ))
        return filters

    async def scrape_search_results(self, search_url: str, max_pages: int = 5) -> List[Product]:
        """Scrape products from Amazon search results using proven extractor."""
        products = []

        for page in range(1, max_pages + 1):
            url = search_url if page == 1 else f"{search_url}&page={page}"

            success = await self.navigate(url)
            if not success:
                break

            await asyncio.sleep(random.uniform(
                self.scraper_config.request_delay_min,
                self.scraper_config.request_delay_max
            ))

            if await self.check_captcha():
                raise Exception("CAPTCHA detected")

            raw = await self.evaluate(JS_EXTRACT_PRODUCTS)
            result = self._parse_json(raw)

            if not result or not isinstance(result, list) or len(result) == 0:
                break

            for item in result:
                asin = item.get('asin', '')
                if not asin or len(asin) < 5:
                    continue
                product_url = item.get('product_url', '') or ''
                if product_url.startswith('/'):
                    product_url = self.scraper_config.amazon_base_url + product_url
                if not product_url or len(product_url) < 10:
                    product_url = f"https://www.amazon.com/dp/{asin}"

                product = Product(
                    asin=asin,
                    title=item.get('title', ''),
                    product_url=product_url,
                    image_url=item.get('image_url'),
                    price=item.get('price'),
                    rating=item.get('rating'),
                    review_count=item.get('review_count'),
                    discovery_source=DiscoverySource.KEYWORD_SEARCH
                )
                products.append(product)

            # Check for next page
            has_next_js = r"""() => {
                return JSON.stringify(
                    document.querySelector('.s-pagination-next:not(.s-pagination-disabled)') !== null
                );
            }"""
            raw_next = await self.evaluate(has_next_js)
            if self._parse_json(raw_next) is not True:
                break

        # Dedup
        seen = set()
        return [p for p in products if p.asin not in seen and not seen.add(p.asin)]

    async def scrape_filter(self, filter_url: str, max_pages: int = 2,
                            filter_name: str = "", filter_section: str = "") -> List[Product]:
        """Scrape products from a specific filter URL."""
        products = []

        for page in range(1, max_pages + 1):
            url = filter_url if page == 1 else f"{filter_url}&page={page}"

            success = await self.navigate(url)
            if not success:
                break

            await asyncio.sleep(random.uniform(
                self.scraper_config.request_delay_min,
                self.scraper_config.request_delay_max
            ))

            if await self.check_captcha():
                raise Exception("CAPTCHA detected")

            raw = await self.evaluate(JS_EXTRACT_PRODUCTS)
            result = self._parse_json(raw)

            if not result or not isinstance(result, list) or len(result) == 0:
                break

            for item in result:
                asin = item.get('asin', '')
                if not asin or len(asin) < 5:
                    continue
                product_url = item.get('product_url', '') or ''
                if product_url.startswith('/'):
                    product_url = self.scraper_config.amazon_base_url + product_url
                if not product_url or len(product_url) < 10:
                    product_url = f"https://www.amazon.com/dp/{asin}"

                disc = f"filter:{filter_section}/{filter_name}" if filter_section else f"filter:{filter_name}"
                product = Product(
                    asin=asin,
                    title=item.get('title', ''),
                    product_url=product_url,
                    image_url=item.get('image_url'),
                    price=item.get('price'),
                    rating=item.get('rating'),
                    review_count=item.get('review_count'),
                    discovery_source=DiscoverySource.FILTER_DISCOVERY
                )
                product.keywords = [f"{filter_section}:{filter_name}"]
                products.append(product)

            # Check for next page
            has_next_js = r"""() => {
                return JSON.stringify(
                    document.querySelector('.s-pagination-next:not(.s-pagination-disabled)') !== null
                );
            }"""
            raw_next = await self.evaluate(has_next_js)
            if self._parse_json(raw_next) is not True:
                break

        # Dedup
        seen = set()
        return [p for p in products if p.asin not in seen and not seen.add(p.asin)]

    async def enrich_product(self, product: Product) -> Product:
        """Enrich product with detailed data from product page."""
        if not product.product_url or len(product.product_url) < 10:
            return product

        success = await self.navigate(product.product_url)
        if not success:
            return product

        await asyncio.sleep(random.uniform(2, 4))

        if await self.check_captcha():
            raise Exception("CAPTCHA detected during enrichment")

        raw = await self.evaluate(JS_PRODUCT_DETAILS)
        result = self._parse_json(raw)

        if result and isinstance(result, dict):
            if result.get('brand'):
                product.brand = result['brand']
            if result.get('bsr'):
                product.bsr = result['bsr']
            if result.get('date_first_available'):
                for fmt in ["%B %d, %Y", "%B %d %Y", "%d %B %Y"]:
                    try:
                        product.date_first_available = datetime.strptime(
                            result['date_first_available'].strip(), fmt
                        )
                        break
                    except ValueError:
                        continue
            if result.get('seller'):
                product.seller = result['seller']

            is_merch = (result.get('is_merch_logo', False) or
                        result.get('is_merch_seller', False) or
                        result.get('is_merch_desc', False))
            product.is_merch_by_amazon = is_merch
            product.enriched_at = datetime.utcnow()

        return product

    async def search_newest_arrivals(self, keyword: str, max_products: int = 50) -> List[Product]:
        """Search for newest arrivals in a keyword niche."""
        url = self.scraper_config.search_base.format(keyword=keyword)
        url += self.scraper_config.newest_sort
        url += self.scraper_config.seller_amazon_filter

        pages = (max_products // self.scraper_config.products_per_page) + 1
        pages = min(pages, self.scraper_config.max_pages_per_search)

        products = await self.scrape_search_results(url, max_pages=pages)

        for product in products:
            product.discovery_source = DiscoverySource.NEWEST_ARRIVALS
            if keyword not in product.keywords:
                product.keywords.append(keyword)

        return products[:max_products]
