"""
Filter and deduplicate keywords for T-shirt niches
"""
import re
from typing import List, Set

# Product types to filter OUT (nie są T-shirts)
NON_TSHIRT_PRODUCTS = [
    'hoodie', 'hoodies',
    'sweatshirt', 'sweatshirts',
    'socks', 'sock',
    'mug', 'mugs',
    'hat', 'hats', 'cap', 'caps',
    'jacket', 'jackets',
    'pants', 'shorts',
    'slippers', 'shoes',
    'bag', 'bags', 'tote',
    'pillow', 'pillows',
    'blanket', 'blankets',
    'sticker', 'stickers',
    'card', 'cards',
    'keychain', 'keychains',
    'phone case',
    'poster', 'posters',
    'long sleeve', 'long-sleeve',
    'tank top', 'tank tops',
    'v-neck', 'vneck'
]

# Generic clothing descriptors to remove
GENERIC_CLOTHING_WORDS = [
    't-shirt', 'tshirt', 't shirt', 'tee', 'shirt', 'shirts',
    'for women', 'for men', 'for kids', 'for girls', 'for boys',
    'womens', 'mens', 'kids', 'women', 'men',
    'unisex', 'adult', 'youth',
    'clothing', 'apparel', 'wear',
    'gift', 'gifts',
    'funny', 'cute', 'cool', 'awesome'  # Keep these in base niche, but remove from duplicates
]

def extract_base_niche(keyword: str) -> str:
    """
    Extract the core niche from a keyword by removing product types and generic words.
    
    Example:
        "funny dog mom shirts for women" -> "dog mom"
        "sarcastic nurse t-shirt" -> "sarcastic nurse"
    """
    keyword_lower = keyword.lower()
    
    # Remove all generic clothing words
    for word in GENERIC_CLOTHING_WORDS:
        keyword_lower = re.sub(r'\b' + re.escape(word) + r'\b', '', keyword_lower)
    
    # Clean up whitespace
    base = ' '.join(keyword_lower.split())
    return base.strip()

def is_tshirt_relevant(keyword: str) -> bool:
    """
    Check if keyword is relevant for T-shirt designs.
    Returns False if it's for other product types.
    """
    keyword_lower = keyword.lower()
    
    # Check for non-tshirt products
    for product in NON_TSHIRT_PRODUCTS:
        if product in keyword_lower:
            return False
    
    return True

def deduplicate_keywords(keywords: List[str]) -> List[str]:
    """
    Deduplicate keywords based on their base niche.
    Keeps only the shortest/cleanest version of each niche.
    
    Example:
        Input: ["funny dog mom", "funny dog mom shirt", "funny dog mom shirts for women"]
        Output: ["funny dog mom"]
    """
    # Group by base niche
    niche_groups = {}
    
    for kw in keywords:
        # Skip non-tshirt keywords
        if not is_tshirt_relevant(kw):
            continue
            
        base = extract_base_niche(kw)
        
        # Skip if base is too short or empty
        if not base or len(base) < 3:
            continue
        
        # Keep the shortest keyword for each base niche
        if base not in niche_groups:
            niche_groups[base] = kw
        else:
            # Prefer shorter keywords (they're usually cleaner)
            if len(kw) < len(niche_groups[base]):
                niche_groups[base] = kw
    
    # Return unique base niches
    return list(set(niche_groups.keys()))

def filter_keywords_for_tshirts(keywords: List[str], max_results: int = 20) -> List[str]:
    """
    Main function: Filter and deduplicate keywords for T-shirt niches.
    
    Args:
        keywords: Raw keyword list
        max_results: Maximum number of unique niches to return
        
    Returns:
        Filtered and deduplicated list of T-shirt niches
    """
    # Step 1: Remove non-tshirt products
    tshirt_keywords = [kw for kw in keywords if is_tshirt_relevant(kw)]
    
    # Step 2: Deduplicate based on base niche
    unique_niches = deduplicate_keywords(tshirt_keywords)
    
    # Step 3: Limit results
    return unique_niches[:max_results]

# --- Test ---
if __name__ == "__main__":
    test_keywords = [
        "funny dog mom",
        "funny dog mom shirts",
        "funny dog mom shirts for women",
        "funny dog mom hoodie",  # Should be filtered out
        "funny dog mom socks",    # Should be filtered out
        "sarcastic nurse",
        "sarcastic nurse t-shirt",
        "sarcastic nurse shirt for women",
        "cat mom",
        "cat mom mug"  # Should be filtered out
    ]
    
    print("Original keywords:")
    for kw in test_keywords:
        print(f"  - {kw}")
    
    print("\nFiltered T-shirt niches:")
    filtered = filter_keywords_for_tshirts(test_keywords)
    for kw in filtered:
        print(f"  ✅ {kw}")
    
    print(f"\n📊 Reduced from {len(test_keywords)} to {len(filtered)} unique niches")
