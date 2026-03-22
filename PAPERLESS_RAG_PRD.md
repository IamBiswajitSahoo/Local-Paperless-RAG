# Paperless-ngx Local RAG Agent — PRD & Architecture

## Overview

A fully local, self-hosted RAG (Retrieval-Augmented Generation) agent that integrates with a
**paperless-ngx** document server to answer natural language queries over personal documents
(invoices, warranties, repair manuals, insurance, etc). The system uses a **3-tier hierarchical
reasoning retrieval strategy** instead of flat vector similarity search, orchestrated via
**LangGraph**, stored in **Postgres + pgvector**, and surfaced through **Open WebUI Pipelines**.

All inference runs locally via **Ollama** with `gpt-oss:20b`. No external API calls are made.

---

## Goals

- Answer natural language queries over documents stored in paperless-ngx
- Handle scanned PDFs, digital PDFs, and mixed documents (text + images/diagrams)
- Support long documents (30–40+ pages) without context window overflow
- Reason at 3 levels of granularity before reading full page content
- Cache extracted document data in Postgres so repeated queries are fast
- Integrate natively with Open WebUI as a selectable pipeline model
- Run entirely in Docker on TrueNAS SCALE

---

## Non-Goals

- No cloud LLM calls (OpenAI, Anthropic, etc.)
- No re-implementing paperless-ngx document ingestion (keep paperless as source of truth)
- No user authentication layer (handled by Open WebUI and paperless-ngx)
- No multi-user isolation (single-user home NAS context)

---

## System Architecture

### Service Topology

```
┌─────────────────────────────────────────────────────────────────────┐
│  TrueNAS SCALE                                                      │
│                                                                     │
│  ── Already Running ──────────────────────────────────────────────  │
│  ┌─────────────┐      ┌──────────────────┐    ┌─────────────────┐   │
│  │ Open WebUI  │      │     Ollama       │    │  Paperless-ngx  │   │
│  │  (existing) │      │   (existing)     │    │   (existing)    │   │
│  │   :3000     │      │    :11434        │    │    :8000        │   │
│  └──────┬──────┘      └────────┬─────────┘    └────────┬────────┘   │
│         │                      │ ▲                      │           │
│         │       ── New ──────  │ │  ──────────────────  │           │
│         ▼                      ▼ │                      ▼           │
│  ┌──────────────────────────────────────────────────────────────┐   │
│  │  Pipelines Server  (NEW — this repo)                         │   │
│  │  FastAPI + LangGraph + OCR                    :9099          │   │
│  └──────────────────────────┬───────────────────────────────────┘   │
│                             │                                       │
│                             ▼                                       │
│                  ┌─────────────────────┐                            │
│                  │  Postgres+pgvector  │  (NEW — this repo)         │
│                  │       :5432         │                            │
│                  └─────────────────────┘                            │
└─────────────────────────────────────────────────────────────────────┘
```

### Services

| Service | Status | Image | Purpose |
|---|---|---|---|
| `open-webui` | **Already running** | — | Chat UI — add Pipelines URL in admin settings |
| `ollama` | **Already running** | — | LLM inference — ensure `gpt-oss:20b`, `llava:13b`, `nomic-embed-text` are pulled |
| `paperless-ngx` | **Already running** | — | Document storage, OCR, search API |
| `pipelines` | **New** | Custom build | LangGraph orchestration, OCR extraction |
| `postgres` | **New** | `pgvector/pgvector:pg16` | 3-tier document index + embeddings |

### One-time Setup in Open WebUI

After deploying the two new services, connect Pipelines to your existing Open WebUI:
1. Open WebUI → **Admin Panel → Settings → Connections**
2. Add OpenAI-compatible connection:
   - URL: `http://<truenas-ip>:9099`
   - API Key: `<your-api-key>` (set via `PIPELINES_API_KEY` env var)
3. The **"Paperless RAG Agent"** model will appear in the model selector automatically

---

## Repository Structure

```
paperless-rag/
├── pyproject.toml                      # uv project — all dependencies
├── uv.lock
├── docker-compose.yml
├── .env.example
├── pipelines/
│   ├── Dockerfile                      # Uses uv sync for dependency install
│   ├── main.py                        # Uvicorn entrypoint (Open WebUI Pipelines)
│   ├── pipelines/
│   │   └── paperless_rag_pipeline.py  # Open WebUI Pipeline class
│   ├── agent/
│   │   ├── __init__.py
│   │   ├── graph.py                   # LangGraph graph assembly
│   │   ├── state.py                   # RetrievalState TypedDict
│   │   ├── nodes/
│   │   │   ├── __init__.py
│   │   │   ├── search_node.py         # Paperless search tool + agent node
│   │   │   ├── tier1_routing.py       # Document-level LLM reasoning node
│   │   │   ├── tier2_navigation.py    # Section-level LLM reasoning node
│   │   │   └── tier3_extraction.py    # Page-level extraction + answer node
│   │   ├── tools/
│   │   │   ├── __init__.py
│   │   │   ├── paperless_tools.py     # @tool decorated: search, download
│   │   │   └── extraction_tools.py    # @tool decorated: extract_document
│   │   └── prompts/
│   │       ├── decomposition.py
│   │       ├── tier1.py
│   │       ├── tier2.py
│   │       └── tier3.py
│   ├── extraction/
│   │   ├── __init__.py
│   │   ├── router.py                  # Scanned vs digital detection (image-coverage analysis)
│   │   ├── digital.py                 # PyMuPDF text + image extraction
│   │   ├── ocr.py                     # PaddleOCR PPStructureV3 service (GPU auto-detect, singleton)
│   │   ├── scanned.py                 # pdf2image + PaddleOCR pipeline (markdown output)
│   │   ├── vision.py                  # LLaVA vision LLM image descriptions
│   │   └── sectioner.py               # Page grouping / TOC-based sectioning
│   ├── store/
│   │   ├── __init__.py
│   │   ├── db.py                      # SQLAlchemy async engine + session
│   │   ├── models.py                  # ORM models: Document, Section, Page
│   │   ├── migrations/
│   │   │   └── 001_initial.sql        # pgvector schema
│   │   └── document_store.py          # CRUD + upsert methods
│   └── paperless/
│       ├── __init__.py
│       ├── models.py                  # Pydantic models for paperless-ngx API responses
│       └── client.py                  # Async httpx paperless-ngx API client (from LocalRAG)
└── scripts/
    ├── warm_index.py                  # Optional: pre-index all existing docs
    └── check_health.py                # Verify all services reachable
```

---

## LangGraph Agent Flow

### State

```python
class RetrievalState(TypedDict):
    # Input
    query: str

    # Search phase (tool-calling ReAct loop)
    messages: list[BaseMessage]           # for search_agent ReAct loop
    paperless_hits: list[dict]            # raw paperless API results

    # Tier 1
    selected_doc_ids: list[str]           # doc IDs chosen by LLM reasoning
    tier1_reasoning: str

    # Tier 2
    selected_section_ids: list[str]       # section UUIDs chosen by LLM reasoning
    tier2_reasoning: str

    # Tier 3
    final_answer: str

    # Observability
    reasoning_trace: Annotated[list[dict], operator.add]
```

### Graph Topology

```
[entry] ──► search_agent ◄──────────────────┐
                │                            │
           tools_condition              (ReAct loop:
                │                       LLM calls
         ┌──────┴────────┐          search_paperless
         ▼               ▼           or download_doc
      "tools"      "tier1_routing"       tools)
         │               │
    [ToolNode]      tier2_navigation
         │               │
         └──────────►tier3_extraction
                         │
                        END
```

### Node Responsibilities

#### `search_agent` node
- Binds `search_paperless` and `download_and_extract_document` as LLM tools
- Uses `gpt-oss:20b` with `.bind_tools()`
- Runs a ReAct loop: LLM decides when it has enough search results
- Populates `state.paperless_hits`

#### `tier1_routing` node
- Loads all `DocumentNode` summaries from Postgres (`documents` table — lightweight, no page content)
- Cross-references with `paperless_hits` to get candidate set
- Calls `gpt-oss:20b` with `.with_structured_output(Tier1Output, method="json_schema")`
- Outputs: `selected_doc_ids`, `tier1_reasoning`
- **Lazy ingestion**: if a hit doc is not in Postgres yet, triggers extraction pipeline before routing

#### `tier2_navigation` node
- For each selected doc, loads `SectionNode` summaries from Postgres (`sections` table)
- If sections don't exist yet, runs `sectioner.py` to build them from page content
- Calls `gpt-oss:20b` with `.with_structured_output(Tier2Output)`
- Outputs: `selected_section_ids`, `tier2_reasoning`
- LLM explicitly reasons which sections to skip — key efficiency gain for 30-40 page docs

#### `tier3_extraction` node
- Loads full `PageNode` content (text + image descriptions) from Postgres for selected sections only
- Builds page context string: `text + [Figure N: <vision description>]` interleaved
- Calls `gpt-oss:20b` for final answer generation with citations `(p.N)`
- Outputs: `final_answer`

---

## Extraction Pipeline

### Detection Strategy (`router.py`)

```
For each document:
  1. Check paperless `content` field length
     └── If avg chars/page > 200 → use paperless content directly (FAST PATH)

  2. Download original PDF
     └── Open with PyMuPDF
         └── Classify each page via image-coverage analysis:
             ├── Image coverage > 85% of page area → SCANNED
             ├── Has extractable text → DIGITAL
             ├── Has images but no text → SCANNED
             └── No images, no text → DIGITAL (blank page)
         └── Aggregate page classifications:
             ├── > 60% scanned pages → SCANNED
             ├── < 40% scanned pages → DIGITAL
             └── else → MIXED (handle page by page)
```

Image-coverage analysis (adapted from LocalRAG `PDFUtilities`) is more robust than
simple character counting — it correctly handles pages with embedded images overlaying
text layers, which are common in scanned-then-OCR'd PDFs.

### Digital PDF (`digital.py`)
- **Library**: PyMuPDF (`fitz`)
- Extract text blocks with layout order preserved (`page.get_text("blocks")`)
- Extract embedded images via `page.get_images()` + `doc.extract_image(xref)`
- Pass extracted images to Vision LLM if they contain diagrams/labels

### Scanned PDF (`scanned.py`) + OCR Service (`ocr.py`)
- **Library**: `pdf2image` (poppler) + `PaddleOCR` via `PPStructureV3`
- **OCR service** (`ocr.py`): singleton `PaddleOCRService` adapted from LocalRAG — GPU/CPU
  auto-detection via `paddle.device`, instantiated once at startup (~2GB model load)
- Uses `PPStructureV3` for structured extraction: tables → HTML → markdown, layout-aware
  parsing, with plain OCR text as fallback
- Render at 200 DPI (balance speed vs quality for 30-40 page docs)
- OCR is synchronous — wrapped in `asyncio.run_in_executor()` for async compatibility
- Detect diagram pages by grayscale std deviation heuristic (`arr.std() > 60`)
- Diagram pages → send full rasterized page to Vision LLM

### Vision LLM (`vision.py`)
- **Model**: `llava:13b` via Ollama (or `qwen2-vl` for better accuracy)
- Input: base64 PNG of page or extracted image
- Prompt focuses on: labels, part numbers, measurements, warning symbols, text in image
- Output is appended inline as `[Figure N: <description>]` to the page text

### Sectioning (`sectioner.py`)

Priority order for building `SectionNode` list:

1. **TOC detection** — check first 3 pages of digital PDFs for table of contents entries
2. **Boundary detection** — ask LLM to identify logical section starts from first 200 chars of each page
3. **Fixed groups** — fallback: group every 5 pages, generate 1-2 sentence summary per group via LLM

---

## Postgres Schema

```sql
CREATE EXTENSION IF NOT EXISTS vector;

-- Tier 1: Document summaries (loaded entirely for routing, must stay lightweight)
CREATE TABLE documents (
    doc_id               TEXT PRIMARY KEY,
    title                TEXT NOT NULL,
    doc_type             TEXT,
    tags                 TEXT[],
    correspondent        TEXT,
    summary              TEXT NOT NULL,       -- ~150 token LLM summary
    page_count           INT,
    is_scanned           BOOLEAN,
    paperless_updated_at TIMESTAMPTZ,
    indexed_at           TIMESTAMPTZ DEFAULT NOW()
);

-- Tier 2: Section summaries (loaded per-doc during navigation)
CREATE TABLE sections (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    doc_id           TEXT REFERENCES documents(doc_id) ON DELETE CASCADE,
    label            TEXT NOT NULL,
    page_start       INT NOT NULL,
    page_end         INT NOT NULL,
    summary          TEXT NOT NULL,           -- ~80 token summary
    summary_embedding VECTOR(768)             -- nomic-embed-text, optional fallback
);

-- Tier 3: Full page content (loaded only for selected sections)
CREATE TABLE pages (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    doc_id              TEXT REFERENCES documents(doc_id) ON DELETE CASCADE,
    section_id          UUID REFERENCES sections(id) ON DELETE CASCADE,
    page_num            INT NOT NULL,
    text_content        TEXT,
    image_descriptions  TEXT[],
    source              TEXT,                 -- "digital" | "ocr" | "vision_llm" | "paperless_cache"
    content_embedding   VECTOR(768),          -- for optional fallback similarity
    UNIQUE (doc_id, page_num)
);

CREATE INDEX idx_documents_tags      ON documents USING GIN(tags);
CREATE INDEX idx_documents_type      ON documents(doc_type);
CREATE INDEX idx_sections_doc        ON sections(doc_id);
CREATE INDEX idx_pages_section       ON pages(section_id);
CREATE INDEX idx_pages_doc_num       ON pages(doc_id, page_num);
CREATE INDEX idx_pages_embedding     ON pages USING hnsw (content_embedding vector_cosine_ops);
CREATE INDEX idx_sections_embedding  ON sections USING hnsw (summary_embedding vector_cosine_ops);
```

### Ingestion Strategy: Lazy + Background

**Lazy (query-time):** If a document returned by paperless search is not in Postgres, the
`tier1_routing` node triggers extraction before proceeding. User waits once per new document.

**Background (optional warm-up):** `scripts/warm_index.py` polls paperless `/api/documents/`
for new or updated documents and queues them for extraction, so frequently accessed docs are
pre-indexed.

**Upsert on conflict:** All inserts use `ON CONFLICT DO UPDATE` so re-indexing is idempotent.

---

## Structured Output Schemas (Pydantic)

```python
# tier1
class SelectedDoc(BaseModel):
    doc_id: str
    confidence: Literal["high", "medium", "low"]
    reason: str

class Tier1Output(BaseModel):
    reasoning: str
    selected_docs: list[SelectedDoc]

# tier2
class SelectedSection(BaseModel):
    label: str
    priority: int          # 1 = most likely to contain answer
    reason: str

class Tier2Output(BaseModel):
    reasoning: str
    selected_sections: list[SelectedSection]
    skipped_sections: list[str]
    skip_reason: str
```

All LLM calls that require structured output use:
```python
llm.with_structured_output(OutputModel, method="json_schema")
```
This uses Ollama's grammar-constrained generation — not prompt-only JSON — ensuring reliable
parsing from `gpt-oss:20b`.

---

## Open WebUI Pipelines Integration

### How it works

Open WebUI's **Pipelines** feature connects to a separate FastAPI server via an OpenAI-compatible
API. The pipeline server is set as the `OPENAI_API_BASE_URL` in Open WebUI. Each `Pipeline`
class in `pipelines/` is auto-discovered and shown as a selectable model in the UI.

### Pipeline class (`paperless_rag_pipeline.py`)

```python
class Pipeline:
    class Valves(BaseModel):           # configurable via Open WebUI admin UI
        OLLAMA_URL: str
        POSTGRES_DSN: str
        PAPERLESS_URL: str
        PAPERLESS_TOKEN: str

    async def on_startup(self): ...    # build LangGraph graph, init DB pool

    async def pipe(
        self,
        user_message: str,
        model_id: str,
        messages: list[dict],
        body: dict
    ) -> Iterator[str]:                # streams tokens back to Open WebUI
```

### Streaming

`graph.astream_events({"query": user_message}, version="v2")` streams:
- Reasoning trace updates as each tier completes (shown as italic status lines)
- Final answer tokens streamed as they generate

---

## Environment Variables

```env
# ── Existing services on TrueNAS (use actual LAN IP or hostname) ──
# Replace 192.168.x.x with your TrueNAS IP or local hostname

OLLAMA_URL=http://192.168.x.x:11434
PAPERLESS_URL=http://192.168.x.x:8000
PAPERLESS_TOKEN=your_paperless_api_token_here

# ── New services (internal docker compose network) ────────────────
POSTGRES_DSN=postgresql+asyncpg://rag:secret@postgres:5432/ragdb

# ── Model config ──────────────────────────────────────────────────
LLM_MODEL=gpt-oss:20b
VISION_MODEL=llava:13b
EMBED_MODEL=nomic-embed-text

# ── Pipelines auth (must match Open WebUI connection API key) ─────
PIPELINES_API_KEY=<your-api-key>

# ── Extraction tuning ─────────────────────────────────────────────
OCR_DPI=200                   # lower = faster, higher = better quality
SECTION_GROUP_SIZE=5           # pages per group (fallback sectioning)
VISION_LLM_ENABLED=true        # set false to skip image descriptions
MIN_CHARS_PER_PAGE=200         # avg chars/page threshold for fast path
SCANNED_THRESHOLD=0.6          # fraction of empty pages → classified as scanned
```

### Getting your Paperless API token

In paperless-ngx: **Settings → API Auth Tokens → Create Token**
Or via CLI: `python manage.py drf_create_token <username>`

---

## docker-compose.yml

Only two new services are deployed. Open WebUI, Ollama, and Paperless-ngx are already
running on TrueNAS and are referenced via their LAN addresses in `.env`.

```yaml
# docker-compose.yml
# Deploys ONLY the new services: pipelines + postgres
# Open WebUI, Ollama, and Paperless-ngx are already running on TrueNAS

services:
  pipelines:
    build: ./pipelines
    ports:
      - "9099:9099"
    env_file: .env
    environment:
      - PIPELINES_API_KEY=<your-api-key>
    depends_on:
      postgres:
        condition: service_healthy
    restart: unless-stopped
    volumes:
      - ./pipelines:/app            # mount for live reload during development

  postgres:
    image: pgvector/pgvector:pg16
    environment:
      POSTGRES_USER: rag
      POSTGRES_PASSWORD: secret
      POSTGRES_DB: ragdb
    volumes:
      - postgres_data:/var/lib/postgresql/data
    ports:
      - "5432:5432"                 # expose for direct inspection if needed
    healthcheck:
      test: ["CMD-SHELL", "pg_isready -U rag -d ragdb"]
      interval: 10s
      timeout: 5s
      retries: 5
    restart: unless-stopped

volumes:
  postgres_data:
```

---

## Key Dependencies (`pyproject.toml`)

Managed via **uv** — install with `uv sync`.

```toml
dependencies = [
    # LangGraph + LangChain
    "langgraph>=1.1.3",
    "langchain>=0.3",
    "langchain-ollama>=0.2",
    "langchain-core>=0.3",

    # PDF extraction
    "pymupdf>=1.27",
    "pdf2image>=1.17",
    "paddleocr>=2.7",
    "paddlepaddle>=2.6",

    # OCR output formatting
    "markdownify>=1.2",

    # DB
    "sqlalchemy[asyncio]>=2.0",
    "asyncpg>=0.29",
    "pgvector>=0.3",

    # HTTP
    "httpx>=0.27",

    # Utilities
    "pydantic>=2.0",
    "numpy>=1.26",
    "pillow>=10.0",
    "python-dotenv",
    "uvicorn[standard]",
]
```

---

## Implementation Phases

### Phase 1 — Infrastructure & Extraction
- [x] `docker-compose.yml` — pipelines + postgres only (no open-webui, ollama, paperless)
- [x] `.env.example` — with LAN IP placeholders for existing services
- [x] `pyproject.toml` + `uv.lock` — uv-managed dependencies
- [x] `pipelines/Dockerfile` — uses `uv sync` for dependency install
- [x] Postgres schema + migrations (`001_initial.sql`)
- [x] `store/db.py` — SQLAlchemy async engine + migration runner
- [x] `store/models.py` — ORM models (Document, Section, Page)
- [x] `store/document_store.py` — upsert + fetch methods
- [x] `paperless/client.py` — adapted from LocalRAG shared client (search, download, metadata)
- [x] `paperless/models.py` — Pydantic models for paperless-ngx API responses
- [x] `extraction/router.py` — image-coverage classification (from LocalRAG PDFUtilities)
- [x] `extraction/digital.py` — PyMuPDF text + image extract
- [x] `extraction/ocr.py` — PaddleOCR PPStructureV3 service (GPU auto-detect, singleton)
- [x] `extraction/scanned.py` — pdf2image + PaddleOCR pipeline (markdown output)
- [x] `extraction/vision.py` — LLaVA image descriptions via existing Ollama
- [x] `extraction/sectioner.py` — TOC / boundary / fixed-group sectioning
- [x] `scripts/check_health.py` — verify reachability of Ollama, Paperless, Postgres + model checks

### Phase 2 — LangGraph Agent
- [x] `agent/state.py` — `RetrievalState` TypedDict with `Annotated` reducers
- [x] `agent/schemas.py` — Pydantic schemas: `Tier1Output`, `Tier2Output` for structured LLM output
- [x] `agent/prompts/` — system + user prompts for search, tier1, tier2, tier3
- [x] `agent/tools/paperless_tools.py` — `@tool` search + download with full extraction pipeline
- [x] `agent/nodes/search_node.py` — ReAct search loop with `bind_tools()`
- [x] `agent/nodes/tier1_routing.py` — structured output document routing with lazy ingestion
- [x] `agent/nodes/tier2_navigation.py` — structured output section navigation with on-demand sectioning
- [x] `agent/nodes/tier3_extraction.py` — page content assembly + final answer synthesis
- [x] `agent/graph.py` — full LangGraph graph: search → tools (ReAct) → extract_hits → tier1 → tier2 → tier3 → END

### Phase 3 — Open WebUI Integration
- [x] `agent/prompts/classify.py` — query classification prompt (document_query/follow_up/general_chat)
- [x] `agent/nodes/classify_query.py` — LLM-based query classification node
- [x] `agent/nodes/general_chat.py` — direct LLM response for non-RAG queries
- [x] `agent/state.py` — add chat_history and query_type fields to RetrievalState
- [x] `agent/graph.py` — add classify entry point, follow-up shortcut, general chat path
- [x] `agent/nodes/tier3_extraction.py` — inject chat_history for follow-up context
- [x] `pipelines/paperless_rag_pipeline.py` — Pipeline class with interrupt-as-conversation, SSE streaming, all reasoning tokens streamed
- [x] `main.py` — FastAPI server with /v1/chat/completions, /v1/models, API key auth
- [x] PostgresSaver checkpointer for conversation persistence across requests
- [x] Streaming all LLM reasoning (search, routing, extraction) + tool calls to Open WebUI
- [x] `pyproject.toml` — add fastapi, langgraph-checkpoint-postgres
- [ ] `Dockerfile` for pipelines service (already exists, needs testing)
- [ ] End-to-end testing with Open WebUI

### Phase 4 — Polish
- [ ] `scripts/warm_index.py` — background pre-indexing
- [x] `scripts/check_health.py` — service connectivity check
- [ ] Paperless webhook listener for real-time new doc ingestion
- [ ] Retry logic for Ollama calls (cold start latency)

---

## Decision Log

| Decision | Rationale |
|---|---|
| LangGraph over custom orchestration | Native streaming, graph visualization, Postgres checkpointer support |
| Postgres + pgvector over ChromaDB | Single DB for both relational hierarchy and vector fallback, easier ops on TrueNAS |
| Tier reasoning over flat vector search | Avoids irrelevant chunk retrieval in long docs; reasoning trace aids debugging |
| `json_schema` structured output | Grammar-constrained sampling in Ollama — more reliable than prompt-only JSON at 20B |
| PaddleOCR over Tesseract | Better accuracy on noisy/rotated scans; superior table and layout detection |
| PPStructureV3 over basic PaddleOCR | Structured extraction (tables, layout parsing, markdown output) vs plain text lines |
| Open WebUI Pipelines over custom UI | Zero frontend work; Pipelines is already the right integration point |
| Lazy ingestion over full pre-index | No upfront crawl needed; index grows organically with usage |
| Paperless as Tier 0 search | Leverages existing OCR + full-text index; no need to replicate search |
| `uv` over pip/requirements.txt | Faster dependency resolution, lockfile for reproducibility, single `pyproject.toml` |
| Image-coverage classification over char-count | More robust scanned/digital detection — handles OCR'd PDFs with text layers correctly |
| Reuse LocalRAG paperless client | Battle-tested client with pagination, error handling, typed models — avoids duplication |

---

## Notes for Claude Code

- **Package management**: use `uv` — run `uv add <pkg>` to add dependencies, `uv sync` to install
- All async — use `async/await` throughout, `AsyncSession` for DB, `httpx.AsyncClient` for HTTP
- Use `pydantic v2` model syntax throughout (`model_config`, `model_fields`, no `class Config`)
- LangGraph state updates must return partial dicts — never mutate state in place
- `with_structured_output(method="json_schema")` requires Ollama >= 0.3 and a model that supports it
- **PaddleOCR** uses `PPStructureV3` via singleton in `extraction/ocr.py` — call `init_ocr()` once
  at startup, then `get_ocr()` elsewhere. GPU/CPU auto-detected via `paddle.device`
- PaddleOCR install is heavy — keep in a separate Docker layer to avoid slow rebuilds
- `pdf2image` requires `poppler-utils` system package in the Dockerfile
- **Paperless client** is adapted from LocalRAG (`shared/clients/paperless_client.py`) — typed
  models live in `paperless/models.py`, client in `paperless/client.py`
- **Open WebUI, Ollama, and Paperless-ngx are NOT in docker-compose** — they are pre-existing services accessed via LAN IP from env vars (`OLLAMA_URL`, `PAPERLESS_URL`)
- **Pipelines container calls Ollama at the TrueNAS host IP**, not `localhost` — containers cannot use `localhost` to reach host services
- Postgres is internal to compose — `pipelines` reaches it via service name `postgres:5432`
- TrueNAS SCALE uses Docker Compose via the Apps section — no Kubernetes/Helm needed
- The `scripts/check_health.py` script should be the first thing run to validate all external service URLs are reachable before starting the agent