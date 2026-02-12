-- ============================================
-- Amazon T-Shirt Scraper — Full Schema
-- Database: tshirt_db (PostgreSQL)
-- Created: 2026-02-12
-- ============================================

CREATE DATABASE tshirt_db;
\c tshirt_db;

-- 1. Główna tabela produktów (rozszerzona wersja christmas)
CREATE TABLE IF NOT EXISTS amazon_products (
    asin VARCHAR(20) NOT NULL,
    marketplace VARCHAR(10) NOT NULL DEFAULT 'com',
    title TEXT NOT NULL,
    image_url TEXT,
    product_url TEXT,
    price DECIMAL(10, 2),
    currency VARCHAR(3) DEFAULT 'USD',
    price_history JSONB DEFAULT '[]'::jsonb,
    rating DECIMAL(3, 2),
    review_count INTEGER,
    bsr_overall INTEGER,
    bsr_category TEXT,
    bsr_rank INTEGER,
    bsr_history JSONB DEFAULT '[]'::jsonb,
    date_added DATE,
    source VARCHAR(20) DEFAULT 'openclaw',
    keywords JSONB DEFAULT '[]'::jsonb,
    first_seen_at TIMESTAMPTZ DEFAULT NOW(),
    last_updated_at TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (asin, marketplace)
);

-- 2. Analiza konkurencji keyword
CREATE TABLE IF NOT EXISTS keyword_competition (
    keyword TEXT NOT NULL,
    marketplace VARCHAR(10) NOT NULL DEFAULT 'com',
    total_results INTEGER,
    page1_avg_bsr INTEGER,
    page1_min_bsr INTEGER,
    page1_avg_reviews INTEGER,
    opportunity_score DECIMAL(5, 3),
    source_asins TEXT[],
    analyzed_at TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (keyword, marketplace)
);

-- 3. Dzienne snapshoty BSR
CREATE TABLE IF NOT EXISTS bsr_daily_snapshots (
    id SERIAL,
    asin VARCHAR(20) NOT NULL,
    marketplace VARCHAR(10) NOT NULL DEFAULT 'com',
    bsr INTEGER NOT NULL,
    price DECIMAL(10, 2),
    snapshot_date DATE NOT NULL DEFAULT CURRENT_DATE,
    created_at TIMESTAMPTZ DEFAULT NOW(),
    UNIQUE (asin, marketplace, snapshot_date)
);

-- 4. Oceny niszy
CREATE TABLE IF NOT EXISTS niche_scores (
    niche TEXT NOT NULL,
    marketplace VARCHAR(10) NOT NULL DEFAULT 'com',
    avg_bsr INTEGER,
    product_count INTEGER,
    saturation DECIMAL(3, 2),
    opportunity DECIMAL(3, 2),
    top_keywords JSONB DEFAULT '[]'::jsonb,
    calculated_at TIMESTAMPTZ DEFAULT NOW(),
    PRIMARY KEY (niche, marketplace)
);

-- 5. Logi scrapowania
CREATE TABLE IF NOT EXISTS scrape_runs (
    id SERIAL PRIMARY KEY,
    run_type VARCHAR(50) NOT NULL,
    marketplace VARCHAR(10),
    keywords_count INTEGER,
    products_found INTEGER,
    products_with_bsr INTEGER,
    source VARCHAR(20),
    duration_seconds INTEGER,
    status VARCHAR(20) DEFAULT 'running',
    error_message TEXT,
    started_at TIMESTAMPTZ DEFAULT NOW(),
    finished_at TIMESTAMPTZ
);

-- Indeksy
CREATE INDEX IF NOT EXISTS idx_products_marketplace ON amazon_products(marketplace);
CREATE INDEX IF NOT EXISTS idx_products_bsr ON amazon_products(bsr_overall);
CREATE INDEX IF NOT EXISTS idx_products_price ON amazon_products(price);
CREATE INDEX IF NOT EXISTS idx_products_source ON amazon_products(source);
CREATE INDEX IF NOT EXISTS idx_products_date_added ON amazon_products(date_added);
CREATE INDEX IF NOT EXISTS idx_products_last_updated ON amazon_products(last_updated_at);
CREATE INDEX IF NOT EXISTS idx_products_keywords_gin ON amazon_products USING gin(keywords);
CREATE INDEX IF NOT EXISTS idx_bsr_snapshots_date ON bsr_daily_snapshots(snapshot_date);
CREATE INDEX IF NOT EXISTS idx_bsr_snapshots_asin ON bsr_daily_snapshots(asin, marketplace);
CREATE INDEX IF NOT EXISTS idx_kw_competition_score ON keyword_competition(opportunity_score DESC);
CREATE INDEX IF NOT EXISTS idx_niche_opportunity ON niche_scores(opportunity DESC);
CREATE INDEX IF NOT EXISTS idx_scrape_runs_status ON scrape_runs(status);
