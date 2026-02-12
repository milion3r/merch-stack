"""
Trademark checker using Marker API.

Checks product titles and brands for active US trademarks.
Interface stability: STABLE - Marker API v2 is versioned.
"""

import aiohttp
from typing import Optional, List
from urllib.parse import quote

from .config import config
from .models import TrademarkStatus


class TrademarkChecker:
    """Check trademarks using markerapi.com."""
    
    def __init__(self):
        self.config = config.trademark
        self.session: Optional[aiohttp.ClientSession] = None
    
    async def __aenter__(self):
        """Context manager entry."""
        self.session = aiohttp.ClientSession(
            timeout=aiohttp.ClientTimeout(total=30)
        )
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        """Context manager exit."""
        if self.session:
            await self.session.close()
    
    def is_enabled(self) -> bool:
        """Check if trademark checking is configured."""
        return self.config.enabled
    
    async def check_trademark(self, search_term: str) -> TrademarkStatus:
        """
        Check if search term has active US trademarks.
        
        API: https://markerapi.com/api/v2/trademarks/trademark/{search}/status/active/start/1/username/{user}/password/{pass}
        
        Returns:
        - NO_TRADEMARK: No active trademarks found
        - ACTIVE_TRADEMARK: Active trademark exists
        - CHECK_FAILED: API error
        """
        if not self.is_enabled():
            return TrademarkStatus.NOT_CHECKED
        
        try:
            # Clean search term
            search_clean = search_term.strip()
            if not search_clean:
                return TrademarkStatus.NOT_CHECKED
            
            # Build API URL
            url = (
                f"{self.config.base_url}/trademark/{quote(search_clean)}/"
                f"status/active/start/1/"
                f"username/{self.config.username}/"
                f"password/{self.config.password}"
            )
            
            async with self.session.get(url) as resp:
                if resp.status == 404:
                    # No trademarks found
                    return TrademarkStatus.NO_TRADEMARK
                
                if resp.status != 200:
                    print(f"Trademark API error {resp.status} for '{search_term}'")
                    return TrademarkStatus.CHECK_FAILED
                
                data = await resp.json()
                
                # Check if any results
                if isinstance(data, list) and len(data) > 0:
                    return TrademarkStatus.ACTIVE_TRADEMARK
                elif isinstance(data, dict) and data.get('count', 0) > 0:
                    return TrademarkStatus.ACTIVE_TRADEMARK
                else:
                    return TrademarkStatus.NO_TRADEMARK
        
        except Exception as e:
            print(f"Trademark check failed for '{search_term}': {e}")
            return TrademarkStatus.CHECK_FAILED
    
    async def check_product_title(self, title: str) -> TrademarkStatus:
        """
        Check product title for trademarks.
        
        Extracts key phrases and checks each.
        """
        # Extract significant words (skip common words)
        skip_words = {
            'the', 'a', 'an', 'and', 'or', 'but', 'in', 'on', 'at', 'to', 'for',
            'of', 'with', 'by', 'from', 'as', 'is', 'was', 'are', 'were',
            'shirt', 'tshirt', 't-shirt', 'tee', 'apparel', 'clothing',
            'mens', 'womens', 'kids', 'unisex', 'adult', 'youth',
            'short', 'sleeve', 'long', 'graphic', 'funny', 'cute', 'cool'
        }
        
        words = title.lower().split()
        significant = [w for w in words if w not in skip_words and len(w) > 3]
        
        # Check each significant phrase
        for word in significant[:5]:  # Check first 5 significant words
            status = await self.check_trademark(word)
            if status == TrademarkStatus.ACTIVE_TRADEMARK:
                return TrademarkStatus.ACTIVE_TRADEMARK
        
        return TrademarkStatus.NO_TRADEMARK
    
    async def check_brand(self, brand: str) -> TrademarkStatus:
        """Check brand name for trademarks."""
        if not brand or len(brand) < 2:
            return TrademarkStatus.NOT_CHECKED
        
        return await self.check_trademark(brand)
    
    async def bulk_check(self, terms: List[str]) -> List[TrademarkStatus]:
        """
        Check multiple terms.
        
        Returns list of statuses in same order as input.
        """
        results = []
        for term in terms:
            status = await self.check_trademark(term)
            results.append(status)
        return results
