"""
Database layer for System A.

Manages PostgreSQL connections, schema, and queries.
Interface stability: STABLE - all queries are versioned.
"""

import asyncio
import asyncpg
import psycopg2
from psycopg2.extras import RealDictCursor
from typing import List, Optional, Dict, Any
from datetime import datetime
import json

from .config import config
from .models import Product, Keyword, Filter, Niche, ScrapeSession


class Database:
    """PostgreSQL database manager."""
    
    def __init__(self):
        self.config = config.db
        self.pool: Optional[asyncpg.Pool] = None
    
    async def connect(self):
        """Create connection pool."""
        if not self.pool:
            self.pool = await asyncpg.create_pool(
                self.config.dsn,
                min_size=2,
                max_size=10,
                command_timeout=60,
            )
    
    async def disconnect(self):
        """Close connection pool."""
        if self.pool:
            await self.pool.close()
            self.pool = None
    
    async def init_schema(self):
        """Create tables if not exist."""
        await self.connect()
        
        async with self.pool.acquire() as conn:
            # Products table
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS products (
                    asin VARCHAR(20) PRIMARY KEY,
                    title TEXT NOT NULL,
                    brand VARCHAR(255),
                    date_first_available TIMESTAMP,
                    bsr INTEGER,
                    price NUMERIC(10, 2),
                    currency VARCHAR(3) DEFAULT 'USD',
                    product_url TEXT NOT NULL,
                    image_url TEXT,
                    seller VARCHAR(255),
                    is_merch_by_amazon BOOLEAN DEFAULT FALSE,
                    rating NUMERIC(3, 2),
                    review_count INTEGER,
                    competition_count INTEGER,
                    discovery_source VARCHAR(50),
                    discovered_at TIMESTAMP DEFAULT NOW(),
                    trademark_status VARCHAR(50),
                    keywords JSONB,
                    enriched_at TIMESTAMP,
                    last_updated TIMESTAMP DEFAULT NOW()
                )
            """)
            
            # Keywords table
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS keywords (
                    id SERIAL PRIMARY KEY,
                    keyword VARCHAR(255) UNIQUE NOT NULL,
                    source VARCHAR(50),
                    priority INTEGER DEFAULT 5,
                    searched_at TIMESTAMP,
                    product_count INTEGER DEFAULT 0,
                    created_at TIMESTAMP DEFAULT NOW()
                )
            """)
            
            # Filters table
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS filters (
                    id SERIAL PRIMARY KEY,
                    category VARCHAR(100),
                    value VARCHAR(255),
                    url_fragment TEXT,
                    product_count INTEGER,
                    discovered_at TIMESTAMP DEFAULT NOW(),
                    UNIQUE(category, value)
                )
            """)
            
            # Niches table
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS niches (
                    id SERIAL PRIMARY KEY,
                    keyword VARCHAR(255) UNIQUE NOT NULL,
                    avg_bsr NUMERIC(12, 2),
                    median_price NUMERIC(10, 2),
                    competition_count INTEGER DEFAULT 0,
                    merch_product_count INTEGER DEFAULT 0,
                    trademark_risk BOOLEAN DEFAULT FALSE,
                    opportunity_score NUMERIC(5, 2),
                    top_asins JSONB,
                    created_at TIMESTAMP DEFAULT NOW()
                )
            """)
            
            # Scrape sessions table
            await conn.execute("""
                CREATE TABLE IF NOT EXISTS scrape_sessions (
                    session_id VARCHAR(100) PRIMARY KEY,
                    started_at TIMESTAMP DEFAULT NOW(),
                    phase VARCHAR(50),
                    keywords_discovered INTEGER DEFAULT 0,
                    filters_discovered INTEGER DEFAULT 0,
                    products_scraped INTEGER DEFAULT 0,
                    products_enriched INTEGER DEFAULT 0,
                    niches_scored INTEGER DEFAULT 0,
                    errors INTEGER DEFAULT 0,
                    status VARCHAR(20) DEFAULT 'running',
                    ended_at TIMESTAMP
                )
            """)
            
            # Create indexes
            await conn.execute("CREATE INDEX IF NOT EXISTS idx_products_bsr ON products(bsr)")
            await conn.execute("CREATE INDEX IF NOT EXISTS idx_products_merch ON products(is_merch_by_amazon)")
            await conn.execute("CREATE INDEX IF NOT EXISTS idx_products_discovered ON products(discovered_at)")
            await conn.execute("CREATE INDEX IF NOT EXISTS idx_keywords_priority ON keywords(priority DESC)")
            await conn.execute("CREATE INDEX IF NOT EXISTS idx_niches_score ON niches(opportunity_score DESC)")
    
    async def insert_product(self, product: Product) -> bool:
        """Insert or update product."""
        await self.connect()
        
        async with self.pool.acquire() as conn:
            try:
                await conn.execute("""
                    INSERT INTO products (
                        asin, title, brand, date_first_available, bsr, price, currency,
                        product_url, image_url, seller, is_merch_by_amazon,
                        rating, review_count, competition_count,
                        discovery_source, discovered_at, trademark_status, keywords,
                        enriched_at, last_updated
                    ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13, $14, $15, $16, $17, $18, $19, $20)
                    ON CONFLICT (asin) DO UPDATE SET
                        title = EXCLUDED.title,
                        brand = EXCLUDED.brand,
                        date_first_available = EXCLUDED.date_first_available,
                        bsr = EXCLUDED.bsr,
                        price = EXCLUDED.price,
                        seller = EXCLUDED.seller,
                        is_merch_by_amazon = EXCLUDED.is_merch_by_amazon,
                        rating = EXCLUDED.rating,
                        review_count = EXCLUDED.review_count,
                        trademark_status = EXCLUDED.trademark_status,
                        enriched_at = EXCLUDED.enriched_at,
                        last_updated = EXCLUDED.last_updated
                """,
                    product.asin, product.title, product.brand, product.date_first_available,
                    product.bsr, product.price, product.currency, product.product_url,
                    product.image_url, product.seller, product.is_merch_by_amazon,
                    product.rating, product.review_count, product.competition_count,
                    product.discovery_source.value, product.discovered_at,
                    product.trademark_status.value, json.dumps(product.keywords),
                    product.enriched_at, product.last_updated
                )
                return True
            except Exception as e:
                print(f"Error inserting product {product.asin}: {e}")
                return False
    
    async def get_products_needing_enrichment(self, limit: int = 100) -> List[Product]:
        """Get products that need enrichment."""
        await self.connect()
        
        async with self.pool.acquire() as conn:
            rows = await conn.fetch("""
                SELECT * FROM products
                WHERE enriched_at IS NULL
                ORDER BY discovered_at DESC
                LIMIT $1
            """, limit)
            
            return [self._row_to_product(dict(row)) for row in rows]
    
    async def insert_keyword(self, keyword: Keyword) -> bool:
        """Insert keyword."""
        await self.connect()
        
        async with self.pool.acquire() as conn:
            try:
                await conn.execute("""
                    INSERT INTO keywords (keyword, source, priority, product_count, created_at)
                    VALUES ($1, $2, $3, $4, $5)
                    ON CONFLICT (keyword) DO UPDATE SET
                        priority = GREATEST(keywords.priority, EXCLUDED.priority),
                        product_count = keywords.product_count + EXCLUDED.product_count
                """, keyword.keyword, keyword.source, keyword.priority, 
                    keyword.product_count, keyword.created_at)
                return True
            except Exception as e:
                print(f"Error inserting keyword {keyword.keyword}: {e}")
                return False
    
    async def get_unsearched_keywords(self, limit: int = 50) -> List[Keyword]:
        """Get keywords not yet searched."""
        await self.connect()
        
        async with self.pool.acquire() as conn:
            rows = await conn.fetch("""
                SELECT * FROM keywords
                WHERE searched_at IS NULL
                ORDER BY priority DESC, created_at ASC
                LIMIT $1
            """, limit)
            
            return [self._row_to_keyword(dict(row)) for row in rows]
    
    async def mark_keyword_searched(self, keyword: str, product_count: int):
        """Mark keyword as searched."""
        await self.connect()
        
        async with self.pool.acquire() as conn:
            await conn.execute("""
                UPDATE keywords
                SET searched_at = NOW(), product_count = $2
                WHERE keyword = $1
            """, keyword, product_count)
    
    async def insert_niche(self, niche: Niche) -> bool:
        """Insert niche."""
        await self.connect()
        
        async with self.pool.acquire() as conn:
            try:
                await conn.execute("""
                    INSERT INTO niches (
                        keyword, avg_bsr, median_price, competition_count,
                        merch_product_count, trademark_risk, opportunity_score,
                        top_asins, created_at
                    ) VALUES ($1, $2, $3, $4, $5, $6, $7, $8, $9)
                    ON CONFLICT (keyword) DO UPDATE SET
                        avg_bsr = EXCLUDED.avg_bsr,
                        median_price = EXCLUDED.median_price,
                        competition_count = EXCLUDED.competition_count,
                        merch_product_count = EXCLUDED.merch_product_count,
                        trademark_risk = EXCLUDED.trademark_risk,
                        opportunity_score = EXCLUDED.opportunity_score,
                        top_asins = EXCLUDED.top_asins
                """, niche.keyword, niche.avg_bsr, niche.median_price,
                    niche.competition_count, niche.merch_product_count,
                    niche.trademark_risk, niche.opportunity_score,
                    json.dumps(niche.top_asins), niche.created_at)
                return True
            except Exception as e:
                print(f"Error inserting niche {niche.keyword}: {e}")
                return False
    
    async def get_top_niches(self, limit: int = 20) -> List[Niche]:
        """Get top scoring niches."""
        await self.connect()
        
        async with self.pool.acquire() as conn:
            rows = await conn.fetch("""
                SELECT * FROM niches
                ORDER BY opportunity_score DESC
                LIMIT $1
            """, limit)
            
            return [self._row_to_niche(dict(row)) for row in rows]
    
    def _row_to_product(self, row: Dict[str, Any]) -> Product:
        """Convert DB row to Product."""
        if row.get('keywords'):
            row['keywords'] = json.loads(row['keywords']) if isinstance(row['keywords'], str) else row['keywords']
        else:
            row['keywords'] = []
        return Product.from_dict(row)
    
    def _row_to_keyword(self, row: Dict[str, Any]) -> Keyword:
        """Convert DB row to Keyword."""
        valid = {f.name for f in Keyword.__dataclass_fields__.values()}
        filtered = {k: v for k, v in row.items() if k in valid}
        return Keyword(**filtered)
    
    def _row_to_niche(self, row: Dict[str, Any]) -> Niche:
        """Convert DB row to Niche."""
        if row.get('top_asins'):
            row['top_asins'] = json.loads(row['top_asins']) if isinstance(row['top_asins'], str) else row['top_asins']
        else:
            row['top_asins'] = []
        valid = {f.name for f in Niche.__dataclass_fields__.values()}
        filtered = {k: v for k, v in row.items() if k in valid}
        return Niche(**filtered)
    
    def acquire_lock(self, lock_id: int) -> bool:
        """
        Acquire distributed lock using PostgreSQL advisory lock.
        Returns True if lock acquired, False otherwise.
        """
        try:
            conn = psycopg2.connect(self.config.sync_dsn)
            cursor = conn.cursor()
            cursor.execute("SELECT pg_try_advisory_lock(%s)", (lock_id,))
            result = cursor.fetchone()[0]
            if not result:
                conn.close()
            return result
        except Exception as e:
            print(f"Error acquiring lock: {e}")
            return False
    
    def release_lock(self, lock_id: int):
        """Release distributed lock."""
        try:
            conn = psycopg2.connect(self.config.sync_dsn)
            cursor = conn.cursor()
            cursor.execute("SELECT pg_advisory_unlock(%s)", (lock_id,))
            conn.close()
        except Exception as e:
            print(f"Error releasing lock: {e}")


# Global database instance
db = Database()
