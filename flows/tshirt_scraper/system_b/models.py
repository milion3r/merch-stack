"""System B — Pydantic models."""
from pydantic import BaseModel, Field
from typing import Optional
from datetime import date
from enum import Enum


class TrademarkStatus(str, Enum):
    UNCHECKED = "unchecked"
    CLEAR = "clear"          # no active trademark found
    RISKY = "risky"          # active trademark exists
    ERROR = "error"          # check failed


class MerchSignal(str, Enum):
    LOGO = "logo"            # Merch on Demand logo on page
    SELLER = "seller"        # "sold by Amazon Merch on Demand"
    DESCRIPTION = "desc"     # standard Merch description pattern
    PRICE = "price"          # price in $13-25 range


class Product(BaseModel):
    """Amazon product with all required fields."""
    asin: str
    marketplace: str = "com"
    title: str = ""
    brand: Optional[str] = None
    seller: Optional[str] = None
    date_first_available: Optional[date] = None
    bsr: Optional[int] = None
    bsr_category: Optional[str] = None
    price: Optional[float] = None
    currency: str = "USD"
    product_url: Optional[str] = None
    image_url: Optional[str] = None
    rating: Optional[float] = None
    review_count: Optional[int] = None
    bought_past_month: Optional[int] = None
    # Merch detection
    is_merch: bool = False
    merch_signals: list[str] = Field(default_factory=list)
    # Trademark
    trademark_status: str = TrademarkStatus.UNCHECKED
    trademark_matches: list[str] = Field(default_factory=list)
    # Discovery
    discovery_source: Optional[str] = None
    keywords: list[str] = Field(default_factory=list)
    competition_count: int = 0
    # Niche scoring
    niche_score: float = 0.0


class NicheAnalysis(BaseModel):
    """Niche evaluation result."""
    keyword: str
    marketplace: str = "com"
    competition_count: int = 0
    avg_bsr: Optional[int] = None
    min_bsr: Optional[int] = None
    avg_price: Optional[float] = None
    avg_reviews: Optional[int] = None
    merch_ratio: float = 0.0       # % products that are Merch
    trademark_risk_count: int = 0
    trend_score: float = 0.0       # from Google Trends (0-100)
    opportunity_score: float = 0.0  # final score


class ScrapeRun(BaseModel):
    """Log of a scraping run."""
    run_type: str
    marketplace: str = "com"
    phase: str = ""
    products_found: int = 0
    products_new: int = 0
    merch_detected: int = 0
    trademarks_checked: int = 0
    errors: int = 0
    duration_seconds: int = 0
    status: str = "running"


class HealthStatus(BaseModel):
    """System health check."""
    openclaw_ok: bool = False
    db_ok: bool = False
    ai_ok: bool = False
    circuit_breaker_state: str = "closed"
    last_successful_scrape: Optional[str] = None
    products_total: int = 0
    uptime_seconds: int = 0
