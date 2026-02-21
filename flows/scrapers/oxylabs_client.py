"""Oxylabs RapidAPI client with key rotation.

Uses apikeyrotator for round-robin key management.
GOTCHA: apikeyrotator auto-adds Authorization header → RapidAPI rejects 401.
Fix: StripAuthMiddleware removes it before each request.
"""
import time
import hashlib
import logging
from typing import Optional

from apikeyrotator import APIKeyRotator
from apikeyrotator.utils import ErrorClassifier, ErrorType
from apikeyrotator.middleware import RotatorMiddleware, RequestInfo, ResponseInfo

from .config import (
    RAPIDAPI_HOST, RAPIDAPI_URL, RAPIDAPI_KEYS,
    RATE_LIMIT_PER_MIN, MAX_RETRIES, TIMEOUT_SECONDS, CACHE_TTL,
    DEFAULT_DOMAIN,
)

logger = logging.getLogger(__name__)


# --- Response helpers ---

def safe_parse_content(content: dict | list | None, key: str = "organic") -> list:
    """Safely extract results from Oxylabs API response content.

    The API sometimes returns content["results"] as a list instead of dict,
    or may return unexpected types. This helper normalizes the response.

    Args:
        content: The parsed API response content (usually from results[0]["content"])
        key: The key to extract from results dict (default: "organic")

    Returns:
        List of results, empty list if parsing fails
    """
    if content is None:
        return []

    # content might be a string that needs parsing
    if isinstance(content, str):
        try:
            import json
            content = json.loads(content)
        except (json.JSONDecodeError, TypeError):
            return []

    # Direct list of items (API sometimes returns this)
    if isinstance(content, list):
        return content

    if not isinstance(content, dict):
        return []

    # Standard dict path: content["results"]["organic"]
    results = content.get("results", {})
    if isinstance(results, list):
        # API returned results as list directly
        return results
    if isinstance(results, dict):
        items = results.get(key, [])
        return items if isinstance(items, list) else []

    return []


# --- Middleware ---

class StripAuthMiddleware(RotatorMiddleware):
    """Remove auto-inferred Authorization header. RapidAPI doesn't accept it."""
    def before_request(self, request_info: RequestInfo) -> RequestInfo:
        if "Authorization" in request_info.headers:
            del request_info.headers["Authorization"]
        return request_info

    def after_request(self, response_info: ResponseInfo) -> ResponseInfo:
        return response_info


class QuotaTracker(RotatorMiddleware):
    """Parse X-RateLimit headers from RapidAPI responses."""
    def __init__(self):
        self.monthly_remaining: Optional[int] = None
        self.hourly_remaining: Optional[int] = None
        self.monthly_limit: Optional[int] = None

    def before_request(self, request_info: RequestInfo) -> RequestInfo:
        return request_info

    def after_request(self, response_info: ResponseInfo) -> ResponseInfo:
        h = response_info.headers
        if h.get("X-RateLimit-Requests-Remaining"):
            self.monthly_remaining = int(h["X-RateLimit-Requests-Remaining"])
        if h.get("X-RateLimit-Requests-Limit"):
            self.monthly_limit = int(h["X-RateLimit-Requests-Limit"])
        if h.get("x-ratelimit-internal-total-default-remaining"):
            self.hourly_remaining = int(h["x-ratelimit-internal-total-default-remaining"])
        return response_info


class RapidAPIErrorClassifier(ErrorClassifier):
    """401 = header issue (TEMPORARY), not bad key."""
    def classify_error(self, response=None, exception=None):
        if response is not None and response.status_code == 401:
            return ErrorType.TEMPORARY
        return super().classify_error(response=response, exception=exception)


def _header_callback(key, existing_headers):
    """RapidAPI requires x-rapidapi-key + host. Block auto Authorization."""
    return {
        "x-rapidapi-host": RAPIDAPI_HOST,
        "x-rapidapi-key": key,
        "Content-Type": "application/json",
        "Authorization": "placeholder",  # StripAuthMiddleware removes this
    }, {}


# --- Client ---

class OxylabsClient:
    """Thin wrapper over APIKeyRotator for Oxylabs/RapidAPI payloads."""

    def __init__(self, keys: list[str] = None):
        keys = keys or RAPIDAPI_KEYS
        if not keys:
            raise ValueError("No RapidAPI keys configured. Set RAPIDAPI_KEYS env var.")

        self.quota = QuotaTracker()
        self.rotator = APIKeyRotator(
            api_keys=keys,
            header_callback=_header_callback,
            error_classifier=RapidAPIErrorClassifier(),
            middlewares=[StripAuthMiddleware(), self.quota],
            max_retries=MAX_RETRIES,
            base_delay=1.0,
            timeout=float(TIMEOUT_SECONDS),
        )
        self._last_request_time = 0.0
        self._min_interval = 60.0 / RATE_LIMIT_PER_MIN  # ~3.75s at 16/min
        self._cache: dict[str, tuple[float, dict]] = {}

    def _rate_limit(self):
        """Token bucket — wait if too fast."""
        now = time.time()
        elapsed = now - self._last_request_time
        if elapsed < self._min_interval:
            time.sleep(self._min_interval - elapsed)
        self._last_request_time = time.time()

    def _cache_key(self, payload: dict) -> str:
        raw = f"{payload.get('source')}:{payload.get('query', payload.get('url', ''))}:{payload.get('domain','com')}:{payload.get('start_page',1)}:{payload.get('context','')}"
        return hashlib.md5(raw.encode()).hexdigest()

    def _cache_get(self, key: str) -> Optional[dict]:
        if key in self._cache:
            ts, data = self._cache[key]
            if time.time() - ts < CACHE_TTL:
                return data
            del self._cache[key]
        return None

    def _post(self, payload: dict) -> dict:
        """POST to RapidAPI with rate limiting and caching."""
        cache_key = self._cache_key(payload)
        cached = self._cache_get(cache_key)
        if cached:
            logger.info(f"Cache hit: {payload.get('source')}:{payload.get('query', '')[:30]}")
            return cached

        self._rate_limit()
        source = payload.get("source", "unknown")
        query = payload.get("query", payload.get("url", ""))[:40]

        try:
            response = self.rotator.post(RAPIDAPI_URL, json=payload)
            data = response.json()

            logger.info(
                f"API {source} [{response.status_code}] q='{query}' "
                f"monthly_rem={self.quota.monthly_remaining} "
                f"hourly_rem={self.quota.hourly_remaining}"
            )

            if response.status_code == 200:
                self._cache[cache_key] = (time.time(), data)

            return data

        except Exception as e:
            logger.error(f"API {source} FAILED q='{query}': {e}")
            raise

    def _extract_suggestions(self, data: dict) -> list[str]:
        """Parse suggestion payloads from different source response shapes."""
        results = data.get("results", [{}])
        content = results[0].get("content", {}) if results else {}

        raw = []
        if isinstance(content, dict):
            raw = (
                content.get("suggestions")
                or content.get("results")
                or content.get("values")
                or []
            )
        elif isinstance(content, list):
            raw = content

        suggestions: list[str] = []
        seen = set()
        for item in raw:
            value = item
            if isinstance(item, dict):
                value = item.get("value") or item.get("keyword") or item.get("suggestion")
            text = str(value).strip() if value is not None else ""
            if text and text not in seen:
                seen.add(text)
                suggestions.append(text)
        return suggestions

    # --- Amazon Sources ---

    def search_products(self, query: str, domain: str = None, pages: int = 1,
                        start_page: int = 1, category_id: str = None,
                        sort_by: str = None, seller: str = None,
                        price_min: float = None, price_max: float = None,
                        extra_refinements: list[str] = None) -> dict:
        """amazon_search — 48 products/page.
        
        Args:
            sort_by: 'featured', 'bestsellers', 'price_low_to_high',
                     'price_high_to_low', 'average_review', 'most_recent'
            seller: Amazon merchant ID filter (e.g. 'ATVPDKIKX0DER' for Amazon.com)
            price_min/price_max: price range filter in dollars (converted to cents)
            extra_refinements: list of Amazon refinement strings (department, gender, theme, etc.)
        """
        payload = {
            "source": "amazon_search",
            "domain": domain or DEFAULT_DOMAIN,
            "query": query,
            "start_page": start_page,
            "pages": pages,
            "parse": True,
        }
        context = []
        if category_id:
            context.append({"key": "category_id", "value": category_id})
        if sort_by:
            context.append({"key": "sort_by", "value": sort_by})
        if seller:
            context.append({"key": "merchant_id", "value": seller})

        # Build refinements list (price + extra filters merged into one list)
        all_refinements = []
        if price_min is not None or price_max is not None:
            price_str = f"{int((price_min or 0) * 100)}-{int((price_max or 9999) * 100)}"
            all_refinements.append(f"p_36:{price_str}")
        if extra_refinements:
            all_refinements.extend(extra_refinements)
        if all_refinements:
            context.append({"key": "refinements", "value": all_refinements})

        if context:
            payload["context"] = context
        return self._post(payload)

    def get_product(self, asin: str, domain: str = None) -> dict:
        """amazon_product — BSR, details, images."""
        return self._post({
            "source": "amazon_product",
            "domain": domain or DEFAULT_DOMAIN,
            "query": asin,
            "parse": True,
        })

    def get_pricing(self, asin: str, domain: str = None) -> dict:
        """amazon_pricing — all seller offers."""
        return self._post({
            "source": "amazon_pricing",
            "domain": domain or DEFAULT_DOMAIN,
            "query": asin,
            "parse": True,
        })

    def get_bestsellers(self, node_id: str, domain: str = None, page: int = 1) -> dict:
        """amazon_bestsellers — MUST use numeric node ID, not name."""
        return self._post({
            "source": "amazon_bestsellers",
            "domain": domain or DEFAULT_DOMAIN,
            "query": node_id,
            "start_page": page,
            "parse": True,
            "render": "html",
        })

    def get_competition_count(self, keyword: str, domain: str = None) -> dict:
        """Get real competition count using page 4 trick.
        
        Amazon deflates total_results on page 1 by ~50%.
        Page 4 gives the real number. If page 4 is empty (<144 results), fall back to page 1.
        """
        result = self.search_products(keyword, domain=domain, start_page=4)
        results = result.get("results", [{}])
        content = results[0].get("content", {}) if results else {}
        total = content.get("total_results_count", 0)
        organic = content.get("results", {}).get("organic", [])

        if not organic and total == 0:
            # Keyword has <144 results — use page 1
            result = self.search_products(keyword, domain=domain, start_page=1)
            results = result.get("results", [{}])
            content = results[0].get("content", {}) if results else {}
            total = content.get("total_results_count", 0)
            organic = content.get("results", {}).get("organic", [])
            page_used = 1
        else:
            page_used = 4

        return {
            "keyword": keyword,
            "total_results": total,
            "page_used": page_used,
            "organic_count": len(organic),
            "content": content,
        }

    # --- Suggest Sources ---

    def get_google_suggestions(self, query: str) -> list[str]:
        """google_suggest — autocomplete keywords."""
        data = self._post({
            "source": "google_suggest",
            "query": query,
            "parse": True,
        })
        return self._extract_suggestions(data)

    def get_amazon_suggestions(self, query: str, domain: str = None) -> list[str]:
        """amazon_suggest — Amazon autocomplete keywords."""
        data = self._post({
            "source": "amazon_suggest",
            "domain": domain or DEFAULT_DOMAIN,
            "query": query,
            "parse": True,
        })
        return self._extract_suggestions(data)

    def expand_amazon_suggestions(
        self,
        seed_keyword: str,
        domain: str = None,
        max_suffixes: int = 12,
    ) -> dict:
        """Amazon suggestion expander (seed + suffix queries)."""
        suffixes = list("abcdefghijklmnopqrstuvwxyz0123456789")
        suffixes = suffixes[:max(0, min(max_suffixes, len(suffixes)))]

        queries = [seed_keyword] + [f"{seed_keyword} {s}" for s in suffixes]
        all_suggestions: list[str] = []
        seen = set()

        for q in queries:
            suggestions = self.get_amazon_suggestions(q, domain=domain)
            for s in suggestions:
                s_norm = s.strip()
                if not s_norm or s_norm in seen:
                    continue
                seen.add(s_norm)
                all_suggestions.append(s_norm)

        return {
            "seed": seed_keyword,
            "queries_used": len(queries),
            "suggestions_count": len(all_suggestions),
            "suggestions": all_suggestions,
        }

    def get_suggestions(self, query: str) -> list[str]:
        """Backward-compatible alias to Google suggestions."""
        return self.get_google_suggestions(query)

    def get_quota_status(self) -> dict:
        return {
            "monthly_remaining": self.quota.monthly_remaining,
            "monthly_limit": self.quota.monthly_limit,
            "hourly_remaining": self.quota.hourly_remaining,
            "keys_count": len(RAPIDAPI_KEYS),
        }
