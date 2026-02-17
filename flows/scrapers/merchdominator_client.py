"""MerchDominator Product History API client.

Fetches BSR, price, and estimated sales history for ASINs.
Data is crowdsourced from all MerchDominator extension users.
API is unmetered — calls don't count against subscription quota.

Usage:
    client = MerchDominatorClient(auth_token="your_jwt_here")
    history = await client.get_history("B07DZJQVDS")
    results = await client.batch_history(["B07DZJQVDS", "B08GTDP4JC"])
"""
import base64
import json as _json
import os
import asyncio
import logging
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

import aiohttp

logger = logging.getLogger(__name__)

BASE_URL = "https://scraperextapi.merchdominator.com/api/scraper"
DEFAULT_MARKETPLACE = "us"
DEFAULT_CONCURRENCY = 5
REQUEST_TIMEOUT = 15


@dataclass
class HistoryPoint:
    """Single BSR/price/sales data point."""
    bsr_date: str
    rank: int
    price: float
    estimated_sales: int


@dataclass
class ProductHistory:
    """History result for one ASIN."""
    asin: str
    found: bool
    data_points: int = 0
    history: list[HistoryPoint] = field(default_factory=list)
    latest_bsr: Optional[int] = None
    latest_price: Optional[float] = None
    latest_sales: Optional[int] = None
    oldest_date: Optional[str] = None
    newest_date: Optional[str] = None
    error: Optional[str] = None


@dataclass
class BatchStats:
    """Stats from a batch history fetch."""
    total: int = 0
    found: int = 0
    not_found: int = 0
    errors: int = 0
    elapsed_seconds: float = 0.0


class MerchDominatorClient:
    """Async client for MerchDominator's Product History API."""

    def __init__(
        self,
        auth_token: Optional[str] = None,
        marketplace: str = DEFAULT_MARKETPLACE,
        concurrency: int = DEFAULT_CONCURRENCY,
        timeout: int = REQUEST_TIMEOUT,
    ):
        self.auth_token = auth_token or os.getenv("MERCHDOMINATOR_TOKEN", "")
        self.marketplace = marketplace
        self.concurrency = concurrency
        self.timeout = timeout
        self._token_expiry: Optional[float] = None

        if not self.auth_token:
            logger.warning("No MerchDominator auth_token — API calls will fail")
        else:
            self._check_token_expiry()

    def _check_token_expiry(self):
        """Decode JWT payload (without verification) to read exp claim."""
        try:
            parts = self.auth_token.split(".")
            if len(parts) >= 2:
                payload = parts[1]
                # Add padding
                payload += "=" * (-len(payload) % 4)
                decoded = _json.loads(base64.urlsafe_b64decode(payload))
                exp = decoded.get("exp")
                if exp:
                    self._token_expiry = float(exp)
                    remaining = self._token_expiry - time.time()
                    if remaining < 0:
                        logger.error(f"MD token EXPIRED {abs(remaining)/3600:.1f}h ago!")
                    elif remaining < 7200:
                        logger.warning(f"MD token expires in {remaining/60:.0f} minutes!")
                    else:
                        logger.info(f"MD token valid for {remaining/3600:.1f}h")
        except Exception as e:
            logger.warning(f"Cannot decode MD token expiry: {e}")

    def _ensure_token_valid(self):
        """Raise if token is expired. Called before each API request."""
        if self._token_expiry and time.time() > self._token_expiry:
            raise RuntimeError(
                f"MerchDominator token expired "
                f"{(time.time() - self._token_expiry)/60:.0f} min ago. "
                f"Refresh MERCHDOMINATOR_TOKEN in .env and restart."
            )

    async def get_history(self, asin: str) -> ProductHistory:
        """Fetch product history for a single ASIN."""
        self._ensure_token_valid()
        url = (
            f"{BASE_URL}/get-merch-product-history"
            f"?asin={asin}&market_place={self.marketplace}"
            f"&category=&token="
        )
        headers = {"Authorization": f"Bearer {self.auth_token}"}
        try:
            async with aiohttp.ClientSession() as session:
                async with session.get(
                    url, headers=headers,
                    timeout=aiohttp.ClientTimeout(total=self.timeout)
                ) as resp:
                    data = await resp.json()
                    return self._parse_response(asin, data)
        except asyncio.TimeoutError:
            logger.warning(f"Timeout fetching {asin}")
            return ProductHistory(asin=asin, found=False, error="timeout")
        except Exception as e:
            logger.error(f"Error fetching {asin}: {e}")
            return ProductHistory(asin=asin, found=False, error=str(e))

    async def batch_history(
        self, asins: list[str], concurrency: Optional[int] = None
    ) -> tuple[list[ProductHistory], BatchStats]:
        """Fetch history for multiple ASINs with controlled concurrency."""
        self._ensure_token_valid()
        conc = concurrency or self.concurrency
        semaphore = asyncio.Semaphore(conc)
        stats = BatchStats(total=len(asins))
        start = time.time()
        headers = {"Authorization": f"Bearer {self.auth_token}"}

        async def _fetch(session: aiohttp.ClientSession, asin: str) -> ProductHistory:
            async with semaphore:
                url = (
                    f"{BASE_URL}/get-merch-product-history"
                    f"?asin={asin}&market_place={self.marketplace}"
                    f"&category=&token="
                )
                try:
                    async with session.get(
                        url, headers=headers,
                        timeout=aiohttp.ClientTimeout(total=self.timeout)
                    ) as resp:
                        data = await resp.json()
                        return self._parse_response(asin, data)
                except asyncio.TimeoutError:
                    return ProductHistory(asin=asin, found=False, error="timeout")
                except Exception as e:
                    return ProductHistory(asin=asin, found=False, error=str(e))

        connector = aiohttp.TCPConnector(limit=conc)
        async with aiohttp.ClientSession(connector=connector) as session:
            results = await asyncio.gather(*[_fetch(session, a) for a in asins])

        stats.elapsed_seconds = time.time() - start
        for r in results:
            if r.error:
                stats.errors += 1
            elif r.found:
                stats.found += 1
            else:
                stats.not_found += 1

        rate = len(asins) / stats.elapsed_seconds * 60 if stats.elapsed_seconds > 0 else 0
        logger.info(
            f"Batch complete: {stats.found}/{stats.total} found, "
            f"{stats.errors} errors, {stats.elapsed_seconds:.1f}s (~{rate:.0f}/min)"
        )
        return list(results), stats

    def _parse_response(self, asin: str, data: dict) -> ProductHistory:
        """Parse API response into ProductHistory."""
        if not data.get("status"):
            return ProductHistory(asin=asin, found=False)

        raw_points = data.get("data", [])
        if not raw_points:
            return ProductHistory(asin=asin, found=False)

        history = []
        for p in raw_points:
            try:
                history.append(HistoryPoint(
                    bsr_date=p.get("bsr_date", ""),
                    rank=int(p.get("rank") or 0),
                    price=float(p.get("price") or 0),
                    estimated_sales=int(p.get("estimated_sales") or 0),
                ))
            except (ValueError, TypeError):
                continue

        # Latest = last entry (sorted by date ascending)
        latest = history[-1]
        oldest = history[0]

        return ProductHistory(
            asin=asin,
            found=True,
            data_points=len(history),
            history=history,
            latest_bsr=latest.rank,
            latest_price=latest.price,
            latest_sales=latest.estimated_sales,
            oldest_date=oldest.bsr_date,
            newest_date=latest.bsr_date,
        )
