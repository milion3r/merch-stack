#!/usr/bin/env python3
"""
Generate 10 Complete Christmas T-Shirt Scraper Variants
Each variant has unique Christmas seed terms focused on different niches.
"""

import os
import re

# Base template path
TEMPLATE_PATH = "complete_variant_01_mens_christmas.py"
OUTPUT_DIR = "."

# Variant configurations
VARIANTS = [
    {
        "number": "01",
        "name": "mens_christmas",
        "title": "Mens Christmas",
        "focus": "Men's Christmas t-shirts",
        "terms": [
            # Single words (14)
            "men", "t-shirt", "holiday", "festive", "santa", "elf", "reindeer",
            "snowman", "grinch", "noel", "jolly", "merry", "winter", "sleigh",
            
            # 2-word combinations (36)
            "christmas tree", "santa claus", "jingle bells", "candy cane", 
            "ugly sweater", "secret santa", "christmas eve", "christmas day",
            "christmas party", "christmas gift", "christmas lights", "christmas carol",
            "santa hat", "elf costume", "reindeer antlers", "snowman nose",
            "christmas stocking", "christmas wreath", "christmas ornament", "gingerbread man",
            "christmas miracle", "christmas spirit", "christmas cheer", "christmas magic",
            "christmas cookie", "christmas tradition", "christmas family", "christmas joy",
            "christmas wishes", "christmas blessing", "christmas season", "christmas time",
            "christmas love", "christmas peace", "christmas hope", "christmas faith",
            "christmas star", "christmas angel", "christmas bell", "christmas bow"
        ]
    },
    {
        "number": "02",
        "name": "womens_holiday",
        "title": "Womens Holiday",
        "focus": "Women's Christmas t-shirts",
        "terms": [
            "women", "t-shirt", "holiday", "festive", "santa", "elf", "sparkle",
            "glitter", "cute", "adorable", "cozy", "warm", "winter", "snowflake",
            
            "christmas tree", "santa baby", "jingle bells", "candy cane",
            "winter wonderland", "christmas queen", "merry christmas", "ho ho ho",
            "christmas diva", "holiday cheer", "christmas lights", "christmas magic",
            "snow princess", "winter fashion", "festive vibes", "holiday style",
            "christmas glamour", "sparkle season", "merry moments", "christmas joy",
            "holiday fashion", "winter vibes", "christmas beauty", "festive style",
            "santa's helper", "christmas angel", "holiday spirit", "winter magic",
            "christmas wishes", "holiday blessing", "festive cheer", "winter wonderland",
            "christmas sparkle", "holiday glam", "festive fashion", "christmas diva"
        ]
    },
    {
        "number": "03",
        "name": "funny_christmas",
        "title": "Funny Christmas",
        "focus": "Funny and humorous Christmas t-shirts",
        "terms": [
            "funny", "t-shirt", "humor", "joke", "sarcastic", "witty", "pun",
            "comedy", "hilarious", "meme", "naughty", "rude", "adult", "drinking",
            
            "christmas humor", "funny santa", "sarcastic christmas", "christmas joke",
            "naughty list", "beer christmas", "wine christmas", "drunk santa",
            "christmas puns", "funny reindeer", "awkward christmas", "christmas meme",
            "sarcastic santa", "funny xmas", "christmas comedy", "holiday humor",
            "funny elf", "christmas drunk", "holiday jokes", "funny grinch",
            "christmas beer", "wine xmas", "party christmas", "funny holiday",
            "christmas hangover", "funny snow", "holiday laughs", "christmas fun",
            "funny tree", "santa jokes", "elf humor", "reindeer puns",
            "christmas laughter", "holiday comedy", "funny festive", "christmas giggles"
        ]
    },
    {
        "number": "04",
        "name": "ugly_sweater",
        "title": "Ugly Sweater",
        "focus": "Ugly Christmas sweater themed t-shirts",
        "terms": [
            "ugly", "t-shirt", "sweater", "tacky", "retro", "vintage", "knit",
            "pattern", "festive", "party", "contest", "funny", "colorful", "bright",
            
            "ugly sweater", "ugly christmas", "tacky sweater", "sweater party",
            "christmas sweater", "retro christmas", "vintage holiday", "sweater contest",
            "tacky christmas", "ugly xmas", "sweater design", "festive sweater",
            "ugly holiday", "christmas tacky", "sweater pattern", "retro sweater",
            "vintage christmas", "ugly festive", "sweater style", "christmas knit",
            "tacky holiday", "ugly pattern", "sweater party", "christmas retro",
            "ugly design", "sweater christmas", "tacky festive", "ugly vintage",
            "christmas pattern", "sweater ugly", "tacky xmas", "ugly party",
            "sweater festive", "christmas design", "ugly style", "sweater fun"
        ]
    },
    {
        "number": "05",
        "name": "santa_claus",
        "title": "Santa Claus",
        "focus": "Santa Claus themed Christmas t-shirts",
        "terms": [
            "santa", "t-shirt", "claus", "beard", "red", "jolly", "sleigh",
            "present", "gift", "north", "pole", "workshop", "elves", "reindeer",
            
            "santa claus", "santa beard", "santa hat", "jolly santa",
            "santa sleigh", "santa gift", "santa present", "santa workshop",
            "santa elves", "santa reindeer", "santa north", "santa pole",
            "santa christmas", "santa holiday", "santa festive", "santa merry",
            "santa noel", "santa xmas", "santa red", "santa jolly",
            "santa belly", "santa costume", "santa suit", "santa boots",
            "santa magic", "santa spirit", "santa cheer", "santa joy",
            "santa wishes", "santa blessing", "santa season", "santa time",
            "santa love", "santa peace", "santa hope", "santa faith"
        ]
    },
    {
        "number": "06",
        "name": "kids_christmas",
        "title": "Kids Christmas",
        "focus": "Kids and family Christmas t-shirts",
        "terms": [
            "kids", "t-shirt", "children", "family", "cute", "cartoon", "fun",
            "playful", "colorful", "bright", "youth", "toddler", "baby", "infant",
            
            "kids christmas", "children holiday", "family christmas", "cute santa",
            "cartoon christmas", "kids xmas", "children festive", "family holiday",
            "cute reindeer", "cartoon santa", "kids festive", "children xmas",
            "family merry", "cute christmas", "cartoon holiday", "kids santa",
            "children tree", "family xmas", "cute festive", "cartoon tree",
            "kids holiday", "children santa", "family festive", "cute xmas",
            "cartoon reindeer", "kids tree", "children festive", "family santa",
            "cute holiday", "cartoon xmas", "kids merry", "children merry",
            "family tree", "cute tree", "cartoon festive", "kids joy"
        ]
    },
    {
        "number": "07",
        "name": "couples_christmas",
        "title": "Couples Christmas",
        "focus": "Matching couples Christmas t-shirts",
        "terms": [
            "couples", "t-shirt", "matching", "his", "hers", "together", "love",
            "romantic", "pair", "duo", "partner", "boyfriend", "girlfriend", "husband",
            
            "couples christmas", "matching christmas", "his hers", "couples holiday",
            "matching holiday", "couples xmas", "matching xmas", "couples festive",
            "matching festive", "his christmas", "hers christmas", "couples merry",
            "matching merry", "couples santa", "matching santa", "couples tree",
            "matching tree", "couples love", "matching love", "couples together",
            "matching together", "couples pair", "matching pair", "couples duo",
            "matching duo", "couples partner", "matching partner", "couples romantic",
            "matching romantic", "couples boyfriend", "matching boyfriend", "couples girlfriend",
            "matching girlfriend", "couples husband", "matching husband", "couples wife"
        ]
    },
    {
        "number": "08",
        "name": "graphic_tees",
        "title": "Graphic Tees",
        "focus": "Graphic design Christmas t-shirts",
        "terms": [
            "graphic", "t-shirt", "design", "art", "print", "illustration", "style",
            "modern", "trendy", "cool", "urban", "fashion", "streetwear", "bold",
            
            "graphic christmas", "design christmas", "art christmas", "print christmas",
            "graphic holiday", "design holiday", "art holiday", "print holiday",
            "graphic xmas", "design xmas", "art xmas", "print xmas",
            "graphic festive", "design festive", "art festive", "print festive",
            "graphic tree", "design tree", "art tree", "print tree",
            "graphic santa", "design santa", "art santa", "print santa",
            "graphic style", "design style", "art style", "print style",
            "graphic modern", "design modern", "art modern", "print modern",
            "graphic trendy", "design trendy", "art trendy", "print trendy",
            "graphic cool", "design cool", "art cool", "print cool"
        ]
    },
    {
        "number": "09",
        "name": "holiday_polo",
        "title": "Holiday Polo",
        "focus": "Holiday polo shirts",
        "terms": [
            "polo", "t-shirt", "collar", "button", "casual", "smart", "dressy",
            "business", "office", "work", "professional", "formal", "elegant", "classy",
            
            "polo christmas", "collar christmas", "button christmas", "polo holiday",
            "collar holiday", "button holiday", "polo xmas", "collar xmas",
            "button xmas", "polo festive", "collar festive", "button festive",
            "polo casual", "collar casual", "button casual", "polo smart",
            "collar smart", "button smart", "polo dressy", "collar dressy",
            "button dressy", "polo business", "collar business", "button business",
            "polo office", "collar office", "button office", "polo work",
            "collar work", "button work", "polo professional", "collar professional",
            "button professional", "polo formal", "collar formal", "button formal"
        ]
    },
    {
        "number": "10",
        "name": "long_sleeve",
        "title": "Long Sleeve",
        "focus": "Long sleeve Christmas t-shirts",
        "terms": [
            "long", "t-shirt", "sleeve", "warm", "cozy", "winter", "thermal",
            "layering", "comfortable", "soft", "fitted", "relaxed", "casual", "everyday",
            
            "long christmas", "sleeve christmas", "long holiday", "sleeve holiday",
            "long xmas", "sleeve xmas", "long festive", "sleeve festive",
            "long santa", "sleeve santa", "long tree", "sleeve tree",
            "long warm", "sleeve warm", "long cozy", "sleeve cozy",
            "long winter", "sleeve winter", "long thermal", "sleeve thermal",
            "long layer", "sleeve layer", "long comfortable", "sleeve comfortable",
            "long soft", "sleeve soft", "long fitted", "sleeve fitted",
            "long relaxed", "sleeve relaxed", "long casual", "sleeve casual",
            "long everyday", "sleeve everyday", "long merry", "sleeve merry"
        ]
    }
]


def generate_variant(variant_config):
    """Generate a complete workflow variant from config."""
    
    # Read template
    with open(TEMPLATE_PATH, 'r') as f:
        content = f.read()
    
    # Replace variant-specific values
    number = variant_config["number"]
    name = variant_config["name"]
    title = variant_config["title"]
    focus = variant_config["focus"]
    terms = variant_config["terms"]
    
    # Generate Python list string for terms
    terms_str = "[\n"
    for i, term in enumerate(terms):
        terms_str += f'    "{term}"'
        if i < len(terms) - 1:
            terms_str += ","
        if (i + 1) % 4 == 0 and i < len(terms) - 1:
            terms_str += "\n"
        else:
            terms_str += " "
    terms_str += "\n]"
    
    # Replace docstring
    new_docstring = f'''"""
Complete Workflow Variant {number}: {title} T-Shirt Scraper
Focus: {focus}

Continuous 24/7 scraping with all 4 steps:
1. Keyword Discovery (Amazon Autocomplete)
2. Search & Collect ASINs (Amazon Search)
3. Product Details Scraper (curious_coder - BSR!)
4. Supabase Sync (Upsert)
"""'''
    
    content = re.sub(
        r'""".*?"""',
        new_docstring,
        content,
        count=1,
        flags=re.DOTALL
    )
    
    # Replace CHRISTMAS_TERMS
    content = re.sub(
        r'CHRISTMAS_TERMS = \[.*?\]',
        f'CHRISTMAS_TERMS = {terms_str}',
        content,
        count=1,
        flags=re.DOTALL
    )
    
    # Replace WORKFLOW_NAME
    content = re.sub(
        r'WORKFLOW_NAME = ".*?"',
        f'WORKFLOW_NAME = "{name}"',
        content
    )
    
    # Replace function names
    content = re.sub(
        r'def mens_christmas_tshirt_scraper_continuous',
        f'def {name}_scraper_continuous',
        content
    )
    
    # Replace flow name
    content = re.sub(
        r'@flow\(name=f"\{WORKFLOW_NAME\}-continuous"',
        f'@flow(name=f"{{WORKFLOW_NAME}}-continuous"',
        content
    )
    
    # Replace main test call
    content = re.sub(
        r'mens_christmas_tshirt_scraper_continuous\(max_iterations=2\)',
        f'{name}_scraper_continuous(max_iterations=2)',
        content
    )
    
    # Write to file
    output_path = os.path.join(OUTPUT_DIR, f"complete_variant_{number}_{name}.py")
    with open(output_path, 'w') as f:
        f.write(content)
    
    print(f"✅ Generated: complete_variant_{number}_{name}.py ({len(content)} bytes)")
    return output_path


def main():
    """Generate all 10 variants."""
    print("=" * 80)
    print("🎄 GENERATING 10 COMPLETE CHRISTMAS T-SHIRT SCRAPER VARIANTS")
    print("=" * 80)
    
    if not os.path.exists(TEMPLATE_PATH):
        print(f"❌ Template not found: {TEMPLATE_PATH}")
        return
    
    generated_files = []
    
    for i, variant in enumerate(VARIANTS, 1):
        print(f"\n[{i}/10] Generating variant {variant['number']}: {variant['title']}...")
        output_path = generate_variant(variant)
        generated_files.append(output_path)
    
    print("\n" + "=" * 80)
    print(f"✅ ALL 10 VARIANTS GENERATED SUCCESSFULLY!")
    print("=" * 80)
    print("\nGenerated files:")
    for filepath in generated_files:
        print(f"  - {filepath}")
    
    print("\n📝 Next steps:")
    print("  1. Review each variant's CHRISTMAS_TERMS")
    print("  2. Test one variant: python3 complete_variant_01_mens_christmas.py")
    print("  3. Deploy to Prefect: prefect deployment build ...")
    print("  4. Monitor database growth")
    print("\n🎯 Goal: 1000+ products → Run 2-5 variants for 24 hours")
    print("=" * 80)


if __name__ == "__main__":
    main()
