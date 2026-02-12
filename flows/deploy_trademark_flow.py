"""
Prefect 3.x deployment script for RapidAPI Trademark Check Flow.

This creates a scheduled deployment that runs hourly.
"""

from rapidapi_trademark_check_flow import rapidapi_trademark_check_flow

if __name__ == "__main__":
    # Deploy with hourly schedule using Prefect 3.x API
    rapidapi_trademark_check_flow.serve(
        name="hourly-trademark-check",
        cron="0 * * * *",  # Every hour at minute 0
        parameters={"batch_size": 50},
        tags=["trademark", "hourly", "automated"],
        description="Hourly trademark check for unchecked products (batch size: 50)"
    )
