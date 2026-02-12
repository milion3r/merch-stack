"""System B — Google Trends integration via trendspyg."""
import logging
from typing import Optional

logger = logging.getLogger(__name__)


def get_trending_keywords(geo: str = "US", category: str = "all") -> list[dict]:
    """Get current Google Trends. Returns list of {title, traffic, link}."""
    try:
        from trendspyg import download_google_trends_rss
        trends = download_google_trends_rss(geo=geo)
        if isinstance(trends, dict):
            items = trends.get("items", trends.get("entries", []))
        elif isinstance(trends, list):
            items = trends
        else:
            items = []

        results = []
        for item in items[:50]:
            if isinstance(item, dict):
                results.append({
                    "title": item.get("title", item.get("query", "")),
                    "traffic": item.get("approx_traffic", item.get("traffic", "")),
                    "link": item.get("link", item.get("url", "")),
                })
            elif isinstance(item, str):
                results.append({"title": item, "traffic": "", "link": ""})

        logger.info(f"[Trends] {len(results)} trending keywords ({geo})")
        return results
    except ImportError:
        logger.warning("trendspyg not installed")
        return []
    except Exception as e:
        logger.warning(f"[Trends] Error: {e}")
        return []


def filter_tshirt_relevant(trends: list[dict]) -> list[str]:
    """Filter trends for t-shirt niche relevance.
    
    Strategy: look for pop culture, memes, events, celebrities
    that could drive t-shirt demand.
    """
    relevant_patterns = [
        # Pop culture & entertainment
        "movie", "show", "series", "season", "premiere", "trailer",
        "star", "celebrity", "actor", "singer", "band", "album",
        # Events & holidays
        "day", "holiday", "festival", "championship", "super bowl",
        "world cup", "olympics", "election", "4th of july",
        # Memes & viral
        "meme", "viral", "trend", "tiktok", "challenge",
        # Sports
        "nfl", "nba", "mlb", "soccer", "football", "basketball",
        # Categories good for t-shirts
        "game", "anime", "marvel", "disney", "pokemon", "dragon",
        "cat", "dog", "beer", "coffee", "camping", "fishing",
    ]

    results = []
    for t in trends:
        title = (t.get("title") or "").lower()
        # Direct match on patterns
        if any(p in title for p in relevant_patterns):
            results.append(t["title"])
            continue
        # High traffic items (anyone might buy a t-shirt about trending topic)
        traffic = str(t.get("traffic", "")).replace(",", "").replace("+", "")
        try:
            if traffic and int(traffic) > 500000:
                results.append(t["title"])
        except (ValueError, TypeError):
            pass

    return results[:20]


def generate_tshirt_keywords(trend_titles: list[str]) -> list[str]:
    """Turn trending topics into t-shirt search keywords."""
    keywords = []
    for title in trend_titles:
        # "Topic Name" → "topic name t-shirt"
        clean = title.strip().lower()
        if clean and len(clean) > 2:
            keywords.append(f"{clean} t-shirt")
            keywords.append(f"funny {clean} t-shirt")
    return keywords[:30]


def discover_trend_keywords(geo: str = "US") -> list[str]:
    """Full pipeline: get trends → filter relevant → generate keywords."""
    trends = get_trending_keywords(geo)
    if not trends:
        return []
    relevant = filter_tshirt_relevant(trends)
    keywords = generate_tshirt_keywords(relevant)
    logger.info(f"[Trends] Discovered {len(keywords)} trend-based keywords from {len(relevant)} topics")
    return keywords
