"""
Example 1: Multi-Source Data Aggregator
Demonstrates: map/reduce, parallel execution, error handling, data validation
"""

import pandas as pd
import requests
from datetime import datetime
from prefect import flow, task
from prefect.tasks import exponential_backoff
from prefect.logging import get_run_logger
from prefect.schedules import Cron
from typing import List, Dict, Optional


@task(retries=3, retry_delay_seconds=exponential_backoff(2))
def fetch_from_api(api_url: str, api_name: str) -> Optional[Dict]:
    """
    Fetch data from external API with retry logic.
    
    Args:
        api_url: API endpoint URL
        api_name: Identifier for logging
    
    Returns:
        JSON response or None if failed
    """
    logger = get_run_logger()
    
    try:
        logger.info(f"Fetching from {api_name}")
        response = requests.get(api_url, timeout=30)
        response.raise_for_status()
        data = response.json()
        logger.info(f"Successfully fetched {len(data)} records from {api_name}")
        return {"source": api_name, "data": data, "timestamp": datetime.now().isoformat()}
    except Exception as e:
        logger.error(f"Failed to fetch from {api_name}: {e}")
        return None


@task
def validate_data(source_data: Optional[Dict]) -> Optional[pd.DataFrame]:
    """
    Validate and clean data from source.
    
    Args:
        source_data: Raw data from API
    
    Returns:
        Validated DataFrame or None
    """
    if source_data is None:
        return None
    
    logger = get_run_logger()
    
    try:
        df = pd.DataFrame(source_data['data'])
        
        # Validation rules
        initial_count = len(df)
        df = df.dropna(subset=['id', 'value'])
        df = df[df['value'] > 0]
        
        removed = initial_count - len(df)
        if removed > 0:
            logger.warning(f"Removed {removed} invalid records from {source_data['source']}")
        
        df['source'] = source_data['source']
        df['fetch_timestamp'] = source_data['timestamp']
        
        return df
    except Exception as e:
        logger.error(f"Validation failed for {source_data['source']}: {e}")
        return None


@task
def merge_dataframes(dfs: List[Optional[pd.DataFrame]]) -> pd.DataFrame:
    """
    Merge multiple DataFrames into one.
    
    Args:
        dfs: List of DataFrames from different sources
    
    Returns:
        Merged DataFrame
    """
    logger = get_run_logger()
    
    # Filter out None values
    valid_dfs = [df for df in dfs if df is not None]
    
    if not valid_dfs:
        logger.error("No valid data to merge!")
        return pd.DataFrame()
    
    merged = pd.concat(valid_dfs, ignore_index=True)
    logger.info(f"Merged {len(valid_dfs)} sources into {len(merged)} total records")
    
    return merged


@task
def aggregate_statistics(df: pd.DataFrame) -> Dict:
    """
    Calculate aggregate statistics.
    
    Args:
        df: Merged DataFrame
    
    Returns:
        Dictionary with statistics
    """
    logger = get_run_logger()
    
    if df.empty:
        return {"error": "No data to aggregate"}
    
    stats = {
        "total_records": len(df),
        "sources_count": df['source'].nunique(),
        "value_sum": df['value'].sum(),
        "value_mean": df['value'].mean(),
        "value_median": df['value'].median(),
        "timestamp": datetime.now().isoformat()
    }
    
    logger.info(f"Aggregated {stats['total_records']} records from {stats['sources_count']} sources")
    
    return stats


@task
def save_results(df: pd.DataFrame, stats: Dict, output_dir: str = "./data"):
    """
    Save results to CSV and JSON.
    
    Args:
        df: Merged DataFrame
        stats: Statistics dictionary
        output_dir: Output directory
    """
    import os
    import json
    
    logger = get_run_logger()
    os.makedirs(output_dir, exist_ok=True)
    
    # Save DataFrame
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    csv_path = f"{output_dir}/aggregated_data_{timestamp}.csv"
    df.to_csv(csv_path, index=False)
    logger.info(f"Saved data to {csv_path}")
    
    # Save statistics
    stats_path = f"{output_dir}/statistics_{timestamp}.json"
    with open(stats_path, 'w') as f:
        json.dump(stats, f, indent=2)
    logger.info(f"Saved statistics to {stats_path}")


@flow(name="multi-source-aggregator", log_prints=True)
def multi_source_aggregator(
    api_endpoints: Dict[str, str] = None
):
    """
    Aggregate data from multiple API sources in parallel.
    
    Args:
        api_endpoints: Dictionary mapping source names to URLs
    """
    if api_endpoints is None:
        # Default test endpoints
        api_endpoints = {
            "source1": "https://api.example.com/data1",
            "source2": "https://api.example.com/data2",
            "source3": "https://api.example.com/data3"
        }
    
    print(f"Starting aggregation from {len(api_endpoints)} sources")
    
    # Step 1: Fetch data from all sources in parallel (map)
    fetch_results = []
    for name, url in api_endpoints.items():
        result = fetch_from_api(url, name)
        fetch_results.append(result)
    
    # Step 2: Validate each source's data
    validated_dfs = []
    for data in fetch_results:
        df = validate_data(data)
        validated_dfs.append(df)
    
    # Step 3: Merge all DataFrames (reduce)
    merged = merge_dataframes(validated_dfs)
    
    # Step 4: Calculate statistics
    stats = aggregate_statistics(merged)
    
    # Step 5: Save results
    save_results(merged, stats)
    
    print(f"Aggregation complete: {stats.get('total_records', 0)} records processed")
    return stats


if __name__ == "__main__":
    # Local testing
    # multi_source_aggregator()
    
    # Deploy with daily schedule
    multi_source_aggregator.serve(
        name="daily-multi-source-aggregator",
        schedules=[
            Cron("0 2 * * *", timezone="UTC")  # 2:00 AM UTC daily
        ]
    )
