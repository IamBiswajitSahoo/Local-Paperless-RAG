# CLAUDE.md — Project Context for Claude Code

## Project Overview

Local RAG agent for **paperless-ngx** with document search, extraction, and Q&A. Documents are stored in an **Obsidian-style 3-layer vault** (`raw/` immutable PDFs, `wiki/` LLM-generated markdown with wikilinks, `schema.md` governing workflows). Orchestrated via **LangGraph** (ReAct loop), thin presence index in **Postgres**, inference via **Ollama** on TrueNAS. Exposed to **Open WebUI** as a selectable model via OpenAI-compatible Pipelines API.

## Current Status — v2 Rewrite

See `.claude/v2_plan.md` for the full restructure plan. Previous version archived at `archive/v1/CLAUDE.md`.

**Completed:** Phases 1-4, 7, 8 — archive, LiteParse docs cache, vault structure, extraction flow plan, vault workflows, DB schema (thin `wiki_index` table)
**Remaining:** Phase 5 (tool refactor), Phase 6 (core function signatures)

## Package Management

- Uses **uv** with workspace members — run `uv add <pkg>`, `uv sync` to install
- All deps in `pyproject.toml`, lockfile in `uv.lock`
- Python 3.12, root venv at `.venv/`
- Service venvs: `services/<name>/.venv/` (use `uv sync --active` or `--package <name>`)
- **Do NOT create a `requirements.txt`** — Dockerfiles use `uv sync --frozen`

## Project Structure

```
pipelines/                    # Main application (becomes /app in Docker)
├── agent/                    # LangGraph agent
│   ├── graph.py              # 2-node ReAct loop: agent_node ←→ tool_node → END
│   ├── llm.py                # Shared LLM factory with auto-detected context length
│   ├── state.py              # AgentState TypedDict (just messages)
│   ├── context.py            # Request-scoped context vars (preview base URL)
│   ├── nodes/
│   │   └── search_node.py    # Agent node: invokes LLM with tools bound
│   ├── tools/
│   │   └── paperless_tools.py  # ⚠ BROKEN — imports archived modules, needs Phase 5 rewrite
│   └── prompts/
│       └── decomposition.py  # Unified system prompt (search + answer)
├── store/                    # Postgres (thin index only, no document content)
│   ├── db.py                 # SQLAlchemy async engine, session factory, migration runner
│   ├── models.py             # ORM: WikiIndex (single table, no embeddings)
│   ├── document_store.py     # upsert_index, search_index, get_by_paperless_id
│   └── migrations/001_initial.sql
├── paperless/                # Paperless-ngx API client
│   ├── client.py             # PaperlessClient with search, download, metadata
│   └── models.py             # Pydantic models for API responses
├── static/
│   └── index.html            # Landing page served at /
├── main.py                   # FastAPI server: /v1/chat/completions, /v1/models, /, auth
├── pipelines/
│   └── paperless_rag_pipeline.py  # Pipeline class: checkpointer, SSE streaming
└── Dockerfile

services/                     # Standalone microservices (separate venvs + Dockerfiles)
├── paddleocr/                # Custom PaddleOCR service (PPStructureV3, returns markdown)
│   ├── main.py               # FastAPI: POST /ocr → {text, texts}
│   ├── Dockerfile            # GPU-enabled (CUDA 12.6) with layer caching
│   ├── Makefile              # make run
│   └── test.sh               # curl test loop over images/
└── liteparse-paddleocr/      # LiteParse-compatible PaddleOCR service (returns bbox)
    ├── server.py             # FastAPI: POST /ocr → {results: [{text, bbox, confidence}]}
    ├── Dockerfile            # GPU-enabled (CUDA 12.6) with layer caching
    ├── Makefile              # make run, make test
    └── test.sh               # curl test loop over images/

vault/                        # Obsidian-style document store (VAULT_ROOT in .env)
├── schema.md                 # System prompt for the agent — conventions + workflow dispatch
├── workflows/                # Progressive disclosure: agent reads on demand
│   ├── ingest.md             # 9-step ingest workflow
│   ├── query.md              # 4-step query workflow
│   └── lint.md               # 5-step contradiction detection
├── raw/                      # Immutable source PDFs + extracted images
│   └── images/               # {doc-slug}/page-{N}/img-{M}.png
└── wiki/                     # LLM-maintained knowledge layer
    ├── index.md              # Hierarchical document catalog with [[wikilinks]]
    ├── log.md                # Append-only operation log
    ├── documents/            # One .md per ingested document (with frontmatter)
    └── entities/             # One .md per person/org/vendor (with backlinks)

archive/v1/                   # Pre-v2 code and CLAUDE.md for reference
docs/
├── liteparse/liteparse.md    # Lazy-loaded LiteParse documentation cache
└── paddleocr-service.md      # PaddleOCR HTTP service contract
```

## Key Architecture Decisions

### Vault (replaces Postgres content storage)
- `raw/` is immutable — PDFs and extracted images never modified after write
- `wiki/` is LLM-maintained — markdown files with YAML frontmatter and `[[wikilinks]]`
- `schema.md` is the agent's runbook — dispatches to per-workflow instruction files
- Progressive disclosure keeps system prompt small for smaller LLMs (gemma4:26b, gpt-oss:20b)

### Database (thin presence index)
- Single `wiki_index` table — no document content, no embeddings, no sections/pages
- `search_index()` uses ILIKE with weighted scoring: title 3x, correspondent 2x, tags 1x
- Tags searched via `array_to_string` + ILIKE
- `upsert_index` uses `pg_insert(WikiIndex.__table__)` with `on_conflict_do_update`

### Two PaddleOCR Services
- `services/paddleocr/` — custom service using PPStructureV3, returns structured markdown + raw texts. Used directly by the pipeline for table-heavy documents.
- `services/liteparse-paddleocr/` — LiteParse-compatible service, returns `{text, bbox, confidence}` per region. Used by LiteParse's `--ocr-server-url` flag.
- Both auto-detect GPU via `paddle.device.is_compiled_with_cuda()`, CPU on Mac, GPU on TrueNAS (RTX 3060)
- Dockerfiles override CPU paddlepaddle with `paddlepaddle-gpu` for CUDA 12.6

### Graph Flow (agent/graph.py)
```
agent_node ←→ tool_node (ReAct loop)
     ↓
    END (when LLM responds without tool calls)
```

### Extraction Flow (planned, not yet implemented)
1. `download_paperless(id)` → save PDF to `raw/{id}-{slug}.pdf`
2. `classify_pdf(bytes)` → digital/scanned/mixed
3. Digital → LiteParse direct; Scanned → LiteParse + PaddleOCR backend
4. Write markdown to `wiki/documents/{YYYY}-{slug}.md`
5. Upsert entities, update index.md, append log.md

## Running Locally for Testing

```bash
# 1. Start postgres
docker run -d --name rag-postgres \
  -e POSTGRES_USER=rag -e POSTGRES_PASSWORD=secret -e POSTGRES_DB=ragdb \
  -p 5432:5432 pgvector/pgvector:pg16

# 2. Configure .env (copy from .env.example, fill in TrueNAS IPs + paperless token)
# POSTGRES_DSN must use localhost (not "postgres") for local testing

# 3. Run migrations
uv run python scripts/run_migrations.py

# 4. Start the FastAPI server locally
uv run uvicorn main:app --host 0.0.0.0 --port 9099 --app-dir pipelines

# 5. Start PaddleOCR services (in separate terminals)
cd services/paddleocr && make run        # port 8100
cd services/liteparse-paddleocr && make run  # port 8829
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
- **Ollama** (`:30068`) — models: `gpt-oss:20b`, `gemma4:26b`, `nomic-embed-text`
- **Paperless-ngx** (`:30070`) — document source, token auth
- **Open WebUI** (`:3000`) — chat UI, connects to pipelines server as OpenAI-compatible endpoint
- **PaddleOCR** (`:8100`) — custom PPStructureV3 service
- **LiteParse PaddleOCR** (`:8829`) — LiteParse-compatible OCR service

## Bugs Fixed (keep these patterns)

- **asyncpg can't execute multiple SQL statements** — migration runner splits on `;` after stripping comments
- **pg_insert with ORM class silently fails** — always use `Model.__table__` for Core inserts with `on_conflict_do_update`
- **ReAct loop infinite recursion** — `MAX_ITERATIONS = 8` hard limit in search_node.py
- **uv workspace name collision** — service project names must differ from their dependencies (e.g., `paddleocr-service` not `paddleocr`)
- **uv targets wrong venv** — use `--active` flag when running from a service directory with its own venv
- **datetime.utcnow deprecated** — use `datetime.now(UTC)` from `datetime` module

## Code Conventions

- All async — `async/await` throughout, `AsyncSession` for DB, `httpx.AsyncClient` for HTTP
- Pydantic v2 syntax (`model_config`, no `class Config`)
- LangGraph state updates return partial dicts — never mutate state in place
- Shared LLM factory in `agent/llm.py` — never construct ChatOllama directly in nodes
- SSE streaming format: `data: {"choices":[{"delta":{"content":"token"}}]}\n\n`
- Vault files use YAML frontmatter + markdown body + `[[wikilink]]` syntax

## LiteParse docs

Local cache at `docs/liteparse/liteparse.md`. Lookup rule:

1. Grep `docs/liteparse/liteparse.md` for the topic first
2. If absent, `WebFetch` from <https://developers.llamaindex.ai/llamaparse/>, extract the relevant section + one level of adjacent context, append under the matching `##` heading
3. Cite the source anchor in the appended block

Never overwrite existing sections — only append new content.

## Git

- Remote uses SSH alias: `git@github-personal:IamBiswajitSahoo/Local-Paperless-RAG.git`
- Do NOT add Co-Authored-By lines in commits
