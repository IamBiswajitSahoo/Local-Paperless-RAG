# Paperless RAG

A local RAG (Retrieval-Augmented Generation) agent for [paperless-ngx](https://github.com/paperless-ngx/paperless-ngx) that lets you search, retrieve, and ask questions about your documents through a conversational chat interface.

Runs entirely on your own hardware - no cloud APIs, no data leaves your network.

## How It Works

```
Open WebUI  ──▶  Pipelines Server (FastAPI)  ──▶  LangGraph ReAct Agent
                        │                              │
                        ▼                              ▼
                   Postgres + pgvector            3 Tools:
                   (documents, sections,          ├─ search_database
                    pages, embeddings)            ├─ search_paperless
                                                  └─ preview_document
                                                       │
                                          ┌────────────┼────────────┐
                                          ▼            ▼            ▼
                                       Ollama    Paperless-ngx   PDF Extraction
                                      (LLM +      (source)      (PyMuPDF, OCR,
                                     embeddings)                  PaddleOCR)
```

The agent follows a simple ReAct loop:

1. **User asks a question** about a document (e.g., "What's my property tax amount for 2025?")
2. **Agent searches** the local database first, then paperless-ngx if needed
3. **Documents are extracted** (digital PDF text, OCR for scanned docs, vision LLM for images)
4. **Agent reads the content** and answers with specific values, citing page numbers
5. **Conversation history persists** across messages via PostgreSQL checkpointer

For general questions (greetings, knowledge questions), the agent responds directly without calling any tools.

## Features

- **Document search & Q&A** - Ask questions in natural language, get answers with citations
- **Automatic extraction** - Handles digital PDFs, scanned documents, and mixed-mode files
- **Smart classification** - Detects whether a PDF is digital, scanned, or mixed before processing
- **OCR pipeline** - PaddleOCR (PPStructureV3) with GPU auto-detection for scanned documents
- **Vision descriptions** - LLaVA generates descriptions for images and vector diagrams
- **Document preview** - On-demand page rendering as PNG when OCR text is illegible
- **Sectioning** - Large documents are split into sections with summaries for efficient retrieval
- **Conversation memory** - Follow-up questions work without re-searching
- **Streaming responses** - SSE streaming with thinking/reasoning token support
- **OpenAI-compatible API** - Works with any client that speaks the OpenAI chat completions format

## Document Storage Architecture

When a document is indexed, it is broken down and stored across three tiers in PostgreSQL. Each tier serves a different purpose during retrieval, allowing the agent to answer questions efficiently without loading entire documents into the LLM context.

```
┌─────────────────────────────────────────────────────────┐
│                     DOCUMENT                            │
│  Metadata: title, type, tags, correspondent, summary    │
│  Used for: keyword search (SQL ILIKE), result ranking   │
├─────────────────────────────────────────────────────────┤
│                     SECTIONS                            │
│  Label, page range, summary, summary_embedding (768d)   │
│  Used for: large doc retrieval (>5 pages), navigation   │
├──────────┬──────────┬──────────┬──────────┬─────────────┤
│  Page 1  │  Page 2  │  Page 3  │  Page 4  │   ...       │
│  text    │  text    │  text    │  text    │             │
│  images  │  images  │  images  │  images  │             │
│  embed.  │  embed.  │  embed.  │  embed.  │             │
└──────────┴──────────┴──────────┴──────────┴─────────────┘
```

### Tier 1: Document

The top-level record stores metadata pulled from paperless-ngx (title, document type, tags, correspondent) plus a generated summary. This tier powers the initial keyword search - `search_database` runs SQL ILIKE queries against the title (weighted 3x) and summary, requiring at least one title match to avoid false positives.

### Tier 2: Section

Documents with more than 2 pages are split into logical sections using a priority strategy:

1. **TOC detection** - Scans the first 3 pages for table-of-contents patterns (dotted leaders, aligned page numbers). If found, section boundaries come directly from the TOC.
2. **LLM boundary detection** - If no TOC exists, page previews are sent to the LLM to identify logical section breaks (e.g., "Introduction", "Terms & Conditions").
3. **Fixed groups** - Fallback: pages are grouped in chunks of 5 (configurable via `SECTION_GROUP_SIZE`).

Each section gets an LLM-generated summary enriched with image descriptions from its pages. The summary is embedded as a 768-dimensional vector (`nomic-embed-text`) for future semantic search.

**Why sections matter:** When the agent searches for a large document (>5 pages), it returns section summaries instead of full page content. This keeps the LLM context manageable while still giving enough information to answer or ask the user to narrow down.

### Tier 3: Page

Every page is stored individually with:
- **text_content** - Extracted text (from PyMuPDF for digital, PaddleOCR for scanned)
- **image_descriptions** - LLaVA-generated descriptions of images, figures, and rasterized vector diagrams
- **source** - How the text was obtained (`digital`, `ocr`, or `paperless_cache`)
- **content_embedding** - 768d vector embedding of the page text

For small documents (5 pages or fewer), the agent returns full page content directly - no need for the section layer. For larger documents, the agent can drill into specific pages after reviewing section summaries.

### Extraction Flow

```
PDF from Paperless-ngx
        │
        ▼
 classify_pdf() ──▶ digital / scanned / mixed
        │
        ▼
 is_content_legible()  ──yes──▶  Use paperless cached text
        │ no
        ▼
 Extract per page type:
   digital ──▶ PyMuPDF (text + images + diagram rasterization)
   scanned ──▶ pdf2image + PaddleOCR (PPStructureV3)
        │
        ▼
 LLaVA describes images ──▶ build_sections() ──▶ generate summary
        │
        ▼
 Store: Document → Sections → Pages (with embeddings)
```

The classifier examines image coverage per page to determine the extraction method. Mixed-mode PDFs (e.g., a scanned form with a digital cover page) are handled page-by-page, using the appropriate extractor for each. A post-extraction legibility check catches cases where even OCR produces garbage - the agent then falls back to rendering page previews as PNG images so the user can view the document visually.

## Prerequisites

These services must be running on your network (not included in docker-compose):

| Service | Purpose | Default Port |
|---------|---------|-------------|
| **Ollama** | LLM inference + embeddings | `11434` |
| **Paperless-ngx** | Document source | `8000` |
| **Open WebUI** | Chat interface | `3000` |

**Ollama models needed:**
- `gpt-oss:20b` (or any chat model) - main reasoning
- `llava:13b` - image descriptions
- `nomic-embed-text` - embeddings

## Quick Start

### 1. Configure environment

```bash
cp .env.example .env
```

Edit `.env` with your network details:
- Ollama and Paperless-ngx IP addresses
- Paperless API token (get from Paperless-ngx admin)
- `PIPELINES_URL` - externally reachable URL for document previews (use a domain if you need WAN access)

### 2. Deploy with Docker Compose

```bash
docker compose -f docker-compose.truenas.yml up -d
```

This starts:
- **Pipelines server** on port `9099` - the FastAPI backend
- **PostgreSQL + pgvector** on port `5432` - document store with vector embeddings

### 3. Connect Open WebUI

In Open WebUI:
1. Go to **Admin Settings** > **Connections**
2. Click **Add OpenAI API**
3. Set URL to `http://<your-ip>:9099` and API key to the value of `PIPELINES_API_KEY`
4. **Paperless RAG** will appear as a selectable model

### 4. Verify

```bash
# Health check
curl http://<your-ip>:9099/health

# Visit the landing page
open http://<your-ip>:9099/
```

## Local Development

```bash
# Start a local postgres
docker run -d --name rag-postgres \
  -e POSTGRES_USER=rag -e POSTGRES_PASSWORD=secret -e POSTGRES_DB=ragdb \
  -p 5432:5432 pgvector/pgvector:pg16

# Configure .env (POSTGRES_DSN must use localhost, not "postgres")
cp .env.example .env

# Install dependencies
uv sync

# Run migrations
uv run python scripts/run_migrations.py

# Check connectivity to Ollama, Paperless, Postgres
uv run python scripts/check_health.py

# Test the agent directly (uses in-memory checkpointer)
uv run python scripts/test_agent.py "Show me my electricity bill"

# Start the server
uv run uvicorn main:app --host 0.0.0.0 --port 9099 --app-dir pipelines
```

## Project Structure

```
pipelines/
├── agent/                # LangGraph ReAct agent
│   ├── graph.py          # 2-node graph: agent_node <-> tool_node -> END
│   ├── llm.py            # LLM factory with auto-detected context limits
│   ├── state.py          # AgentState (messages list)
│   ├── context.py        # Request-scoped context vars (preview base URL)
│   ├── nodes/
│   │   └── search_node.py
│   ├── tools/
│   │   └── paperless_tools.py
│   └── prompts/
│       └── decomposition.py
├── extraction/           # PDF extraction pipeline
│   ├── router.py         # Classify: digital / scanned / mixed
│   ├── digital.py        # PyMuPDF text + images + diagram rasterization
│   ├── scanned.py        # pdf2image + PaddleOCR
│   ├── ocr.py            # PaddleOCR singleton (PPStructureV3)
│   ├── vision.py         # LLaVA image descriptions
│   ├── embedding.py      # nomic-embed-text via Ollama
│   ├── sectioner.py      # TOC detection + section grouping
│   └── models.py         # ExtractedPage, SectionInfo
├── store/                # Postgres + pgvector
│   ├── db.py             # Async engine + migrations
│   ├── models.py         # ORM: Document, Section, Page
│   ├── document_store.py # CRUD + ILIKE search
│   └── migrations/
├── paperless/            # Paperless-ngx API client
│   ├── client.py
│   └── models.py
├── main.py               # FastAPI server
├── static/index.html     # Landing page
├── pipelines/
│   └── paperless_rag_pipeline.py  # Pipeline: checkpointer + SSE streaming
└── Dockerfile
```

## Environment Variables

| Variable | Description | Default |
|----------|-------------|---------|
| `OLLAMA_URL` | Ollama server URL | `http://localhost:11434` |
| `PAPERLESS_URL` | Paperless-ngx URL | - |
| `PAPERLESS_TOKEN` | Paperless API token | - |
| `POSTGRES_DSN` | PostgreSQL connection string | - |
| `PIPELINES_URL` | Externally reachable URL for preview images | `http://localhost:9099` |
| `PIPELINES_API_KEY` | API key (must match Open WebUI config) | - |
| `LLM_MODEL` | Ollama chat model | `gpt-oss:20b` |
| `VISION_MODEL` | Ollama vision model | `llava:13b` |
| `EMBED_MODEL` | Ollama embedding model | `nomic-embed-text` |
| `LLM_CONTEXT_FRACTION` | Fraction of model context to use | `0.4` |
| `OCR_DPI` | DPI for scanned page rendering | `200` |
| `PREVIEW_DPI` | DPI for preview image rendering | `150` |
| `VISION_LLM_ENABLED` | Enable LLaVA image descriptions | `true` |
| `TZ` | Timezone for date/time in system prompt | `Asia/Kolkata` |

## Tech Stack

- **Python 3.12** with async throughout
- **LangGraph** - ReAct agent orchestration
- **FastAPI** - OpenAI-compatible API server
- **Ollama** - Local LLM inference
- **PostgreSQL + pgvector** - Document storage + vector embeddings
- **PyMuPDF** - PDF text extraction + page rendering
- **PaddleOCR** - OCR for scanned documents
- **SQLAlchemy** (async) - Database ORM
- **uv** - Package management

## License

Private project.
