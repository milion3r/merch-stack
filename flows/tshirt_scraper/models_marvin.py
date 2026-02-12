"""Modele Pydantic dla Marvin AI flows — Faza 4."""
from pydantic import BaseModel, Field
from typing import List, Optional
from enum import Enum


class KeywordCandidate(BaseModel):
    """Kandydat na keyword wygenerowany przez Marvin."""
    keyword: str
    source_niche: str = ""
    estimated_demand: str = "medium"  # low/medium/high
    reasoning: str = ""


class NicheEvaluation(BaseModel):
    """Ocena niszy przez Marvin AI."""
    niche_name: str
    demand_level: str = "medium"  # low/medium/high
    competition_level: str = "medium"  # low/medium/high
    profit_potential: float = Field(default=0.5, ge=0, le=1)
    suggested_keywords: List[str] = Field(default_factory=list)
    reasoning: str = ""


class QualityAnomaly(BaseModel):
    """Anomalia jakości danych."""
    anomaly_type: str  # missing_bsr, duplicate, suspicious_price, stale_data
    severity: str = "low"  # low/medium/high/critical
    affected_asins: List[str] = Field(default_factory=list)
    description: str = ""
    suggested_action: str = ""


class ProductQualityReport(BaseModel):
    """Raport jakości danych po scrapingu."""
    total_products: int = 0
    products_with_bsr: int = 0
    bsr_coverage_pct: float = 0.0
    duplicate_count: int = 0
    anomalies: List[QualityAnomaly] = Field(default_factory=list)
    overall_quality: str = "good"  # poor/fair/good/excellent
    needs_rescrape: bool = False
    reasoning: str = ""


class ScrapeAction(str, Enum):
    """Typ akcji scrapingowej."""
    DISCOVER_KEYWORDS = "discover_keywords"
    SCRAPE_NEW = "scrape_new"
    REFRESH_BSR = "refresh_bsr"
    REFRESH_COMPETITION = "refresh_competition"
    DEEP_SCRAPE = "deep_scrape"
    WAIT = "wait"


class ScrapeDecision(BaseModel):
    """Decyzja orchestratora — co scrapować następnie."""
    action: str = "wait"  # discover_keywords/scrape_new/refresh_bsr/refresh_competition/deep_scrape/wait
    target_marketplace: str = "com"
    target_keywords: List[str] = Field(default_factory=list)
    priority: float = Field(default=0.5, ge=0, le=1)
    max_pages: int = 1
    reasoning: str = ""
    estimated_duration_minutes: int = 5


class ScrapingState(BaseModel):
    """Stan systemu scrapingu — input do orchestratora."""
    total_products: int = 0
    products_by_marketplace: dict = Field(default_factory=dict)
    keywords_scraped: int = 0
    keywords_pending: int = 0
    last_scrape_hours_ago: float = 999
    last_bsr_update_hours_ago: float = 999
    last_competition_hours_ago: float = 999
    openclaw_status: str = "unknown"  # ok/degraded/down
    error_rate_last_hour: float = 0.0
    rate_limit_remaining: int = 100
