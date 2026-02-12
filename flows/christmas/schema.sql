-- Amazon Christmas T-Shirt Scraper - Supabase Schema
-- Table: amazon_products
-- Purpose: Store Amazon product data with BSR and price tracking

CREATE TABLE IF NOT EXISTS amazon_products (
    -- Primary Key
    asin VARCHAR(20) PRIMARY KEY,
    
    -- Product Info
    title TEXT NOT NULL,
    image_url TEXT,
    product_url TEXT,
    
    -- Pricing
    price DECIMAL(10, 2),
    currency VARCHAR(3) DEFAULT 'USD',
    price_history JSONB DEFAULT '[]'::jsonb,
    
    -- Ratings & Reviews
    rating DECIMAL(3, 2),
    review_count INTEGER,
    
    -- Bestsellers Rank (BSR) - REQUIRED FOR INSERT
    bsr_overall INTEGER NOT NULL,
    bsr_category TEXT,
    bsr_rank INTEGER,
    bsr_history JSONB DEFAULT '[]'::jsonb,
    
    -- Metadata
    keywords JSONB DEFAULT '[]'::jsonb,
    first_seen_at TIMESTAMP DEFAULT NOW(),
    last_updated_at TIMESTAMP DEFAULT NOW()
);

-- Indexes for performance
CREATE INDEX IF NOT EXISTS idx_bsr_overall ON amazon_products(bsr_overall);
CREATE INDEX IF NOT EXISTS idx_price ON amazon_products(price);
CREATE INDEX IF NOT EXISTS idx_rating ON amazon_products(rating);
CREATE INDEX IF NOT EXISTS idx_last_updated ON amazon_products(last_updated_at);
CREATE INDEX IF NOT EXISTS idx_keywords_gin ON amazon_products USING gin(keywords);

-- Comments
COMMENT ON TABLE amazon_products IS 'Amazon Christmas T-Shirt products with BSR tracking';
COMMENT ON COLUMN amazon_products.asin IS 'Amazon Standard Identification Number (Primary Key)';
COMMENT ON COLUMN amazon_products.bsr_overall IS 'Overall Bestsellers Rank (REQUIRED - cannot be NULL)';
COMMENT ON COLUMN amazon_products.bsr_history IS 'Historical BSR data: [{"date": "2025-01-15", "bsr": 12345}, ...]';
COMMENT ON COLUMN amazon_products.price_history IS 'Historical price data: [{"date": "2025-01-15", "price": 19.99}, ...]';
COMMENT ON COLUMN amazon_products.keywords IS 'Search keywords that found this product: ["christmas t-shirt", "santa tee", ...]';
