"""
Blacklist for trademarked/protected terms
Includes: sports teams, celebrities, brands, proper nouns
"""

# NFL Teams
NFL_TEAMS = [
    "cowboys", "patriots", "packers", "49ers", "steelers", "chiefs", "raiders",
    "eagles", "giants", "bears", "broncos", "seahawks", "rams", "bills",
    "texans", "browns", "bengals", "ravens", "colts", "titans", "jaguars",
    "saints", "buccaneers", "panthers", "falcons", "cardinals", "chargers",
    "jets", "dolphins", "vikings", "lions", "commanders"
]

# NBA Teams
NBA_TEAMS = [
    "lakers", "celtics", "warriors", "bulls", "heat", "knicks", "nets",
    "rockets", "spurs", "mavericks", "clippers", "jazz", "suns", "nuggets",
    "blazers", "kings", "thunder", "timberwolves", "pelicans", "grizzlies",
    "raptors", "wizards", "hornets", "pistons", "cavaliers", "pacers",
    "hawks", "bucks", "76ers", "magic"
]

# NHL Teams
NHL_TEAMS = [
    "maple leafs", "canadiens", "bruins", "rangers", "blackhawks", "red wings",
    "penguins", "flyers", "capitals", "lightning", "avalanche", "oilers",
    "flames", "canucks", "kings", "sharks", "ducks", "golden knights",
    "devils", "islanders", "sabres", "senators", "jets", "blue jackets",
    "hurricanes", "panthers", "predators", "blues", "stars", "wild", "kraken"
]

# MLB Teams
MLB_TEAMS = [
    "yankees", "red sox", "dodgers", "cubs", "cardinals", "giants", "mets",
    "phillies", "braves", "astros", "rangers", "angels", "athletics", "mariners",
    "padres", "rockies", "diamondbacks", "white sox", "tigers", "twins",
    "indians", "guardians", "royals", "orioles", "rays", "blue jays",
    "nationals", "marlins", "pirates", "reds", "brewers"
]

# Major Universities
UNIVERSITIES = [
    "alabama", "auburn", "clemson", "georgia", "lsu", "michigan", "ohio state",
    "notre dame", "usc", "ucla", "texas", "oklahoma", "florida", "penn state",
    "wisconsin", "oregon", "stanford", "duke", "unc", "kentucky"
]

# Generic Sport Terms (often trademarked when combined)
SPORT_KEYWORDS = [
    "nfl", "nba", "mlb", "nhl", "ncaa", "fifa", "ufc", "wwe", "nascar",
    "olympics", "super bowl", "world series", "stanley cup", "world cup"
]

# Known Brands
BRANDS = [
    "nike", "adidas", "puma", "under armour", "reebok", "new balance",
    "coca cola", "pepsi", "mcdonalds", "starbucks", "apple", "samsung",
    "disney", "marvel", "dc comics", "star wars", "pokemon", "nintendo",
    "playstation", "xbox", "fortnite", "minecraft"
]

# Combine all
ALL_BLACKLIST = set(
    NFL_TEAMS + NBA_TEAMS + NHL_TEAMS + MLB_TEAMS + 
    UNIVERSITIES + SPORT_KEYWORDS + BRANDS
)

def is_blacklisted(keyword: str) -> tuple[bool, str]:
    """
    Check if keyword contains blacklisted terms
    Returns: (is_blacklisted, reason)
    """
    keyword_lower = keyword.lower()
    
    # Check each term
    for term in ALL_BLACKLIST:
        if term in keyword_lower:
            return (True, f"Contains protected term: '{term}'")
    
    # Check for proper names (capitalized words that might be surnames/celebrities)
    words = keyword.split()
    capitalized_words = [w for w in words if w and w[0].isupper() and len(w) > 1]
    
    # If 2+ capitalized words (likely a person's name)
    if len(capitalized_words) >= 2:
        # Exceptions: common words that should be capitalized
        exceptions = {'Mom', 'Dad', 'Mama', 'Papa', 'Best', 'Life', 'Love', 'World'}
        non_exception_caps = [w for w in capitalized_words if w not in exceptions]
        
        if len(non_exception_caps) >= 2:
            return (True, f"Likely celebrity/person name: {' '.join(capitalized_words)}")
    
    return (False, "")

def get_safe_keywords_only(keywords: list[str]) -> list[str]:
    """Filter out blacklisted keywords"""
    safe = []
    for kw in keywords:
        is_blocked, reason = is_blacklisted(kw)
        if not is_blocked:
            safe.append(kw)
    return safe
