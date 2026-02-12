"""
Data models for System A.

Stable interface: These models define the contract with the database.
Breaking changes require migration path.
"""

from dataclasses import dataclass, field, asdict
from datetime import datetime
from typing import Optional, List, Dict, Any
from enum import Enum


class DiscoverySource(str, Enum):
    """How the product was discovered."""
    KEYWORD_SEARCH = "keyword_search"
    FILTER_DISCOVERY = "filter_discovery"
    NEWEST_ARRIVALS = "newest_arrivals"
    TRENDING = "trending"
    RELATED_PRODUCTS = "related_products"


class TrademarkStatus(str, Enum):
    """Trademark check result."""
    NOT_CHECKED = "not_checked"
    NO_TRADEMARK = "no_trademark"
    ACTIVE_TRADEMARK = "active_trademark"
    CHECK_FAILED = "check_failed"


@dataclass
class Product:
    """
    Core product data model.
    
    Interface stability: STABLE
    - Adding fields: OK (backwards compatible)
    - Removing fields: BREAKING (requires migration)
    - Renaming fields: BREAKING (requires migration)
    """
    # Required fields
    asin: str
    title: str
    product_url: str
    
    # Amazon metadata
    brand: Optional[str] = None
    date_first_available: Optional[datetime] = None
    bsr: Optional[int] = None  # Best Seller Rank
    price: Optional[float] = None
    currency: str = "USD"
    image_url: Optional[str] = None  # Thumbnail URL
    
    # Seller info
    seller: Optional[str] = None
    is_merch_by_amazon: bool = False
    
    # Product metrics
    rating: Optional[float] = None
    review_count: Optional[int] = None
    
    # Competition analysis
    competition_count: Optional[int] = None  # Similar products found
    
    # Discovery metadata
    discovery_source: DiscoverySource = DiscoverySource.KEYWORD_SEARCH
    discovered_at: datetime = field(default_factory=datetime.utcnow)
    
    # Trademark status
    trademark_status: TrademarkStatus = TrademarkStatus.NOT_CHECKED
    
    # Keywords that led to discovery
    keywords: List[str] = field(default_factory=list)
    
    # Enrichment metadata
    enriched_at: Optional[datetime] = None
    last_updated: datetime = field(default_factory=datetime.utcnow)
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dict for database insertion."""
        data = asdict(self)
        # Convert enums to strings
        data['discovery_source'] = self.discovery_source.value
        data['trademark_status'] = self.trademark_status.value
        # Convert datetime to ISO format
        for key in ['date_first_available', 'discovered_at', 'enriched_at', 'last_updated']:
            if data.get(key):
                data[key] = data[key].isoformat()
        return data
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> "Product":
        """Create from database row."""
        # Convert string enums back
        if 'discovery_source' in data:
            data['discovery_source'] = DiscoverySource(data['discovery_source'])
        if 'trademark_status' in data:
            data['trademark_status'] = TrademarkStatus(data['trademark_status'])
        # Convert ISO strings to datetime
        for key in ['date_first_available', 'discovered_at', 'enriched_at', 'last_updated']:
            if data.get(key) and isinstance(data[key], str):
                data[key] = datetime.fromisoformat(data[key])
        return cls(**data)


@dataclass
class Keyword:
    """Search keyword with metadata."""
    keyword: str
    source: str  # "trends", "ai_generated", "manual"
    priority: int = 5  # 1-10, higher = more important
    searched_at: Optional[datetime] = None
    product_count: int = 0
    created_at: datetime = field(default_factory=datetime.utcnow)


@dataclass
class Filter:
    """Amazon sidebar filter discovered."""
    category: str  # "Theme", "Pattern", "Occasion", etc.
    value: str  # "Christmas", "Floral", "Birthday", etc.
    url_fragment: str  # Amazon URL parameter
    product_count: Optional[int] = None
    discovered_at: datetime = field(default_factory=datetime.utcnow)


@dataclass
class Niche:
    """
    Profitable niche identified by scoring algorithm.
    
    Scoring factors:
    - Low BSR (high sales)
    - Low competition
    - No trademark conflicts
    - Trending keywords
    """
    keyword: str
    avg_bsr: Optional[float] = None
    median_price: Optional[float] = None
    competition_count: int = 0
    merch_product_count: int = 0
    trademark_risk: bool = False
    opportunity_score: float = 0.0  # 0-100
    
    # Contributing products
    top_asins: List[str] = field(default_factory=list)
    
    created_at: datetime = field(default_factory=datetime.utcnow)
    
    def calculate_score(self) -> float:
        """
        Calculate opportunity score (0-100).
        
        Formula:
        - BSR score: Lower BSR = higher score (inverse)
        - Competition score: Lower competition = higher score
        - Price score: $15-25 range = optimal
        - Trademark penalty: -50 if risky
        """
        score = 0.0
        
        # BSR score (0-40 points)
        if self.avg_bsr:
            if self.avg_bsr < 10000:
                score += 40
            elif self.avg_bsr < 50000:
                score += 30
            elif self.avg_bsr < 100000:
                score += 20
            elif self.avg_bsr < 500000:
                score += 10
        
        # Competition score (0-30 points)
        if self.competition_count == 0:
            score += 30
        elif self.competition_count < 10:
            score += 25
        elif self.competition_count < 50:
            score += 15
        elif self.competition_count < 100:
            score += 5
        
        # Price score (0-20 points)
        if self.median_price:
            if 15 <= self.median_price <= 25:
                score += 20
            elif 13 <= self.median_price <= 30:
                score += 10
        
        # Merch presence (0-10 points)
        if self.merch_product_count > 0:
            score += 10
        
        # Trademark penalty
        if self.trademark_risk:
            score -= 50
        
        self.opportunity_score = max(0.0, min(100.0, score))
        return self.opportunity_score


@dataclass
class ScrapeSession:
    """Track scraping session for monitoring."""
    session_id: str
    started_at: datetime = field(default_factory=datetime.utcnow)
    phase: str = "init"
    keywords_discovered: int = 0
    filters_discovered: int = 0
    products_scraped: int = 0
    products_enriched: int = 0
    niches_scored: int = 0
    errors: int = 0
    status: str = "running"  # running, completed, failed
    ended_at: Optional[datetime] = None
