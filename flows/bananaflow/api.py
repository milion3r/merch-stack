"""BananaFlow API — FastAPI backend connecting BananaFlow UI to Prefect.

Endpoints:
  POST /api/workflow/run     — Submit workflow JSON → trigger Prefect flow
  GET  /api/workflow/{id}    — Get workflow run status + results
  GET  /api/workflows        — List recent workflow runs
  GET  /health               — Health check
"""
import os
import json
import logging
import uuid
from datetime import datetime, timezone
from typing import Optional
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("bananaflow-api")

# Prefect Cloud config
PREFECT_API_URL = os.environ.get("PREFECT_API_URL", "")
PREFECT_API_KEY = os.environ.get("PREFECT_API_KEY", "")

# In-memory store for workflow runs (small scale, no DB needed yet)
workflow_runs: dict[str, dict] = {}


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("BananaFlow API starting...")
    logger.info(f"  Prefect API: {PREFECT_API_URL[:60]}..." if PREFECT_API_URL else "  Prefect API: NOT SET")
    yield
    logger.info("BananaFlow API shutting down.")


app = FastAPI(
    title="BananaFlow API",
    description="Bridge between BananaFlow visual editor and Prefect workflow engine",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # BananaFlow UI on different domain
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# --- Models ---

class WorkflowSubmit(BaseModel):
    workflow_json: str  # Full BananaFlow workflow JSON
    name: Optional[str] = "Untitled Workflow"


class WorkflowRunResponse(BaseModel):
    run_id: str
    status: str  # pending, running, completed, failed
    prefect_flow_run_id: Optional[str] = None
    created_at: str
    name: str


class WorkflowStatusResponse(BaseModel):
    run_id: str
    status: str
    prefect_flow_run_id: Optional[str] = None
    prefect_flow_run_url: Optional[str] = None
    created_at: str
    completed_at: Optional[str] = None
    name: str
    node_count: int = 0
    error: Optional[str] = None
    result: Optional[dict] = None


# --- Prefect Client ---

async def _trigger_prefect_flow(workflow_json: str, workflow_name: str) -> str:
    """Trigger bananaflow-execute flow via Prefect REST API. Returns flow_run_id."""
    import httpx

    if not PREFECT_API_URL or not PREFECT_API_KEY:
        raise HTTPException(status_code=500, detail="Prefect API not configured")

    # Find the deployment
    async with httpx.AsyncClient(timeout=30) as client:
        # List deployments to find bananaflow-execute
        resp = await client.post(
            f"{PREFECT_API_URL}/deployments/filter",
            headers={"Authorization": f"Bearer {PREFECT_API_KEY}"},
            json={"deployments": {"name": {"any_": ["cloud-bananaflow"]}}},
        )
        if resp.status_code != 200:
            raise HTTPException(status_code=502, detail=f"Prefect API error: {resp.status_code}")

        deployments = resp.json()
        if not deployments:
            raise HTTPException(status_code=404, detail="BananaFlow deployment not found in Prefect Cloud")

        deployment_id = deployments[0]["id"]

        # Create flow run
        resp = await client.post(
            f"{PREFECT_API_URL}/deployments/{deployment_id}/create_flow_run",
            headers={"Authorization": f"Bearer {PREFECT_API_KEY}"},
            json={
                "parameters": {
                    "workflow_json": workflow_json,
                    "workflow_name": workflow_name,
                },
                "tags": ["bananaflow", "ui-triggered"],
            },
        )
        if resp.status_code not in (200, 201):
            raise HTTPException(status_code=502, detail=f"Failed to create flow run: {resp.text}")

        flow_run = resp.json()
        return flow_run["id"]


async def _get_prefect_flow_run(flow_run_id: str) -> dict:
    """Get Prefect flow run status."""
    import httpx

    async with httpx.AsyncClient(timeout=15) as client:
        resp = await client.get(
            f"{PREFECT_API_URL}/flow_runs/{flow_run_id}",
            headers={"Authorization": f"Bearer {PREFECT_API_KEY}"},
        )
        if resp.status_code != 200:
            return {"state_type": "UNKNOWN"}
        return resp.json()


# --- Endpoints ---

@app.get("/health")
async def health():
    return {"status": "ok", "service": "bananaflow-api", "prefect_configured": bool(PREFECT_API_URL)}


@app.post("/api/workflow/run", response_model=WorkflowRunResponse)
async def run_workflow(body: WorkflowSubmit):
    """Submit a BananaFlow workflow for execution in Prefect."""
    run_id = str(uuid.uuid4())

    # Validate JSON
    try:
        wf = json.loads(body.workflow_json)
        node_count = len(wf.get("nodes", []))
    except json.JSONDecodeError:
        raise HTTPException(status_code=400, detail="Invalid workflow JSON")

    if node_count == 0:
        raise HTTPException(status_code=400, detail="Workflow has no nodes")

    # Trigger Prefect flow
    try:
        prefect_run_id = await _trigger_prefect_flow(body.workflow_json, body.name)
    except HTTPException:
        raise
    except Exception as e:
        logger.error(f"Prefect trigger failed: {e}")
        raise HTTPException(status_code=502, detail=f"Failed to trigger Prefect flow: {e}")

    now = datetime.now(timezone.utc).isoformat()
    run = {
        "run_id": run_id,
        "status": "pending",
        "prefect_flow_run_id": prefect_run_id,
        "created_at": now,
        "name": body.name,
        "node_count": node_count,
    }
    workflow_runs[run_id] = run

    logger.info(f"Workflow '{body.name}' submitted → Prefect run {prefect_run_id}")
    return WorkflowRunResponse(**run)


@app.get("/api/workflow/{run_id}", response_model=WorkflowStatusResponse)
async def get_workflow_status(run_id: str):
    """Get status of a workflow run."""
    run = workflow_runs.get(run_id)
    if not run:
        raise HTTPException(status_code=404, detail="Workflow run not found")

    # Fetch live status from Prefect
    prefect_run_id = run.get("prefect_flow_run_id")
    if prefect_run_id and run["status"] not in ("completed", "failed"):
        try:
            pf_run = await _get_prefect_flow_run(prefect_run_id)
            state = pf_run.get("state_type", "UNKNOWN")
            state_map = {
                "SCHEDULED": "pending",
                "PENDING": "pending",
                "RUNNING": "running",
                "COMPLETED": "completed",
                "FAILED": "failed",
                "CANCELLED": "failed",
                "CANCELLING": "running",
            }
            run["status"] = state_map.get(state, "running")
            if run["status"] in ("completed", "failed"):
                run["completed_at"] = datetime.now(timezone.utc).isoformat()
        except Exception as e:
            logger.warning(f"Could not fetch Prefect status: {e}")

    # Build Prefect Cloud URL
    prefect_url = None
    if prefect_run_id and PREFECT_API_URL:
        # Extract account/workspace from API URL
        # https://api.prefect.cloud/api/accounts/{acct}/workspaces/{ws}
        parts = PREFECT_API_URL.rstrip("/").split("/")
        if len(parts) >= 7:
            acct = parts[-3]
            ws = parts[-1]
            prefect_url = f"https://app.prefect.cloud/account/{acct}/workspace/{ws}/flow-runs/flow-run/{prefect_run_id}"

    return WorkflowStatusResponse(
        run_id=run["run_id"],
        status=run["status"],
        prefect_flow_run_id=prefect_run_id,
        prefect_flow_run_url=prefect_url,
        created_at=run["created_at"],
        completed_at=run.get("completed_at"),
        name=run["name"],
        node_count=run.get("node_count", 0),
        error=run.get("error"),
        result=run.get("result"),
    )


@app.get("/api/workflows")
async def list_workflows(limit: int = 20):
    """List recent workflow runs."""
    runs = sorted(workflow_runs.values(), key=lambda r: r["created_at"], reverse=True)[:limit]
    return {"runs": runs, "total": len(workflow_runs)}


if __name__ == "__main__":
    import uvicorn
    port = int(os.environ.get("PORT", "8081"))
    uvicorn.run(app, host="0.0.0.0", port=port)
