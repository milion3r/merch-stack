"""
Supabase client for batch operations.
"""

from typing import List, Dict, Any
import logging
from supabase import create_client, Client

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)


class SupabaseClient:
    """Supabase client with batch insert support."""
    
    def __init__(self, url: str, key: str):
        self.client: Client = create_client(url, key)
        logger.info(f"✅ Supabase client initialized: {url}")
    
    async def batch_insert(
        self,
        table_name: str,
        records: List[Dict[str, Any]],
        batch_size: int = 100,
        unique_key: str = "asin"
    ) -> Dict[str, Any]:
        """
        Insert records in batches with UPSERT logic.
        
        For products:
        - New products → INSERT all fields
        - Existing products (by ASIN) → UPDATE only price and bsr
        
        Args:
            table_name: Supabase table name
            records: List of records to insert
            batch_size: Records per batch
            unique_key: Column to check for duplicates (default: "asin")
            
        Returns:
            Insert/update summary with counts
        """
        total = len(records)
        inserted = 0
        updated = 0
        errors = []
        
        logger.info(f"💾 Batch upserting {total} records to '{table_name}' (unique key: {unique_key})")
        
        for i in range(0, total, batch_size):
            batch = records[i:i + batch_size]
            
            try:
                # Supabase UPSERT: INSERT or UPDATE if unique_key exists
                # on_conflict tells Supabase which column to check for duplicates
                result = self.client.table(table_name).upsert(
                    batch,
                    on_conflict=unique_key,
                    # Update only price and bsr for existing records
                    # (Supabase updates all fields by default, so we filter in prepare step)
                ).execute()
                
                batch_count = len(batch)
                inserted += batch_count
                logger.info(f"   Batch {i//batch_size + 1}: {batch_count} records upserted")
                
            except Exception as e:
                error_msg = str(e)
                logger.error(f"   Batch {i//batch_size + 1} failed: {error_msg}")
                
                # If upsert fails, try individual records to find problematic ones
                if "duplicate" not in error_msg.lower():
                    for j, record in enumerate(batch):
                        try:
                            self.client.table(table_name).upsert(
                                [record],
                                on_conflict=unique_key
                            ).execute()
                            inserted += 1
                        except Exception as single_error:
                            logger.error(f"     Record {j} failed: {record.get(unique_key)}: {single_error}")
                            errors.append({
                                "record_index": i + j,
                                "unique_value": record.get(unique_key),
                                "error": str(single_error)
                            })
                else:
                    errors.append({
                        "batch_start": i,
                        "batch_size": len(batch),
                        "error": error_msg
                    })
        
        return {
            "total": total,
            "inserted": inserted,
            "updated": updated,  # Supabase doesn't return separate counts
            "failed": len(errors),
            "errors": errors
        }
    
    async def upsert_products(
        self,
        table_name: str,
        products: List[Dict[str, Any]],
        batch_size: int = 100
    ) -> Dict[str, Any]:
        """
        Smart product UPSERT:
        - New products → INSERT all fields
        - Existing products → UPDATE only price + bsr
        
        Args:
            table_name: Supabase table name
            products: List of product records
            batch_size: Records per batch
            
        Returns:
            Summary with insert/update counts
        """
        if not products:
            return {"total": 0, "inserted": 0, "updated": 0, "failed": 0, "errors": []}
        
        total = len(products)
        logger.info(f"🔄 Smart UPSERT: checking {total} products for duplicates")
        
        # Get all ASINs from products
        asins = [p.get("asin") for p in products if p.get("asin")]
        
        # Check which ASINs already exist
        existing_asins = set()
        if asins:
            try:
                # Query in batches (Supabase has query limits)
                for i in range(0, len(asins), 1000):
                    batch_asins = asins[i:i+1000]
                    result = self.client.table(table_name).select("asin").in_("asin", batch_asins).execute()
                    existing_asins.update(r["asin"] for r in result.data)
                
                logger.info(f"   Found {len(existing_asins)} existing products")
            except Exception as e:
                logger.warning(f"   Could not check existing ASINs: {e}")
        
        # Split products into NEW and EXISTING
        new_products = []
        update_products = []
        
        for product in products:
            asin = product.get("asin")
            if asin in existing_asins:
                # Existing → update only price + bsr + updated_at
                update_products.append({
                    "asin": asin,
                    "price": product.get("price"),
                    "bsr": product.get("bsr"),
                    "updated_at": product.get("updated_at", "now()")
                })
            else:
                # New → insert all fields
                new_products.append(product)
        
        logger.info(f"   NEW: {len(new_products)}, UPDATE: {len(update_products)}")
        
        inserted = 0
        updated = 0
        errors = []
        
        # INSERT new products (all fields)
        if new_products:
            result = await self.batch_insert(
                table_name=table_name,
                records=new_products,
                batch_size=batch_size,
                unique_key="asin"
            )
            inserted = result["inserted"]
            errors.extend(result["errors"])
        
        # UPDATE existing products (price + bsr only)
        if update_products:
            for i in range(0, len(update_products), batch_size):
                batch = update_products[i:i + batch_size]
                
                try:
                    for product in batch:
                        self.client.table(table_name).update({
                            "price": product["price"],
                            "bsr": product["bsr"],
                            "updated_at": product["updated_at"]
                        }).eq("asin", product["asin"]).execute()
                        updated += 1
                    
                    logger.info(f"   Updated batch {i//batch_size + 1}: {len(batch)} products")
                    
                except Exception as e:
                    logger.error(f"   Update batch {i//batch_size + 1} failed: {e}")
                    errors.append({
                        "batch_start": i,
                        "batch_size": len(batch),
                        "operation": "update",
                        "error": str(e)
                    })
        
        return {
            "total": total,
            "inserted": inserted,
            "updated": updated,
            "failed": len(errors),
            "errors": errors
        }
    
    def query(self, table_name: str, filters: Dict = None, limit: int = 100) -> List[Dict]:
        """Simple query with optional filters."""
        query = self.client.table(table_name).select("*")
        
        if filters:
            for key, value in filters.items():
                query = query.eq(key, value)
        
        if limit:
            query = query.limit(limit)
        
        result = query.execute()
        return result.data
