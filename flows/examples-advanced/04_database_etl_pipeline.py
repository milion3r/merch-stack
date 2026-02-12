"""
Example 4: Database ETL with Transactions
Demonstrates: database operations, transactions, error recovery, data validation
"""

import pandas as pd
from datetime import datetime
from prefect import flow, task
from prefect.logging import get_run_logger
from prefect.schedules import Cron
from typing import List, Dict
import sqlite3


@task(retries=2)
def extract_from_source_db(query: str, db_path: str = "./data/source.db") -> pd.DataFrame:
    """
    Extract data from source database.
    
    Args:
        query: SQL query
        db_path: Path to source database
    
    Returns:
        DataFrame with results
    """
    logger = get_run_logger()
    logger.info(f"Extracting from {db_path}")
    
    conn = sqlite3.connect(db_path)
    try:
        df = pd.read_sql_query(query, conn)
        logger.info(f"Extracted {len(df)} rows")
        return df
    finally:
        conn.close()


@task
def validate_data_quality(df: pd.DataFrame, required_columns: List[str]) -> pd.DataFrame:
    """
    Validate data quality.
    
    Args:
        df: Input DataFrame
        required_columns: List of required columns
    
    Returns:
        Validated DataFrame
    """
    logger = get_run_logger()
    
    # Check required columns exist
    missing_cols = set(required_columns) - set(df.columns)
    if missing_cols:
        raise ValueError(f"Missing required columns: {missing_cols}")
    
    # Remove duplicates
    initial_count = len(df)
    df = df.drop_duplicates()
    removed = initial_count - len(df)
    if removed > 0:
        logger.warning(f"Removed {removed} duplicate rows")
    
    # Remove rows with null in required columns
    df = df.dropna(subset=required_columns)
    
    logger.info(f"Data validation complete: {len(df)} valid rows")
    
    return df


@task
def transform_for_target_schema(df: pd.DataFrame) -> pd.DataFrame:
    """
    Transform data to match target schema.
    
    Args:
        df: Source DataFrame
    
    Returns:
        Transformed DataFrame
    """
    logger = get_run_logger()
    
    # Example transformations
    df['processed_at'] = datetime.now().isoformat()
    df['record_hash'] = df.apply(lambda row: hash(tuple(row)), axis=1)
    
    # Data type conversions
    if 'amount' in df.columns:
        df['amount'] = pd.to_numeric(df['amount'], errors='coerce')
    
    if 'date' in df.columns:
        df['date'] = pd.to_datetime(df['date'])
    
    logger.info("Data transformation complete")
    
    return df


@task
def load_to_target_db(
    df: pd.DataFrame,
    table_name: str,
    db_path: str = "./data/target.db",
    if_exists: str = "append"
):
    """
    Load data to target database with transaction.
    
    Args:
        df: DataFrame to load
        table_name: Target table name
        db_path: Path to target database
        if_exists: How to behave if table exists
    """
    logger = get_run_logger()
    logger.info(f"Loading {len(df)} rows to {table_name}")
    
    conn = sqlite3.connect(db_path)
    try:
        # Begin transaction
        conn.execute("BEGIN TRANSACTION")
        
        # Load data
        df.to_sql(table_name, conn, if_exists=if_exists, index=False)
        
        # Commit transaction
        conn.commit()
        logger.info(f"Successfully loaded {len(df)} rows")
        
    except Exception as e:
        # Rollback on error
        conn.rollback()
        logger.error(f"Transaction rolled back due to error: {e}")
        raise
    finally:
        conn.close()


@task
def create_audit_record(
    source_count: int,
    target_count: int,
    transformation_name: str,
    audit_db: str = "./data/audit.db"
):
    """
    Create audit record for ETL run.
    
    Args:
        source_count: Records from source
        target_count: Records loaded to target
        transformation_name: Name of transformation
        audit_db: Path to audit database
    """
    logger = get_run_logger()
    
    audit_record = pd.DataFrame([{
        'timestamp': datetime.now().isoformat(),
        'transformation': transformation_name,
        'source_records': source_count,
        'target_records': target_count,
        'success_rate': target_count / source_count if source_count > 0 else 0
    }])
    
    conn = sqlite3.connect(audit_db)
    try:
        audit_record.to_sql('etl_audit', conn, if_exists='append', index=False)
        logger.info("Audit record created")
    finally:
        conn.close()


@task
def verify_load(
    expected_count: int,
    table_name: str,
    db_path: str = "./data/target.db"
) -> bool:
    """
    Verify data was loaded correctly.
    
    Args:
        expected_count: Expected number of rows
        table_name: Table to verify
        db_path: Database path
    
    Returns:
        True if verification passed
    """
    logger = get_run_logger()
    
    conn = sqlite3.connect(db_path)
    try:
        cursor = conn.cursor()
        cursor.execute(f"SELECT COUNT(*) FROM {table_name}")
        actual_count = cursor.fetchone()[0]
        
        if actual_count >= expected_count:
            logger.info(f"✅ Verification passed: {actual_count} rows in {table_name}")
            return True
        else:
            logger.error(f"❌ Verification failed: {actual_count} < {expected_count}")
            return False
    finally:
        conn.close()


@flow(name="database-etl-pipeline", log_prints=True)
def database_etl_pipeline(
    source_query: str = "SELECT * FROM source_table WHERE date >= date('now', '-1 day')",
    target_table: str = "analytics_table",
    required_columns: List[str] = None
):
    """
    Complete database ETL with validation and audit trail.
    
    Args:
        source_query: SQL query for extraction
        target_table: Target table name
        required_columns: List of required column names
    """
    if required_columns is None:
        required_columns = ['id', 'date', 'amount']
    
    print("Starting database ETL pipeline")
    
    # Extract
    source_df = extract_from_source_db(source_query)
    source_count = len(source_df)
    
    if source_count == 0:
        print("No records to process")
        return {"status": "no_data"}
    
    # Validate
    validated_df = validate_data_quality(source_df, required_columns)
    
    # Transform
    transformed_df = transform_for_target_schema(validated_df)
    target_count = len(transformed_df)
    
    # Load
    load_to_target_db(transformed_df, target_table)
    
    # Verify
    verification_passed = verify_load(target_count, target_table)
    
    # Audit
    create_audit_record(source_count, target_count, "daily_etl")
    
    print(f"ETL complete: {source_count} extracted → {target_count} loaded")
    
    return {
        "source_records": source_count,
        "loaded_records": target_count,
        "verification": "passed" if verification_passed else "failed"
    }


if __name__ == "__main__":
    # Local testing
    # database_etl_pipeline()
    
    # Deploy with daily schedule
    database_etl_pipeline.serve(
        name="daily-database-etl",
        schedules=[
            Cron("0 0 * * *", timezone="UTC")  # Midnight UTC daily
        ]
    )
