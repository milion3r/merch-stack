"""
HTML Chunker - Splits large HTML files into manageable chunks for parsing.

Handles HTML files up to 300MB by:
1. Preserving HTML structure (doesn't break tags)
2. Detecting repeating patterns (product listings, tables)
3. Creating context-aware chunks with overlap
4. Supporting parallel processing
"""

import re
from typing import List, Dict, Tuple, Optional
from dataclasses import dataclass
from bs4 import BeautifulSoup, Tag
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


@dataclass
class HTMLChunk:
    """Represents a chunk of HTML with metadata."""
    chunk_id: int
    html: str
    start_pos: int
    end_pos: int
    total_chunks: int
    context: Dict = None  # Parent elements for context
    
    def __post_init__(self):
        if self.context is None:
            self.context = {}


class HTMLChunker:
    """
    Intelligent HTML chunker that preserves structure and detects patterns.
    
    Strategy:
    1. Try to find repeating container patterns (e.g., product cards)
    2. If found, chunk by container boundaries
    3. If not found, chunk by size with tag preservation
    4. Add overlap context to maintain relationships
    """
    
    def __init__(
        self,
        max_chunk_size: int = 500_000,  # 500KB per chunk
        overlap_size: int = 5000,        # 5KB overlap for context
        detect_patterns: bool = True
    ):
        self.max_chunk_size = max_chunk_size
        self.overlap_size = overlap_size
        self.detect_patterns = detect_patterns
        
    def chunk_html(self, html: str, url: Optional[str] = None) -> List[HTMLChunk]:
        """
        Main chunking method - automatically selects best strategy.
        
        Args:
            html: Raw HTML string (can be 300MB+)
            url: Optional URL for pattern detection hints
            
        Returns:
            List of HTMLChunk objects ready for parsing
        """
        file_size = len(html)
        logger.info(f"Chunking HTML: {file_size:,} bytes ({file_size/1024/1024:.1f} MB)")
        
        # Small files don't need chunking
        if file_size <= self.max_chunk_size:
            return [HTMLChunk(
                chunk_id=0,
                html=html,
                start_pos=0,
                end_pos=file_size,
                total_chunks=1,
                context={"url": url} if url else {}
            )]
        
        # Try pattern-based chunking first (best for listings)
        if self.detect_patterns:
            pattern_chunks = self._chunk_by_pattern(html, url)
            if pattern_chunks:
                logger.info(f"✅ Pattern-based chunking: {len(pattern_chunks)} chunks")
                return pattern_chunks
        
        # Fallback to size-based chunking
        logger.info("📊 Using size-based chunking with tag preservation")
        return self._chunk_by_size(html, url)
    
    def _chunk_by_pattern(self, html: str, url: Optional[str] = None) -> Optional[List[HTMLChunk]]:
        """
        Detect repeating patterns and chunk by container boundaries.
        
        Works for:
        - Product listings (div.product, li.item)
        - Table rows (tr)
        - Article lists (article, div.post)
        - Search results
        """
        try:
            soup = BeautifulSoup(html, 'lxml')
            
            # Common container patterns to detect
            patterns = [
                # E-commerce
                {'selector': 'div[data-asin]', 'name': 'Amazon product'},  # Amazon
                {'selector': 'div.s-result-item', 'name': 'Amazon result'},
                {'selector': 'div[data-component-type="s-search-result"]', 'name': 'Amazon search'},
                {'selector': 'div.product', 'name': 'Generic product'},
                {'selector': 'li.product-item', 'name': 'Product item'},
                {'selector': 'div.item', 'name': 'Generic item'},
                
                # Content
                {'selector': 'article', 'name': 'Article'},
                {'selector': 'div.post', 'name': 'Blog post'},
                {'selector': 'tr', 'name': 'Table row', 'min_count': 10},
                
                # Search results
                {'selector': 'div.result', 'name': 'Search result'},
                {'selector': 'li.search-result', 'name': 'Search item'},
            ]
            
            # Try each pattern
            for pattern in patterns:
                selector = pattern['selector']
                min_count = pattern.get('min_count', 5)
                
                containers = soup.select(selector)
                
                if len(containers) >= min_count:
                    logger.info(f"🎯 Detected pattern: {pattern['name']} ({len(containers)} items)")
                    return self._chunk_by_containers(containers, html, url, pattern['name'])
            
            logger.info("⚠️ No repeating pattern detected")
            return None
            
        except Exception as e:
            logger.warning(f"Pattern detection failed: {e}")
            return None
    
    def _chunk_by_containers(
        self,
        containers: List[Tag],
        original_html: str,
        url: Optional[str],
        pattern_name: str
    ) -> List[HTMLChunk]:
        """
        Chunk HTML by grouping containers.
        
        Strategy:
        - Group containers into chunks that fit max_chunk_size
        - Preserve parent structure (header, nav, etc.)
        - Add context from parent elements
        """
        chunks = []
        current_chunk_items = []
        current_size = 0
        
        # Extract parent context (everything before first container)
        first_container_html = str(containers[0])
        context_end = original_html.find(first_container_html)
        parent_context = original_html[:context_end] if context_end > 0 else ""
        
        # Calculate parent context size
        parent_size = len(parent_context)
        
        for container in containers:
            container_html = str(container)
            container_size = len(container_html)
            
            # Check if adding this container exceeds limit
            if current_size + container_size + parent_size > self.max_chunk_size and current_chunk_items:
                # Create chunk from accumulated items
                chunk_html = parent_context + "\n".join(current_chunk_items)
                chunks.append(HTMLChunk(
                    chunk_id=len(chunks),
                    html=chunk_html,
                    start_pos=len(chunks) * self.max_chunk_size,  # Approximate
                    end_pos=(len(chunks) + 1) * self.max_chunk_size,
                    total_chunks=-1,  # Will be set later
                    context={
                        "url": url,
                        "pattern": pattern_name,
                        "items_in_chunk": len(current_chunk_items)
                    }
                ))
                
                # Reset for next chunk
                current_chunk_items = []
                current_size = parent_size
            
            current_chunk_items.append(container_html)
            current_size += container_size
        
        # Add last chunk
        if current_chunk_items:
            chunk_html = parent_context + "\n".join(current_chunk_items)
            chunks.append(HTMLChunk(
                chunk_id=len(chunks),
                html=chunk_html,
                start_pos=len(chunks) * self.max_chunk_size,
                end_pos=len(original_html),
                total_chunks=-1,
                context={
                    "url": url,
                    "pattern": pattern_name,
                    "items_in_chunk": len(current_chunk_items)
                }
            ))
        
        # Update total_chunks
        total = len(chunks)
        for chunk in chunks:
            chunk.total_chunks = total
        
        return chunks
    
    def _chunk_by_size(self, html: str, url: Optional[str] = None) -> List[HTMLChunk]:
        """
        Fallback chunking by size with tag preservation.
        
        Strategy:
        - Find safe breakpoints (end of tags: >, </tag>)
        - Avoid breaking in the middle of tags
        - Add overlap for context continuity
        """
        chunks = []
        current_pos = 0
        html_len = len(html)
        
        while current_pos < html_len:
            # Calculate chunk end (with buffer for tag search)
            chunk_end = min(current_pos + self.max_chunk_size, html_len)
            
            # Find safe breakpoint (end of tag)
            if chunk_end < html_len:
                # Look for closing tag near chunk_end
                search_start = max(chunk_end - 1000, current_pos)
                search_area = html[search_start:chunk_end + 1000]
                
                # Find last closing tag
                closing_tags = [m.end() for m in re.finditer(r'</[^>]+>|/>', search_area)]
                if closing_tags:
                    # Adjust chunk_end to last closing tag
                    chunk_end = search_start + closing_tags[-1]
            
            # Extract chunk with overlap from previous
            if current_pos > 0:
                overlap_start = max(0, current_pos - self.overlap_size)
                chunk_html = html[overlap_start:chunk_end]
            else:
                chunk_html = html[current_pos:chunk_end]
            
            chunks.append(HTMLChunk(
                chunk_id=len(chunks),
                html=chunk_html,
                start_pos=current_pos,
                end_pos=chunk_end,
                total_chunks=-1,  # Will be set later
                context={"url": url} if url else {}
            ))
            
            current_pos = chunk_end
        
        # Update total_chunks
        total = len(chunks)
        for chunk in chunks:
            chunk.total_chunks = total
        
        logger.info(f"✅ Created {total} size-based chunks")
        return chunks
    
    def get_chunk_stats(self, chunks: List[HTMLChunk]) -> Dict:
        """Get statistics about chunks."""
        if not chunks:
            return {}
        
        sizes = [len(chunk.html) for chunk in chunks]
        
        return {
            "total_chunks": len(chunks),
            "total_size": sum(sizes),
            "avg_chunk_size": sum(sizes) / len(sizes),
            "min_chunk_size": min(sizes),
            "max_chunk_size": max(sizes),
            "chunking_method": chunks[0].context.get("pattern", "size-based")
        }


# CLI for testing
if __name__ == "__main__":
    import sys
    
    if len(sys.argv) < 2:
        print("Usage: python html_chunker.py <html_file>")
        sys.exit(1)
    
    html_file = sys.argv[1]
    
    with open(html_file, 'r', encoding='utf-8') as f:
        html = f.read()
    
    chunker = HTMLChunker(
        max_chunk_size=500_000,  # 500KB
        overlap_size=5000,
        detect_patterns=True
    )
    
    chunks = chunker.chunk_html(html, url=html_file)
    stats = chunker.get_chunk_stats(chunks)
    
    print(f"\n📊 Chunking Results:")
    print(f"   Total chunks: {stats['total_chunks']}")
    print(f"   Total size: {stats['total_size']:,} bytes ({stats['total_size']/1024/1024:.1f} MB)")
    print(f"   Avg chunk: {stats['avg_chunk_size']:,.0f} bytes ({stats['avg_chunk_size']/1024:.0f} KB)")
    print(f"   Method: {stats['chunking_method']}")
    
    # Save chunks for inspection
    for chunk in chunks[:3]:  # Save first 3 for testing
        output_file = f"chunk_{chunk.chunk_id}.html"
        with open(output_file, 'w', encoding='utf-8') as f:
            f.write(chunk.html)
        print(f"   Saved: {output_file}")
