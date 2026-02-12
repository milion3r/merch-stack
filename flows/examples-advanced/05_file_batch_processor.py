"""
Example 5: Batch File Processing with Archiving
Demonstrates: file operations, batch processing, archiving, error handling
"""

import os
import shutil
import json
from glob import glob
from datetime import datetime
from prefect import flow, task
from prefect.logging import get_run_logger
from prefect.schedules import Cron
from typing import List, Dict
import pandas as pd


@task
def discover_files(
    input_dir: str,
    pattern: str = "*.json",
    max_files: int = 100
) -> List[str]:
    """
    Discover files matching pattern.
    
    Args:
        input_dir: Directory to scan
        pattern: File pattern (glob)
        max_files: Maximum files to process
    
    Returns:
        List of file paths
    """
    logger = get_run_logger()
    
    files = glob(f"{input_dir}/{pattern}")
    files = sorted(files)[:max_files]
    
    logger.info(f"Discovered {len(files)} files matching {pattern}")
    
    return files


@task(retries=2)
def process_single_file(filepath: str) -> Dict:
    """
    Process single file.
    
    Args:
        filepath: Path to file
    
    Returns:
        Processing result
    """
    logger = get_run_logger()
    
    try:
        with open(filepath, 'r') as f:
            data = json.load(f)
        
        # Processing logic
        result = {
            'filepath': filepath,
            'filename': os.path.basename(filepath),
            'record_count': len(data) if isinstance(data, list) else 1,
            'size_bytes': os.path.getsize(filepath),
            'processed_at': datetime.now().isoformat(),
            'status': 'success'
        }
        
        logger.info(f"Processed {result['filename']}: {result['record_count']} records")
        
        return result
        
    except Exception as e:
        logger.error(f"Failed to process {filepath}: {e}")
        return {
            'filepath': filepath,
            'filename': os.path.basename(filepath),
            'status': 'failed',
            'error': str(e)
        }


@task
def aggregate_results(results: List[Dict]) -> pd.DataFrame:
    """
    Aggregate processing results.
    
    Args:
        results: List of processing results
    
    Returns:
        Summary DataFrame
    """
    logger = get_run_logger()
    
    df = pd.DataFrame(results)
    
    success_count = len(df[df['status'] == 'success'])
    failed_count = len(df[df['status'] == 'failed'])
    total_records = df[df['status'] == 'success']['record_count'].sum()
    
    logger.info(f"Processed: {success_count} success, {failed_count} failed, {total_records} total records")
    
    return df


@task
def archive_processed_files(filepaths: List[str], archive_dir: str = "./data/archive"):
    """
    Move processed files to archive.
    
    Args:
        filepaths: List of files to archive
        archive_dir: Archive directory
    """
    logger = get_run_logger()
    
    os.makedirs(archive_dir, exist_ok=True)
    
    # Create dated subdirectory
    date_dir = datetime.now().strftime("%Y%m%d")
    full_archive_dir = f"{archive_dir}/{date_dir}"
    os.makedirs(full_archive_dir, exist_ok=True)
    
    archived_count = 0
    for filepath in filepaths:
        if os.path.exists(filepath):
            filename = os.path.basename(filepath)
            archive_path = f"{full_archive_dir}/{filename}"
            shutil.move(filepath, archive_path)
            archived_count += 1
    
    logger.info(f"Archived {archived_count} files to {full_archive_dir}")


@task
def save_processing_report(df: pd.DataFrame, report_dir: str = "./data/reports"):
    """
    Save processing report.
    
    Args:
        df: Results DataFrame
        report_dir: Report directory
    """
    logger = get_run_logger()
    os.makedirs(report_dir, exist_ok=True)
    
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    report_path = f"{report_dir}/processing_report_{timestamp}.csv"
    
    df.to_csv(report_path, index=False)
    logger.info(f"Saved report to {report_path}")


@flow(name="batch-file-processor", log_prints=True)
def batch_file_processor(
    input_dir: str = "./data/input",
    pattern: str = "*.json",
    archive: bool = True
):
    """
    Process batch of files with archiving.
    
    Args:
        input_dir: Input directory
        pattern: File pattern
        archive: Whether to archive processed files
    """
    print(f"Starting batch file processing: {input_dir}/{pattern}")
    
    # Discover files
    files = discover_files(input_dir, pattern)
    
    if not files:
        print("No files to process")
        return {"status": "no_files"}
    
    # Process files
    results = []
    for filepath in files:
        result = process_single_file(filepath)
        results.append(result)
    
    # Aggregate results
    summary_df = aggregate_results(results)
    
    # Save report
    save_processing_report(summary_df)
    
    # Archive processed files
    if archive:
        successful_files = summary_df[summary_df['status'] == 'success']['filepath'].tolist()
        if successful_files:
            archive_processed_files(successful_files)
    
    success_count = len(summary_df[summary_df['status'] == 'success'])
    print(f"Batch processing complete: {success_count}/{len(files)} files successful")
    
    return {
        "total_files": len(files),
        "successful": success_count,
        "failed": len(files) - success_count
    }


if __name__ == "__main__":
    batch_file_processor.serve(
        name="hourly-file-processor",
        schedules=[
            Cron("0 * * * *", timezone="UTC")  # Every hour
        ]
    )
