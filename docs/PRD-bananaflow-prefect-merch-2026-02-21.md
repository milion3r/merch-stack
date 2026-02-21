# PRD: BananaFlow × Prefect — Merch Image Generation Platform

## 1. Problem Statement

Potrzebujemy wizualnego edytora workflow do tworzenia grafik na Amazon Merch (t-shirt designs).
Mamy gotowy BananaFlow-ZHO (React node editor + Gemini API) i działający Prefect stack (Cloud Run + CockroachDB).
**Cel:** Połączyć oba — projektować workflow wizualnie, wykonywać przez Prefect z pełnym monitoringiem.

## 2. Architektura Docelowa

```
┌─────────────────────────────────────────────────┐
│  MerchFlow UI (React — fork BananaFlow)         │
│  ├─ Wizualny node editor (drag & drop)          │
│  ├─ 28 presetów ZHO + 8 nowych Merch presetów   │
│  ├─ Save/Load workflow JSON                      │
│  ├─ "▶ Run in Prefect" button                   │
│  └─ Real-time progress z Prefect API             │
└──────────────┬──────────────────────────────────┘
               │ POST /api/workflows/run
               ▼
┌─────────────────────────────────────────────────┐
│  MerchFlow API (FastAPI)                         │
│  ├─ POST /api/workflows/run    → trigger flow    │
│  ├─ GET  /api/workflows/{id}   → status/results  │
│  ├─ POST /api/workflows/save   → persist JSON     │
│  ├─ GET  /api/workflows/list   → saved workflows  │
│  ├─ GET  /api/workflows/{id}/images → outputs     │
│  └─ WebSocket /ws/progress     → live updates     │
└──────────────┬──────────────────────────────────┘
               │ Prefect Client API
               ▼
┌─────────────────────────────────────────────────┐
│  Prefect Flow: merch_workflow_flow               │
│  ├─ parse_workflow_task(json)  → DAG             │
│  ├─ gemini_text_task()         → text generation │
│  ├─ gemini_image_task()        → image gen/edit  │
│  ├─ gemini_video_task()        → video gen       │
│  ├─ merch_resize_task()        → 4500×5400 PNG   │
│  ├─ bg_remove_task()           → transparent bg  │
│  ├─ text_overlay_task()        → dodaj tekst     │
│  ├─ mockup_task()              → preview na shirt│
│  ├─ batch_variants_task()      → N wariantów     │
│  └─ export_task()              → final output    │
│  Execution: GCP Cloud Run (existing runner)      │
└──────────────┬──────────────────────────────────┘
               │ Results
               ▼
┌─────────────────────────────────────────────────┐
│  CockroachDB (existing cluster)                  │
│  ├─ merch_workflows       → saved workflow JSONs │
│  ├─ merch_workflow_runs   → execution history    │
│  ├─ merch_node_results    → per-node outputs     │
│  └─ merch_generated_images → final images        │
└─────────────────────────────────────────────────┘
```

## 3. Zakres — Co robimy, czego NIE robimy

### ✅ W zakresie (MVP)
- Fork BananaFlow UI z nowymi Merch node types
- FastAPI backend z Prefect Client integration
- Prefect flow parsujący BananaFlow JSON → DAG tasks
- 5 nowych Merch tasks (resize, bg_remove, text_overlay, mockup, export)
- 4 nowe DB tabele w CockroachDB
- Deployment: UI na Fly.io, API+Flow na GCP Cloud Run
- Integracja z istniejącym cloud_runner_docker.py

### ❌ Poza zakresem (v2+)
- Collaboration / multi-user
- Custom model fine-tuning
- Stable Diffusion / ControlNet nodes
- Mobile app
- Payment / billing
- ComfyUI backend integration

## 4. Źródłowy BananaFlow — Co dokładnie forkujemy

### 4.1 Obecny stack BananaFlow
| Komponent | Technologia |
|-----------|-------------|
| Framework | React 19.1.1 |
| Język | TypeScript 5.8.2 |
| Build | Vite 6.2.0 |
| AI SDK | @google/genai ^1.17.0 |
| Styling | Tailwind CSS (CDN) |

### 4.2 Istniejące Node Types (7)
```typescript
enum NodeType {
  TEXT_INPUT       // Wejście tekstowe (prompt)
  IMAGE_INPUT      // Upload obrazu
  TEXT_GENERATOR   // Gemini text gen (gemini-2.5-flash)
  IMAGE_EDITOR     // Gemini image gen/edit (gemini-2.5-flash-image-preview)
  VIDEO_GENERATOR  // Veo video gen (veo-2.0-generate-001)
  OUTPUT_DISPLAY   // Wyświetlenie wyniku
  PROMPT_PRESET    // Pre-konfigurowany workflow
}
```

### 4.3 Istniejące Presety (28)
```
to-figure, change-angle, arch-to-model, combine-objects,
high-res, to-line-art, colorize-by-palette, generate-char-sheet,
virtual-real-combo, anime-to-real, pose-reference, to-action-figure,
to-funko-pop, to-lego, to-knit-doll, to-barbie, to-gundam,
generate-child, product-render, pro-photo, lighting-reference,
generate-process, to-realistic, to-keychain, add-effect,
product-packaging, virtual-makeup, expression-reference
```

### 4.4 Execution Model (obecny)
1. **Topological sort** — Kahn's algorithm (BFS queue)
2. **Sequential execution** — node po node w dependency order
3. **nodeOutputs accumulator** — `Record<handleId, value>`
4. **Edge data flow** — sourceHandleId → targetHandleId
5. **Retry** — 3x z exponential backoff (2s × 2^i + jitter)
6. **Muted nodes** — pass-through first input → all outputs

### 4.5 Gemini API calls
| Funkcja | Model | Input | Output |
|---------|-------|-------|--------|
| `generateText()` | gemini-2.5-flash | prompt string | text string |
| `generateImage()` | imagen-4.0-generate-001 | prompt string | base64 data URL |
| `editImage()` | gemini-2.5-flash-image-preview | base64 + prompt | {image, text} |
| `executePreset()` | gemini-2.5-flash-image-preview | images[] + prompt | {image, text} |
| `generateVideo()` | veo-2.0-generate-001 | base64 + prompt | video blob URI |

### 4.6 Workflow JSON format (save/load)
```json
{
  "nodes": { "<uuid>": { "id": "...", "type": "IMAGE_EDITOR", "position": {x, y}, "data": {...} } },
  "edges": { "<uuid>": { "sourceNodeId": "...", "sourceHandleId": "...", "targetNodeId": "...", "targetHandleId": "..." } },
  "groups": [],
  "history": [],
  "viewTransform": { "scale": 1, "x": 0, "y": 0 },
  "theme": { "canvasBackground": "#000", "nodeBackground": "#171517", ... },
  "shortcuts": { "run": "Enter", "save": "s", "load": "o", ... }
}
```

## 5. Nowe Merch Node Types (8)

### 5.1 MERCH_TEMPLATE
- **Input:** prompt (text)
- **Output:** image (4500×5400 PNG, transparent)
- **Task:** Gemini generuje design, resize do Amazon Merch wymiarów
- **Config:** aspect ratio presets (Standard T-Shirt, Pop Socket, Phone Case)

### 5.2 MERCH_TEXT_OVERLAY
- **Input:** image, text, font_config
- **Output:** image
- **Task:** Nakłada tekst na design (PIL/Pillow)
- **Config:** font, size, color, position, rotation, outline

### 5.3 MERCH_BG_REMOVE
- **Input:** image
- **Output:** image (transparent PNG)
- **Task:** Gemini "remove background, make transparent" lub rembg library

### 5.4 MERCH_MOCKUP
- **Input:** image (design)
- **Output:** image (design na koszulce)
- **Task:** Composite design na mockup template (perspektywa, cień)
- **Config:** color koszulki (black, white, navy, red...)

### 5.5 MERCH_BATCH_VARIANTS
- **Input:** prompt (text), count (int)
- **Output:** images[] (N wariantów)
- **Task:** Prefect .map() — generuje N wariantów równolegle
- **Config:** variation_strength (0.1-1.0), count (1-50)

### 5.6 MERCH_NICHE_PROMPT
- **Input:** niche_keyword (text)
- **Output:** prompt (text)
- **Task:** Generuje optymalny prompt z nazwy niszy (LLM)
- **Config:** style (minimalist, vintage, funny, cute), target (t-shirt, hoodie)

### 5.7 MERCH_STYLE_TRANSFER
- **Input:** image (base), style_image (reference)
- **Output:** image
- **Task:** Gemini "apply the style of reference to base design"

### 5.8 MERCH_EXPORT
- **Input:** image(s)
- **Output:** file paths
- **Task:** Walidacja (4500×5400, PNG, <25MB), zapis do storage
- **Config:** format, quality, naming_pattern

## 6. Prefect Flow Design

### 6.1 Główny flow — merch_workflow_flow

```python
@flow(
    name="merch-workflow",
    description="Execute BananaFlow workflow via Prefect",
    retries=0,  # retries na poziomie tasków
    timeout_seconds=600,
    log_prints=True,
)
def merch_workflow_flow(
    workflow_json: dict,
    run_id: str,
    gemini_api_key: str,
):
    """
    1. Parse workflow JSON (nodes + edges)
    2. Topological sort → execution order
    3. Execute each node as Prefect task
    4. Store results per-node in CockroachDB
    5. Return final outputs
    """
```

### 6.2 Task mapping — node type → Prefect task

```python
TASK_MAP = {
    "TEXT_INPUT":        text_input_task,       # pass-through
    "IMAGE_INPUT":       image_input_task,      # load from storage
    "TEXT_GENERATOR":    gemini_text_task,       # gemini-2.5-flash
    "IMAGE_EDITOR":      gemini_image_task,      # gemini-2.5-flash-image-preview
    "VIDEO_GENERATOR":   gemini_video_task,      # veo-2.0-generate-001
    "OUTPUT_DISPLAY":    output_display_task,    # save to DB
    "PROMPT_PRESET":     preset_execution_task,  # executePreset equivalent
    # Nowe Merch taski:
    "MERCH_TEMPLATE":    merch_template_task,
    "MERCH_TEXT_OVERLAY": merch_text_overlay_task,
    "MERCH_BG_REMOVE":   merch_bg_remove_task,
    "MERCH_MOCKUP":      merch_mockup_task,
    "MERCH_BATCH_VARIANTS": merch_batch_task,
    "MERCH_NICHE_PROMPT": merch_niche_prompt_task,
    "MERCH_STYLE_TRANSFER": merch_style_transfer_task,
    "MERCH_EXPORT":      merch_export_task,
}
```

### 6.3 Topological sort (Python)

```python
def topological_sort(nodes: dict, edges: dict) -> list[str]:
    """Kahn's algorithm — identyczny jak w BananaFlow App.tsx"""
    in_degree = {nid: 0 for nid in nodes}
    adj = {nid: [] for nid in nodes}
    
    for edge in edges.values():
        src, tgt = edge["sourceNodeId"], edge["targetNodeId"]
        if src in adj and tgt in in_degree:
            adj[src].append(tgt)
            in_degree[tgt] += 1
    
    queue = [nid for nid, deg in in_degree.items() if deg == 0]
    order = []
    while queue:
        node_id = queue.pop(0)
        order.append(node_id)
        for neighbor in adj[node_id]:
            in_degree[neighbor] -= 1
            if in_degree[neighbor] == 0:
                queue.append(neighbor)
    
    return order
```

### 6.4 Input resolution (edges → task inputs)

```python
def resolve_inputs(node_id: str, edges: dict, node_outputs: dict) -> dict:
    """Zbiera inputy z upstream nodów przez edges"""
    inputs = {}
    for edge in edges.values():
        if edge["targetNodeId"] == node_id:
            source_handle = edge["sourceHandleId"]
            target_handle = edge["targetHandleId"]
            if source_handle in node_outputs:
                inputs[target_handle] = node_outputs[source_handle]
    return inputs
```

### 6.5 Przykładowe taski

```python
@task(retries=3, retry_delay_seconds=2, timeout_seconds=120,
      task_run_name="gemini-image-{node_id}")
def gemini_image_task(node_id: str, prompt: str, 
                      input_images: list[str] | None = None,
                      api_key: str = "") -> dict:
    """BananaFlow IMAGE_EDITOR → Prefect task"""
    from google import genai
    client = genai.Client(api_key=api_key)
    
    parts = []
    for img_b64 in (input_images or []):
        parts.append({"inline_data": {"data": img_b64, "mime_type": "image/png"}})
    parts.append({"text": prompt})
    
    response = client.models.generate_content(
        model="gemini-2.5-flash-image-preview",
        contents={"parts": parts},
        config={"response_modalities": ["IMAGE", "TEXT"]},
    )
    
    result = {"image": None, "text": None}
    for part in response.candidates[0].content.parts:
        if hasattr(part, "inline_data") and part.inline_data:
            result["image"] = part.inline_data.data  # base64
        elif hasattr(part, "text") and part.text:
            result["text"] = part.text
    
    return result

@task(retries=1, timeout_seconds=30,
      task_run_name="merch-resize-{node_id}")
def merch_template_task(node_id: str, prompt: str, 
                        api_key: str = "",
                        width: int = 4500, height: int = 5400) -> str:
    """Generate + resize to Amazon Merch dimensions"""
    # 1. Generate via Gemini
    result = gemini_image_task.fn(node_id, prompt, api_key=api_key)
    if not result["image"]:
        raise ValueError("Image generation failed")
    
    # 2. Resize to Merch dimensions
    from PIL import Image
    import io, base64
    img_bytes = base64.b64decode(result["image"])
    img = Image.open(io.BytesIO(img_bytes)).convert("RGBA")
    img = img.resize((width, height), Image.LANCZOS)
    
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()
```

## 7. Database Schema (CockroachDB)

### 7.1 merch_workflows

```sql
CREATE TABLE merch_workflows (
    id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::TEXT,
    name TEXT NOT NULL,
    description TEXT,
    workflow_json JSONB NOT NULL,        -- BananaFlow exported JSON
    category TEXT DEFAULT 'custom',      -- custom, template, shared
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now(),
    is_template BOOL DEFAULT FALSE
);
```

### 7.2 merch_workflow_runs

```sql
CREATE TABLE merch_workflow_runs (
    id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::TEXT,
    workflow_id TEXT REFERENCES merch_workflows(id),
    prefect_flow_run_id TEXT,            -- Prefect flow run UUID
    status TEXT DEFAULT 'pending',       -- pending, running, completed, failed
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    total_nodes INT,
    completed_nodes INT DEFAULT 0,
    error_message TEXT,
    created_at TIMESTAMPTZ DEFAULT now()
);
```

### 7.3 merch_node_results

```sql
CREATE TABLE merch_node_results (
    id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::TEXT,
    run_id TEXT REFERENCES merch_workflow_runs(id),
    node_id TEXT NOT NULL,               -- BananaFlow node UUID
    node_type TEXT NOT NULL,
    status TEXT DEFAULT 'pending',       -- pending, running, completed, failed
    input_data JSONB,
    output_data JSONB,                   -- {"image": "base64...", "text": "..."}
    execution_time_ms INT,
    error_message TEXT,
    created_at TIMESTAMPTZ DEFAULT now()
);
```

### 7.4 merch_generated_images

```sql
CREATE TABLE merch_generated_images (
    id TEXT PRIMARY KEY DEFAULT gen_random_uuid()::TEXT,
    run_id TEXT REFERENCES merch_workflow_runs(id),
    node_id TEXT NOT NULL,
    image_data BYTEA,                    -- lub URL do cloud storage
    width INT,
    height INT,
    format TEXT DEFAULT 'PNG',
    file_size_bytes INT,
    niche_keyword TEXT,
    prompt_used TEXT,
    is_final BOOL DEFAULT FALSE,         -- czy to final export
    created_at TIMESTAMPTZ DEFAULT now()
);
```

## 8. FastAPI Backend

### 8.1 Endpointy

```
POST   /api/workflows              → Create/save workflow
GET    /api/workflows              → List saved workflows
GET    /api/workflows/{id}         → Get workflow details
PUT    /api/workflows/{id}         → Update workflow
DELETE /api/workflows/{id}         → Delete workflow

POST   /api/workflows/{id}/run     → Trigger Prefect flow run
GET    /api/runs/{run_id}          → Get run status + progress
GET    /api/runs/{run_id}/nodes    → Get per-node results
GET    /api/runs/{run_id}/images   → Get generated images
WS     /ws/runs/{run_id}           → Live progress updates

GET    /api/presets                 → List available presets (ZHO + Merch)
GET    /api/templates              → List workflow templates
GET    /api/health                 → Health check
```

### 8.2 Trigger Prefect Flow

```python
from prefect.client import get_client

async def trigger_workflow_run(workflow_id: str, db) -> str:
    workflow = await db.get_workflow(workflow_id)
    
    # Create run record
    run_id = str(uuid4())
    await db.create_run(run_id, workflow_id)
    
    # Trigger Prefect flow
    async with get_client() as client:
        deployment = await client.read_deployment_by_name(
            "merch-workflow/merch-workflow-runner"
        )
        flow_run = await client.create_flow_run_from_deployment(
            deployment.id,
            parameters={
                "workflow_json": workflow.workflow_json,
                "run_id": run_id,
                "gemini_api_key": os.environ["GEMINI_API_KEY"],
            },
        )
    
    # Update run with Prefect ID
    await db.update_run(run_id, prefect_flow_run_id=str(flow_run.id))
    return run_id
```

## 9. Frontend Modifications (BananaFlow fork)

### 9.1 Nowe pliki

```
merchflow-ui/
├── src/
│   ├── App.tsx                    # Fork z BananaFlow (zmodyfikowany)
│   ├── types.ts                   # + 8 nowych NodeType enum values
│   ├── presets.ts                 # + 8 Merch presets
│   ├── merchPresets.ts            # Merch-specific presets (NEW)
│   ├── services/
│   │   ├── geminiService.ts       # Bez zmian (local execution fallback)
│   │   ├── apiService.ts          # NEW: FastAPI client
│   │   └── websocketService.ts    # NEW: WS progress listener
│   ├── components/
│   │   ├── ... (existing)
│   │   ├── MerchNode.tsx          # NEW: Merch node rendering
│   │   ├── RunProgress.tsx        # NEW: Prefect run status panel
│   │   ├── ImageGallery.tsx       # NEW: Generated images gallery
│   │   └── WorkflowManager.tsx    # NEW: Save/Load/Templates UI
│   └── hooks/
│       └── usePrefectRun.ts       # NEW: Hook for run management
```

### 9.2 Modyfikacje App.tsx

1. **Dual execution mode:**
   - "▶ Run Local" — obecne zachowanie (browser, Gemini direct)
   - "🚀 Run in Prefect" — nowy tryb (API → Prefect → Cloud)
2. **Run Progress panel** — real-time z WebSocket
3. **Sidebar** — nowa sekcja "🎽 Merch Nodes" z 8 nowymi typami
4. **Gallery** — dolny panel z historią wygenerowanych obrazów

### 9.3 Nowe Merch presety (workflow templates)

```typescript
// merchPresets.ts
export const MERCH_PRESETS = {
  'merch-simple': {
    label: '🎽 Simple T-Shirt Design',
    description: 'Niche keyword → prompt → image → resize → export',
    nodes: [/* TEXT_INPUT → MERCH_NICHE_PROMPT → MERCH_TEMPLATE → MERCH_EXPORT */],
    edges: [/* connections */],
  },
  'merch-with-text': {
    label: '✏️ Design + Text Overlay',
    description: 'Generate image → add text → resize → mockup → export',
    nodes: [/* ... */],
    edges: [/* ... */],
  },
  'merch-batch': {
    label: '📦 Batch Niche Designs',
    description: 'One niche → 10 design variants → mockups → export all',
    nodes: [/* ... */],
    edges: [/* ... */],
  },
  'merch-style-transfer': {
    label: '🎨 Style Transfer Design',
    description: 'Upload style reference → apply to niche → export',
    nodes: [/* ... */],
    edges: [/* ... */],
  },
};
```

## 10. Deployment Plan

### 10.1 MerchFlow UI → Fly.io (existing account)

```toml
# fly.toml
app = "merchflow-ui"
primary_region = "arn"

[build]
  dockerfile = "Dockerfile"

[http_service]
  internal_port = 3000
  force_https = true
  auto_stop_machines = true
  auto_start_machines = true

[[vm]]
  memory = "256mb"
  cpu_kind = "shared"
  cpus = 1
```

### 10.2 MerchFlow API → GCP Cloud Run (existing project)

```dockerfile
FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8080"]
```

### 10.3 Prefect Flow → Existing cloud_runner_docker.py

Dodajemy `merch_workflow_flow` do istniejącego `flow.serve()`:

```python
# cloud_runner_docker.py (modified)
merch_workflow_flow.serve(
    name="merch-workflow-runner",
    limit=1,
    pause_on_shutdown=False,
)
```

Albo osobny deployment z wyższym limitem pamięci (obrazy base64 = duże).

## 11. Integracja z Istniejącym Stackiem

### 11.1 Połączenie z niche research pipeline

```
keyword_dashboard (Fly.io)           merchflow_ui (Fly.io)
    │ "Dodaj GO nisze"                    │
    ▼                                      ▼
keyword_queue (CockroachDB)    ←→   merch_workflows
    │                                      │
    ▼                                      ▼
niche_search_flow (Prefect)        merch_workflow_flow (Prefect)
    │                                      │
    ▼                                      ▼
keyword_research_products      merch_generated_images
```

### 11.2 Auto-generation pipeline (v2)

```python
@flow(name="auto-merch-pipeline")
def auto_merch_pipeline():
    """Automatyczny pipeline: top nisze → designy → export"""
    # 1. Pobierz top GO nisze z DB
    niches = get_top_niches(limit=10, verdict="GO")
    
    # 2. Dla każdej niszy uruchom merch workflow
    for niche in niches:
        workflow = load_template("merch-batch")
        workflow["nodes"]["niche_input"]["data"]["value"] = niche.keyword
        
        merch_workflow_flow(
            workflow_json=workflow,
            run_id=str(uuid4()),
            gemini_api_key=os.environ["GEMINI_API_KEY"],
        )
```

## 12. Plan Implementacji — Fazy

### Faza 1: Prefect Backend (3-4 dni)
1. `merch_workflow_flow.py` — główny flow + topological sort + input resolution
2. `gemini_tasks.py` — text, image, edit, video taski (port z geminiService.ts)
3. `merch_tasks.py` — 5 Merch tasków (template, bg_remove, text_overlay, mockup, export)
4. DB migration — 4 nowe tabele w CockroachDB
5. Testy — unit test każdego taska, integration test full workflow

### Faza 2: FastAPI Backend (2-3 dni)
1. `main.py` — FastAPI app z endpointami
2. `db.py` — CockroachDB client (reuse existing patterns)
3. `prefect_client.py` — trigger flows, poll status
4. `websocket.py` — real-time progress
5. Dockerfile + deploy na GCP Cloud Run

### Faza 3: Frontend Fork (3-4 dni)
1. Fork BananaFlow → merchflow-ui
2. Dodaj 8 nowych NodeType do types.ts + createNode()
3. Dodaj Merch presety do presets.ts
4. Dodaj apiService.ts + websocketService.ts
5. Dodaj "Run in Prefect" button + RunProgress panel
6. Dodaj WorkflowManager (save/load z API)
7. Deploy na Fly.io

### Faza 4: Integration & Polish (2-3 dni)
1. End-to-end test: UI → API → Prefect → Gemini → DB → UI
2. Merch workflow templates (4 gotowe)
3. Niche integration (keyword dashboard → merchflow)
4. Error handling & retry UI
5. Documentation

## 13. Koszt Operacyjny (szacunek)

| Komponent | Koszt/miesiąc | Źródło |
|-----------|---------------|--------|
| Fly.io UI | $0 | Free tier (256mb, auto-stop) |
| GCP Cloud Run API | ~$5 | $300 credits remain |
| GCP Cloud Run Prefect | ~$15 | Existing runner |
| CockroachDB | $0 | Free tier (5GB) |
| Gemini API | ~$13-27/100 imgs | $0.134/img (2K) |
| **TOTAL** | **~$20 + Gemini usage** | |

## 14. Ryzyka i Mitigacje

| Ryzyko | Prawdopodobieństwo | Wpływ | Mitigacja |
|--------|-------------------|-------|-----------|
| Gemini rate limiting | Wysokie | Średni | Retry z backoff, queue, multiple API keys |
| Base64 images = duże payloady | Średnie | Średni | Cloud storage URLs zamiast inline base64 |
| CockroachDB 5GB limit | Niskie | Wysoki | Images w GCS bucket, tylko metadane w DB |
| Cloud Run cold starts | Średnie | Niski | min-instances=1 (już skonfigurowane) |
| Prefect Hobby plan limits | Niskie | Średni | flow.serve() omija ograniczenia |

## 15. Success Criteria

- [ ] Użytkownik może wizualnie zbudować workflow z Merch nodami
- [ ] Workflow wykonuje się w Prefect z pełnym logowaniem
- [ ] Wygenerowany obraz ma 4500×5400 PNG (Amazon Merch standard)
- [ ] Batch generation: 10+ wariantów z jednego workflow
- [ ] End-to-end czas: <60s na pojedynczy design (excluding Gemini latency)
- [ ] Pełna historia runów z podglądem per-node
