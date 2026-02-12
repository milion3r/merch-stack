import asyncio
import os
import sys

# Add parent directory to path
sys.path.insert(0, '/opt/prefect')

from prefect import flow, get_run_logger
from md_parser_flow import md_parser_flow
from rapidapi_trademark_check_flow import rapidapi_trademark_check_flow

@flow(name="Orchestrate MD Parser and Trademark Check")
async def orchestrate_md_trademark(html_path: str):
    logger = get_run_logger()
    
    # 1. Read HTML File
    logger.info(f"Reading HTML file: {html_path}")
    if not os.path.exists(html_path):
        logger.error(f"File not found: {html_path}")
        return

    with open(html_path, 'r', encoding='utf-8') as f:
        html_content = f.read()

    # 2. Run MD Parser (dry_run=True to get product data back)
    logger.info("Running MD-Parser (Dry Run) to extract ASINs...")
    parse_result = await md_parser_flow(html=html_content, dry_run=True)
    
    if not parse_result.get('success'):
        logger.error("Parsing failed!")
        return
        
    products_data = parse_result.get('data', [])
    products_count = parse_result.get('products', 0)
    
    logger.info(f"Parser found {products_count} products.")
    
    # Get ASINs from product data
    asins = [p.get('asin') for p in products_data if p.get('asin')]
    
    if not asins:
        logger.warning("No ASINs extracted.")
        return

    logger.info(f"Extracted {len(asins)} ASINs.")

    # 3. Run MD Parser again (dry_run=False) to SAVE to DB
    logger.info("Running MD-Parser (Save Mode) to persist data...")
    save_result = await md_parser_flow(html=html_content, dry_run=False)
    
    if not save_result.get('success'):
        logger.error("Saving failed!")
        # We continue anyway because maybe they were already saved?
    else:
        logger.info(f"Saved {save_result.get('saved', 0)} products to database.")

    logger.info(f"Extracted {len(asins)} ASINs for trademark checking.")

    # 3. Run Trademark Check on these ASINs
    logger.info(f"Triggering Trademark Check for {len(asins)} ASINs...")
    
    # Note: Calling a sync flow from an async flow in Prefect
    # We can just call it directly if it's a flow decorated function
    checked_products = rapidapi_trademark_check_flow(batch_size=len(asins), specific_asins=asins)
    
    # 4. Report Results
    logger.info("--- Trademark Check Results ---")
    tm_found = [p for p in checked_products if p.get('trademark_risk_level') == 'Trademarked']
    safe_count = len([p for p in checked_products if p.get('trademark_risk_level') == 'Safe'])
    
    print(f"\n✅ Analysis Complete!")
    print(f"Total Products Checked: {len(checked_products)}")
    print(f"Safe: {safe_count}")
    print(f"Trademarked: {len(tm_found)}")
    
    if tm_found:
        print("\n❌ TRADEMARKED PRODUCTS DETECTED:")
        for p in tm_found:
            print(f"   ASIN: {p.get('asin')} | Brand: {p.get('brand')} | Title: {p.get('title')[:40]}...")
            print(f"   Conflict: {p.get('trademark_details', {}).get('conflicts', [{}])[0].get('mark', 'Unknown')}")
            print("   ---")
    else:
        print("\n✨ All products are Safe!")

if __name__ == "__main__":
    # 1. Define input file
    # Note: We are running on WSL host now, so use local path
    HTML_FILE = "/root/final-ai-stack/data/CBest Sellers.html"
    asyncio.run(orchestrate_md_trademark(HTML_FILE))
