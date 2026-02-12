-- Create amazon_products table with UPSERT support
CREATE TABLE IF NOT EXISTS public.amazon_products (
    id BIGSERIAL PRIMARY KEY,
    
    -- Product fields
    asin TEXT NOT NULL UNIQUE,  -- UNIQUE constraint for UPSERT
    title TEXT,
    price TEXT,
    bsr TEXT,  -- Best Seller Rank
    image_url TEXT,
    
    -- Metadata
    source_url TEXT,
    parser_version TEXT DEFAULT '2.0.0',
    _chunk_id INTEGER,
    _chunk_context JSONB,
    
    -- Timestamps
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- Indexes
CREATE INDEX IF NOT EXISTS idx_amazon_products_asin ON public.amazon_products(asin);
CREATE INDEX IF NOT EXISTS idx_amazon_products_bsr ON public.amazon_products(bsr);
CREATE INDEX IF NOT EXISTS idx_amazon_products_created_at ON public.amazon_products(created_at);
CREATE INDEX IF NOT EXISTS idx_amazon_products_updated_at ON public.amazon_products(updated_at);

-- RLS (Row Level Security)
ALTER TABLE public.amazon_products ENABLE ROW LEVEL SECURITY;

-- Policies
CREATE POLICY "Enable read access for all users" ON public.amazon_products
    FOR SELECT USING (true);

CREATE POLICY "Enable insert for authenticated users" ON public.amazon_products
    FOR INSERT WITH CHECK (true);

CREATE POLICY "Enable update for authenticated users" ON public.amazon_products
    FOR UPDATE USING (true);

CREATE POLICY "Enable delete for authenticated users" ON public.amazon_products
    FOR DELETE USING (true);

-- Grants
GRANT ALL ON public.amazon_products TO authenticated;
GRANT ALL ON public.amazon_products TO service_role;
GRANT ALL ON public.amazon_products TO anon;
GRANT USAGE, SELECT ON SEQUENCE amazon_products_id_seq TO authenticated;
GRANT USAGE, SELECT ON SEQUENCE amazon_products_id_seq TO service_role;
GRANT USAGE, SELECT ON SEQUENCE amazon_products_id_seq TO anon;

-- Function to auto-update updated_at
CREATE OR REPLACE FUNCTION update_updated_at_column()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$ language 'plpgsql';

-- Trigger to call function on UPDATE
CREATE TRIGGER update_amazon_products_updated_at BEFORE UPDATE ON public.amazon_products
    FOR EACH ROW EXECUTE FUNCTION update_updated_at_column();

-- Example usage:
-- INSERT INTO amazon_products (asin, title, price, bsr) VALUES ('B001', 'Product 1', '$19.99', '100');
-- UPSERT: INSERT INTO amazon_products (asin, price, bsr) VALUES ('B001', '$24.99', '50') ON CONFLICT (asin) DO UPDATE SET price = EXCLUDED.price, bsr = EXCLUDED.bsr;
