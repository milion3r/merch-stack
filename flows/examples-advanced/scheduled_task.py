from prefect import flow, task
from prefect.deployments import Deployment
from datetime import timedelta

@task
def process_data():
    """Process daily data"""
    print("Processing daily data...")
    # Your processing logic here
    return "Processed"

@flow(log_prints=True)
def daily_process_workflow():
    """Workflow that runs on schedule"""
    result = process_data()
    print(f"Result: {result}")
    return result

# To deploy with schedule:
# prefect deployment build scheduled_task.py:daily_process_workflow --name "Daily Job" --cron "0 2 * * *" --apply

if __name__ == "__main__":
    daily_process_workflow()