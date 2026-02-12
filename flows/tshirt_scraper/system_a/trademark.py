"""
Free trademark checker — blacklist + heuristics (no API needed).

193 known trademarked brands, symbol detection, pattern analysis.
"""

import re
from typing import List, Optional, Tuple
from .models import TrademarkStatus


KNOWN_TRADEMARKS = {
    # Entertainment & Media
    "disney", "marvel", "dc comics", "star wars", "harry potter",
    "lord of the rings", "game of thrones", "stranger things", "squid game",
    "the office", "friends", "seinfeld", "breaking bad", "simpsons",
    "south park", "rick and morty", "family guy", "spongebob",
    "ninja turtles", "power rangers", "transformers", "jurassic park",
    "jurassic world", "minions", "despicable me", "frozen", "pixar",
    "dreamworks", "warner bros", "universal", "paramount", "netflix",
    "hbo", "hulu",
    # Superheroes
    "batman", "superman", "spider-man", "spiderman", "spider man",
    "iron man", "captain america", "wonder woman", "aquaman", "deadpool",
    "wolverine", "hulk", "thor", "black panther", "avengers",
    "justice league", "x-men", "xmen", "fantastic four", "flash",
    # Anime & Manga
    "naruto", "dragon ball", "one piece", "pokemon", "pikachu",
    "hello kitty", "sailor moon", "attack on titan", "my hero academia",
    "demon slayer", "jujutsu kaisen", "one punch man", "bleach",
    "hunter x hunter", "fullmetal alchemist", "studio ghibli",
    "totoro", "spirited away",
    # Gaming
    "minecraft", "fortnite", "roblox", "zelda", "mario", "luigi",
    "sonic", "pac-man", "pacman", "tetris", "playstation", "xbox",
    "nintendo", "sega", "atari", "call of duty", "grand theft auto",
    "gta", "halo", "overwatch", "league of legends", "world of warcraft",
    "among us", "fall guys",
    # Music
    "beatles", "rolling stones", "metallica", "nirvana", "ac/dc",
    "acdc", "pink floyd", "led zeppelin", "guns n roses", "kiss",
    "grateful dead", "queen", "bob marley", "elvis", "taylor swift",
    "beyonce", "bts",
    # Sports Teams & Leagues
    "nfl", "nba", "mlb", "nhl", "fifa", "premier league",
    "yankees", "lakers", "cowboys", "patriots",
    # Fashion Brands
    "nike", "adidas", "puma", "reebok", "under armour",
    "gucci", "louis vuitton", "chanel", "prada", "versace",
    "ralph lauren", "calvin klein", "tommy hilfiger", "lacoste",
    "north face", "patagonia", "carhartt", "levis", "levi's",
    "gap", "zara", "h&m",
    # Tech
    "apple", "google", "microsoft", "amazon", "facebook", "meta",
    "instagram", "tiktok", "twitter", "snapchat", "youtube",
    "tesla", "spacex", "nasa",
    # Food & Drink
    "coca-cola", "coca cola", "pepsi", "starbucks", "mcdonald",
    "mcdonalds", "burger king", "jack daniels", "budweiser",
    "red bull", "monster energy", "mountain dew",
    # Automotive
    "ford", "chevrolet", "chevy", "dodge", "jeep", "harley-davidson",
    "harley davidson", "ferrari", "lamborghini", "porsche", "bmw",
    "mercedes", "audi", "toyota", "honda",
    # Other
    "barbie", "hot wheels", "lego", "nerf", "monopoly",
    "coca cola", "pepsi cola",
}

# Words that are common English but also trademarks — only flag when capitalized
EXACT_MATCH_TM = {
    "apple", "amazon", "champion", "supreme", "gap", "guess",
    "coach", "dove", "delta", "jaguar", "mustang", "ranger",
    "explorer", "pioneer", "maverick", "patriot", "viper",
}


class TrademarkChecker:
    """Free trademark checker using blacklist + heuristics."""

    def is_enabled(self) -> bool:
        return True

    def check_trademark(self, text: str) -> dict:
        """Check text for trademark issues. Returns {status, matches, confidence}."""
        if not text or len(text) < 2:
            return {"status": "clear", "matches": [], "confidence": 0.0}

        matches = []
        text_lower = text.lower()

        # 1. Check against known trademarks
        for tm in KNOWN_TRADEMARKS:
            if tm in EXACT_MATCH_TM:
                # Only match if capitalized in original text
                pattern = re.compile(re.escape(tm), re.IGNORECASE)
                for m in pattern.finditer(text):
                    found = m.group()
                    if found[0].isupper():
                        matches.append({"term": found, "source": "blacklist", "confidence": 0.95})
            else:
                if tm in text_lower:
                    matches.append({"term": tm, "source": "blacklist", "confidence": 0.95})

        # 2. Symbol detection
        for symbol, name in [("\u00ae", "registered"), ("\u2122", "trademark"), ("\u00a9", "copyright")]:
            if symbol in text:
                matches.append({"term": f"{name} symbol", "source": "symbol", "confidence": 0.99})

        # 3. ALL CAPS brand-like patterns (2-4 words, all uppercase)
        caps_pattern = re.compile(r'\b([A-Z]{2,}(?:\s+[A-Z]{2,}){0,3})\b')
        for m in caps_pattern.finditer(text):
            word = m.group(1)
            if len(word) > 3 and word not in {"USA", "NYC", "NFL", "NBA", "MLB", "NEW", "THE", "AND", "FOR"}:
                matches.append({"term": word, "source": "caps_pattern", "confidence": 0.5})

        if not matches:
            return {"status": "clear", "matches": [], "confidence": 0.0}

        max_conf = max(m["confidence"] for m in matches)
        status = "risky" if max_conf >= 0.8 else "warning"
        return {"status": status, "matches": matches, "confidence": max_conf}

    def check_brand(self, brand: str) -> TrademarkStatus:
        """Check brand name. Returns TrademarkStatus enum."""
        result = self.check_trademark(brand)
        if result["status"] == "risky":
            return TrademarkStatus.ACTIVE_TRADEMARK
        elif result["status"] == "warning":
            return TrademarkStatus.NO_TRADEMARK  # Low confidence
        return TrademarkStatus.NO_TRADEMARK

    def check_product_title(self, title: str) -> TrademarkStatus:
        """Check product title for trademark issues."""
        result = self.check_trademark(title)
        if result["status"] == "risky":
            return TrademarkStatus.ACTIVE_TRADEMARK
        return TrademarkStatus.NO_TRADEMARK

    def bulk_check(self, terms: List[str]) -> List[TrademarkStatus]:
        """Check multiple terms."""
        return [self.check_brand(t) for t in terms]
