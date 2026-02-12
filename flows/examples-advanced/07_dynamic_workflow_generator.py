"""
Example 7: Dynamic Workflow Generator
Demonstrates: dynamic task generation, subflows, advanced patterns
"""

from prefect import flow, task
from prefect.logging import get_run_logger
from prefect.schedules import Cron
from typing import List, Dict, Any
import pandas as pd
from datetime import datetime


@task
def load_workflow_config(config_file: str = "./data/workflow_config.json") -> Dict:
    """
    Load workflow configuration.
    
    Args:
        config_file: Path to config JSON
    
    Returns:
        Configuration dictionary
    """
    import json
    
    logger = get_run_logger()
    
    with open(config_file, 'r') as f:
        config = json.load(f)
    
    logger.info(f"Loaded config with {len(config.get('tasks', []))} tasks")
    
    return config


@task
def execute_dynamic_task(task_name: str, task_config: Dict) -> Any:
    """
    Execute dynamically generated task.
    
    Args:
        task_name: Task identifier
        task_config: Task configuration
    
    Returns:
        Task result
    """
    logger = get_run_logger()
    logger.info(f"Executing task: {task_name}")
    
    task_type = task_config.get('type')
    params = task_config.get('parameters', {})
    
    # Dynamic task execution based on type
    if task_type == 'fetch_api':
        import requests
        url = params.get('url')
        response = requests.get(url)
        return response.json()
        
    elif task_type == 'transform_data':
        input_data = params.get('input_data', [])
        operation = params.get('operation', 'identity')
        
        if operation == 'filter':
            field = params.get('field')
            value = params.get('value')
            return [item for item in input_data if item.get(field) == value]
        elif operation == 'map':
            field = params.get('field')
            return [item.get(field) for item in input_data]
        else:
            return input_data
            
    elif task_type == 'save_data':
        data = params.get('data')
        filepath = params.get('filepath', './data/output.json')
        
        import json
        with open(filepath, 'w') as f:
            json.dump(data, f, indent=2)
        
        return {'filepath': filepath, 'record_count': len(data) if isinstance(data, list) else 1}
        
    else:
        logger.warning(f"Unknown task type: {task_type}")
        return None


@flow
def dynamic_subflow(task_name: str, task_config: Dict) -> Any:
    """
    Subflow for executing dynamic task.
    
    Args:
        task_name: Task name
        task_config: Task configuration
    
    Returns:
        Task result
    """
    return execute_dynamic_task(task_name, task_config)


@task
def validate_workflow_results(results: Dict[str, Any]) -> bool:
    """
    Validate workflow execution results.
    
    Args:
        results: Dictionary of task results
    
    Returns:
        True if valid
    """
    logger = get_run_logger()
    
    failed_tasks = [name for name, result in results.items() if result is None]
    
    if failed_tasks:
        logger.warning(f"Failed tasks: {failed_tasks}")
        return False
    else:
        logger.info("All tasks completed successfully")
        return True


@task
def generate_execution_report(results: Dict[str, Any], start_time: datetime) -> Dict:
    """
    Generate execution report.
    
    Args:
        results: Task results
        start_time: Workflow start time
    
    Returns:
        Report dictionary
    """
    logger = get_run_logger()
    
    end_time = datetime.now()
    duration = (end_time - start_time).total_seconds()
    
    report = {
        'start_time': start_time.isoformat(),
        'end_time': end_time.isoformat(),
        'duration_seconds': round(duration, 2),
        'total_tasks': len(results),
        'successful_tasks': sum(1 for r in results.values() if r is not None),
        'failed_tasks': sum(1 for r in results.values() if r is None)
    }
    
    logger.info(f"Execution report: {report['successful_tasks']}/{report['total_tasks']} tasks successful in {duration:.2f}s")
    
    return report


@flow(name="dynamic-workflow-generator", log_prints=True)
def dynamic_workflow_generator(config_file: str = "./data/workflow_config.json"):
    """
    Generate and execute workflow dynamically from configuration.
    
    Args:
        config_file: Path to workflow configuration
    """
    start_time = datetime.now()
    print(f"Starting dynamic workflow from {config_file}")
    
    # Load configuration
    config = load_workflow_config(config_file)
    
    # Extract tasks from config
    tasks = config.get('tasks', [])
    
    if not tasks:
        print("No tasks defined in configuration")
        return {"error": "no_tasks"}
    
    # Execute tasks dynamically
    results = {}
    task_outputs = {}
    
    for task_def in tasks:
        task_name = task_def.get('name')
        task_config = task_def.copy()
        
        # Substitute previous task outputs if referenced
        if 'input_from' in task_config['parameters']:
            input_task = task_config['parameters']['input_from']
            if input_task in task_outputs:
                task_config['parameters']['input_data'] = task_outputs[input_task]
        
        # Execute task via subflow
        result = dynamic_subflow(task_name, task_config)
        results[task_name] = result
        task_outputs[task_name] = result
    
    # Validate results
    validation = validate_workflow_results(results)
    
    # Generate report
    report = generate_execution_report(results, start_time)
    report['validation_passed'] = validation
    
    print(f"Dynamic workflow complete: {report['successful_tasks']}/{report['total_tasks']} tasks successful")
    
    return report


if __name__ == "__main__":
    dynamic_workflow_generator.serve(
        name="daily-dynamic-workflow",
        schedules=[
            Cron("0 4 * * *", timezone="UTC")  # 4:00 AM UTC daily
        ]
    )
