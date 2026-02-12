"""System B — Trademark Checker (FREE — no API required).

Uses:
1. Built-in blacklist of ~200+ known trademarked brands in Amazon t-shirt space
2. Pattern-based heuristic detection (®, ™, known franchise patterns)
3. Smart word analysis — flags terms that look like registered brands
"""
import re
import logging
from typing import Optional

logger = logging.getLogger(__name__)

# ── Known Trademarked Brands (Amazon Merch t-shirt space) ────
# These appear frequently on Amazon and ARE trademarked.
# Selling products with these terms = trademark violation risk.
KNOWN_TRADEMARKS = {
    # Entertainment / Studios
    "disney", "marvel", "dc comics", "warner bros", "pixar", "dreamworks",
    "lucasfilm", "universal", "paramount", "lionsgate", "mgm",
    # Superheroes / Franchises
    "batman", "superman", "spider-man", "spiderman", "iron man", "hulk",
    "captain america", "thor", "black panther", "wonder woman", "aquaman",
    "deadpool", "wolverine", "x-men", "avengers", "justice league",
    "guardians of the galaxy", "fantastic four",
    # Star Wars
    "star wars", "jedi", "sith", "darth vader", "yoda", "mandalorian",
    "baby yoda", "grogu", "chewbacca", "millennium falcon", "lightsaber",
    # Harry Potter
    "harry potter", "hogwarts", "gryffindor", "slytherin", "hufflepuff",
    "ravenclaw", "quidditch", "muggle", "voldemort", "dumbledore",
    # Anime / Manga
    "pokemon", "pikachu", "naruto", "dragon ball", "one piece", "my hero academia",
    "attack on titan", "demon slayer", "jujutsu kaisen", "sailor moon",
    "studio ghibli", "totoro", "spirited away",
    # Gaming
    "nintendo", "mario", "zelda", "minecraft", "fortnite", "roblox",
    "playstation", "xbox", "halo", "call of duty", "grand theft auto",
    "league of legends", "overwatch", "among us", "sonic",
    # TV Shows
    "game of thrones", "stranger things", "the office", "friends",
    "breaking bad", "rick and morty", "simpsons", "family guy",
    "south park", "spongebob", "squid game", "the witcher",
    "peaky blinders", "mandalorian", "house of the dragon",
    # Music / Artists
    "beatles", "rolling stones", "metallica", "nirvana", "ac/dc",
    "led zeppelin", "pink floyd", "guns n roses", "iron maiden",
    "grateful dead", "bob marley", "elvis", "taylor swift", "beyonce",
    # Sports / Brands
    "nike", "adidas", "puma", "reebok", "under armour", "new balance",
    "nfl", "nba", "mlb", "nhl", "fifa", "ufc", "wwe",
    "yankees", "lakers", "cowboys", "patriots",
    # Fashion / Luxury
    "gucci", "louis vuitton", "chanel", "versace", "prada", "hermes",
    "burberry", "fendi", "dior", "armani", "ralph lauren", "tommy hilfiger",
    "calvin klein", "hugo boss",
    # Tech
    "apple", "google", "microsoft", "amazon", "tesla", "spacex", "nasa",
    "facebook", "instagram", "tiktok", "youtube", "twitter",
    # Food / Drink
    "coca-cola", "coca cola", "pepsi", "starbucks", "mcdonalds",
    "burger king", "jack daniels", "budweiser", "red bull",
    # Cars
    "ferrari", "lamborghini", "porsche", "bmw", "mercedes", "ford",
    "chevrolet", "jeep", "harley davidson", "harley-davidson",
    # Miscellaneous popular TM
    "hello kitty", "barbie", "hot wheels", "lego", "nerf",
    "transformers", "power rangers", "teenage mutant ninja turtles", "tmnt",
    "sesame street", "peppa pig", "paw patrol", "bluey",
    "star trek", "lord of the rings", "hobbit",
    "coca cola", "dr pepper", "mountain dew",
    "john deere", "caterpillar", "stanley",
    "supreme", "off-white", "bape", "champion",
}

# Single-word trademarks that need exact match (common English words that ARE trademarked)
EXACT_MATCH_TM = {
    "apple", "champion", "supreme", "stanley", "ford", "jeep",
    "puma", "sonic", "thor", "hulk", "yoda",
}


class TrademarkChecker:
    """Free trademark checker using blacklist + heuristics.

    Methods:
    1. Blacklist — instant match against ~200+ known trademarks
    2. Symbol detection — ® ™ in product title/brand
    3. Pattern analysis — multi-word capitalized phrases (brand-like)
    """

    def __init__(self):
        self._checked_count = 0

    @property
    def is_configured(self) -> bool:
        return True  # always available — no API needed

    def check(self, text: str) -> dict:
        """Check text for trademark risks.

        Returns:
            {"status": "clear"|"risky"|"warning",
             "matches": [{"term": ..., "method": ..., "confidence": ...}]}
        """
        if not text or not text.strip():
            return {"status": "clear", "matches": []}

        self._checked_count += 1
        matches = []

        # Method 1: Blacklist check
        matches.extend(self._check_blacklist(text))

        # Method 2: Symbol detection (® ™ ©)
        matches.extend(self._check_symbols(text))

        # Method 3: Brand-like pattern detection
        matches.extend(self._check_patterns(text))

        # Deduplicate
        seen = set()
        unique = []
        for m in matches:
            key = m["term"].lower()
            if key not in seen:
                seen.add(key)
                unique.append(m)

        if not unique:
            return {"status": "clear", "matches": []}

        high_confidence = any(m["confidence"] >= 0.8 for m in unique)
        status = "risky" if high_confidence else "warning"
        return {"status": status, "matches": unique[:10]}

    def _check_blacklist(self, text: str) -> list[dict]:
        """Check against known trademark database."""
        text_lower = text.lower()
        matches = []

        for tm in KNOWN_TRADEMARKS:
            if tm in EXACT_MATCH_TM:
                # Exact word match for common English words
                if re.search(rf'\b{re.escape(tm)}\b', text_lower):
                    # Only flag if it looks like a brand reference (capitalized in original)
                    cap_pattern = re.compile(rf'\b{re.escape(tm)}\b', re.IGNORECASE)
                    found = cap_pattern.search(text)
                    if found and found.group()[0].isupper():
                        matches.append({
                            "term": tm,
                            "method": "blacklist",
                            "confidence": 0.9,
                        })
            else:
                if tm in text_lower:
                    matches.append({
                        "term": tm,
                        "method": "blacklist",
                        "confidence": 0.95,
                    })

        return matches

    def _check_symbols(self, text: str) -> list[dict]:
        """Detect ® ™ © symbols indicating registered trademarks."""
        matches = []
        # Find words before ® or ™
        for match in re.finditer(r'(\w[\w\s]{1,30}?)\s*[®™©]', text):
            term = match.group(1).strip()
            if len(term) >= 2:
                matches.append({
                    "term": term,
                    "method": "symbol",
                    "confidence": 0.99,
                })
        return matches

    def _check_patterns(self, text: str) -> list[dict]:
        """Detect brand-like patterns — ALL CAPS phrases, etc."""
        matches = []

        # ALL CAPS multi-word (likely brand): "ACME CORP", but skip generic like "T-SHIRT"
        generic_caps = {"T-SHIRT", "GRAPHIC", "TEE", "SHIRT", "MEN", "WOMEN", "USA", "NYC"}
        for match in re.finditer(r'\b([A-Z]{2,}(?:\s+[A-Z]{2,})+)\b', text):
            phrase = match.group(1)
            words = phrase.split()
            non_generic = [w for w in words if w not in generic_caps]
            if len(non_generic) >= 1 and len(phrase) >= 4:
                matches.append({
                    "term": phrase,
                    "method": "pattern_allcaps",
                    "confidence": 0.5,
                })

        return matches

    @staticmethod
    def _extract_searchable(text: str) -> list[str]:
        """Extract meaningful search terms from product title/brand."""
        if not text:
            return []
        generic = {
            "t-shirt", "tshirt", "shirt", "tee", "graphic", "funny", "cool",
            "vintage", "retro", "men", "women", "unisex", "adult", "cotton",
            "polyester", "lightweight", "classic", "fit", "sleeve", "short",
            "long", "neck", "crew", "round", "novelty", "for", "with",
            "the", "and", "of", "in", "on", "a", "an", "to", "is",
            "gift", "birthday", "christmas", "halloween", "ideas",
            "size", "small", "medium", "large", "xl", "xxl",
        }
        words = re.findall(r"[A-Za-z']+", text)
        meaningful = [w for w in words if w.lower() not in generic and len(w) >= 3]
        terms = []
        if len(meaningful) >= 2:
            terms.append(" ".join(meaningful[:2]))
        if meaningful:
            terms.append(meaningful[0])
        return terms[:2]


# Singleton
_checker = None

def get_checker() -> TrademarkChecker:
    global _checker
    if _checker is None:
        _checker = TrademarkChecker()
    return _checker
