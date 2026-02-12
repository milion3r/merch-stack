"""
Google Trends integration using trendspyg.

Discovers trending keywords related to t-shirts.
Interface stability: STABLE - trendspyg API is stable.
"""

import asyncio
from typing import List, Optional
from datetime import datetime, timedelta

from .models import Keyword


class TrendsDiscovery:
    """Google Trends keyword discovery."""
    
    def __init__(self):
        self.tshirt_categories = [
            "t-shirts",
            "graphic tees",
            "funny shirts",
            "apparel",
            "clothing",
            "fashion",
            "custom shirts"
        ]
    
    async def get_trending_keywords(self, category: Optional[str] = None) -> List[Keyword]:
        """
        Get trending keywords from Google Trends.
        
        Uses trendspyg to fetch RSS trends feed.
        """
        try:
            # Import here to avoid issues if not installed
            from trendspyg import download_google_trends_rss
            
            keywords = []
            
            # If no category specified, use all t-shirt categories
            categories = [category] if category else self.tshirt_categories
            
            for cat in categories:
                try:
                    # Get US trends (trendspyg returns global trending, no category filter)
                    trends = await asyncio.to_thread(
                        download_google_trends_rss,
                        geo='US',
                        output_format='dict'
                    )
                    
                    if not trends:
                        continue
                    
                    # Convert to Keyword objects
                    for i, trend in enumerate(trends[:10]):  # Top 10
                        # Trend format varies, extract title
                        title = trend.get('title', '') if isinstance(trend, dict) else str(trend)
                        
                        if not title or len(title) < 3:
                            continue
                        
                        # Calculate priority (higher for top trends)
                        priority = 10 - i  # 10 for #1, 1 for #10
                        
                        keyword = Keyword(
                            keyword=title.lower().strip(),
                            source="trends",
                            priority=priority
                        )
                        keywords.append(keyword)
                
                except Exception as e:
                    print(f"Error fetching trends for '{cat}': {e}")
                    continue
            
            # Deduplicate
            seen = set()
            unique = []
            for kw in keywords:
                if kw.keyword not in seen:
                    seen.add(kw.keyword)
                    unique.append(kw)
            
            return unique
        
        except ImportError:
            print("trendspyg not installed, skipping trends discovery")
            return []
        except Exception as e:
            print(f"Trends discovery error: {e}")
            return []
    
    async def get_seasonal_keywords(self) -> List[Keyword]:
        """
        Generate seasonal keywords based on current date.
        
        Returns keywords for upcoming holidays/seasons.
        """
        keywords = []
        now = datetime.utcnow()
        month = now.month
        
        # Seasonal mapping
        seasonal_map = {
            1: ["new year", "winter", "snow", "skiing"],  # January
            2: ["valentine", "love", "hearts", "couples"],  # February
            3: ["st patricks", "irish", "green", "spring"],  # March
            4: ["easter", "spring", "flowers", "bunny"],  # April
            5: ["mothers day", "mom", "spring", "flowers"],  # May
            6: ["fathers day", "dad", "summer", "beach"],  # June
            7: ["independence day", "july 4th", "america", "patriotic"],  # July
            8: ["back to school", "summer", "vacation", "beach"],  # August
            9: ["labor day", "autumn", "fall", "school"],  # September
            10: ["halloween", "scary", "pumpkin", "costume"],  # October
            11: ["thanksgiving", "turkey", "autumn", "fall"],  # November
            12: ["christmas", "holiday", "santa", "winter"]  # December
        }
        
        # Get current month and next month
        current_season = seasonal_map.get(month, [])
        next_month = (month % 12) + 1
        next_season = seasonal_map.get(next_month, [])
        
        # Combine and create keywords
        all_seasonal = current_season + next_season
        
        for term in all_seasonal:
            keywords.append(Keyword(
                keyword=term,
                source="seasonal",
                priority=8
            ))
        
        return keywords
    
    async def get_evergreen_keywords(self) -> List[Keyword]:
        """
        Get evergreen t-shirt keywords that are always relevant.
        """
        evergreen = [
            # Animals
            "cat", "dog", "unicorn", "dinosaur", "panda",
            # Professions
            "nurse", "teacher", "firefighter", "police", "engineer",
            # Hobbies
            "gaming", "fishing", "camping", "hiking", "yoga",
            # Humor
            "sarcastic", "funny quotes", "dad jokes", "puns",
            # Family
            "mom life", "dad life", "grandma", "grandpa", "family",
            # Lifestyle
            "coffee", "wine", "beer", "fitness", "music",
            # Generic
            "vintage", "retro", "minimalist", "aesthetic"
        ]
        
        keywords = []
        for term in evergreen:
            keywords.append(Keyword(
                keyword=term,
                source="evergreen",
                priority=5
            ))
        
        return keywords
    
    async def discover_all(self) -> List[Keyword]:
        """
        Run all discovery methods and combine results.
        """
        tasks = [
            self.get_trending_keywords(),
            self.get_seasonal_keywords(),
            self.get_evergreen_keywords()
        ]
        
        results = await asyncio.gather(*tasks, return_exceptions=True)
        
        all_keywords = []
        for result in results:
            if isinstance(result, list):
                all_keywords.extend(result)
        
        # Deduplicate by keyword
        seen = {}
        for kw in all_keywords:
            if kw.keyword in seen:
                # Keep higher priority
                if kw.priority > seen[kw.keyword].priority:
                    seen[kw.keyword] = kw
            else:
                seen[kw.keyword] = kw
        
        return list(seen.values())
