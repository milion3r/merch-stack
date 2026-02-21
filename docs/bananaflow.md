# BananaFlow — Visual Workflow Editor for AI Image Generation

> Fork of [BananaFlow-ZHO](https://github.com/ZHO-ZHO-ZHO/BananaFlow) visual node editor, extended with Prefect Cloud backend execution.

---

## 1. Overview

BananaFlow is a visual node-based workflow editor for AI image and text generation. Users connect nodes on a canvas to build generation pipelines — from simple text prompts to multi-step image editing chains with 28 built-in presets.

**Key features:**
- **Visual node editor** — drag-and-drop nodes, connect with edges, group nodes
- **Dual execution modes:**
  - **"Run Local"** — executes directly in-browser via the Gemini API (no backend needed)
  - **"Run in Prefect"** — submits the workflow JSON to a FastAPI backend, which triggers a Prefect Cloud flow run
- **28 prompt presets** — one-click image transformations (figure, Funko Pop, LEGO, realistic, etc.)
- **History sidebar** — saves generated images for reuse
- **Theming & shortcuts** — customizable canvas, node colors, keyboard shortcuts

**Tech stack:**
| Layer | Technology |
|-------|------------|
| Frontend | React 19 + TypeScript + Vite |
| AI (client) | `@google/genai` SDK (Gemini, Imagen, Veo) |
| API | Python FastAPI (port 8081) |
| Orchestration | Prefect Cloud |
| Executor | Python — `bananaflow/executor.py` (runs inside Cloud Runner) |
| AI (server) | `google-genai` Python SDK |
| Deployment | GCP Cloud Run (nginx for UI, uvicorn for API) |

---

## 2. Architecture

```
┌──────────────────────────────────────────────────────┐
│  User creates workflow in BananaFlow UI (React 19)   │
│                                                       │
│  ┌─────────────┐       ┌──────────────┐              │
│  │ "Run Local"  │       │"Run in Prefect"│             │
│  └──────┬──────┘       └──────┬───────┘              │
│         │                      │                      │
│         ▼                      ▼                      │
│  geminiService.ts       prefectService.ts             │
│  (direct Gemini API)    (POST /api/workflow/run)      │
└─────────┬──────────────────────┬─────────────────────┘
          │                      │
          │                      ▼
          │              ┌──────────────────┐
          │              │ FastAPI Backend   │
          │              │ (api.py:8081)     │
          │              └────────┬─────────┘
          │                       │
          │                       │ POST /deployments/{id}/create_flow_run
          │                       ▼
          │              ┌──────────────────┐
          │              │  Prefect Cloud   │
          │              │  (orchestration) │
          │              └────────┬─────────┘
          │                       │ picks up run
          │                       ▼
          │              ┌──────────────────┐
          │              │  Cloud Runner    │
          │              │ (executor.py)    │
          │              └────────┬─────────┘
          │                       │ topological sort → execute nodes
          │                       ▼
          ├──────────────►┌──────────────────┐
          │               │   Gemini API     │
          │               │ (gemini_tasks.py)│
          │               └────────┬─────────┘
          │                        │ text/image generation
          │                        ▼
          │               ┌──────────────────┐
          │               │    Results       │
          │               │ (Prefect         │
          │               │  artifacts)      │
          └───────────────┴──────────────────┘
```

**Local mode** calls the Gemini API directly from the browser via `geminiService.ts`.
**Prefect mode** serializes the workflow JSON, sends it to the FastAPI backend, which creates a Prefect Cloud flow run. The Cloud Runner picks it up, executes nodes in topological order, and stores results as Prefect artifacts.

---

## 3. Node Types

BananaFlow has 7 node types, defined in `types.ts` and mirrored in `executor.py`:

| Type | Inputs | Outputs | Description |
|------|--------|---------|-------------|
| `TEXT_INPUT` | none | `text` | User enters freeform text. Content stored in `data.content`. |
| `IMAGE_INPUT` | none | `image` | User uploads an image (base64 data URL). Content stored in `data.content`. |
| `TEXT_GENERATOR` | `text` (prompt) | `text` | Sends prompt to **Gemini 2.5 Flash** for text generation. |
| `IMAGE_EDITOR` | `image` (optional) + `text` (prompt) | `image` + `text` | If image provided → **Gemini 2.5 Flash Image Preview** (edit). If no image → **Imagen 4.0 Generate** (create from scratch). |
| `VIDEO_GENERATOR` | `image` + `text` | `video` | **Veo 2.0** video generation. Polls for completion. (Local mode only — not yet supported in Prefect executor.) |
| `OUTPUT_DISPLAY` | `any` | none | Renders the result (text, image, or video) in the canvas. |
| `PROMPT_PRESET` | `image(s)` | `image` + `text` | Pre-configured prompt template. Accepts single or multi-image input. Uses **Gemini 2.5 Flash Image Preview** via `execute_preset`. |

### Handle IDs Convention

Each node generates handle IDs based on its UUID:
```
TEXT_INPUT:      output → {id}-output
IMAGE_INPUT:     output → {id}-output
TEXT_GENERATOR:  input  → {id}-input,      output → {id}-output
IMAGE_EDITOR:    inputs → {id}-input-image, {id}-input-text
                 outputs → {id}-output-image, {id}-output-text
OUTPUT_DISPLAY:  input  → {id}-input
PROMPT_PRESET:   input  → {id}-input-multi-image  (combined)
                         or {id}-input-0, {id}-input-1 (individual)
                 output → {id}-output-0
```

### Muted Nodes

Any node can be muted (`data.isMuted = true`). Muted nodes pass the first input value through to all outputs without processing — useful for temporarily disabling a step.

---

## 4. Presets

BananaFlow ships with **28 prompt presets** — pre-configured `PROMPT_PRESET` nodes with specialized prompts. Defined in `presets.ts`.

| # | Key | Label | Inputs | Description |
|---|-----|-------|--------|-------------|
| 1 | `to-figure` | 图片变手办 | 1 image | Transform photo into a collectible character figure with box |
| 2 | `change-angle` | 切换人物视角 | 1 image | Change camera angle to high-angled selfie perspective |
| 3 | `arch-to-model` | 建筑图转模型 | 1 image | Convert architecture photo into a PVC scale model |
| 4 | `combine-objects` | 组合物体 | 2 images | Combine two objects into one scene |
| 5 | `high-res` | 高清修复 | 1 image | Enhance image to high resolution |
| 6 | `to-line-art` | 图转线稿 | 1 image | Convert to hand-drawn line art |
| 7 | `colorize-by-palette` | 按照色卡上色 | 2 images (image + palette) | Colorize using a reference color palette |
| 8 | `generate-char-sheet` | 生成一套角色设定 | 1 image | Generate character design sheet (proportions, 3-view, expressions, poses, costumes) |
| 9 | `virtual-real-combo` | 虚实结合/跨次元 | 1 image | Add illustrated characters into a real photo |
| 10 | `anime-to-real` | 动漫转真人 | 1 image | Convert anime illustration to realistic cosplay photo |
| 11 | `pose-reference` | 姿势参考 | 2 images (person + pose) | Apply a reference pose to a person |
| 12 | `to-action-figure` | 图片转人偶玩具 | 1 image | Transform into action figure in toy packaging |
| 13 | `to-funko-pop` | 图片转 Funko Pop | 1 image | Transform into Funko Pop figure with packaging |
| 14 | `to-lego` | 图片转乐高 | 1 image | Transform into LEGO minifigure with packaging |
| 15 | `to-knit-doll` | 图片转针织玩偶 | 1 image | Transform into handmade crocheted yarn doll |
| 16 | `to-barbie` | 图片转芭比娃娃 | 1 image | Transform into Barbie doll with packaging |
| 17 | `to-gundam` | 万物变高达 | 1 image | Transform into Gundam model kit with packaging |
| 18 | `generate-child` | 赛博生娃 | 2 images (parents) | Generate what a child of two people would look like |
| 19 | `product-render` | 产品设计图转渲染 | 1 image | Turn product illustration into realistic render |
| 20 | `pro-photo` | 秒变专业摄影大片 | 1 image | Transform into editorial/magazine cover photography |
| 21 | `lighting-reference` | 光影参考 | 2 images (subject + light ref) | Apply lighting from reference photo to subject |
| 22 | `generate-process` | 生成绘画过程 | 1 image | Generate 4-panel painting process (line art → flat color → shadow → final) |
| 23 | `to-realistic` | 任何风格变写实 | 1 image | Convert any art style to photorealistic |
| 24 | `to-keychain` | 图片变挂件 | 1 image | Turn photo into a cute keychain accessory |
| 25 | `add-effect` | 指定效果叠加 | 2 images (base + effect) | Overlay an effect from one image onto another |
| 26 | `product-packaging` | 产品包装贴合 | 2 images (sticker + box) | Apply image onto product packaging in studio setting |
| 27 | `virtual-makeup` | 虚拟试妆 | 2 images (face + makeup) | Apply makeup style from reference to person |
| 28 | `expression-reference` | 表情参考 | 2 images (face + expression) | Transfer expression from reference to person |

---

## 5. Workflow JSON Format

The executor receives the same JSON format that BananaFlow saves to disk. Here's a minimal 3-node example (text input → text generator → output):

```json
{
  "nodes": [
    {
      "id": "a1b2c3",
      "type": "TEXT_INPUT",
      "position": { "x": 100, "y": 200 },
      "data": {
        "label": "Text Input",
        "content": "Write a haiku about bananas",
        "inputs": [],
        "outputs": [{ "id": "a1b2c3-output", "label": "Text", "type": "text" }],
        "status": "IDLE",
        "isMuted": false
      }
    },
    {
      "id": "d4e5f6",
      "type": "TEXT_GENERATOR",
      "position": { "x": 500, "y": 200 },
      "data": {
        "label": "Text Generator",
        "content": null,
        "inputs": [{ "id": "d4e5f6-input", "label": "Prompt", "type": "text" }],
        "outputs": [{ "id": "d4e5f6-output", "label": "Text", "type": "text" }],
        "status": "IDLE",
        "isMuted": false
      }
    },
    {
      "id": "g7h8i9",
      "type": "OUTPUT_DISPLAY",
      "position": { "x": 900, "y": 200 },
      "data": {
        "label": "Output",
        "content": null,
        "inputs": [{ "id": "g7h8i9-input", "label": "Input", "type": "any" }],
        "outputs": [],
        "status": "IDLE",
        "isMuted": false
      }
    }
  ],
  "edges": [
    {
      "id": "e1",
      "sourceNodeId": "a1b2c3",
      "sourceHandleId": "a1b2c3-output",
      "targetNodeId": "d4e5f6",
      "targetHandleId": "d4e5f6-input"
    },
    {
      "id": "e2",
      "sourceNodeId": "d4e5f6",
      "sourceHandleId": "d4e5f6-output",
      "targetNodeId": "g7h8i9",
      "targetHandleId": "g7h8i9-input"
    }
  ],
  "groups": [],
  "history": []
}
```

The `groups` and `history` arrays are ignored by the executor — they're UI-only state.

---

## 6. Execution Engine (`executor.py`)

The executor is a Prefect flow (`bananaflow-execute`) that runs BananaFlow workflows server-side. It's a direct port of the `runWorkflow()` function from the frontend `App.tsx`.

**Source:** `flows/bananaflow/executor.py`

### Execution Steps

1. **Parse** — Deserialize the workflow JSON, extract `nodes` and `edges`
2. **Topological sort** — Kahn's algorithm determines execution order
3. **Sequential execution** — Process nodes one by one in topological order
4. **Input resolution** — For each node, resolve inputs by following edge connections
5. **Output propagation** — Store outputs keyed by handle ID for downstream nodes
6. **Artifact creation** — On success/failure, create Prefect markdown artifacts

### Kahn's Topological Sort

```python
def _topological_sort(nodes, edges) -> list[str]:
    # 1. Build adjacency list and in-degree count from edges
    # 2. Initialize queue with all zero-in-degree nodes (sources)
    # 3. BFS: pop from queue, append to order, decrement neighbors' in-degree
    # 4. If sorted count ≠ total nodes → cycle detected (raises ValueError)
```

This guarantees that every node's inputs are computed before it executes. Cycles are detected and raise an error.

### Input Resolution

```python
def _resolve_inputs(node_id, edges, node_outputs) -> dict:
    # For each edge targeting this node:
    #   inputs[targetHandleId] = node_outputs[sourceHandleId]
```

This mirrors how the frontend resolves connected values — each edge maps a source output handle to a target input handle.

### Output Propagation

After a node executes, its output is stored for each defined output handle:
- For `IMAGE_EDITOR` and `PROMPT_PRESET` returning `{image, text}` dicts, the image and text outputs are split across their respective handles
- For all other nodes, the same output value is assigned to all output handles

### Error Handling

- **Stops on first error** — if any node returns `ERROR` status, the flow halts immediately
- Error artifact is created in Prefect with workflow name, failed node, and error message
- The flow has a **10-minute timeout** (`timeout_seconds=600`)

---

## 7. Gemini Tasks (`gemini_tasks.py`)

Four Prefect tasks that wrap the Gemini API. Each is a direct Python port of the corresponding function in `geminiService.ts`.

**Source:** `flows/bananaflow/gemini_tasks.py`

| Task | Model | Description |
|------|-------|-------------|
| `generate_text` | `gemini-2.5-flash` | Text generation from a prompt |
| `generate_image` | `imagen-4.0-generate-001` | Image generation from a text prompt. Returns base64 data URL. |
| `edit_image` | `gemini-2.5-flash-preview` | Image editing — takes base64 image + prompt, returns `{image, text}`. Uses `response_modalities=["IMAGE", "TEXT"]`. |
| `execute_preset` | `gemini-2.5-flash-preview` | Multi-image preset execution — takes list of `{data, mime_type}` images + prompt, returns `{image, text}`. |

### Retry Logic

Both frontend and backend use the same retry strategy for rate-limit errors (HTTP 429 / `RESOURCE_EXHAUSTED`):

```
Attempts:    3 (MAX_RETRIES)
Base delay:  2 seconds (INITIAL_DELAY_S)
Backoff:     exponential — 2s × 2^attempt
Jitter:      + random(0, 1) seconds (Python) / random(0, 1000) ms (TypeScript)
Triggers:    "429", "rate", "resource_exhausted" in error message
```

Example delays: attempt 0 → ~2s, attempt 1 → ~4s, attempt 2 → ~8s (+ jitter).

Each Prefect task also has built-in `retries=1` with `retry_delay_seconds` (5s for text, 10s for image operations).

---

## 8. API Endpoints (`api.py`)

The FastAPI backend bridges the BananaFlow UI to Prefect Cloud.

**Source:** `flows/bananaflow/api.py`  
**Base URL:** `http://localhost:8081` (dev) or `https://bananaflow-api-*.run.app` (production)

### `GET /health`

Health check.

**Response:**
```json
{
  "status": "ok",
  "service": "bananaflow-api",
  "prefect_configured": true
}
```

### `POST /api/workflow/run`

Submit a workflow for execution in Prefect.

**Request body:**
```json
{
  "workflow_json": "{\"nodes\":[...],\"edges\":[...]}",
  "name": "My Workflow"
}
```

**Response** (`201`):
```json
{
  "run_id": "550e8400-e29b-41d4-a716-446655440000",
  "status": "pending",
  "prefect_flow_run_id": "abc12345-...",
  "created_at": "2025-01-15T10:30:00+00:00",
  "name": "My Workflow"
}
```

**Errors:**
- `400` — Invalid JSON or empty workflow
- `404` — BananaFlow deployment not found in Prefect Cloud
- `500` — Prefect API not configured
- `502` — Prefect API communication failure

**Flow:**
1. Validates the workflow JSON and node count
2. Queries Prefect Cloud for the `cloud-bananaflow` deployment
3. Creates a flow run with `workflow_json` and `workflow_name` as parameters
4. Tags the run with `["bananaflow", "ui-triggered"]`

### `GET /api/workflow/{run_id}`

Get status of a workflow run. Fetches live status from Prefect Cloud.

**Response:**
```json
{
  "run_id": "550e8400-...",
  "status": "running",
  "prefect_flow_run_id": "abc12345-...",
  "prefect_flow_run_url": "https://app.prefect.cloud/account/.../flow-runs/flow-run/abc12345-...",
  "created_at": "2025-01-15T10:30:00+00:00",
  "completed_at": null,
  "name": "My Workflow",
  "node_count": 5,
  "error": null,
  "result": null
}
```

**Status mapping** (Prefect → BananaFlow):
| Prefect state | BananaFlow status |
|--------------|-------------------|
| `SCHEDULED`, `PENDING` | `pending` |
| `RUNNING`, `CANCELLING` | `running` |
| `COMPLETED` | `completed` |
| `FAILED`, `CANCELLED` | `failed` |

### `GET /api/workflows`

List recent workflow runs.

**Query params:** `limit` (default: 20)

**Response:**
```json
{
  "runs": [ /* array of workflow run objects */ ],
  "total": 42
}
```

---

## 9. UI Components

The frontend is 10 React components + 2 service modules, located in `bananaflow-ui/`:

| Component | File | Description |
|-----------|------|-------------|
| **App** | `App.tsx` | Main orchestrator — canvas state, node/edge management, workflow execution, save/load, keyboard shortcuts. Contains both local and Prefect execution logic. |
| **Sidebar** | `components/Sidebar.tsx` | Left panel — node palette (drag to create), preset selector, execution mode toggle ("Run Local" / "Run in Prefect"). |
| **Node** | `components/Node.tsx` | Renders a single node on the canvas — input/output handles, status indicator, content display (text area, image preview), mute toggle. |
| **Edge** | `components/Edge.tsx` | SVG path connecting two node handles. Color-coded by data type (text, image, video, any). |
| **GroupComponent** | `components/GroupComponent.tsx` | Visual grouping — draws a labeled, colored rectangle around a set of nodes. |
| **HistorySidebar** | `components/HistorySidebar.tsx` | Right panel — chronological list of generated images with prompts. Click to reuse in a node. |
| **SettingsPanel** | `components/SettingsPanel.tsx` | Theme customization (colors, opacity, edge width), keyboard shortcut configuration. |
| **AppModeView** | `components/AppModeView.tsx` | Simplified "app mode" — hides the editor, shows only input fields and output results. For end-user consumption of a workflow. |
| **OutputDisplay** | `components/OutputDisplay.tsx` | Renders node output content — text (markdown), image (with download), or video (with controls). |
| **FileUploader** | `components/FileUploader.tsx` | Drag-and-drop / click-to-upload image component used by `IMAGE_INPUT` nodes. |
| **icons** | `components/icons.tsx` | SVG icon components (Play, Save, FolderOpen, Settings, Eye, etc.). |

**Services:**

| Module | File | Description |
|--------|------|-------------|
| **geminiService** | `services/geminiService.ts` | Direct Gemini API calls from browser — `generateText`, `generateImage`, `editImage`, `executePreset`, `generateVideo`. |
| **prefectService** | `services/prefectService.ts` | Backend API client — `submitWorkflow`, `getWorkflowStatus`, `listWorkflows`, `pollWorkflowStatus`. |

---

## 10. Deployment

### UI — GCP Cloud Run (nginx)

Static Vite build served by nginx on port 8080.

**Dockerfile:** `bananaflow-ui/Dockerfile`

```bash
# Build
cd bananaflow-ui
docker build \
  --build-arg GEMINI_API_KEY="your-key" \
  --build-arg VITE_BANANAFLOW_API_URL="https://bananaflow-api-XXXXX.us-central1.run.app" \
  -t bananaflow-ui .

# Deploy to Cloud Run
gcloud run deploy bananaflow-ui \
  --image bananaflow-ui \
  --port 8080 \
  --allow-unauthenticated \
  --region us-central1
```

### API — GCP Cloud Run (FastAPI)

Python FastAPI server on port 8081.

```bash
# Run locally
cd flows
PREFECT_API_URL="https://api.prefect.cloud/api/accounts/{acct}/workspaces/{ws}" \
PREFECT_API_KEY="pnu_..." \
python -m bananaflow.api

# Deploy to Cloud Run
gcloud run deploy bananaflow-api \
  --source . \
  --port 8081 \
  --set-env-vars "PREFECT_API_URL=...,PREFECT_API_KEY=..." \
  --allow-unauthenticated \
  --region us-central1
```

### Executor — Part of Cloud Runner

The executor runs as part of the existing Cloud Runner process (`flows/cloud_runner.py`). No separate deployment needed — it's registered as the `cloud-bananaflow` deployment in Prefect Cloud.

### Environment Variables

| Variable | Service | Description |
|----------|---------|-------------|
| `GEMINI_API_KEY` | UI (build-time), Executor | Google AI API key for Gemini/Imagen/Veo |
| `VITE_BANANAFLOW_API_URL` | UI (build-time) | FastAPI backend URL (default: `http://localhost:8081`) |
| `PREFECT_API_URL` | API | Prefect Cloud API URL (e.g., `https://api.prefect.cloud/api/accounts/{acct}/workspaces/{ws}`) |
| `PREFECT_API_KEY` | API | Prefect Cloud API key (starts with `pnu_`) |

---

## 11. Local Development

### UI

```bash
cd bananaflow-ui

# Install dependencies
npm install

# Set API key (create .env in bananaflow-ui/ or parent directory)
echo "GEMINI_API_KEY=your-gemini-api-key" > .env

# Optional: point to local API backend
echo "VITE_BANANAFLOW_API_URL=http://localhost:8081" >> .env

# Start dev server
npm run dev
# → http://localhost:5173
```

**"Run Local" mode** works immediately with just a `GEMINI_API_KEY` — no backend needed.

### API Backend

```bash
cd flows

# Install Python deps
pip install fastapi uvicorn httpx google-genai prefect

# Set env vars
export PREFECT_API_URL="https://api.prefect.cloud/api/accounts/{acct}/workspaces/{ws}"
export PREFECT_API_KEY="pnu_..."
export GEMINI_API_KEY="your-key"

# Run API server
python -m bananaflow.api
# → http://localhost:8081
# → Health check: http://localhost:8081/health
```

### Quick Workflow Test

1. Open `http://localhost:5173`
2. Drag a **Text Input** node onto the canvas
3. Type a prompt (e.g., "A banana wearing sunglasses")
4. Drag an **Image Generator/Editor** node
5. Connect Text Input output → Image Editor text input
6. Drag an **Output Display** node
7. Connect Image Editor image output → Output Display input
8. Click **▶ Run** (local mode)

For Prefect mode, ensure the API backend is running and the `cloud-bananaflow` deployment exists in Prefect Cloud.
