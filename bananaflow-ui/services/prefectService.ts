/**
 * Prefect Service — connects BananaFlow UI to Prefect via FastAPI backend.
 */

// API URL: use Vite env var (build-time) or fallback to same-origin /api proxy
const API_BASE = (import.meta as any).env?.VITE_BANANAFLOW_API_URL 
  || (typeof window !== 'undefined' && (window as any).__BANANAFLOW_API_URL__)
  || 'https://bananaflow-api-527764352084.us-central1.run.app';

export interface WorkflowRunResponse {
  run_id: string;
  status: string;
  prefect_flow_run_id: string | null;
  created_at: string;
  name: string;
}

export interface WorkflowStatusResponse {
  run_id: string;
  status: string; // pending, running, completed, failed
  prefect_flow_run_id: string | null;
  prefect_flow_run_url: string | null;
  created_at: string;
  completed_at: string | null;
  name: string;
  node_count: number;
  error: string | null;
  result: any | null;
}

/**
 * Submit a workflow for execution in Prefect.
 */
export const submitWorkflow = async (
  workflowJson: string,
  name: string = 'Untitled Workflow'
): Promise<WorkflowRunResponse> => {
  const resp = await fetch(`${API_BASE}/api/workflow/run`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ workflow_json: workflowJson, name }),
  });
  if (!resp.ok) {
    const err = await resp.json().catch(() => ({ detail: resp.statusText }));
    throw new Error(err.detail || `API error: ${resp.status}`);
  }
  return resp.json();
};

/**
 * Get status of a workflow run.
 */
export const getWorkflowStatus = async (runId: string): Promise<WorkflowStatusResponse> => {
  const resp = await fetch(`${API_BASE}/api/workflow/${runId}`);
  if (!resp.ok) {
    throw new Error(`API error: ${resp.status}`);
  }
  return resp.json();
};

/**
 * List recent workflow runs.
 */
export const listWorkflows = async (limit: number = 20): Promise<{ runs: WorkflowStatusResponse[], total: number }> => {
  const resp = await fetch(`${API_BASE}/api/workflows?limit=${limit}`);
  if (!resp.ok) {
    throw new Error(`API error: ${resp.status}`);
  }
  return resp.json();
};

/**
 * Poll workflow status until completion.
 */
export const pollWorkflowStatus = async (
  runId: string,
  onUpdate: (status: WorkflowStatusResponse) => void,
  intervalMs: number = 3000,
  timeoutMs: number = 600000,
): Promise<WorkflowStatusResponse> => {
  const start = Date.now();
  while (Date.now() - start < timeoutMs) {
    const status = await getWorkflowStatus(runId);
    onUpdate(status);
    if (status.status === 'completed' || status.status === 'failed') {
      return status;
    }
    await new Promise(r => setTimeout(r, intervalMs));
  }
  throw new Error('Workflow polling timed out');
};
