"""
Example 8: Conditional Workflow with Branching Logic
Demonstrates: conditional execution, branching, different execution paths
"""

from prefect import flow, task
from prefect.logging import get_run_logger
from prefect.schedules import Cron
from typing import Dict, Literal
from datetime import datetime
import random


@task
def fetch_source_data(source: str = "api") -> Dict:
    """
    Fetch data from configurable source.
    
    Args:
        source: Data source identifier
    
    Returns:
        Data dictionary with metadata
    """
    logger = get_run_logger()
    logger.info(f"Fetching from {source}")
    
    # Simulated data fetch
    data = {
        'records': [{'id': i, 'value': random.randint(1, 100)} for i in range(50)],
        'source': source,
        'timestamp': datetime.now().isoformat(),
        'quality_score': random.uniform(0.5, 1.0)
    }
    
    logger.info(f"Fetched {len(data['records'])} records with quality score {data['quality_score']:.2f}")
    
    return data


@task
def assess_data_quality(data: Dict) -> Literal['high', 'medium', 'low']:
    """
    Assess data quality and return quality tier.
    
    Args:
        data: Data dictionary
    
    Returns:
        Quality tier: high, medium, or low
    """
    logger = get_run_logger()
    
    quality_score = data.get('quality_score', 0.0)
    
    if quality_score >= 0.9:
        tier = 'high'
    elif quality_score >= 0.7:
        tier = 'medium'
    else:
        tier = 'low'
    
    logger.info(f"Data quality: {tier} (score: {quality_score:.2f})")
    
    return tier


@task
def process_high_quality(data: Dict) -> Dict:
    """
    Full processing for high quality data.
    
    Args:
        data: Input data
    
    Returns:
        Processed data
    """
    logger = get_run_logger()
    logger.info("Applying full processing pipeline")
    
    records = data['records']
    
    # Advanced processing
    processed = [
        {
            **record,
            'processed': True,
            'category': 'premium' if record['value'] > 75 else 'standard',
            'processed_at': datetime.now().isoformat()
        }
        for record in records
    ]
    
    return {
        'records': processed,
        'processing_tier': 'high',
        'enhancements': ['categorization', 'timestamp', 'premium_flag']
    }


@task
def process_medium_quality(data: Dict) -> Dict:
    """
    Standard processing for medium quality data.
    
    Args:
        data: Input data
    
    Returns:
        Processed data
    """
    logger = get_run_logger()
    logger.info("Applying standard processing")
    
    records = data['records']
    
    # Standard processing
    processed = [
        {
            **record,
            'processed': True,
            'processed_at': datetime.now().isoformat()
        }
        for record in records
    ]
    
    return {
        'records': processed,
        'processing_tier': 'medium',
        'enhancements': ['timestamp']
    }


@task
def process_low_quality(data: Dict) -> Dict:
    """
    Minimal processing for low quality data (quarantine).
    
    Args:
        data: Input data
    
    Returns:
        Quarantine record
    """
    logger = get_run_logger()
    logger.warning("Data quality too low - quarantining for review")
    
    return {
        'records': data['records'],
        'processing_tier': 'quarantine',
        'quarantine_reason': 'low_quality_score',
        'quarantined_at': datetime.now().isoformat(),
        'requires_review': True
    }


@task
def save_processed_data(processed_data: Dict, output_dir: str = "./data/processed"):
    """
    Save processed data to appropriate location.
    
    Args:
        processed_data: Processed data dictionary
        output_dir: Output directory
    """
    import os
    import json
    
    logger = get_run_logger()
    
    tier = processed_data.get('processing_tier', 'unknown')
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    
    # Different paths based on tier
    if tier == 'quarantine':
        subdir = f"{output_dir}/quarantine"
    else:
        subdir = f"{output_dir}/{tier}"
    
    os.makedirs(subdir, exist_ok=True)
    
    filepath = f"{subdir}/data_{timestamp}.json"
    
    with open(filepath, 'w') as f:
        json.dump(processed_data, f, indent=2)
    
    logger.info(f"Saved {len(processed_data['records'])} records to {filepath}")


@task
def generate_processing_summary(
    quality_tier: str,
    processed_data: Dict,
    original_data: Dict
) -> Dict:
    """
    Generate processing summary.
    
    Args:
        quality_tier: Assessed quality tier
        processed_data: Processed data
        original_data: Original input data
    
    Returns:
        Summary dictionary
    """
    logger = get_run_logger()
    
    summary = {
        'timestamp': datetime.now().isoformat(),
        'quality_tier': quality_tier,
        'processing_tier': processed_data.get('processing_tier'),
        'input_records': len(original_data['records']),
        'output_records': len(processed_data['records']),
        'quality_score': original_data.get('quality_score'),
        'enhancements_applied': processed_data.get('enhancements', []),
        'requires_review': processed_data.get('requires_review', False)
    }
    
    logger.info(f"Processing summary: {quality_tier} quality → {summary['processing_tier']} tier")
    
    return summary


@flow(name="conditional-branching-workflow", log_prints=True)
def conditional_branching_workflow(source: str = "api"):
    """
    Workflow with conditional branching based on data quality.
    
    Args:
        source: Data source identifier
    """
    print(f"Starting conditional workflow for source: {source}")
    
    # Fetch data
    data = fetch_source_data(source)
    
    # Assess quality
    quality_tier = assess_data_quality(data)
    
    print(f"Data quality tier: {quality_tier}")
    
    # Conditional branching based on quality
    if quality_tier == 'high':
        processed = process_high_quality(data)
    elif quality_tier == 'medium':
        processed = process_medium_quality(data)
    else:  # low
        processed = process_low_quality(data)
    
    # Save results
    save_processed_data(processed)
    
    # Generate summary
    summary = generate_processing_summary(quality_tier, processed, data)
    
    print(f"Workflow complete: {summary['input_records']} records processed via {summary['processing_tier']} path")
    
    return summary


if __name__ == "__main__":
    conditional_branching_workflow.serve(
        name="hourly-conditional-workflow",
        schedules=[
            Cron("0 * * * *", timezone="UTC")  # Every hour
        ]
    )
