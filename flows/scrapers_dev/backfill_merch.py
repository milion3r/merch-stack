"""Backfill merch detection for existing products in DB.

Uses Oxylabs API to fetch detail content for each product,
then runs merch detection and updates is_merch_by_amazon + merch_signals.

Processes in batches to respect API quota.
"""
import sys
import json
import time
sys.path.insert(0, '/opt/prefect/flows')

from scrapers_dev.merch_detector import is_merch_by_amazon
from scrapers.oxylabs_client import OxylabsClient
from scrapers.config import DB_HOST, DB_PORT, DB_NAME, DB_USER, DB_PASSWORD
import psycopg2

BATCH_SIZE = 20  # products per batch
PAUSE_BETWEEN = 1  # seconds between API calls

def main():
    conn = psycopg2.connect(host=DB_HOST, port=DB_PORT, dbname=DB_NAME, user=DB_USER, password=DB_PASSWORD)
    conn.autocommit = True
    cur = conn.cursor()
    
    # Count products needing classification
    cur.execute("SELECT count(*) FROM amazon_products WHERE is_merch_by_amazon IS NULL OR merch_signals IS NULL")
    total = cur.fetchone()[0]
    print(f"Products needing merch classification: {total}")
    
    if total == 0:
        print("Nothing to do!")
        return
    
    # Get batch of unclassified products
    cur.execute("""
        SELECT asin FROM amazon_products 
        WHERE (is_merch_by_amazon IS NULL OR merch_signals IS NULL)
          AND primary_bsr IS NOT NULL
        ORDER BY primary_bsr ASC
        LIMIT %s
    """, (BATCH_SIZE,))
    asins = [row[0] for row in cur.fetchall()]
    
    client = OxylabsClient()
    merch_count = 0
    fba_count = 0
    errors = 0
    
    for i, asin in enumerate(asins):
        try:
            r = client.get_product(asin)
            content = r.get('results', [{}])[0].get('content', {})
            
            is_merch, signals = is_merch_by_amazon(content)
            signals_json = json.dumps(signals) if signals else None
            
            cur.execute("""
                UPDATE amazon_products 
                SET is_merch_by_amazon = %s, merch_signals = %s::jsonb
                WHERE asin = %s
            """, (is_merch, signals_json, asin))
            
            flag = "MERCH" if is_merch else "FBA"
            if is_merch:
                merch_count += 1
            else:
                fba_count += 1
            
            title = content.get('title', '')[:40]
            print(f"  [{i+1}/{len(asins)}] {flag} {asin} signals={signals} | {title}")
            
            time.sleep(PAUSE_BETWEEN)
            
        except Exception as e:
            errors += 1
            print(f"  [{i+1}/{len(asins)}] ERR {asin}: {e}")
    
    conn.close()
    print(f"\nDone: {merch_count} merch, {fba_count} fba, {errors} errors")
    print(f"Remaining: ~{total - len(asins)} products unclassified")


if __name__ == "__main__":
    main()
