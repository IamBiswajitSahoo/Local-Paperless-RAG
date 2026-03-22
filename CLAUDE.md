# CLAUDE.md — Project Context for Claude Code

## Project Overview

Local RAG agent for **paperless-ngx** with 3-tier hierarchical retrieval (document → section → page). Orchestrated via **LangGraph**, stored in **Postgres + pgvector**, inference via **Ollama** on TrueNAS. Exposed to **Open WebUI** as a selectable model via OpenAI-compatible Pipelines API. See `PAPERLESS_RAG_PRD.md` for full architecture.

## Current Status

**Phase 1 (Infrastructure & Extraction):** Complete
**Phase 2 (LangGraph Agent):** Complete
**Phase 3 (Open WebUI Integration):** Complete — Pipeline class, FastAPI server, conversational RAG with query classification, follow-up support, streaming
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
│   ├── graph.py     # Graph assembly: classify → search/chat/follow-up → tier1 → tier2 → tier3
│   ├── llm.py       # Shared LLM factory with auto-detected context length + safe fraction
│   ├── state.py     # RetrievalState TypedDict (query, chat_history, query_type, etc.)
│   ├── schemas.py   # Tier1Output, Tier2Output Pydantic models
│   ├── nodes/
│   │   ├── classify_query.py    # Routes to document_query/follow_up/general_chat
│   │   ├── general_chat.py      # Direct LLM response for non-RAG queries
│   │   ├── search_node.py       # ReAct search loop with bound tools
│   │   ├── tier1_routing.py     # Structured output document routing
│   │   ├── tier2_navigation.py  # Structured output section navigation
│   │   └── tier3_extraction.py  # Page content assembly + map-reduce answer synthesis
│   ├── tools/
│   │   └── paperless_tools.py   # @tool: search_local_index, search_paperless, download_and_extract_document, ask_user
│   └── prompts/
│       ├── classify.py      # Query classification prompt
│       ├── decomposition.py # Search agent system prompt
│       ├── tier1.py         # Document routing prompts
│       ├── tier2.py         # Section navigation prompts
│       └── tier3.py         # Answer synthesis + map-reduce prompts
├── extraction/      # PDF extraction pipeline
│   ├── models.py    # ExtractedPage + SectionInfo (Pydantic models)
│   ├── router.py    # Image-coverage classification (digital/scanned/mixed), skips fast path for >5 pages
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
├── main.py          # FastAPI server: /v1/chat/completions, /v1/models, auth
├── pipelines/paperless_rag_pipeline.py  # Pipeline class: checkpointer, SSE streaming, interrupt-as-conversation
└── Dockerfile
```

## Key Architecture Decisions

### Graph Flow (agent/graph.py)
```
classify_query ─┬─ "general_chat"    → general_chat → END
                ├─ "follow_up"       → tier2_navigation → tier3_extraction → END
                └─ "document_query"  → search_agent ←→ tools (ReAct)
                                          │
                                          ├── ask_user (interrupt for clarification)
                                          │
                                          └── parse_search_results → select_document (interrupt) → tier1_routing
                                                                                                       │
                                                                                             ┌─────────┴──────────┐
                                                                                        tier2_navigation    paperless_fallback
                                                                                             │                    │
                                                                                        tier3_extraction    tier1 (retry)
                                                                                             │
                                                                                            END
```

### Query Classification (entry point)
- `classify_query` node classifies each message as `document_query`, `follow_up`, or `general_chat`
- `follow_up` reuses previously selected docs from checkpointed state (skips search + tier1)
- `general_chat` responds directly via LLM without RAG pipeline

### LLM Context Management (agent/llm.py)
- Auto-detects model max context from Ollama `/api/show` (model-agnostic, per-model cache)
- Applies `LLM_CONTEXT_FRACTION=0.4` (40% of max) as effective working limit
- All `get_llm()` calls use effective context by default
- Tier 3 map-reduce kicks in when content exceeds 70% of effective context

### Tier 3 Map-Reduce (tier3_extraction.py)
- Estimates tokens at ~3.5 chars/token
- **Single pass:** if content fits within budget (normal for small docs)
- **Map-reduce:** if content exceeds budget — map per page ("extract relevant info") → reduce (synthesize answer)
- Includes chat_history (last 3 exchanges) for follow-up context

### Large Document Handling
- Documents >5 pages skip paperless cache fast path — always download actual PDF
- Vector diagrams detected via drawing count heuristic → rasterized to PNG for vision LLM
- Section summaries include image descriptions from pages_data
- Page limits: 20 per section, 40 total (env-configurable)

### Human-in-the-Loop (interrupt)
- **Document selection:** `select_document` uses `interrupt()` when multiple un-indexed candidates found
- **Clarification:** `ask_user` tool triggers `_ask_user_handler` which uses `interrupt()`
- In Open WebUI: interrupts become conversational round-trips (assistant asks, user replies, graph resumes)
- Requires checkpointer: `MemorySaver()` for testing, `PostgresSaver` for production

### Search Priority
1. `search_local_index` — SQL ILIKE on title/summary in local Postgres
2. `search_paperless` — only if local has no matches
3. `ask_user` — only after 2+ failed search attempts with zero results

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

See `run_instructions.md` for full deployment guide. Quick start:

```bash
cp .env.example .env   # Fill in TrueNAS IPs + paperless token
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
- **ReAct loop infinite recursion** — `MAX_SEARCH_ITERATIONS = 8` hard limit in search_node.py
- **is_scanned flag wrong for digital PDFs** — now tracks actual `overall_type` from classification
- **Paperless cache fast path produces garbage for large docs** — skipped for docs >5 pages
- **Vector diagrams invisible** — pages with >50 drawings + <100 chars text get rasterized to PNG
- **LLM calls ask_user after successful index** — blocked by `_has_successful_index()` check in router
- **Structured LLM output crash** — tier1/tier2 wrapped in try/except, fail gracefully
- **Context overflow in Tier 3** — map-reduce strategy compresses before synthesis

## Code Conventions

- All async — `async/await` throughout, `AsyncSession` for DB, `httpx.AsyncClient` for HTTP
- Pydantic v2 syntax (`model_config`, no `class Config`)
- LangGraph state updates return partial dicts — never mutate state in place
- `with_structured_output(method="json_schema")` for Tier1/Tier2 LLM calls
- Shared LLM factory in `agent/llm.py` — never construct ChatOllama directly in nodes
- Unified `ExtractedPage` and `SectionInfo` Pydantic models in `extraction/models.py`
- SSE streaming format: `data: {"choices":[{"delta":{"content":"token"}}]}\n\n`

## Git

- Remote uses SSH alias: `git@github-personal:IamBiswajitSahoo/Local-Paperless-RAG.git`
- Do NOT add Co-Authored-By lines in commits
