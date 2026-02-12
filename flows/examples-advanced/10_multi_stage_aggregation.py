"""
Example 10: Multi-Stage Data Aggregation with Parallel Processing
Demonstrates: map/reduce, parallel execution, multi-stage aggregation, complex transformations
"""

from prefect import flow, task
from prefect.task_runners import ConcurrentTaskRunner
from prefect.logging import get_run_logger
from prefect.schedules import Cron
from typing import List, Dict
from datetime import datetime
import pandas as pd
import numpy as np


@task
def generate_sample_data(region: str, num_records: int = 100) -> pd.DataFrame:
    """
    Generate sample sales data for region.
    
    Args:
        region: Region identifier
        num_records: Number of records to generate
    
    Returns:
        Sample data DataFrame
    """
    logger = get_run_logger()
    
    np.random.seed(hash(region) % 2**32)
    
    data = pd.DataFrame({
        'region': region,
        'product': np.random.choice(['A', 'B', 'C', 'D'], num_records),
        'quantity': np.random.randint(1, 100, num_records),
        'price': np.random.uniform(10, 500, num_records),
        'date': pd.date_range(start='2024-01-01', periods=num_records, freq='D')
    })
    
    data['revenue'] = data['quantity'] * data['price']
    
    logger.info(f"Generated {len(data)} records for region {region}")
    
    return data


@task
def calculate_regional_metrics(df: pd.DataFrame) -> Dict:
    """
    Calculate metrics for single region.
    
    Args:
        df: Regional data
    
    Returns:
        Regional metrics dictionary
    """
    logger = get_run_logger()
    
    region = df['region'].iloc[0]
    
    metrics = {
        'region': region,
        'total_revenue': df['revenue'].sum(),
        'total_quantity': df['quantity'].sum(),
        'avg_price': df['price'].mean(),
        'num_transactions': len(df),
        'top_product': df.groupby('product')['revenue'].sum().idxmax(),
        'date_range': {
            'start': df['date'].min().isoformat(),
            'end': df['date'].max().isoformat()
        }
    }
    
    logger.info(f"Calculated metrics for {region}: ${metrics['total_revenue']:.2f} revenue")
    
    return metrics


@task
def aggregate_product_sales(dfs: List[pd.DataFrame]) -> pd.DataFrame:
    """
    Aggregate sales across all regions by product.
    
    Args:
        dfs: List of regional DataFrames
    
    Returns:
        Product aggregation DataFrame
    """
    logger = get_run_logger()
    
    # Combine all regional data
    combined = pd.concat(dfs, ignore_index=True)
    
    # Aggregate by product
    product_agg = combined.groupby('product').agg({
        'quantity': 'sum',
        'revenue': 'sum',
        'price': 'mean'
    }).reset_index()
    
    product_agg.columns = ['product', 'total_quantity', 'total_revenue', 'avg_price']
    product_agg['market_share'] = (product_agg['total_revenue'] / product_agg['total_revenue'].sum()) * 100
    
    logger.info(f"Aggregated {len(product_agg)} products across all regions")
    
    return product_agg


@task
def calculate_global_metrics(
    regional_metrics: List[Dict],
    product_agg: pd.DataFrame
) -> Dict:
    """
    Calculate global metrics.
    
    Args:
        regional_metrics: List of regional metrics
        product_agg: Product aggregation DataFrame
    
    Returns:
        Global metrics dictionary
    """
    logger = get_run_logger()
    
    global_metrics = {
        'timestamp': datetime.now().isoformat(),
        'total_revenue': sum(m['total_revenue'] for m in regional_metrics),
        'total_quantity': sum(m['total_quantity'] for m in regional_metrics),
        'num_regions': len(regional_metrics),
        'num_products': len(product_agg),
        'avg_revenue_per_region': np.mean([m['total_revenue'] for m in regional_metrics]),
        'top_region': max(regional_metrics, key=lambda x: x['total_revenue'])['region'],
        'top_product': product_agg.loc[product_agg['total_revenue'].idxmax(), 'product'],
        'regional_breakdown': {
            m['region']: {
                'revenue': m['total_revenue'],
                'share': (m['total_revenue'] / sum(r['total_revenue'] for r in regional_metrics)) * 100
            }
            for m in regional_metrics
        }
    }
    
    logger.info(f"Global metrics: ${global_metrics['total_revenue']:.2f} across {global_metrics['num_regions']} regions")
    
    return global_metrics


@task
def save_aggregated_results(
    regional_metrics: List[Dict],
    product_agg: pd.DataFrame,
    global_metrics: Dict,
    output_dir: str = "./data/aggregations"
):
    """
    Save all aggregation results.
    
    Args:
        regional_metrics: Regional metrics
        product_agg: Product aggregation
        global_metrics: Global metrics
        output_dir: Output directory
    """
    import os
    import json
    
    logger = get_run_logger()
    os.makedirs(output_dir, exist_ok=True)
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    
    # Save regional metrics
    regional_df = pd.DataFrame(regional_metrics)
    regional_path = f"{output_dir}/regional_metrics_{timestamp}.csv"
    regional_df.to_csv(regional_path, index=False)
    logger.info(f"Saved regional metrics to {regional_path}")
    
    # Save product aggregation
    product_path = f"{output_dir}/product_aggregation_{timestamp}.csv"
    product_agg.to_csv(product_path, index=False)
    logger.info(f"Saved product aggregation to {product_path}")
    
    # Save global metrics
    global_path = f"{output_dir}/global_metrics_{timestamp}.json"
    with open(global_path, 'w') as f:
        json.dump(global_metrics, f, indent=2)
    logger.info(f"Saved global metrics to {global_path}")


@task
def generate_executive_summary(global_metrics: Dict) -> str:
    """
    Generate executive summary report.
    
    Args:
        global_metrics: Global metrics dictionary
    
    Returns:
        Summary report string
    """
    logger = get_run_logger()
    
    summary = f"""
    
    ═══════════════════════════════════════════════════════════
    EXECUTIVE SUMMARY - MULTI-REGION SALES AGGREGATION
    ═══════════════════════════════════════════════════════════
    
    Generated: {global_metrics['timestamp']}
    
    GLOBAL PERFORMANCE
    ─────────────────────────────────────────────────────────
    Total Revenue:        ${global_metrics['total_revenue']:,.2f}
    Total Units Sold:     {global_metrics['total_quantity']:,}
    Regions Analyzed:     {global_metrics['num_regions']}
    Products Tracked:     {global_metrics['num_products']}
    Avg Revenue/Region:   ${global_metrics['avg_revenue_per_region']:,.2f}
    
    TOP PERFORMERS
    ─────────────────────────────────────────────────────────
    Top Region:           {global_metrics['top_region']}
    Top Product:          {global_metrics['top_product']}
    
    REGIONAL BREAKDOWN
    ─────────────────────────────────────────────────────────
    """
    
    for region, data in sorted(
        global_metrics['regional_breakdown'].items(),
        key=lambda x: x[1]['revenue'],
        reverse=True
    ):
        summary += f"    {region:15s} ${data['revenue']:>12,.2f}  ({data['share']:5.1f}%)\n"
    
    summary += """
    ═══════════════════════════════════════════════════════════
    """
    
    logger.info("Generated executive summary")
    
    return summary


@flow(
    name="multi-stage-aggregation",
    log_prints=True,
    task_runner=ConcurrentTaskRunner()
)
def multi_stage_aggregation(
    regions: List[str] = None,
    records_per_region: int = 1000
):
    """
    Multi-stage aggregation with parallel processing.
    
    Args:
        regions: List of region identifiers
        records_per_region: Number of records per region
    """
    if regions is None:
        regions = ['North', 'South', 'East', 'West', 'Central']
    
    print(f"Starting multi-stage aggregation for {len(regions)} regions")
    
    # Stage 1: Generate data for all regions (parallel)
    print("Stage 1: Generating regional data...")
    regional_dfs = []
    for region in regions:
        df = generate_sample_data(region, records_per_region)
        regional_dfs.append(df)
    
    # Stage 2: Calculate regional metrics (parallel with map)
    print("Stage 2: Calculating regional metrics...")
    regional_metrics = calculate_regional_metrics.map(regional_dfs)
    
    # Stage 3: Aggregate products across all regions
    print("Stage 3: Aggregating product data...")
    product_agg = aggregate_product_sales(regional_dfs)
    
    # Stage 4: Calculate global metrics (reduce)
    print("Stage 4: Calculating global metrics...")
    global_metrics = calculate_global_metrics(regional_metrics, product_agg)
    
    # Stage 5: Save all results
    print("Stage 5: Saving results...")
    save_aggregated_results(regional_metrics, product_agg, global_metrics)
    
    # Stage 6: Generate executive summary
    print("Stage 6: Generating summary...")
    summary = generate_executive_summary(global_metrics)
    print(summary)
    
    print(f"Aggregation complete: ${global_metrics['total_revenue']:,.2f} across {len(regions)} regions")
    
    return global_metrics


if __name__ == "__main__":
    multi_stage_aggregation.serve(
        name="weekly-sales-aggregation",
        schedules=[
            Cron("0 5 * * 1", timezone="UTC")  # Monday 5:00 AM
        ],
        parameters={
            "regions": ['North', 'South', 'East', 'West', 'Central', 'International'],
            "records_per_region": 5000
        }
    )
