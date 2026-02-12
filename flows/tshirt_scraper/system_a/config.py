"""
Configuration management for System A.

All config from environment variables with sensible defaults.
Interface stability: STABLE - config keys are versioned and backwards compatible.
"""

import os
from typing import Optional
from dataclasses import dataclass


@dataclass
class DatabaseConfig:
    """PostgreSQL connection config."""
    host: str = "postgres"
    port: int = 5432
    database: str = "tshirt_db"
    user: str = "postgres"
    password: str = "postgres"
    
    @property
    def dsn(self) -> str:
        """Connection string for asyncpg."""
        return f"postgresql://{self.user}:{self.password}@{self.host}:{self.port}/{self.database}"
    
    @property
    def sync_dsn(self) -> str:
        """Connection string for psycopg2."""
        return f"host={self.host} port={self.port} dbname={self.database} user={self.user} password={self.password}"


@dataclass
class OpenClawConfig:
    """OpenClaw browser automation config."""
    api_url: str = "http://pyinvoke-api:5000"
    api_token: str = "local-dev-token"
    timeout: int = 30
    
    def get_endpoint(self, action: str) -> str:
        """Get full endpoint URL for OpenClaw action."""
        return f"{self.api_url}/openclaw/{action}"


@dataclass
class MarvinConfig:
    """Marvin AI gateway config."""
    base_url: str = "http://host.docker.internal:8317/v1"
    api_key: str = "devdash-key-1"
    model: str = "gemini-2.5-flash"


@dataclass
class TrademarkConfig:
    """Marker API trademark checker config."""
    username: Optional[str] = None
    password: Optional[str] = None
    base_url: str = "https://markerapi.com/api/v2/trademarks"
    
    @property
    def enabled(self) -> bool:
        """Check if trademark checking is configured."""
        return bool(self.username and self.password)


@dataclass
class ScraperConfig:
    """Scraping behavior config."""
    amazon_base_url: str = "https://www.amazon.com"
    search_base: str = "https://www.amazon.com/s?k={keyword}&i=fashion-novelty-clothing"
    newest_sort: str = "&s=date-desc-rank"
    seller_amazon_filter: str = "&rh=p_6%3AATVPDKIKX0DER"  # US
    
    # Rate limiting
    request_delay_min: float = 2.0
    request_delay_max: float = 5.0
    
    # Pagination
    max_pages_per_search: int = 20
    products_per_page: int = 48
    
    # Enrichment
    enrich_batch_size: int = 10
    
    # Circuit breaker
    failure_threshold: int = 3
    recovery_timeout: int = 300  # 5 minutes
    
    # Distributed lock
    lock_timeout: int = 3600  # 1 hour
    
    # Sleep chunking for interruptibility
    sleep_chunk_size: int = 30  # seconds


@dataclass
class SystemConfig:
    """Master system configuration."""
    db: DatabaseConfig
    openclaw: OpenClawConfig
    marvin: MarvinConfig
    trademark: TrademarkConfig
    scraper: ScraperConfig
    
    # Orchestration
    run_interval: int = 3600  # 1 hour between cycles
    enable_24x7: bool = True
    
    @classmethod
    def from_env(cls) -> "SystemConfig":
        """Load config from environment variables."""
        return cls(
            db=DatabaseConfig(
                host=os.getenv("POSTGRES_HOST", "postgres"),
                port=int(os.getenv("POSTGRES_PORT", "5432")),
                database=os.getenv("POSTGRES_DB", "tshirt_db"),
                user=os.getenv("POSTGRES_USER", "postgres"),
                password=os.getenv("POSTGRES_PASSWORD", "postgres"),
            ),
            openclaw=OpenClawConfig(
                api_url=os.getenv("PYINVOKE_API_URL", "http://pyinvoke-api:5000"),
                api_token=os.getenv("INVOKE_API_TOKEN", "local-dev-token"),
                timeout=int(os.getenv("OPENCLAW_TIMEOUT", "30")),
            ),
            marvin=MarvinConfig(
                base_url=os.getenv("MARVIN_BASE_URL", "http://host.docker.internal:8317/v1"),
                api_key=os.getenv("MARVIN_API_KEY", "devdash-key-1"),
                model=os.getenv("MARVIN_MODEL", "gemini-2.5-flash"),
            ),
            trademark=TrademarkConfig(
                username=os.getenv("MARKER_API_USERNAME"),
                password=os.getenv("MARKER_API_PASSWORD"),
            ),
            scraper=ScraperConfig(
                request_delay_min=float(os.getenv("SCRAPER_DELAY_MIN", "2.0")),
                request_delay_max=float(os.getenv("SCRAPER_DELAY_MAX", "5.0")),
                max_pages_per_search=int(os.getenv("SCRAPER_MAX_PAGES", "20")),
                failure_threshold=int(os.getenv("CIRCUIT_BREAKER_THRESHOLD", "3")),
                recovery_timeout=int(os.getenv("CIRCUIT_BREAKER_RECOVERY", "300")),
            ),
            run_interval=int(os.getenv("RUN_INTERVAL", "3600")),
            enable_24x7=os.getenv("ENABLE_24X7", "true").lower() == "true",
        )


# Global config instance
config = SystemConfig.from_env()
