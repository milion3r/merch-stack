"""
Create Supabase table for Amazon bestsellers.
"""

from supabase import create_client, Client
import os
from dotenv import load_dotenv

load_dotenv()

url = os.getenv("SUPABASE_URL")
key = os.getenv("SUPABASE_SERVICE_ROLE_KEY")

supabase: Client = create_client(url, key)

# Create table with SQL
sql = """
-- Create amazon_bestsellers table
CREATE TABLE IF NOT EXISTS public.amazon_bestsellers (
    id BIGSERIAL PRIMARY KEY,
    title TEXT,
    price TEXT,
    rating NUMERIC,
    asin TEXT,
    image_url TEXT,
    source_url TEXT,
    parser_version TEXT,
    _chunk_id INTEGER,
    _chunk_context JSONB,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);

-- Create indexes
CREATE INDEX IF NOT EXISTS idx_amazon_bestsellers_asin ON public.amazon_bestsellers(asin);
CREATE INDEX IF NOT EXISTS idx_amazon_bestsellers_created_at ON public.amazon_bestsellers(created_at);

-- Enable RLS (Row Level Security)
ALTER TABLE public.amazon_bestsellers ENABLE ROW LEVEL SECURITY;

-- Create policy for authenticated users
CREATE POLICY IF NOT EXISTS "Enable read access for all users" ON public.amazon_bestsellers
    FOR SELECT USING (true);

CREATE POLICY IF NOT EXISTS "Enable insert for authenticated users only" ON public.amazon_bestsellers
    FOR INSERT WITH CHECK (true);

-- Grant permissions
GRANT ALL ON public.amazon_bestsellers TO authenticated;
GRANT ALL ON public.amazon_bestsellers TO service_role;
"""

print("Creating table...")
try:
    result = supabase.rpc("exec_sql", {"sql": sql}).execute()
    print("✅ Table created successfully!")
except Exception as e:
    print(f"Using alternative method (direct insert test)...")
    # Try direct insert to test if table exists
    try:
        test_data = {
            "title": "Test Product",
            "price": "$0.99",
            "rating": 5.0,
            "asin": "TEST123",
            "image_url": "https://example.com/test.jpg",
            "source_url": "test",
            "parser_version": "2.0.0"
        }
        result = supabase.table("amazon_bestsellers").insert(test_data).execute()
        print("✅ Table exists and is accessible!")
        # Delete test record
        supabase.table("amazon_bestsellers").delete().eq("asin", "TEST123").execute()
    except Exception as e2:
        print(f"❌ Error: {e2}")
        print("\nPlease create table manually in Supabase SQL Editor:")
        print(sql)
