# CLAUDE.md — Project Context for Claude Code

## Project Overview

Local RAG agent for **paperless-ngx** with document search, extraction, and Q&A. Orchestrated via **LangGraph** (simple ReAct loop), stored in **Postgres + pgvector**, inference via **Ollama** on TrueNAS. Exposed to **Open WebUI** as a selectable model via OpenAI-compatible Pipelines API.

## Current Status

**Phase 1 (Infrastructure & Extraction):** Complete
**Phase 2 (LangGraph Agent):** Complete — simplified ReAct architecture with 3 tools
**Phase 3 (Open WebUI Integration):** Complete — Pipeline class, FastAPI server, conversational RAG, streaming
**Phase 4 (Polish):** Not started

## Package Management

- Uses **uv** — run `uv add <pkg>`, `uv sync` to install
- All deps in `pyproject.toml`, lockfile in `uv.lock`
- Python 3.12, venv at `.venv/`
- **Do NOT create a `requirements.txt`** — the Dockerfile uses `uv sync --frozen`

## Project Structure

All application code lives under `pipelines/` (this becomes `/app` in Docker):

```
pipelines/
├── agent/           # LangGraph agent
│   ├── graph.py     # 2-node ReAct loop: agent_node ←→ tool_node → END
│   ├── llm.py       # Shared LLM factory with auto-detected context length + safe fraction
│   ├── state.py     # AgentState TypedDict (just messages)
│   ├── context.py   # Request-scoped context vars (preview base URL)
│   ├── nodes/
│   │   └── search_node.py       # Agent node: invokes LLM with 3 tools bound
│   ├── tools/
│   │   └── paperless_tools.py   # @tool: search_database, search_paperless, preview_document
│   └── prompts/
│       └── decomposition.py     # Unified system prompt (search + answer)
├── extraction/      # PDF extraction pipeline
│   ├── models.py    # ExtractedPage + SectionInfo (Pydantic models)
│   ├── router.py    # Image-coverage classification (digital/scanned/mixed) + LLM legibility check
│   ├── digital.py   # PyMuPDF text + images + vector diagram rasterization
│   ├── scanned.py   # pdf2image + PaddleOCR
│   ├── ocr.py       # PaddleOCRService singleton (PPStructureV3, GPU auto-detect)
│   ├── vision.py    # LLaVA image descriptions via Ollama
│   ├── embedding.py # nomic-embed-text embeddings via Ollama
│   └── sectioner.py # TOC → LLM boundaries → fixed groups, image-enriched summaries
├── store/           # Postgres + pgvector
│   ├── db.py        # SQLAlchemy async engine, session factory, migration runner
│   ├── models.py    # ORM: Document, Section, Page (with Vector(768) embeddings)
│   ├── document_store.py  # CRUD + SQL ILIKE search + batched page commits
│   └── migrations/001_initial.sql
├── paperless/       # Paperless-ngx API client
│   ├── client.py    # PaperlessClient with search, download, metadata
│   └── models.py    # Pydantic models for API responses
├── static/
│   └── index.html   # Landing page served at /
├── main.py          # FastAPI server: /v1/chat/completions, /v1/models, /preview/{doc_id}/{page_num}, /, auth
├── pipelines/
│   └── paperless_rag_pipeline.py  # Pipeline class: checkpointer, SSE streaming
└── Dockerfile
```

## Key Architecture Decisions

### Graph Flow (agent/graph.py)
```
agent_node ←→ tool_node (ReAct loop)
     ↓
    END (when LLM responds without tool calls)
```

### Simple ReAct Agent
- 2 nodes total: `agent_node` + `tool_node`
- **General chat**: LLM responds directly without calling any tools → END
- **Document query**: LLM calls `search_database` → reads content → answers directly → END
- **New document**: LLM calls `search_paperless` → downloads & extracts → answers → END
- **Disambiguation**: LLM asks the user conversationally (no interrupts)
- **Follow-ups**: Prior tool results persist via checkpointer; LLM sees them in context
- `MAX_ITERATIONS = 8` hard limit on tool calls

### 3 Tools
1. `search_database(query)` — SQL ILIKE search on local Postgres; returns metadata + page content for small docs (≤5 pages), section summaries for large docs
2. `search_paperless(query, download_id?)` — search mode (returns metadata list) or download mode (extracts, indexes, returns content)
3. `preview_document(doc_id, pages?)` — generates markdown image links for on-demand page rendering

### Document Extraction Flow
1. Always classify PDF first via `classify_pdf()` (digital/scanned/mixed)
2. Check paperless cached content legibility via LLM (`is_content_legible()`)
3. If legible → use cached content
4. If not legible → run appropriate extraction pipeline (digital/scanned/mixed)
5. Post-extraction legibility check → if still illegible, include preview image links

### Document Preview
- `/preview/{doc_id}/{page_num}` endpoint renders pages as PNG on demand via PyMuPDF
- Used when OCR produces illegible text — agent includes `![Page N](url)` markdown in response
- Open WebUI renders these inline; images re-fetch on demand (not stored)
- Requires `PIPELINES_URL` env var pointing to externally reachable server URL

### LLM Context Management (agent/llm.py)
- Auto-detects model max context from Ollama `/api/show` (model-agnostic, per-model cache)
- Applies `LLM_CONTEXT_FRACTION=0.4` (40% of max) as effective working limit
- Tool results capped at `MAX_TOOL_RESULT_CHARS=30000` to prevent context overflow

### Large Document Handling
- Documents >5 pages: search_database returns section summaries instead of full page content
- Vector diagrams detected via drawing count heuristic → rasterized to PNG for vision LLM
- Section summaries include image descriptions from pages_data

### Document Store
- Uses `pg_insert(Model.__table__)` for Core inserts with `on_conflict_do_update`
- `search_documents()` uses SQL ILIKE with weighted scoring (title 3x, summary 1x)
- Page upserts batched (single commit after loop)
- Section upserts via raw SQL DELETE + ORM add (avoids cascade issues)
- Tag/correspondent/type lookups cached with 5-min TTL

## Running Locally for Testing

```bash
# 0. Cleanup postgres (Optional)
docker rm -f rag-postgres && docker run -d --name rag-postgres \
    -e POSTGRES_USER=rag -e POSTGRES_PASSWORD=secret -e POSTGRES_DB=ragdb \
    -p 5432:5432 pgvector/pgvector:pg16

# 1. Start postgres
docker run -d --name rag-postgres \
  -e POSTGRES_USER=rag -e POSTGRES_PASSWORD=secret -e POSTGRES_DB=ragdb \
  -p 5432:5432 pgvector/pgvector:pg16

# 2. Configure .env (copy from .env.example, fill in TrueNAS IPs + paperless token)
# POSTGRES_DSN must use localhost (not "postgres") for local testing

# 3. Run migrations
uv run python scripts/run_migrations.py

# 4. Check services
uv run python scripts/check_health.py

# 5. Test the agent (uses MemorySaver, no PostgresSaver needed)
uv run python scripts/test_agent.py "your question here"

# 6. Start the FastAPI server locally
uv run uvicorn main:app --host 0.0.0.0 --port 9099 --app-dir pipelines
```

## Running with Docker Compose (Production)

See `.claude/run_instructions.md` for full deployment guide. Quick start:

```bash
cp .env.example .env   # Fill in TrueNAS IPs + paperless token + PIPELINES_URL
docker compose up -d --build
# Verify: curl http://<truenas-ip>:9099/health
# Connect Open WebUI: Admin → Settings → Connections → Add OpenAI API → URL: http://<ip>:9099, Key: <your-api-key>
```

## External Services (NOT in docker-compose)

All on TrueNAS at LAN IP (from `.env`):
- **Ollama** (`:11434`) — models: `gpt-oss:20b`, `llava:13b`, `nomic-embed-text`
- **Paperless-ngx** (`:8000`) — document source, token auth
- **Open WebUI** (`:3000`) — chat UI, connects to pipelines server as OpenAI-compatible endpoint

## Bugs Fixed (keep these patterns)

- **asyncpg can't execute multiple SQL statements** — migration runner splits on `;` after stripping comments
- **asyncpg needs datetime objects, not strings** — `_parse_datetime()` helper in paperless_tools.py
- **Sectioner parses phone numbers as page numbers** — TOC and boundary detection both validate `0 <= page_num < total_pages`; docs with ≤2 pages skip sectioning entirely
- **pg_insert with ORM class silently fails** — always use `Model.__table__` for Core inserts with `on_conflict_do_update`
- **ReAct loop infinite recursion** — `MAX_ITERATIONS = 8` hard limit in search_node.py
- **is_scanned flag wrong for digital PDFs** — always classify PDF first, then check legibility
- **Paperless cache with garbage OCR used as-is** — LLM legibility check (`is_content_legible`) before accepting cache
- **Vector diagrams invisible** — pages with >50 drawings + <100 chars text get rasterized to PNG

## Code Conventions

- All async — `async/await` throughout, `AsyncSession` for DB, `httpx.AsyncClient` for HTTP
- Pydantic v2 syntax (`model_config`, no `class Config`)
- LangGraph state updates return partial dicts — never mutate state in place
- Shared LLM factory in `agent/llm.py` — never construct ChatOllama directly in nodes
- Unified `ExtractedPage` and `SectionInfo` Pydantic models in `extraction/models.py`
- SSE streaming format: `data: {"choices":[{"delta":{"content":"token"}}]}\n\n`

## LiteParse docs

Local cache at `docs/liteparse/liteparse.md`. Lookup rule:

1. Grep `docs/liteparse/liteparse.md` for the topic first
2. If absent, `WebFetch` from <https://docs.cloud.llamaindex.ai/category/liteparse>, extract the relevant section + one level of adjacent context, append under the matching `##` heading
3. Cite the source anchor in the appended block

Never overwrite existing sections — only append new content.

## Git

- Remote uses SSH alias: `git@github-personal:IamBiswajitSahoo/Local-Paperless-RAG.git`
- Do NOT add Co-Authored-By lines in commits
