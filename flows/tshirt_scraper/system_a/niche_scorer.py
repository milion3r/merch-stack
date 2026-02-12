"""
Niche scoring algorithm for profitability analysis.

Evaluates niches based on:
- BSR (lower = more sales)
- Competition (lower = easier entry)
- Price (optimal $15-25 range)
- Trademark risk (avoid protected terms)
"""

from typing import List, Dict, Optional
from statistics import mean, median
import asyncio

from .models import Product, Niche, TrademarkStatus
from .db import db


class NicheScorer:
    """Niche opportunity scorer."""
    
    def __init__(self):
        pass
    
    async def score_keyword_niche(self, keyword: str, products: List[Product]) -> Optional[Niche]:
        """
        Score a keyword niche based on products found.
        
        Returns Niche object with opportunity score.
        """
        if not products:
            return None
        
        # Filter to only products with BSR (these are selling)
        selling_products = [p for p in products if p.bsr is not None]
        
        if not selling_products:
            # No sales data
            return Niche(
                keyword=keyword,
                competition_count=len(products),
                opportunity_score=0.0
            )
        
        # Calculate metrics
        bsr_values = [p.bsr for p in selling_products]
        price_values = [p.price for p in selling_products if p.price]
        
        avg_bsr = mean(bsr_values) if bsr_values else None
        median_price = median(price_values) if price_values else None
        
        # Count Merch by Amazon products
        merch_count = sum(1 for p in products if p.is_merch_by_amazon)
        
        # Check trademark risk
        trademark_risk = any(
            p.trademark_status == TrademarkStatus.ACTIVE_TRADEMARK 
            for p in products
        )
        
        # Get top ASINs (by BSR)
        top_products = sorted(selling_products, key=lambda p: p.bsr)[:5]
        top_asins = [p.asin for p in top_products]
        
        # Create niche
        niche = Niche(
            keyword=keyword,
            avg_bsr=avg_bsr,
            median_price=median_price,
            competition_count=len(products),
            merch_product_count=merch_count,
            trademark_risk=trademark_risk,
            top_asins=top_asins
        )
        
        # Calculate score
        niche.calculate_score()
        
        return niche
    
    async def score_all_keywords(self) -> List[Niche]:
        """
        Score all keywords in database.
        
        Groups products by keyword and scores each niche.
        """
        await db.connect()
        
        async with db.pool.acquire() as conn:
            # Get all unique keywords from products
            rows = await conn.fetch("""
                SELECT DISTINCT jsonb_array_elements_text(keywords) as keyword
                FROM products
                WHERE keywords IS NOT NULL
            """)
            
            keywords = [row['keyword'] for row in rows]
        
        niches = []
        
        for keyword in keywords:
            # Get products for this keyword
            async with db.pool.acquire() as conn:
                rows = await conn.fetch("""
                    SELECT * FROM products
                    WHERE keywords @> $1::jsonb
                """, f'["{keyword}"]')
            
            products = [db._row_to_product(dict(row)) for row in rows]
            
            # Score niche
            niche = await self.score_keyword_niche(keyword, products)
            if niche:
                niches.append(niche)
        
        # Sort by score
        niches.sort(key=lambda n: n.opportunity_score, reverse=True)
        
        return niches
    
    async def find_low_competition_high_sales(self, min_score: float = 50.0) -> List[Niche]:
        """
        Find niches with low competition but high sales potential.
        
        These are the golden opportunities.
        """
        niches = await self.score_all_keywords()
        
        # Filter by criteria
        opportunities = [
            n for n in niches
            if n.opportunity_score >= min_score
            and n.competition_count < 100
            and n.avg_bsr and n.avg_bsr < 100000
            and not n.trademark_risk
        ]
        
        return opportunities
    
    async def analyze_price_trends(self) -> Dict[str, any]:
        """
        Analyze price distribution across all products.
        
        Returns insights on optimal pricing.
        """
        await db.connect()
        
        async with db.pool.acquire() as conn:
            rows = await conn.fetch("""
                SELECT price, bsr, is_merch_by_amazon
                FROM products
                WHERE price IS NOT NULL AND bsr IS NOT NULL
            """)
        
        prices = [row['price'] for row in rows]
        
        if not prices:
            return {}
        
        # Price ranges
        price_ranges = {
            "under_15": [],
            "15_to_20": [],
            "20_to_25": [],
            "25_to_30": [],
            "over_30": []
        }
        
        for row in rows:
            price = row['price']
            bsr = row['bsr']
            
            if price < 15:
                price_ranges["under_15"].append(bsr)
            elif 15 <= price < 20:
                price_ranges["15_to_20"].append(bsr)
            elif 20 <= price < 25:
                price_ranges["20_to_25"].append(bsr)
            elif 25 <= price < 30:
                price_ranges["25_to_30"].append(bsr)
            else:
                price_ranges["over_30"].append(bsr)
        
        # Calculate avg BSR for each range
        analysis = {}
        for range_name, bsr_values in price_ranges.items():
            if bsr_values:
                analysis[range_name] = {
                    "count": len(bsr_values),
                    "avg_bsr": mean(bsr_values),
                    "median_bsr": median(bsr_values),
                    "min_bsr": min(bsr_values)
                }
        
        return analysis
    
    async def generate_report(self) -> Dict[str, any]:
        """
        Generate comprehensive niche report.
        
        Returns:
        - Top 20 opportunities
        - Price analysis
        - Competition insights
        - Trademark warnings
        """
        niches = await self.score_all_keywords()
        top_niches = niches[:20]
        
        # Price analysis
        price_analysis = await self.analyze_price_trends()
        
        # Competition stats
        await db.connect()
        async with db.pool.acquire() as conn:
            stats = await conn.fetchrow("""
                SELECT 
                    COUNT(DISTINCT asin) as total_products,
                    COUNT(DISTINCT asin) FILTER (WHERE is_merch_by_amazon) as merch_products,
                    AVG(bsr) FILTER (WHERE bsr IS NOT NULL) as avg_bsr,
                    AVG(price) FILTER (WHERE price IS NOT NULL) as avg_price,
                    COUNT(DISTINCT asin) FILTER (WHERE trademark_status = 'active_trademark') as trademark_issues
                FROM products
            """)
        
        report = {
            "generated_at": asyncio.get_event_loop().time(),
            "summary": {
                "total_products": stats['total_products'],
                "merch_products": stats['merch_products'],
                "avg_bsr": float(stats['avg_bsr']) if stats['avg_bsr'] else None,
                "avg_price": float(stats['avg_price']) if stats['avg_price'] else None,
                "trademark_issues": stats['trademark_issues']
            },
            "top_opportunities": [
                {
                    "keyword": n.keyword,
                    "score": n.opportunity_score,
                    "avg_bsr": n.avg_bsr,
                    "median_price": n.median_price,
                    "competition": n.competition_count,
                    "merch_count": n.merch_product_count,
                    "trademark_risk": n.trademark_risk
                }
                for n in top_niches
            ],
            "price_analysis": price_analysis,
            "recommendations": self._generate_recommendations(top_niches, price_analysis)
        }
        
        return report
    
    def _generate_recommendations(self, niches: List[Niche], price_analysis: Dict) -> List[str]:
        """Generate actionable recommendations."""
        recommendations = []
        
        if not niches:
            recommendations.append("No profitable niches found. Expand keyword discovery.")
            return recommendations
        
        # Top niche recommendation
        top = niches[0]
        recommendations.append(
            f"Top opportunity: '{top.keyword}' with {top.opportunity_score:.0f} score "
            f"(BSR: {f'{top.avg_bsr:.0f}' if top.avg_bsr else 'N/A'}, Competition: {top.competition_count})"
        )
        
        # Trademark warnings
        trademark_niches = [n for n in niches[:10] if n.trademark_risk]
        if trademark_niches:
            recommendations.append(
                f"⚠️ Trademark risk in {len(trademark_niches)} top niches. Avoid: " +
                ", ".join([n.keyword for n in trademark_niches[:3]])
            )
        
        # Price recommendations
        if price_analysis:
            best_range = min(
                price_analysis.items(),
                key=lambda x: x[1].get('avg_bsr', float('inf'))
            )
            recommendations.append(
                f"Optimal price range: {best_range[0].replace('_', ' ')} "
                f"(avg BSR: {best_range[1]['avg_bsr']:.0f})"
            )
        
        # Low competition opportunities
        low_comp = [n for n in niches[:20] if n.competition_count < 20]
        if low_comp:
            recommendations.append(
                f"Found {len(low_comp)} low-competition niches (< 20 competitors)"
            )
        
        return recommendations
