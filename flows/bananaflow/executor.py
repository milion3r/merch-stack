"""BananaFlow workflow executor — runs visual workflows as Prefect flows.

Direct port of BananaFlow-ZHO App.tsx runWorkflow() logic:
1. Kahn's topological sort on nodes/edges
2. Sequential node execution with input resolution via edges
3. Node output propagation through handle IDs

Workflow JSON format (same as BananaFlow save):
{
  "nodes": [...],
  "edges": [...],
  "groups": [...],  # ignored by executor
  "history": [...], # ignored by executor
  ...
}
"""
import json
import logging
import re
from collections import deque
from typing import Any, Optional
from prefect import flow, task, get_run_logger
from prefect.artifacts import create_markdown_artifact

from bananaflow.gemini_tasks import (
    generate_text,
    generate_image,
    edit_image,
    execute_preset,
)

logger = logging.getLogger("bananaflow.executor")

# Node types — matches BananaFlow types.ts
TEXT_INPUT = "TEXT_INPUT"
IMAGE_INPUT = "IMAGE_INPUT"
TEXT_GENERATOR = "TEXT_GENERATOR"
IMAGE_EDITOR = "IMAGE_EDITOR"
VIDEO_GENERATOR = "VIDEO_GENERATOR"
OUTPUT_DISPLAY = "OUTPUT_DISPLAY"
PROMPT_PRESET = "PROMPT_PRESET"

# Node statuses
IDLE = "IDLE"
PROCESSING = "PROCESSING"
COMPLETED = "COMPLETED"
ERROR = "ERROR"


def _parse_data_url(data_url: str) -> tuple[str, str]:
    """Parse data:mime;base64,DATA → (base64_data, mime_type)."""
    if not data_url or not isinstance(data_url, str):
        return ("", "image/jpeg")
    match = re.match(r"data:([^;]+);base64,(.+)", data_url)
    if match:
        return (match.group(2), match.group(1))
    return (data_url, "image/jpeg")


def _topological_sort(nodes: list[dict], edges: list[dict]) -> list[str]:
    """Kahn's algorithm — identical to BananaFlow App.tsx lines 514-532."""
    node_ids = [n["id"] for n in nodes]
    adj: dict[str, list[str]] = {nid: [] for nid in node_ids}
    in_degree: dict[str, int] = {nid: 0 for nid in node_ids}

    for edge in edges:
        src = edge["sourceNodeId"]
        tgt = edge["targetNodeId"]
        adj[src].append(tgt)
        in_degree[tgt] += 1

    queue = deque(nid for nid in node_ids if in_degree[nid] == 0)
    order = []
    while queue:
        u = queue.popleft()
        order.append(u)
        for v in adj[u]:
            in_degree[v] -= 1
            if in_degree[v] == 0:
                queue.append(v)

    if len(order) != len(node_ids):
        raise ValueError(f"Cycle detected: sorted {len(order)} of {len(node_ids)} nodes")
    return order


def _resolve_inputs(node_id: str, edges: list[dict], node_outputs: dict[str, Any]) -> dict[str, Any]:
    """Resolve input values for a node via edges — mirrors App.tsx lines 539-543."""
    inputs = {}
    for edge in edges:
        if edge["targetNodeId"] == node_id:
            inputs[edge["targetHandleId"]] = node_outputs.get(edge["sourceHandleId"])
    return inputs


@task(name="bf-process-image-input")
def process_image_input(image_input: Any) -> Optional[dict]:
    """Convert various image formats to {data: b64, mime_type: str}."""
    if not image_input:
        return None
    if isinstance(image_input, str) and image_input.startswith("data:image"):
        b64, mime = _parse_data_url(image_input)
        return {"data": b64, "mime_type": mime}
    if isinstance(image_input, dict) and "data" in image_input:
        return image_input
    return None


@task(name="bf-execute-node", log_prints=True)
def execute_node(
    node: dict,
    inputs: dict[str, Any],
    edges: list[dict],
) -> dict:
    """Execute a single BananaFlow node. Returns {status, output, error}."""
    node_id = node["id"]
    node_type = node["type"]
    data = node.get("data", {})
    is_muted = data.get("isMuted", False)

    # Muted nodes pass first input to all outputs
    if is_muted:
        first_input_handle = data.get("inputs", [{}])[0] if data.get("inputs") else {}
        input_value = inputs.get(first_input_handle.get("id", ""))
        return {"status": COMPLETED, "output": input_value, "error": None}

    try:
        output = None

        if node_type in (TEXT_INPUT, IMAGE_INPUT):
            output = data.get("content")

        elif node_type == TEXT_GENERATOR:
            prompt = inputs.get(f"{node_id}-input", "")
            output = generate_text(prompt)

        elif node_type == IMAGE_EDITOR:
            image_input = inputs.get(f"{node_id}-input-image")
            text_input = inputs.get(f"{node_id}-input-text", "")
            if not text_input:
                raise ValueError("A text prompt is required for image generation/editing.")

            img = process_image_input(image_input)
            if img:
                result = edit_image(img["data"], img["mime_type"], text_input)
                if result.get("image"):
                    output = {"image": result["image"], "text": result.get("text")}
                else:
                    raise ValueError(result.get("text", "Image editing failed."))
            else:
                result = generate_image(text_input)
                if result and result.startswith("data:image"):
                    output = {"image": result, "text": None}
                else:
                    raise ValueError(result or "Image generation failed.")

        elif node_type == PROMPT_PRESET:
            node_inputs = data.get("inputs", [])
            multi_handle = next(
                (i for i in node_inputs if i.get("id", "").endswith("-input-multi-image")),
                None,
            )

            if multi_handle:
                multi_edges = [e for e in edges if e["targetNodeId"] == node_id and e["targetHandleId"] == multi_handle["id"]]
                image_inputs_raw = [inputs.get(e["sourceHandleId"]) for e in multi_edges]
            else:
                image_inputs_raw = [inputs.get(inp["id"]) for inp in node_inputs]

            image_files = []
            for raw in image_inputs_raw:
                img = process_image_input(raw)
                if img:
                    image_files.append(img)

            prompt = data.get("prompt", "")
            if image_files and prompt:
                result = execute_preset(image_files, prompt)
                if result.get("image"):
                    output = {"image": result["image"], "text": result.get("text")}
                else:
                    raise ValueError(result.get("text", "Preset failed."))
            else:
                raise ValueError(f"Missing inputs for preset: {data.get('label', 'unknown')}")

        elif node_type == VIDEO_GENERATOR:
            # Video generation skipped in Prefect (long-running, needs polling)
            output = "Video generation not yet supported in Prefect executor."

        elif node_type == OUTPUT_DISPLAY:
            output = inputs.get(f"{node_id}-input")

        return {"status": COMPLETED, "output": output, "error": None}

    except Exception as e:
        logger.error(f"Node {node_id} ({node_type}) error: {e}")
        return {"status": ERROR, "output": None, "error": str(e)}


@flow(name="bananaflow-execute", log_prints=True, timeout_seconds=600)
def bananaflow_execute(workflow_json: str, workflow_name: str = "Untitled") -> dict:
    """Execute a BananaFlow workflow as a Prefect flow.

    Args:
        workflow_json: JSON string of the workflow (same format as BananaFlow save)
        workflow_name: Human-readable name for logging

    Returns:
        {status, node_results: {node_id: {status, output, error}}, execution_order: [...]}
    """
    log = get_run_logger()
    log.info(f"🍌 BananaFlow executing: {workflow_name}")

    workflow = json.loads(workflow_json)
    nodes = workflow.get("nodes", [])
    edges = workflow.get("edges", [])

    if not nodes:
        return {"status": "error", "error": "No nodes in workflow", "node_results": {}, "execution_order": []}

    # Build node lookup
    node_map = {n["id"]: n for n in nodes}

    log.info(f"  Nodes: {len(nodes)}, Edges: {len(edges)}")

    # 1. Topological sort (Kahn's algorithm)
    execution_order = _topological_sort(nodes, edges)
    log.info(f"  Execution order: {len(execution_order)} nodes")

    # 2. Execute nodes sequentially
    node_outputs: dict[str, Any] = {}  # handleId → value
    node_results: dict[str, dict] = {}

    for node_id in execution_order:
        node = node_map[node_id]
        node_type = node["type"]
        label = node.get("data", {}).get("label", node_type)

        log.info(f"  ▶ [{node_type}] {label}")

        # Resolve inputs from edges
        inputs = _resolve_inputs(node_id, edges, node_outputs)

        # Execute node
        result = execute_node(node, inputs, edges)
        node_results[node_id] = result

        if result["status"] == ERROR:
            log.error(f"  ✗ Node {label} failed: {result['error']}")
            # Create error artifact
            create_markdown_artifact(
                key="bananaflow-error",
                markdown=f"## ❌ BananaFlow Error\n\n**Workflow:** {workflow_name}\n**Node:** {label}\n**Error:** {result['error']}",
            )
            return {
                "status": "error",
                "error": f"Node '{label}' failed: {result['error']}",
                "failed_node": node_id,
                "node_results": node_results,
                "execution_order": execution_order,
            }

        # Propagate outputs to handles
        output = result["output"]
        outputs_def = node.get("data", {}).get("outputs", [])
        for o in outputs_def:
            if node_type in (IMAGE_EDITOR, PROMPT_PRESET) and isinstance(output, dict) and "image" in output:
                node_outputs[o["id"]] = output["image"] if o.get("type") == "image" else output.get("text")
            else:
                node_outputs[o["id"]] = output

        log.info(f"  ✓ {label} completed")

    # Create success artifact
    node_summary = "\n".join(
        f"- **{node_map[nid].get('data', {}).get('label', nid)}**: {r['status']}"
        for nid, r in node_results.items()
    )
    create_markdown_artifact(
        key="bananaflow-result",
        markdown=f"## ✅ BananaFlow Workflow Complete\n\n**Workflow:** {workflow_name}\n**Nodes processed:** {len(execution_order)}\n\n{node_summary}",
    )

    log.info(f"🍌 Workflow '{workflow_name}' completed — {len(execution_order)} nodes")
    return {
        "status": "success",
        "node_results": node_results,
        "execution_order": execution_order,
    }
