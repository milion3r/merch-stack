"""Merch by Amazon detection from Oxylabs API response data.

Ported from System B (browser-based JS extraction) to work with
Oxylabs amazon_product API response fields.

4 detection signals:
  DESCRIPTION - "Lightweight, Classic fit" + "Double-needle sleeve" in bullet_points
  BRAND       - brand name contains generic merch patterns
  PRICE       - price in typical Merch range ($13-25)
  SELLER      - featured_merchant or buybox seller = "Amazon.com"

Any single signal → is_merch = True
"""
import re
import logging
from enum import Enum
from typing import Optional

logger = logging.getLogger(__name__)

# --- Configuration ---
MERCH_PRICE_MIN = 13.0
MERCH_PRICE_MAX = 25.99

# Standard Merch by Amazon t-shirt description fragments
MERCH_DESC_PATTERNS = [
    ("lightweight", "classic fit"),
    ("double-needle sleeve",),
    ("double-needle hem",),
]

# Generic brand patterns typical for Merch sellers (not real brands)
MERCH_BRAND_PATTERNS = [
    r"funny\s+\w+\s+(shirts?|tees?|apparel)",
    r"\w+\s+lover\s+gifts?",
    r"\w+\s+mom\s+(shirts?|tees?|gifts?)",
    r"\w+\s+dad\s+(shirts?|tees?|gifts?)",
    r"retro\s+vintage\s+\w+",
    r"\w+\s+humor\s+\w+",
    r"novelty\s+\w+\s+\w+",
]


class MerchSignal(str, Enum):
    DESCRIPTION = "description"
    BRAND = "brand"
    PRICE = "price"
    SELLER = "seller"


def detect_merch_signals(content: dict) -> list[MerchSignal]:
    """Analyze Oxylabs amazon_product content for Merch by Amazon signals.
    
    Args:
        content: The 'content' dict from Oxylabs results[0].content
        
    Returns:
        List of detected MerchSignal values. Empty = not Merch.
    """
    signals = []
    
    # --- DESCRIPTION signal ---
    # Merch products have standardized bullet points
    bp = content.get("bullet_points", "") or ""
    if isinstance(bp, list):
        bp = " ".join(str(b) for b in bp)
    bp_lower = bp.lower()
    
    desc = content.get("description", "") or ""
    if isinstance(desc, list):
        desc = " ".join(str(d) for d in desc)
    desc_lower = str(desc).lower()
    
    combined_text = bp_lower + " " + desc_lower
    
    # Check for the classic Merch t-shirt description
    has_lightweight_classic = "lightweight" in combined_text and "classic fit" in combined_text
    has_double_needle = "double-needle sleeve" in combined_text or "double-needle hem" in combined_text
    
    if has_lightweight_classic and has_double_needle:
        signals.append(MerchSignal.DESCRIPTION)
    
    # --- BRAND signal ---
    brand = content.get("brand", "") or ""
    if isinstance(brand, list):
        brand = " ".join(str(b) for b in brand)
    brand_lower = brand.lower() if isinstance(brand, str) else ""
    
    if brand_lower:
        for pattern in MERCH_BRAND_PATTERNS:
            if re.search(pattern, brand_lower):
                signals.append(MerchSignal.BRAND)
                break
    
    # --- PRICE signal ---
    price = content.get("price")
    if isinstance(price, (int, float)) and MERCH_PRICE_MIN <= price <= MERCH_PRICE_MAX:
        # Price alone is weak signal, only count if in standard Merch tiers
        merch_price_tiers = [13.99, 14.99, 15.99, 16.99, 17.99, 18.99, 19.99, 21.99, 22.99, 24.99]
        if any(abs(price - tier) < 0.02 for tier in merch_price_tiers):
            signals.append(MerchSignal.PRICE)
    
    # --- SELLER signal ---
    # Check featured_merchant and buybox for Amazon.com seller (Merch is sold by Amazon)
    fm = content.get("featured_merchant", {}) or {}
    if isinstance(fm, dict):
        seller_name = fm.get("seller_name", "") or fm.get("name", "") or ""
        if isinstance(seller_name, list):
            seller_name = " ".join(str(s) for s in seller_name)
        if "amazon.com" in str(seller_name).lower():
            signals.append(MerchSignal.SELLER)
    
    bb = content.get("buybox", {}) or {}
    if isinstance(bb, dict) and MerchSignal.SELLER not in signals:
        bb_seller = bb.get("seller_name", "") or bb.get("sold_by", "") or ""
        if isinstance(bb_seller, list):
            bb_seller = " ".join(str(s) for s in bb_seller)
        if "amazon.com" in str(bb_seller).lower():
            signals.append(MerchSignal.SELLER)
    
    return signals


def is_merch_by_amazon(content: dict, min_signals: int = 1) -> tuple[bool, list[str]]:
    """Determine if product is Merch by Amazon.
    
    Args:
        content: Oxylabs product content dict
        min_signals: Minimum signals required (default 1)
        
    Returns:
        (is_merch, signal_names) tuple
    """
    try:
        signals = detect_merch_signals(content)
    except Exception as e:
        logger.warning(f"Merch detection error: {e}")
        signals = []
    signal_names = [s.value for s in signals]
    is_merch = len(signals) >= min_signals
    
    if is_merch:
        logger.debug(f"Merch detected: signals={signal_names}")
    
    return is_merch, signal_names


def classify_product_type(content: dict) -> str:
    """Classify product as 'merch', 'fba', or 'unknown'.
    
    Uses signal strength:
      - 2+ signals = definitely merch
      - 1 signal (DESCRIPTION or SELLER) = likely merch  
      - 1 signal (PRICE or BRAND only) = unknown
      - 0 signals = fba (or other non-merch)
    """
    signals = detect_merch_signals(content)
    
    if len(signals) >= 2:
        return "merch"
    
    if len(signals) == 1:
        sig = signals[0]
        if sig in (MerchSignal.DESCRIPTION, MerchSignal.SELLER):
            return "merch"  # Strong single signal
        return "unknown"  # Weak single signal (price or brand alone)
    
    return "fba"
