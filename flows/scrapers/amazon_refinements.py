"""Amazon search refinement IDs for Oxylabs API.

Values extracted from real Oxylabs responses stored in keyword_research_stats.refinements.
Used by search_products() to build refinement parameters.

Format: refinement_value as used in Oxylabs context[].value
  - Departments use "n:XXXXX" (Amazon node IDs)
  - Other filters use "p_XXX/YYYYY" format
"""

DEPARTMENTS = {
    "Men's Novelty T-Shirts": "n:9056987011",
    "Men's Fashion": "n:7147441011",
    "Women's Fashion": "n:7147440011",
    "Women's Novelty T-Shirts": "n:9056923011",
    "Boys' Fashion": "n:7147443011",
    "Girls' Novelty T-Shirts": "n:9057040011",
    "Boys' Novelty T-Shirts": "n:9057094011",
    "Girls' Fashion": "n:7147442011",
}

GENDERS = {
    "Men": "p_n_g-101015233022111/121075132011",
    "Women": "p_n_g-101015233022111/121075131011",
    "Girls": "p_n_g-101015233022111/121075133011",
    "Unisex": "p_n_g-101015233022111/121833112011",
}

THEMES = {
    "Animal": "p_n_pt_nav_size_boy_size_three/9214014011",
    "Anime": "p_n_pt_nav_size_boy_size_three/9214015011",
    "Careers & Professions": "p_n_pt_nav_size_boy_size_three/9214017011",
    "Cartoon": "p_n_pt_nav_size_boy_size_three/9214018011",
    "Cities, Countries & Flags": "p_n_pt_nav_size_boy_size_three/9214013011",
    "Fantasy & Sci-Fi": "p_n_pt_nav_size_boy_size_three/9214020011",
    "Food & Drink": "p_n_pt_nav_size_boy_size_three/9214021011",
    "Gamer": "p_n_pt_nav_size_boy_size_three/9214022011",
    "Hawaiian": "p_n_pt_nav_size_boy_size_three/9214023011",
    "Hobbies": "p_n_pt_nav_size_boy_size_three/9214024011",
    "Holiday & Seasonal": "p_n_pt_nav_size_boy_size_three/9214025011",
    "Humor": "p_n_pt_nav_size_boy_size_three/9214026011",
    "Literary": "p_n_pt_nav_size_boy_size_three/9214027011",
    "Maternity": "p_n_pt_nav_size_boy_size_three/9214028011",
    "Math & Science": "p_n_pt_nav_size_boy_size_three/9214029011",
    "Meme": "p_n_pt_nav_size_boy_size_three/9214030011",
    "Music & Band": "p_n_pt_nav_size_boy_size_three/17051383011",
    "Relatives & Family": "p_n_pt_nav_size_boy_size_three/9214031011",
    "Retro": "p_n_pt_nav_size_boy_size_three/9214032011",
    "Sports": "p_n_pt_nav_size_boy_size_three/9214033011",
    "Superheroes": "p_n_pt_nav_size_boy_size_three/9214034011",
    "Workout": "p_n_pt_nav_size_boy_size_three/9214036011",
}

OCCASIONS = {
    "Anniversary": "p_n_g-1003500754111/28820724011",
    "Baby Shower": "p_n_g-1003500754111/116915974011",
    "Bachelor Party": "p_n_g-1003500754111/28820709011",
    "Bachelorette Party": "p_n_g-1003500754111/28820717011",
    "Baptism": "p_n_g-1003500754111/28820707011",
    "Birthday": "p_n_g-1003500754111/28820725011",
    "Bridal Shower": "p_n_g-1003500754111/116915972011",
    "Christmas": "p_n_g-1003500754111/28820721011",
    "Communion": "p_n_g-1003500754111/28820720011",
    "Easter": "p_n_g-1003500754111/28820705011",
    "Engagement": "p_n_g-1003500754111/59171220011",
    "Father's Day": "p_n_g-1003500754111/28820712011",
    "Gender Reveal": "p_n_g-1003500754111/206846323011",
    "Graduation": "p_n_g-1003500754111/28820708011",
    "Halloween": "p_n_g-1003500754111/28820718011",
    "Honeymoon": "p_n_g-1003500754111/28820710011",
    "Independence Day": "p_n_g-1003500754111/28820713011",
    "Mother's Day": "p_n_g-1003500754111/28820704011",
    "New Year": "p_n_g-1003500754111/28820723011",
    "Prom Homecoming": "p_n_g-1003500754111/28820714011",
    "St. Patrick's Day": "p_n_g-1003500754111/28820719011",
    "Thanksgiving": "p_n_g-1003500754111/28820711011",
    "Valentine's Day": "p_n_g-1003500754111/28820706011",
    "Wedding": "p_n_g-1003500754111/28820715011",
    "Women's Day": "p_n_g-1003500754111/59171219011",
}

SELLERS = {
    "Amazon.com": "ATVPDKIKX0DER",
}

CUSTOMER_REVIEWS = {
    "4 Stars & Up": "p_72/2661618011",
}

DEALS = {
    "All Discounts": "p_n_deal_type/23566065011",
}

SORT_TYPES = {
    "bestsellers": "bestsellers",
    "featured": "featured",
    "newest": "most_recent",
    "price_low": "price_low_to_high",
    "price_high": "price_high_to_low",
    "avg_review": "average_review",
}


def get_all_filter_options() -> dict:
    """Return all available filter options for dashboard dropdowns."""
    return {
        "departments": list(DEPARTMENTS.keys()),
        "genders": list(GENDERS.keys()),
        "themes": list(THEMES.keys()),
        "occasions": list(OCCASIONS.keys()),
        "sellers": list(SELLERS.keys()),
        "customer_reviews": list(CUSTOMER_REVIEWS.keys()),
        "deals": list(DEALS.keys()),
        "sort_types": list(SORT_TYPES.keys()),
    }


def build_refinements_list(profile: dict) -> list[str]:
    """Convert profile dict to list of Amazon refinement strings for Oxylabs.

    Args:
        profile: dict with keys: department, gender, themes[], occasions[],
                 customer_reviews, deals
    Returns:
        list of refinement strings like ["p_n_g-.../...", "n:XXXXX"]
    """
    refinements = []

    dept = profile.get("department")
    if dept and dept in DEPARTMENTS:
        refinements.append(DEPARTMENTS[dept])

    gender = profile.get("gender")
    if gender and gender in GENDERS:
        refinements.append(GENDERS[gender])

    for theme in (profile.get("themes") or []):
        if theme in THEMES:
            refinements.append(THEMES[theme])

    for occasion in (profile.get("occasions") or []):
        if occasion in OCCASIONS:
            refinements.append(OCCASIONS[occasion])

    cr = profile.get("customer_reviews")
    if cr and cr in CUSTOMER_REVIEWS:
        refinements.append(CUSTOMER_REVIEWS[cr])

    deal = profile.get("deals")
    if deal and deal in DEALS:
        refinements.append(DEALS[deal])

    return refinements
