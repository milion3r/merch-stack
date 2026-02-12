"""Klient OpenClaw — HTTP API wrapper do OpenClaw CLI przez PyInvoke."""
import json
import re
import time
import logging
from typing import Optional

from .config import RATE_LIMITS, MARKETPLACES
from .models import Product

logger = logging.getLogger(__name__)


class CircuitBreaker:
    """Prosty circuit breaker — zatrzymuje requesty po zbyt wielu błędach."""
    def __init__(self, failure_threshold: int = 3, recovery_sec: int = 300):
        self.failure_threshold = failure_threshold
        self.recovery_sec = recovery_sec
        self._failures = 0
        self._last_failure_time = 0.0
        self._state = "closed"  # closed=ok, open=blocking, half_open=testing

    @property
    def is_open(self) -> bool:
        if self._state == "open":
            if time.time() - self._last_failure_time > self.recovery_sec:
                self._state = "half_open"
                return False
            return True
        return False

    def record_success(self):
        self._failures = 0
        self._state = "closed"

    def record_failure(self, is_captcha: bool = False):
        self._failures += 1
        self._last_failure_time = time.time()
        if is_captcha or self._failures >= self.failure_threshold:
            self._state = "open"
            wait = self.recovery_sec * (2 if is_captcha else 1)
            logger.warning(f"Circuit OPEN — czekam {wait}s (failures={self._failures}, captcha={is_captcha})")


# Global circuit breaker shared across calls within same worker process
_circuit = CircuitBreaker(failure_threshold=3, recovery_sec=300)

# JavaScript do ekstrakcji produktów z wyników wyszukiwania Amazon
EXTRACT_PRODUCTS_JS = """() => {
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
            const m = priceEl.textContent.match(/([\\d,.]+)/);
            if (m) price = parseFloat(m[1].replace(",", ""));
        }
        
        let rating = null;
        if (ratingEl) {
            const m = ratingEl.textContent.match(/([\\d.]+)/);
            if (m) rating = parseFloat(m[1]);
        }
        
        let reviews = null;
        const spans = item.querySelectorAll("span");
        let boughtPastMonth = null;
        let isNewOnAmazon = false;
        for (const sp of spans) {
            const t = sp.textContent.trim();
            const rm = t.match(/^\\((([\\d,.]+)[KkMm]?)\\)$/);
            if (rm) {
                let val = rm[1].replace(/,/g, "");
                if (val.match(/[Kk]$/)) val = parseFloat(val) * 1000;
                else if (val.match(/[Mm]$/)) val = parseFloat(val) * 1000000;
                reviews = parseInt(val);
            }
            // "1K+ bought in past month" / "50+ bought in past month"
            const bm = t.match(/^([\\d,.]+[KkMm]?)\\+?\\s+bought\\s+in\\s+past\\s+month/i);
            if (bm) {
                let val = bm[1].replace(/,/g, "");
                if (val.match(/[Kk]$/i)) val = parseFloat(val) * 1000;
                else if (val.match(/[Mm]$/i)) val = parseFloat(val) * 1000000;
                boughtPastMonth = parseInt(val);
            }
            // "New on Amazon in past month" badge
            if (/new\\s+on\\s+amazon/i.test(t)) {
                isNewOnAmazon = true;
            }
        }
        
        const href = linkEl ? linkEl.getAttribute("href") : null;
        const url = href ? (href.startsWith("http") ? href : origin + href) : null;
        products.push({
            asin: asin,
            title: item.querySelector("h2 span")?.textContent?.trim() || "",
            price: price,
            rating: rating,
            review_count: reviews,
            bought_past_month: boughtPastMonth,
            is_new_on_amazon: isNewOnAmazon,
            image_url: imgEl?.src || null,
            product_url: url
        });
    });
    return JSON.stringify(products);
}"""

EXTRACT_COMPETITION_JS = """() => {
    const el = document.querySelector('[data-component-type="s-result-info-bar"] span')
        || document.querySelector(".a-section .a-spacing-small .a-spacing-top-small span");
    if (!el) return "0";
    const text = el.textContent || "";
    const m = text.match(/of\\s+(?:over\\s+)?([\\d,]+)/i);
    return m ? m[1].replace(/,/g, "") : "0";
}"""

EXTRACT_BSR_JS = """() => {
    // Szukaj BSR w detailBullets lub productDetails
    const bullets = document.getElementById("detailBullets_feature_div");
    const table = document.getElementById("productDetails_detailBullets_sections1");
    let text = "";
    if (bullets) text = bullets.textContent;
    else if (table) text = table.textContent;
    else text = document.body?.textContent?.substring(0, 50000) || "";
    
    const m = text.match(/Best\\s*Sellers\\s*Rank[:\\s]*#?([\\d,]+)/i);
    const bsr = m ? parseInt(m[1].replace(/,/g, "")) : null;
    
    let category = null;
    const cm = text.match(/Best\\s*Sellers\\s*Rank[^\\n]*in\\s+([^(\\n]+)/i);
    if (cm) category = cm[1].trim();
    
    return JSON.stringify({bsr: bsr, category: category});
}"""

# Wyciągnij Date First Available, seller, brand ze strony produktu
EXTRACT_PRODUCT_DETAILS_JS = """() => {
    const result = {date_first_available: null, seller: null, brand: null, is_merch: false};
    
    // Szukaj w detailBullets i productDetails
    const bullets = document.getElementById("detailBullets_feature_div");
    const table = document.getElementById("productDetails_detailBullets_sections1");
    const techTable = document.getElementById("productDetails_techSpec_section_1");
    let text = "";
    if (bullets) text += bullets.textContent;
    if (table) text += table.textContent;
    if (techTable) text += techTable.textContent;
    if (!text) text = document.body?.textContent?.substring(0, 50000) || "";
    
    // Date First Available — różne formaty: "January 1, 2024", "1 Jan. 2024", "01/01/2024"
    const datePatterns = [
        /Date\\s*First\\s*Available[:\\s]*([A-Z][a-z]+\\s+\\d{1,2},?\\s+\\d{4})/i,
        /Date\\s*First\\s*Available[:\\s]*(\\d{1,2}\\s+[A-Z][a-z.]+\\s+\\d{4})/i,
        /Date\\s*First\\s*Available[:\\s]*(\\d{1,2}[\\/\\-]\\d{1,2}[\\/\\-]\\d{4})/i,
    ];
    for (const pat of datePatterns) {
        const dm = text.match(pat);
        if (dm) { result.date_first_available = dm[1].trim(); break; }
    }
    
    // Seller / Sold by
    const byBox = document.getElementById("tabular-buybox");
    const merchantEl = document.getElementById("merchant-info");
    let sellerText = "";
    if (byBox) sellerText = byBox.textContent;
    else if (merchantEl) sellerText = merchantEl.textContent;
    
    const sm = sellerText.match(/(?:Sold|Ships?)\\s+(?:by|from)[:\\s]*([^\\n]+)/i);
    if (sm) result.seller = sm[1].trim().substring(0, 100);
    
    // Brand
    const brandRow = document.getElementById("bylineInfo");
    if (brandRow) {
        const bt = brandRow.textContent.trim();
        const bm = bt.match(/(?:Brand|Visit the|Visit)\\s*:?\\s*(.+?)\\s*(?:Store|$)/i);
        result.brand = bm ? bm[1].trim() : bt.substring(0, 80);
    }
    
    // Is Merch by Amazon? (seller=Amazon.com + brand patterns)
    const sellerLower = (result.seller || "").toLowerCase();
    const brandLower = (result.brand || "").toLowerCase();
    if (sellerLower.includes("amazon.com") || sellerLower.includes("amazon.co.uk")) {
        // Amazon is seller — likely Merch
        result.is_merch = true;
    }
    // Additional Merch signals: "Solid Gold Bomb", generic brand patterns
    if (text.includes("Lightweight, Classic fit") && text.includes("Double-needle sleeve")) {
        result.is_merch = true;  // Standardowy opis Merch t-shirt
    }
    
    return JSON.stringify(result);
}"""

# Wyciągnij filtry z sidebara Amazon (sekcja + nazwa + URL)
# Nagłówki sekcji: span.puis-bold-weigh*, filtry: a > span (bez bold)
EXTRACT_SIDEBAR_FILTERS_JS = r"""() => {
    const sidebar = document.getElementById("s-refinements");
    if (!sidebar) return JSON.stringify([]);

    const filters = [];
    let currentSection = "Unknown";

    // Walk through ALL elements in sidebar in DOM order
    const allEls = sidebar.querySelectorAll("*");
    for (const el of allEls) {
        const tag = el.tagName.toLowerCase();
        const cls = (el.className || "").toString();

        // Detect section heading: span with puis-bold-weigh class
        if (tag === "span" && cls.includes("puis-bold-weigh")) {
            let directText = "";
            for (const n of el.childNodes) {
                if (n.nodeType === 3) directText += n.textContent.trim();
            }
            if (directText && directText.length > 1 && directText.length < 60) {
                currentSection = directText;
            }
            continue;
        }

        // Detect filter link: <a> with href containing /s? or /s/
        if (tag === "a") {
            const href = el.getAttribute("href");
            if (!href || (!href.includes("/s?") && !href.includes("/s/"))) continue;

            // Get visible filter name from span inside link
            let name = "";
            const spans = el.querySelectorAll("span:not(.a-offscreen)");
            for (const sp of spans) {
                const t = sp.textContent.trim();
                if (t && t.length > 1 && !t.includes("$") && !/^\d+$/.test(t)) {
                    name = t;
                    break;
                }
            }
            if (!name) name = el.textContent.trim();
            // Clean: remove counts like "(123)" and trailing whitespace
            name = name.replace(/\s*\(\d[\d,]*\)\s*$/, "").trim();
            if (!name || name.length < 2 || name.length > 80) continue;
            // Skip navigation/utility links
            if (/^(Clear|See\s+more|See\s+Less|Any\s|Cancel|Go\b|Submit)/i.test(name)) continue;
            // Skip "& Up" (star ratings)
            if (/^&\s*Up$/i.test(name)) continue;

            const url = href.startsWith("http")
                ? href
                : window.location.origin + href;

            filters.push({section: currentSection, name: name, url: url});
        }
    }

    // Deduplicate by section+name
    const seen = new Set();
    return JSON.stringify(filters.filter(f => {
        const key = f.section + "|" + f.name;
        if (seen.has(key)) return false;
        seen.add(key);
        return true;
    }));
}"""

# Wyciągnij produkty z Movers & Shakers page
EXTRACT_MOVERS_JS = """() => {
    const items = document.querySelectorAll("#zg-ordered-list li, .zg-item-immersion");
    const products = [];
    items.forEach(item => {
        const linkEl = item.querySelector("a.a-link-normal[href*='/dp/']")
            || item.querySelector("a[href*='/dp/']");
        if (!linkEl) return;
        
        const href = linkEl.getAttribute("href");
        const asinMatch = href.match(/\\/dp\\/([A-Z0-9]{10})/);
        if (!asinMatch) return;
        
        const titleEl = item.querySelector(".p13n-sc-truncate, ._cDEzb_p13n-sc-css-line-clamp-1_1Fn1y, .a-truncate-full, span.a-size-small");
        const priceEl = item.querySelector(".a-price .a-offscreen, ._cDEzb_p13n-sc-price_3mJ9Z");
        const rankChangeEl = item.querySelector(".zg-bdg-text, .a-badge-text, .zg-percent-change");
        const imgEl = item.querySelector("img");
        
        let price = null;
        if (priceEl) {
            const m = priceEl.textContent.match(/([\\d,.]+)/);
            if (m) price = parseFloat(m[1].replace(",", ""));
        }
        
        let rankChange = null;
        if (rankChangeEl) {
            const rc = rankChangeEl.textContent.trim();
            const rcm = rc.match(/([\\d,]+)%/);
            if (rcm) rankChange = parseInt(rcm[1].replace(/,/g, ""));
        }
        
        products.push({
            asin: asinMatch[1],
            title: titleEl?.textContent?.trim() || "",
            price: price,
            rank_change_pct: rankChange,
            image_url: imgEl?.src || null,
            product_url: window.location.origin + href.split("?")[0]
        });
    });
    return JSON.stringify(products);
}"""


class OpenClawClient:
    """Wrapper HTTP API do OpenClaw CLI."""

    def __init__(self, api_url: str = None, api_token: str = None):
        from .config import PYINVOKE_API_URL, PYINVOKE_API_TOKEN
        self.api_url = api_url or PYINVOKE_API_URL
        self.api_token = api_token or PYINVOKE_API_TOKEN
        self._limits = RATE_LIMITS["openclaw"]

    def _safe_json_parse(self, raw: str):
        """Parse JSON z evaluate — obsługuje podwójną serializację i None."""
        if not raw:
            return []
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, str):
                parsed = json.loads(parsed)
            return parsed
        except (json.JSONDecodeError, TypeError):
            return []

    def _api_call(self, action: str, data: dict = None, timeout: int = 60) -> str:
        """Call PyInvoke API endpoint for OpenClaw."""
        import requests

        if _circuit.is_open and action != "status":
            raise OpenClawError("Circuit breaker OPEN — zbyt wiele błędów, czekam na recovery")

        url = f"{self.api_url}/openclaw/{action}"
        headers = {"Authorization": f"Bearer {self.api_token}", "Content-Type": "application/json"}
        try:
            resp = requests.post(url, json=data or {}, headers=headers, timeout=timeout)
            result = resp.json()
            if not result.get("success"):
                stderr = result.get("stderr", "")
                if "captcha" in stderr.lower():
                    _circuit.record_failure(is_captcha=True)
                    raise CaptchaError(f"CAPTCHA: {stderr}")
                _circuit.record_failure()
                raise OpenClawError(f"OpenClaw error: {stderr or result.get('error', 'unknown')}")
            _circuit.record_success()
            return result.get("stdout", "").strip()
        except requests.Timeout:
            _circuit.record_failure()
            raise OpenClawError(f"API timeout ({timeout}s): {action}")
        except requests.ConnectionError as e:
            _circuit.record_failure()
            raise OpenClawError(f"Cannot reach PyInvoke API: {e}")

    def navigate(self, url: str) -> str:
        return self._api_call("navigate", {"url": url})

    def evaluate(self, fn: str) -> str:
        return self._api_call("evaluate", {"fn": fn})

    def snapshot(self, efficient: bool = True) -> str:
        return self._api_call("snapshot", {"efficient": efficient})

    def status(self) -> dict:
        raw = self._api_call("status")
        result = {}
        for line in raw.split("\n"):
            if ": " in line:
                k, v = line.split(": ", 1)
                result[k.strip()] = v.strip()
        return result

    def search_products(self, keyword: str, marketplace: str = "com",
                        max_pages: int = 3) -> list[Product]:
        """Scrape wyników wyszukiwania Amazon. Zwraca listę produktów."""
        mp_config = MARKETPLACES.get(marketplace, MARKETPLACES["com"])
        base = mp_config["search_base"]
        cat = mp_config["category_filter"]
        currency = mp_config["currency"]

        url = f"{base}?k={keyword.replace(' ', '+')}&i={cat}"
        all_products = []
        competition_count = 0

        for page in range(1, max_pages + 1):
            page_url = url if page == 1 else f"{url}&page={page}"
            logger.info(f"[OpenClaw] Scraping page {page}: {page_url[:80]}")

            try:
                self.navigate(page_url)
                time.sleep(self._limits["page_delay"])

                # Wyciągnij produkty
                raw = self.evaluate(EXTRACT_PRODUCTS_JS)
                # OpenClaw evaluate zwraca podwójnie serializowany JSON
                parsed = json.loads(raw)
                if isinstance(parsed, str):
                    parsed = json.loads(parsed)
                products_data = parsed

                # Competition count (tylko strona 1)
                if page == 1:
                    comp_raw = self.evaluate(EXTRACT_COMPETITION_JS)
                    comp_val = json.loads(comp_raw) if comp_raw.startswith('"') else comp_raw
                    if isinstance(comp_val, str):
                        comp_val = comp_val.strip()
                    competition_count = int(comp_val) if str(comp_val).isdigit() else 0

                for pd in products_data:
                    if pd.get("product_url") and not pd["product_url"].startswith("http"):
                        pd["product_url"] = f"https://www.{mp_config['domain']}{pd['product_url']}"

                    disc = "new_on_amazon" if pd.get("is_new_on_amazon") else "search"
                    all_products.append(Product(
                        asin=pd["asin"],
                        marketplace=marketplace,
                        title=pd.get("title", ""),
                        price=pd.get("price"),
                        currency=currency,
                        rating=pd.get("rating"),
                        review_count=pd.get("review_count"),
                        bought_past_month=pd.get("bought_past_month"),
                        image_url=pd.get("image_url"),
                        product_url=pd.get("product_url"),
                        source="openclaw",
                        keywords=[keyword],
                        discovery_source=disc,
                    ))

                logger.info(f"[OpenClaw] Page {page}: {len(products_data)} products")

            except (OpenClawError, CaptchaError) as e:
                logger.warning(f"[OpenClaw] Page {page} failed: {e}")
                break
            except json.JSONDecodeError as e:
                logger.warning(f"[OpenClaw] JSON parse error page {page}: {e}")
                break

        # Deduplikacja po ASIN
        seen = set()
        unique = []
        for p in all_products:
            if p.asin not in seen:
                seen.add(p.asin)
                unique.append(p)

        return unique

    def get_product_bsr(self, asin: str, marketplace: str = "com") -> Optional[dict]:
        """Pobierz BSR z product page."""
        domain = MARKETPLACES.get(marketplace, MARKETPLACES["com"])["domain"]
        url = f"https://www.{domain}/dp/{asin}"

        try:
            self.navigate(url)
            time.sleep(3)
            raw = self.evaluate(EXTRACT_BSR_JS)
            parsed = json.loads(raw)
            if isinstance(parsed, str):
                parsed = json.loads(parsed)
            return parsed
        except Exception as e:
            logger.warning(f"[OpenClaw] BSR fetch failed for {asin}: {e}")
            return None

    def get_competition_count(self, keyword: str, marketplace: str = "com") -> int:
        """Pobierz liczbę wyników dla keyword."""
        mp_config = MARKETPLACES.get(marketplace, MARKETPLACES["com"])
        url = f"{mp_config['search_base']}?k={keyword.replace(' ', '+')}&i={mp_config['category_filter']}"

        self.navigate(url)
        time.sleep(3)
        raw = self.evaluate(EXTRACT_COMPETITION_JS)
        val = json.loads(raw) if raw.startswith('"') else raw
        if isinstance(val, str):
            val = val.strip()
        return int(val) if str(val).isdigit() else 0

    def search_newest(self, keyword: str, marketplace: str = "com",
                      max_pages: int = 2) -> list[Product]:
        """Szukaj najnowszych produktów (sort by date-desc-rank)."""
        mp_config = MARKETPLACES.get(marketplace, MARKETPLACES["com"])
        base = mp_config["search_base"]
        cat = mp_config["category_filter"]
        currency = mp_config["currency"]

        url = f"{base}?k={keyword.replace(' ', '+')}&i={cat}&s=date-desc-rank"
        all_products = []

        for page in range(1, max_pages + 1):
            page_url = url if page == 1 else f"{url}&page={page}"
            logger.info(f"[OpenClaw] Newest page {page}: {page_url[:80]}")

            try:
                self.navigate(page_url)
                time.sleep(self._limits["page_delay"])

                raw = self.evaluate(EXTRACT_PRODUCTS_JS)
                parsed = json.loads(raw)
                if isinstance(parsed, str):
                    parsed = json.loads(parsed)

                for pd in parsed:
                    if pd.get("product_url") and not pd["product_url"].startswith("http"):
                        pd["product_url"] = f"https://www.{mp_config['domain']}{pd['product_url']}"

                    all_products.append(Product(
                        asin=pd["asin"],
                        marketplace=marketplace,
                        title=pd.get("title", ""),
                        price=pd.get("price"),
                        currency=currency,
                        rating=pd.get("rating"),
                        review_count=pd.get("review_count"),
                        bought_past_month=pd.get("bought_past_month"),
                        image_url=pd.get("image_url"),
                        product_url=pd.get("product_url"),
                        source="openclaw",
                        keywords=[keyword],
                        discovery_source="newest",
                    ))
                logger.info(f"[OpenClaw] Newest page {page}: {len(parsed)} products")
            except (OpenClawError, CaptchaError) as e:
                logger.warning(f"[OpenClaw] Newest page {page} failed: {e}")
                break
            except json.JSONDecodeError as e:
                logger.warning(f"[OpenClaw] JSON parse error: {e}")
                break

        # Deduplikacja
        seen = set()
        return [p for p in all_products if p.asin not in seen and not seen.add(p.asin)]

    def scrape_movers_shakers(self, marketplace: str = "com") -> list[Product]:
        """Scrape Movers & Shakers — produkty z największym wzrostem sprzedaży (24h)."""
        domain = MARKETPLACES.get(marketplace, MARKETPLACES["com"])["domain"]
        currency = MARKETPLACES.get(marketplace, MARKETPLACES["com"])["currency"]
        url = f"https://www.{domain}/gp/movers-and-shakers/fashion/"
        logger.info(f"[OpenClaw] Movers & Shakers: {url}")

        try:
            self.navigate(url)
            time.sleep(self._limits["page_delay"] + 2)

            raw = self.evaluate(EXTRACT_MOVERS_JS)
            parsed = json.loads(raw)
            if isinstance(parsed, str):
                parsed = json.loads(parsed)

            products = []
            for pd in parsed:
                products.append(Product(
                    asin=pd["asin"],
                    marketplace=marketplace,
                    title=pd.get("title", ""),
                    price=pd.get("price"),
                    currency=currency,
                    image_url=pd.get("image_url"),
                    product_url=pd.get("product_url"),
                    source="openclaw",
                    discovery_source="movers_shakers",
                ))
            logger.info(f"[OpenClaw] Movers: {len(products)} products")
            return products
        except Exception as e:
            logger.warning(f"[OpenClaw] Movers & Shakers failed: {e}")
            return []

    def enrich_product_details(self, asin: str, marketplace: str = "com") -> dict:
        """Pobierz Date First Available, seller, brand, is_merch ze strony produktu."""
        domain = MARKETPLACES.get(marketplace, MARKETPLACES["com"])["domain"]
        url = f"https://www.{domain}/dp/{asin}"

        try:
            self.navigate(url)
            time.sleep(3)

            result = {}

            # BSR (istniejący extractor)
            try:
                bsr_raw = self.evaluate(EXTRACT_BSR_JS)
                if bsr_raw:
                    bsr_data = json.loads(bsr_raw)
                    if isinstance(bsr_data, str):
                        bsr_data = json.loads(bsr_data)
                    if isinstance(bsr_data, dict):
                        result.update(bsr_data)
            except (json.JSONDecodeError, TypeError):
                pass

            # Detale produktu (nowy extractor)
            try:
                details_raw = self.evaluate(EXTRACT_PRODUCT_DETAILS_JS)
                if details_raw:
                    details = json.loads(details_raw)
                    if isinstance(details, str):
                        details = json.loads(details)
                    if isinstance(details, dict):
                        result.update(details)
            except (json.JSONDecodeError, TypeError):
                pass

            # Parse date string → YYYY-MM-DD
            if result.get("date_first_available"):
                result["date_first_available"] = self._parse_date(result["date_first_available"])

            return result
        except Exception as e:
            logger.warning(f"[OpenClaw] Enrich failed for {asin}: {e}")
            return {}

    def discover_filters(
        self, keyword: str, marketplace: str = "com",
        sort_newest: bool = True, seller_amazon: bool = True,
    ) -> list[dict]:
        """Odkryj dostępne filtry z sidebara Amazon dla danego searcha.
        
        Returns list of {section, name, url} dicts grouped by filter section.
        """
        from .config import AMAZON_SELLER_IDS
        mp_config = MARKETPLACES.get(marketplace, MARKETPLACES["com"])
        base = mp_config["search_base"]
        cat = mp_config["category_filter"]

        url = f"{base}?k={keyword.replace(' ', '+')}&i={cat}"
        if sort_newest:
            url += "&s=date-desc-rank"
        if seller_amazon:
            sid = AMAZON_SELLER_IDS.get(marketplace, AMAZON_SELLER_IDS["com"])
            url += f"&rh=p_6%3A{sid}"

        logger.info(f"[OpenClaw] Discovering filters: {url[:100]}")
        self.navigate(url)
        time.sleep(self._limits["page_delay"] + 1)

        raw = self.evaluate(EXTRACT_SIDEBAR_FILTERS_JS)
        filters = self._safe_json_parse(raw)
        if not isinstance(filters, list):
            filters = []

        logger.info(f"[OpenClaw] Found {len(filters)} filter options")
        return filters

    def scrape_filter_url(
        self, filter_url: str, marketplace: str = "com",
        max_pages: int = 3, filter_name: str = "",
        filter_section: str = "",
    ) -> list[Product]:
        """Scrapuj produkty z konkretnego URL filtra Amazon.
        
        filter_url: pełny URL z sidebara (zawiera już rh= parametry)
        """
        mp_config = MARKETPLACES.get(marketplace, MARKETPLACES["com"])
        currency = mp_config["currency"]
        all_products = []

        for page in range(1, max_pages + 1):
            page_url = filter_url if page == 1 else f"{filter_url}&page={page}"
            logger.info(f"[OpenClaw] Filter '{filter_name}' p{page}: {page_url[:90]}")

            try:
                self.navigate(page_url)
                time.sleep(self._limits["page_delay"])

                raw = self.evaluate(EXTRACT_PRODUCTS_JS)
                parsed = self._safe_json_parse(raw)
                if not isinstance(parsed, list):
                    break

                if not parsed:
                    logger.info(f"[OpenClaw] Filter '{filter_name}' p{page}: 0 products, stopping")
                    break

                for pd in parsed:
                    if pd.get("product_url") and not pd["product_url"].startswith("http"):
                        pd["product_url"] = f"https://www.{mp_config['domain']}{pd['product_url']}"

                    # discovery_source = "filter:{section}/{name}"
                    disc = f"filter:{filter_section}/{filter_name}" if filter_section else f"filter:{filter_name}"

                    all_products.append(Product(
                        asin=pd["asin"],
                        marketplace=marketplace,
                        title=pd.get("title", ""),
                        price=pd.get("price"),
                        currency=currency,
                        rating=pd.get("rating"),
                        review_count=pd.get("review_count"),
                        bought_past_month=pd.get("bought_past_month"),
                        image_url=pd.get("image_url"),
                        product_url=pd.get("product_url"),
                        source="openclaw",
                        keywords=[f"graphic t shirt|{filter_name}"],
                        discovery_source=disc,
                    ))
                logger.info(f"[OpenClaw] Filter '{filter_name}' p{page}: {len(parsed)} products")
            except (OpenClawError, CaptchaError) as e:
                logger.warning(f"[OpenClaw] Filter '{filter_name}' p{page} failed: {e}")
                break
            except json.JSONDecodeError as e:
                logger.warning(f"[OpenClaw] JSON error: {e}")
                break

        # Dedup
        seen = set()
        return [p for p in all_products if p.asin not in seen and not seen.add(p.asin)]

    @staticmethod
    def _parse_date(date_str: str) -> Optional[str]:
        """Parse różne formaty daty Amazon → YYYY-MM-DD."""
        from datetime import datetime
        formats = [
            "%B %d, %Y",      # January 1, 2024
            "%B %d %Y",       # January 1 2024
            "%d %B %Y",       # 1 January 2024
            "%d %b. %Y",      # 1 Jan. 2024
            "%d %b %Y",       # 1 Jan 2024
            "%m/%d/%Y",       # 01/01/2024
            "%d/%m/%Y",       # 01/01/2024 (UK)
        ]
        for fmt in formats:
            try:
                return datetime.strptime(date_str.strip(), fmt).strftime("%Y-%m-%d")
            except ValueError:
                continue
        logger.warning(f"Cannot parse date: {date_str}")
        return None


class OpenClawError(Exception):
    pass


class CaptchaError(OpenClawError):
    pass
