"""System B — OpenClaw Scraping Engine.

All scraping logic in one place: search, filters, enrichment, Merch detection.
"""
import json
import time
import logging
import requests
from typing import Optional
from datetime import datetime

from .config import (
    OPENCLAW_API_URL, OPENCLAW_API_TOKEN, OPENCLAW_PROFILE, MARKETPLACES,
    PAGE_DELAY, MERCH_PRICE_MIN, MERCH_PRICE_MAX,
)
from .models import Product, MerchSignal
from .tasks.self_healing import circuit, retry_with_backoff

logger = logging.getLogger(__name__)


# ── JavaScript Extractors ─────────────────────────────────────

JS_EXTRACT_PRODUCTS = r"""() => {
    const items = document.querySelectorAll("[data-asin]");
    const products = [];
    const origin = window.location.origin;
    items.forEach(item => {
        const asin = item.dataset.asin;
        if (!asin || asin.length < 5) return;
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
        let reviews = null, boughtPM = null, isNew = false;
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
            if (/new\s+on\s+amazon/i.test(t)) isNew = true;
        }
        const href = linkEl ? linkEl.getAttribute("href") : null;
        const url = href ? (href.startsWith("http") ? href : origin + href) : null;
        products.push({
            asin, title: item.querySelector("h2 span")?.textContent?.trim() || "",
            price, rating, review_count: reviews, bought_past_month: boughtPM,
            is_new: isNew,
            image_url: imgEl?.src || null, product_url: url
        });
    });
    return JSON.stringify(products);
}"""

JS_COMPETITION_COUNT = r"""() => {
    const el = document.querySelector('[data-component-type="s-result-info-bar"] span')
        || document.querySelector(".a-section .a-spacing-small .a-spacing-top-small span");
    if (!el) return "0";
    const m = (el.textContent || "").match(/of\s+(?:over\s+)?([\d,]+)/i);
    return m ? m[1].replace(/,/g, "") : "0";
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
            filters.push({section, name, url});
        }
    }
    const seen = new Set();
    return JSON.stringify(filters.filter(f => {
        const k = f.section + "|" + f.name;
        if (seen.has(k)) return false;
        seen.add(k); return true;
    }));
}"""

JS_PRODUCT_DETAILS = r"""() => {
    const r = {date_first_available: null, seller: null, brand: null,
               is_merch_logo: false, is_merch_seller: false, is_merch_desc: false,
               bsr: null, bsr_category: null};

    // Merch logo detection
    const imgs = document.querySelectorAll("img");
    for (const img of imgs) {
        if ((img.alt || "").toLowerCase().includes("merch on demand") ||
            (img.src || "").includes("merch_on_demand") ||
            (img.src || "").includes("amazon_merch")) {
            r.is_merch_logo = true; break;
        }
    }

    // Detail bullets + product details tables
    let text = "";
    for (const id of ["detailBullets_feature_div", "productDetails_detailBullets_sections1",
                       "productDetails_techSpec_section_1"]) {
        const el = document.getElementById(id);
        if (el) text += el.textContent;
    }
    if (!text) text = (document.body?.textContent || "").substring(0, 50000);

    // Date First Available
    const dp = [
        /Date\s*First\s*Available[:\s]*([A-Z][a-z]+\s+\d{1,2},?\s+\d{4})/i,
        /Date\s*First\s*Available[:\s]*(\d{1,2}\s+[A-Z][a-z.]+\s+\d{4})/i,
        /Date\s*First\s*Available[:\s]*(\d{1,2}[\/\-]\d{1,2}[\/\-]\d{4})/i,
    ];
    for (const p of dp) { const m = text.match(p); if (m) { r.date_first_available = m[1].trim(); break; } }

    // BSR
    const bm = text.match(/Best\s*Sellers\s*Rank[:\s]*#?([\d,]+)/i);
    if (bm) r.bsr = parseInt(bm[1].replace(/,/g, ""));
    const cm = text.match(/Best\s*Sellers\s*Rank[^\n]*in\s+([^(\n]+)/i);
    if (cm) r.bsr_category = cm[1].trim();

    // Seller
    const byBox = document.getElementById("tabular-buybox");
    const merchant = document.getElementById("merchant-info");
    let sellerText = (byBox || merchant || {}).textContent || "";
    const sm = sellerText.match(/(?:Sold|Ships?)\s+(?:by|from)[:\s]*([^\n]+)/i);
    if (sm) {
        r.seller = sm[1].trim().substring(0, 100);
        if (/merch\s+on\s+demand/i.test(r.seller)) r.is_merch_seller = true;
    }

    // Brand
    const brandEl = document.getElementById("bylineInfo");
    if (brandEl) {
        const bt = brandEl.textContent.trim();
        const bm2 = bt.match(/(?:Brand|Visit the|Visit)\s*:?\s*(.+?)\s*(?:Store|$)/i);
        r.brand = bm2 ? bm2[1].trim() : bt.substring(0, 80);
    }

    // Merch description pattern
    if (text.includes("Lightweight, Classic fit") && text.includes("Double-needle sleeve")) {
        r.is_merch_desc = true;
    }

    return JSON.stringify(r);
}"""

JS_BSR = r"""() => {
    let text = "";
    for (const id of ["detailBullets_feature_div", "productDetails_detailBullets_sections1"]) {
        const el = document.getElementById(id);
        if (el) text += el.textContent;
    }
    if (!text) text = (document.body?.textContent || "").substring(0, 50000);
    const bm = text.match(/Best\s*Sellers\s*Rank[:\s]*#?([\d,]+)/i);
    const bsr = bm ? parseInt(bm[1].replace(/,/g, "")) : null;
    const cm = text.match(/Best\s*Sellers\s*Rank[^\n]*in\s+([^(\n]+)/i);
    const cat = cm ? cm[1].trim() : null;
    return JSON.stringify({bsr, category: cat});
}"""


class ScraperEngine:
    """OpenClaw-based Amazon scraper with self-healing."""

    def __init__(self, profile: str = None):
        self.api_url = OPENCLAW_API_URL
        self.api_token = OPENCLAW_API_TOKEN
        self.profile = profile or OPENCLAW_PROFILE

    def _call(self, action: str, data: dict = None, timeout: int = 60) -> str:
        """Low-level OpenClaw API call with circuit breaker."""
        if circuit.is_open and action != "status":
            raise ScraperError("Circuit breaker OPEN")

        url = f"{self.api_url}/openclaw/{action}"
        headers = {
            "Authorization": f"Bearer {self.api_token}",
            "Content-Type": "application/json",
        }
        payload = data or {}
        payload["profile"] = self.profile
        try:
            resp = requests.post(url, json=payload, headers=headers, timeout=timeout)
            result = resp.json()
            if not result.get("success"):
                stderr = result.get("stderr", "")
                if "captcha" in stderr.lower():
                    circuit.failure(is_captcha=True)
                    raise CaptchaError(f"CAPTCHA: {stderr[:200]}")
                circuit.failure()
                raise ScraperError(f"OpenClaw: {stderr or result.get('error', 'unknown')}")
            circuit.success()
            return result.get("stdout", "").strip()
        except requests.Timeout:
            circuit.failure()
            raise ScraperError(f"Timeout ({timeout}s): {action}")
        except requests.ConnectionError as e:
            circuit.failure()
            raise ScraperError(f"Connection error: {e}")

    def _parse_json(self, raw: str):
        """Safely parse double-serialized JSON from evaluate."""
        if not raw:
            return []
        try:
            data = json.loads(raw)
            if isinstance(data, str):
                data = json.loads(data)
            return data
        except (json.JSONDecodeError, TypeError):
            return []

    def navigate(self, url: str) -> str:
        return self._call("navigate", {"url": url})

    def evaluate(self, js: str) -> str:
        return self._call("evaluate", {"fn": js})

    # ── Search & Extract ──────────────────────────────────────

    def search_products(
        self, keyword: str, marketplace: str = "com",
        max_pages: int = 2, sort_newest: bool = False,
        seller_filter: bool = False,
    ) -> tuple[list[Product], int]:
        """Search Amazon and extract products. Returns (products, competition_count)."""
        mp = MARKETPLACES[marketplace]
        url = f"{mp['search_base']}?k={keyword.replace(' ', '+')}&i={mp['category']}"
        if sort_newest:
            url += "&s=date-desc-rank"
        if seller_filter:
            url += f"&rh=p_6%3A{mp['seller_id']}"

        all_products = []
        competition = 0

        for page in range(1, max_pages + 1):
            purl = url if page == 1 else f"{url}&page={page}"
            logger.info(f"[SB] Search p{page}: {purl[:90]}")

            try:
                def _do_page():
                    self.navigate(purl)
                    time.sleep(PAGE_DELAY)
                    return self.evaluate(JS_EXTRACT_PRODUCTS)

                raw = retry_with_backoff(_do_page, max_retries=2)
                parsed = self._parse_json(raw)
                if not isinstance(parsed, list) or not parsed:
                    break

                if page == 1:
                    comp_raw = self.evaluate(JS_COMPETITION_COUNT)
                    comp_val = self._parse_json(comp_raw) if comp_raw else "0"
                    if isinstance(comp_val, str):
                        competition = int(comp_val) if comp_val.isdigit() else 0

                for pd in parsed:
                    purl_fix = pd.get("product_url", "")
                    if purl_fix and not purl_fix.startswith("http"):
                        purl_fix = f"https://www.{mp['domain']}{purl_fix}"

                    # Preliminary Merch check from search results
                    merch_signals = []
                    price = pd.get("price")
                    if price and MERCH_PRICE_MIN <= price <= MERCH_PRICE_MAX:
                        merch_signals.append(MerchSignal.PRICE)

                    disc = "newest" if sort_newest else ("new_on_amazon" if pd.get("is_new") else "search")

                    all_products.append(Product(
                        asin=pd["asin"],
                        marketplace=marketplace,
                        title=pd.get("title", ""),
                        price=price,
                        currency=mp["currency"],
                        rating=pd.get("rating"),
                        review_count=pd.get("review_count"),
                        bought_past_month=pd.get("bought_past_month"),
                        image_url=pd.get("image_url"),
                        product_url=purl_fix,
                        is_merch=bool(merch_signals),
                        merch_signals=[s.value for s in merch_signals],
                        discovery_source=disc,
                        keywords=[keyword],
                        competition_count=competition,
                    ))

                logger.info(f"[SB] p{page}: {len(parsed)} products")
            except (ScraperError, CaptchaError) as e:
                logger.warning(f"[SB] p{page} failed: {e}")
                break

        # Dedup
        seen = set()
        unique = [p for p in all_products if p.asin not in seen and not seen.add(p.asin)]
        return unique, competition

    def discover_filters(
        self, keyword: str, marketplace: str = "com",
        sort_newest: bool = True, seller_filter: bool = True,
    ) -> dict[str, list[dict]]:
        """Discover available sidebar filters. Returns {section: [{name, url}]}."""
        mp = MARKETPLACES[marketplace]
        url = f"{mp['search_base']}?k={keyword.replace(' ', '+')}&i={mp['category']}"
        if sort_newest:
            url += "&s=date-desc-rank"
        if seller_filter:
            url += f"&rh=p_6%3A{mp['seller_id']}"

        logger.info(f"[SB] Discovering filters: {url[:90]}")
        self.navigate(url)
        time.sleep(PAGE_DELAY + 1)

        raw = self.evaluate(JS_SIDEBAR_FILTERS)
        filters = self._parse_json(raw)
        if not isinstance(filters, list):
            return {}

        by_section: dict[str, list[dict]] = {}
        for f in filters:
            sec = f.get("section", "Unknown")
            by_section.setdefault(sec, []).append({"name": f["name"], "url": f["url"]})

        logger.info(f"[SB] Filters: {sum(len(v) for v in by_section.values())} in {len(by_section)} sections")
        return by_section

    def scrape_filter(
        self, filter_url: str, marketplace: str = "com",
        max_pages: int = 2, filter_name: str = "", filter_section: str = "",
    ) -> list[Product]:
        """Scrape products from a specific filter URL."""
        mp = MARKETPLACES[marketplace]
        products = []

        for page in range(1, max_pages + 1):
            purl = filter_url if page == 1 else f"{filter_url}&page={page}"
            try:
                self.navigate(purl)
                time.sleep(PAGE_DELAY)
                raw = self.evaluate(JS_EXTRACT_PRODUCTS)
                parsed = self._parse_json(raw)
                if not isinstance(parsed, list) or not parsed:
                    break

                for pd in parsed:
                    purl_fix = pd.get("product_url", "")
                    if purl_fix and not purl_fix.startswith("http"):
                        purl_fix = f"https://www.{mp['domain']}{purl_fix}"

                    merch_signals = []
                    price = pd.get("price")
                    if price and MERCH_PRICE_MIN <= price <= MERCH_PRICE_MAX:
                        merch_signals.append(MerchSignal.PRICE)

                    disc = f"filter:{filter_section}/{filter_name}" if filter_section else f"filter:{filter_name}"
                    products.append(Product(
                        asin=pd["asin"], marketplace=marketplace,
                        title=pd.get("title", ""), price=price,
                        currency=mp["currency"], rating=pd.get("rating"),
                        review_count=pd.get("review_count"),
                        bought_past_month=pd.get("bought_past_month"),
                        image_url=pd.get("image_url"), product_url=purl_fix,
                        is_merch=bool(merch_signals),
                        merch_signals=[s.value for s in merch_signals],
                        discovery_source=disc,
                        keywords=[f"{filter_section}:{filter_name}"],
                    ))
                logger.info(f"[SB] Filter '{filter_name}' p{page}: {len(parsed)}")
            except (ScraperError, CaptchaError) as e:
                logger.warning(f"[SB] Filter '{filter_name}' p{page} fail: {e}")
                break

        seen = set()
        return [p for p in products if p.asin not in seen and not seen.add(p.asin)]

    def enrich_product(self, asin: str, marketplace: str = "com") -> dict:
        """Get full details from product page: BSR, date, seller, brand, Merch detection."""
        mp = MARKETPLACES[marketplace]
        url = f"https://www.{mp['domain']}/dp/{asin}"

        try:
            self.navigate(url)
            time.sleep(3)

            raw = self.evaluate(JS_PRODUCT_DETAILS)
            details = self._parse_json(raw)
            if not isinstance(details, dict):
                return {}

            # Parse date
            if details.get("date_first_available"):
                details["date_first_available"] = self._parse_date(details["date_first_available"])

            # Aggregate Merch signals
            signals = []
            if details.get("is_merch_logo"):
                signals.append(MerchSignal.LOGO.value)
            if details.get("is_merch_seller"):
                signals.append(MerchSignal.SELLER.value)
            if details.get("is_merch_desc"):
                signals.append(MerchSignal.DESCRIPTION.value)
            details["merch_signals"] = signals
            details["is_merch"] = len(signals) > 0

            return details
        except Exception as e:
            logger.warning(f"[SB] Enrich {asin} fail: {e}")
            return {}

    @staticmethod
    def _parse_date(s: str) -> Optional[str]:
        """Parse Amazon date formats → YYYY-MM-DD."""
        for fmt in ["%B %d, %Y", "%B %d %Y", "%d %B %Y", "%d %b. %Y",
                     "%d %b %Y", "%m/%d/%Y", "%d/%m/%Y"]:
            try:
                return datetime.strptime(s.strip(), fmt).strftime("%Y-%m-%d")
            except ValueError:
                continue
        return None


class ScraperError(Exception):
    pass


class CaptchaError(ScraperError):
    pass
