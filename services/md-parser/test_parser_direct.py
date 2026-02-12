"""
Direct parser test with hardcoded schema (skip prompt_to_schema).
"""

import asyncio
import sys
from pathlib import Path
from parser_service import ParserService
import os
from dotenv import load_dotenv

load_dotenv()

async def test_direct():
    """Test parser with direct schema (no LLM for schema generation)."""
    
    # Hardcoded schema for Amazon products
    schema = {
        "title": "string - product title",
        "price": "string - price with currency symbol",
        "rating": "number - rating out of 5 (or null)",
        "asin": "string - Amazon ASIN code",
        "image_url": "string - product image URL"
    }
    
    html_file = Path("../archived-docs/agent-backups/Best Sellers.html")
    
    if not html_file.exists():
        print(f"❌ File not found: {html_file}")
        return
    
    print(f"🚀 Testing parser with: {html_file}")
    print(f"📊 Schema: {schema}")
    print()
    
    # Create service
    service = ParserService(
        supabase_url=os.getenv("SUPABASE_URL"),
        supabase_key=os.getenv("SUPABASE_ANON_KEY"),
        openai_api_key=os.getenv("OPENAI_API_KEY"),
        openai_model="meta-llama/llama-3.2-3b-instruct:free",
        max_chunk_size=500_000,
        parallel_chunks=3
    )
    
    # Parse with direct schema (NO Supabase save for now - test only)
    # Load HTML
    with open(html_file, 'r', encoding='utf-8') as f:
        html_content = f.read()
    
    # Chunk HTML
    chunks = service.chunker.chunk_html(html_content, url=str(html_file))
    chunk_stats = service.chunker.get_chunk_stats(chunks)
    
    print(f"✂️ Created {len(chunks)} chunks using {chunk_stats['chunking_method']}")
    
    # Parse first 3 chunks only (testing)
    all_items = []
    for chunk in chunks[:3]:
        print(f"🔄 Processing chunk {chunk.chunk_id}/{chunk.total_chunks}...")
        items = await service.parser.parse(html=chunk.html, schema=schema)
        all_items.extend(items)
        print(f"✅ Chunk {chunk.chunk_id}: {len(items)} items")
    
    # Save to JSON instead of Supabase (for testing)
    import json
    output_file = Path("test_output.json")
    with open(output_file, 'w', encoding='utf-8') as f:
        json.dump(all_items, f, indent=2, ensure_ascii=False)
    
    print(f"\n💾 Saved {len(all_items)} items to: {output_file}")
    
    # Mock result
    result = {
        'status': 'success',
        'file': str(html_file),
        'file_size_mb': round(len(html_content) / 1024 / 1024, 2),
        'chunks_total': len(chunks),
        'chunks_processed': min(3, len(chunks)),  # Tested first 3
        'chunks_failed': 0,
        'failed_chunk_ids': [],
        'items_extracted': len(all_items),
        'items_saved': len(all_items),  # Saved to JSON
        'chunking_method': chunk_stats['chunking_method'],
        'table_name': 'JSON (test_output.json)'
    }
    
    # Print results
    print(f"\n{'='*60}")
    print(f"📊 PARSE RESULTS")
    print(f"{'='*60}")
    print(f"Status:          {result['status']}")
    print(f"File:            {result['file']} ({result['file_size_mb']} MB)")
    print(f"Chunks:          {result['chunks_processed']}/{result['chunks_total']}")
    print(f"Method:          {result['chunking_method']}")
    print(f"Items extracted: {result['items_extracted']}")
    print(f"Items saved:     {result['items_saved']}")
    print(f"Table:           {result['table_name']}")
    
    if result['chunks_failed'] > 0:
        print(f"\n⚠️ Failed chunks: {result['failed_chunk_ids']}")
    
    print(f"{'='*60}\n")

if __name__ == "__main__":
    asyncio.run(test_direct())
