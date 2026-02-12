"""Modele danych Pydantic dla Amazon T-Shirt Scraper."""
from pydantic import BaseModel, Field
from typing import Optional
from datetime import date, datetime


class Product(BaseModel):
    """Produkt Amazon z BSR."""
    asin: str
    marketplace: str = "com"
    title: str
    price: Optional[float] = None
    currency: str = "USD"
    bsr_overall: Optional[int] = None
    bsr_category: Optional[str] = None
    bsr_rank: Optional[int] = None
    rating: Optional[float] = None
    review_count: Optional[int] = None
    date_added: Optional[date] = None
    image_url: Optional[str] = None
    product_url: Optional[str] = None
    source: str = "openclaw"
    keywords: list[str] = Field(default_factory=list)
    # Freshness & sales signals
    date_first_available: Optional[date] = None
    bought_past_month: Optional[int] = None
    is_merch_by_amazon: bool = False
    seller: Optional[str] = None
    brand: Optional[str] = None
    discovery_source: Optional[str] = None  # search/newest/movers/enrichment


class KeywordCompetition(BaseModel):
    """Analiza konkurencji dla keyword."""
    keyword: str
    marketplace: str = "com"
    total_results: int = 0
    page1_avg_bsr: Optional[int] = None
    page1_min_bsr: Optional[int] = None
    page1_avg_reviews: Optional[int] = None
    opportunity_score: float = 0.0
    source_asins: list[str] = Field(default_factory=list)


class BSRSnapshot(BaseModel):
    """Dzienny snapshot BSR."""
    asin: str
    marketplace: str = "com"
    bsr: int
    price: Optional[float] = None
    snapshot_date: date = Field(default_factory=date.today)


class NicheScore(BaseModel):
    """Ocena niszy."""
    niche: str
    marketplace: str = "com"
    avg_bsr: Optional[int] = None
    product_count: int = 0
    saturation: float = 0.0
    opportunity: float = 0.0
    top_keywords: list[str] = Field(default_factory=list)


class ScrapeRun(BaseModel):
    """Log jednego runu scrapowania."""
    run_type: str
    marketplace: Optional[str] = None
    keywords_count: int = 0
    products_found: int = 0
    products_with_bsr: int = 0
    source: Optional[str] = None
    duration_seconds: int = 0
    status: str = "running"
    error_message: Optional[str] = None
