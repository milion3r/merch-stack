"""
Example 9: Data Pipeline with Checkpoints & Recovery
Demonstrates: checkpointing, state management, recovery from failures
"""

from prefect import flow, task
from prefect.tasks import task_input_hash
from prefect.logging import get_run_logger
from prefect.schedules import Cron
from typing import List, Dict
from datetime import datetime, timedelta
import pandas as pd
import json
import os


@task
def create_checkpoint_dir(checkpoint_dir: str = "./data/checkpoints") -> str:
    """
    Create checkpoint directory.
    
    Args:
        checkpoint_dir: Checkpoint directory path
    
    Returns:
        Checkpoint directory path
    """
    os.makedirs(checkpoint_dir, exist_ok=True)
    return checkpoint_dir


@task(cache_key_fn=task_input_hash, cache_expiration=timedelta(hours=24))
def load_checkpoint(checkpoint_file: str) -> Dict:
    """
    Load checkpoint if exists.
    
    Args:
        checkpoint_file: Checkpoint file path
    
    Returns:
        Checkpoint data or empty dict
    """
    logger = get_run_logger()
    
    if os.path.exists(checkpoint_file):
        with open(checkpoint_file, 'r') as f:
            checkpoint = json.load(f)
        logger.info(f"Loaded checkpoint from {checkpoint_file}")
        return checkpoint
    else:
        logger.info("No checkpoint found, starting from beginning")
        return {}


@task
def save_checkpoint(checkpoint_data: Dict, checkpoint_file: str):
    """
    Save checkpoint for recovery.
    
    Args:
        checkpoint_data: Data to checkpoint
        checkpoint_file: Checkpoint file path
    """
    logger = get_run_logger()
    
    with open(checkpoint_file, 'w') as f:
        json.dump(checkpoint_data, f, indent=2)
    
    logger.info(f"Saved checkpoint to {checkpoint_file}")


@task(retries=3)
def extract_batch(
    batch_num: int,
    batch_size: int = 1000,
    total_records: int = 10000
) -> List[Dict]:
    """
    Extract single batch of data.
    
    Args:
        batch_num: Batch number (0-indexed)
        batch_size: Records per batch
        total_records: Total records available
    
    Returns:
        List of records
    """
    logger = get_run_logger()
    
    start_idx = batch_num * batch_size
    end_idx = min(start_idx + batch_size, total_records)
    
    # Simulated extraction
    batch = [
        {
            'id': i,
            'value': i * 10,
            'batch': batch_num,
            'extracted_at': datetime.now().isoformat()
        }
        for i in range(start_idx, end_idx)
    ]
    
    logger.info(f"Extracted batch {batch_num}: {len(batch)} records ({start_idx}-{end_idx})")
    
    return batch


@task
def transform_batch(batch: List[Dict]) -> pd.DataFrame:
    """
    Transform batch data.
    
    Args:
        batch: Raw batch data
    
    Returns:
        Transformed DataFrame
    """
    logger = get_run_logger()
    
    df = pd.DataFrame(batch)
    
    # Transformations
    df['value_squared'] = df['value'] ** 2
    df['category'] = df['value'].apply(lambda x: 'high' if x > 5000 else 'low')
    df['transformed_at'] = datetime.now().isoformat()
    
    logger.info(f"Transformed {len(df)} records")
    
    return df


@task
def load_batch(df: pd.DataFrame, output_file: str, mode: str = 'append'):
    """
    Load batch to output file.
    
    Args:
        df: DataFrame to load
        output_file: Output CSV path
        mode: Write mode ('append' or 'write')
    """
    logger = get_run_logger()
    
    os.makedirs(os.path.dirname(output_file), exist_ok=True)
    
    if mode == 'append' and os.path.exists(output_file):
        df.to_csv(output_file, mode='a', header=False, index=False)
    else:
        df.to_csv(output_file, index=False)
    
    logger.info(f"Loaded {len(df)} records to {output_file}")


@task
def calculate_progress(completed_batches: int, total_batches: int) -> float:
    """
    Calculate processing progress.
    
    Args:
        completed_batches: Number of completed batches
        total_batches: Total batches to process
    
    Returns:
        Progress percentage
    """
    logger = get_run_logger()
    
    progress = (completed_batches / total_batches) * 100 if total_batches > 0 else 0
    
    logger.info(f"Progress: {progress:.1f}% ({completed_batches}/{total_batches} batches)")
    
    return progress


@flow(name="data-pipeline-with-checkpoints", log_prints=True)
def data_pipeline_with_checkpoints(
    total_records: int = 10000,
    batch_size: int = 1000,
    checkpoint_file: str = "./data/checkpoints/pipeline_checkpoint.json"
):
    """
    Resumable data pipeline with checkpointing.
    
    Args:
        total_records: Total records to process
        batch_size: Records per batch
        checkpoint_file: Path to checkpoint file
    """
    print(f"Starting checkpointed pipeline: {total_records} records in batches of {batch_size}")
    
    # Setup
    checkpoint_dir = create_checkpoint_dir()
    output_file = "./data/output/processed_data.csv"
    
    # Load checkpoint
    checkpoint = load_checkpoint(checkpoint_file)
    completed_batches = checkpoint.get('completed_batches', 0)
    
    if completed_batches > 0:
        print(f"Resuming from batch {completed_batches}")
    
    # Calculate total batches
    total_batches = (total_records + batch_size - 1) // batch_size
    
    # Process batches
    for batch_num in range(completed_batches, total_batches):
        print(f"Processing batch {batch_num + 1}/{total_batches}")
        
        # ETL for this batch
        raw_batch = extract_batch(batch_num, batch_size, total_records)
        
        if not raw_batch:
            print(f"No more data at batch {batch_num}")
            break
        
        transformed_batch = transform_batch(raw_batch)
        
        mode = 'append' if batch_num > 0 else 'write'
        load_batch(transformed_batch, output_file, mode)
        
        # Update checkpoint
        checkpoint_data = {
            'completed_batches': batch_num + 1,
            'last_updated': datetime.now().isoformat(),
            'total_batches': total_batches,
            'total_records_processed': (batch_num + 1) * batch_size
        }
        save_checkpoint(checkpoint_data, checkpoint_file)
        
        # Show progress
        progress = calculate_progress(batch_num + 1, total_batches)
    
    # Clear checkpoint on completion
    if os.path.exists(checkpoint_file):
        os.remove(checkpoint_file)
        print("Pipeline complete - checkpoint cleared")
    
    final_stats = {
        'total_records': total_records,
        'batch_size': batch_size,
        'total_batches': total_batches,
        'completed': True,
        'output_file': output_file
    }
    
    print(f"Pipeline complete: {total_records} records processed in {total_batches} batches")
    
    return final_stats


if __name__ == "__main__":
    data_pipeline_with_checkpoints.serve(
        name="daily-checkpointed-pipeline",
        schedules=[
            Cron("0 2 * * *", timezone="UTC")  # 2:00 AM UTC daily
        ]
    )
