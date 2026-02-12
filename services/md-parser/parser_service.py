"""
Parser Service with HTML Chunking Support.

Workflow:
1. Load HTML file (300MB+)
2. Detect patterns (Amazon products, tables, etc.)
3. Split into chunks (~500KB each)
4. Parse each chunk with LLM
5. Merge results to Supabase

Supports parallel processing and automatic retry.
"""

from typing import List, Dict, Optional, Any
import asyncio
import logging
from pathlib import Path
import json

from html_chunker import HTMLChunker, HTMLChunk
from supabase_client import SupabaseClient
from llm_parser import LLMParser, ParserConfig

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class ParserService:
    """
    Main parser service coordinating chunking, parsing, and storage.
    """
    
    def __init__(
        self,
        supabase_url: str,
        supabase_key: str,
        openai_api_key: str,
        openai_model: str = "qwen/qwen3-coder:free",
        max_chunk_size: int = 500_000,
        parallel_chunks: int = 3  # Process 3 chunks at a time
    ):
        self.chunker = HTMLChunker(max_chunk_size=max_chunk_size)
        self.supabase = SupabaseClient(supabase_url, supabase_key)
        self.parser = LLMParser(
            api_key=openai_api_key,
            config=ParserConfig(
                model=openai_model,
                temperature=0.1,
                max_retries=3
            )
        )
        self.parallel_chunks = parallel_chunks
    
    async def parse_file(
        self,
        html_file: Path,
        schema: Dict,
        table_name: str,
        url: Optional[str] = None,
        metadata: Optional[Dict] = None
    ) -> Dict[str, Any]:
        """
        Parse large HTML file and save to Supabase.
        
        Args:
            html_file: Path to HTML file (can be 300MB+)
            schema: JSON schema for extraction
            table_name: Supabase table name
            url: Source URL (optional)
            metadata: Additional metadata to store
            
        Returns:
            Results summary with stats
        """
        logger.info(f"🚀 Starting parse job for: {html_file}")
        
        # Load HTML
        with open(html_file, 'r', encoding='utf-8') as f:
            html = f.read()
        
        file_size = len(html)
        logger.info(f"📄 File size: {file_size:,} bytes ({file_size/1024/1024:.1f} MB)")
        
        # Chunk HTML
        chunks = self.chunker.chunk_html(html, url=url or str(html_file))
        chunk_stats = self.chunker.get_chunk_stats(chunks)
        
        logger.info(f"✂️ Created {len(chunks)} chunks using {chunk_stats['chunking_method']}")
        
        # Parse chunks in parallel
        all_items = []
        failed_chunks = []
        
        for i in range(0, len(chunks), self.parallel_chunks):
            batch = chunks[i:i + self.parallel_chunks]
            logger.info(f"🔄 Processing batch {i//self.parallel_chunks + 1}/{(len(chunks)-1)//self.parallel_chunks + 1}")
            
            # Parse batch concurrently
            tasks = [
                self._parse_chunk(chunk, schema)
                for chunk in batch
            ]
            
            batch_results = await asyncio.gather(*tasks, return_exceptions=True)
            
            # Collect results
            for chunk, result in zip(batch, batch_results):
                if isinstance(result, Exception):
                    logger.error(f"❌ Chunk {chunk.chunk_id} failed: {result}")
                    failed_chunks.append(chunk.chunk_id)
                else:
                    all_items.extend(result)
                    logger.info(f"✅ Chunk {chunk.chunk_id}: {len(result)} items")
        
        # Save to Supabase
        logger.info(f"💾 Saving {len(all_items)} items to Supabase table '{table_name}'")
        
        # Add metadata
        for item in all_items:
            if metadata:
                item.update(metadata)
            item['source_url'] = url or str(html_file)
            item['parser_version'] = '2.0.0'
        
        # Smart UPSERT: INSERT new products, UPDATE price+bsr for existing
        save_result = await self.supabase.upsert_products(
            table_name=table_name,
            products=all_items,
            batch_size=100
        )
        
        # Prepare summary
        summary = {
            "status": "success" if not failed_chunks else "partial",
            "file": str(html_file),
            "file_size_mb": round(file_size / 1024 / 1024, 2),
            "chunks_total": len(chunks),
            "chunks_processed": len(chunks) - len(failed_chunks),
            "chunks_failed": len(failed_chunks),
            "failed_chunk_ids": failed_chunks,
            "items_extracted": len(all_items),
            "items_inserted": save_result['inserted'],
            "items_updated": save_result['updated'],
            "items_saved": save_result['inserted'] + save_result['updated'],
            "chunking_method": chunk_stats['chunking_method'],
            "table_name": table_name
        }
        
        logger.info(f"✅ Parse job complete: {summary['items_inserted']} new + {summary['items_updated']} updated = {summary['items_saved']} total")
        
        return summary
    
    async def _parse_chunk(self, chunk: HTMLChunk, schema: Dict) -> List[Dict]:
        """
        Parse single chunk with LLM.
        
        Args:
            chunk: HTMLChunk to parse
            schema: JSON schema for extraction
            
        Returns:
            List of extracted items
        """
        try:
            # Add chunk context to schema
            enhanced_schema = schema.copy()
            enhanced_schema['_chunk_context'] = {
                "chunk_id": chunk.chunk_id,
                "total_chunks": chunk.total_chunks,
                **chunk.context
            }
            
            # Parse with LLM
            items = await self.parser.parse(
                html=chunk.html,
                schema=enhanced_schema
            )
            
            # Add chunk metadata to items
            for item in items:
                item['_chunk_id'] = chunk.chunk_id
            
            return items
            
        except Exception as e:
            logger.error(f"Chunk {chunk.chunk_id} parse error: {e}")
            raise
    
    async def parse_file_simple(
        self,
        html_file: Path,
        prompt: str,
        table_name: str,
        url: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Simplified parsing with natural language prompt instead of schema.
        
        Args:
            html_file: Path to HTML file
            prompt: Natural language description of what to extract
                   Example: "Extract products with title, price, rating, image"
            table_name: Supabase table name
            url: Source URL (optional)
            
        Returns:
            Results summary
        """
        # Convert prompt to schema using LLM
        schema = await self.parser.prompt_to_schema(prompt)
        
        # Use standard parse_file
        return await self.parse_file(
            html_file=html_file,
            schema=schema,
            table_name=table_name,
            url=url
        )


# CLI for testing
async def main():
    import sys
    import os
    
    if len(sys.argv) < 3:
        print("Usage: python parser_service.py <html_file> <table_name> [prompt]")
        print("\nExample:")
        print("  python parser_service.py bestsellers.html amazon_products 'Extract title, price, rating'")
        sys.exit(1)
    
    html_file = Path(sys.argv[1])
    table_name = sys.argv[2]
    prompt = sys.argv[3] if len(sys.argv) > 3 else "Extract all items with their properties"
    
    # Get credentials from env
    supabase_url = os.getenv("SUPABASE_URL", "https://mlqltnfqzjovjwpvjpbi.supabase.co")
    supabase_key = os.getenv("SUPABASE_ANON_KEY")
    openai_key = os.getenv("OPENAI_API_KEY", "sk-or-v1-...")
    
    if not supabase_key:
        print("❌ SUPABASE_ANON_KEY not set in environment")
        sys.exit(1)
    
    # Create service
    service = ParserService(
        supabase_url=supabase_url,
        supabase_key=supabase_key,
        openai_api_key=openai_key,
        max_chunk_size=500_000,
        parallel_chunks=3
    )
    
    # Parse file
    result = await service.parse_file_simple(
        html_file=html_file,
        prompt=prompt,
        table_name=table_name,
        url=html_file.name
    )
    
    # Print results
    print(f"\n{'='*60}")
    print(f"📊 PARSE RESULTS")
    print(f"{'='*60}")
    print(f"Status:          {result['status']}")
    print(f"File:            {result['file']} ({result['file_size_mb']} MB)")
    print(f"Chunks:          {result['chunks_processed']}/{result['chunks_total']}")
    print(f"Method:          {result['chunking_method']}")
    print(f"Items extracted: {result['items_extracted']}")
    print(f"Items inserted:  {result.get('items_inserted', 0)} (new products)")
    print(f"Items updated:   {result.get('items_updated', 0)} (price + bsr)")
    print(f"Items saved:     {result['items_saved']} (total)")
    print(f"Table:           {result['table_name']}")
    
    if result['chunks_failed'] > 0:
        print(f"\n⚠️ Failed chunks: {result['failed_chunk_ids']}")
    
    print(f"{'='*60}\n")


if __name__ == "__main__":
    asyncio.run(main())
