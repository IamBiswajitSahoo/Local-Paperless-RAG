# Run Instructions — Paperless RAG Pipeline

## Prerequisites

- **Docker** and **Docker Compose** installed on your TrueNAS server (or deployment target)
- The following services already running on TrueNAS:
  - **Ollama** (default port `:11434`) with models: `gpt-oss:20b`, `llava:13b`, `nomic-embed-text`
  - **Paperless-ngx** (default port `:8000`) with an API token configured
  - **Open WebUI** (default port `:3000`) for the chat interface

---

## 1. Configure Environment Variables

Copy the example env file and fill in your actual values:

```bash
cp .env.example .env
```

Edit `.env`:

```env
# ── Existing services on TrueNAS ──────────────────────────────
# Replace with your TrueNAS LAN IP. These are services already running
# on your server — the pipeline connects to them over the network.

OLLAMA_URL=http://192.168.29.3:30068       # Ollama API endpoint
PAPERLESS_URL=http://192.168.29.3:8000     # Paperless-ngx API endpoint
PAPERLESS_TOKEN=<your-paperless-api-token> # Paperless API token (Settings → API)

# ── New services (internal docker-compose network) ─────────────
# The pipeline and postgres containers communicate over Docker's internal
# network. "postgres" is the service name defined in docker-compose.yml.
# Do NOT change this to localhost — it must use the Docker service name.

POSTGRES_DSN=postgresql+asyncpg://rag:secret@postgres:5432/ragdb

# ── Model configuration ───────────────────────────────────────
# These must match model names available in your Ollama instance.
# The pipeline auto-detects context window size from the model.

LLM_MODEL=gpt-oss:20b          # Main reasoning model (search, routing, answers)
VISION_MODEL=llava:13b          # Vision model for image/diagram descriptions
EMBED_MODEL=nomic-embed-text    # Embedding model for vector search (768-dim)

# ── Pipeline authentication ────────────────────────────────────
# This key must match exactly what you configure in Open WebUI's
# connection settings. It authenticates requests from Open WebUI
# to the pipeline server.

PIPELINES_API_KEY=<your-api-key>

# ── Extraction tuning (optional, defaults are usually fine) ────

OCR_DPI=200                 # DPI for scanned page rendering (higher = slower but sharper)
SECTION_GROUP_SIZE=5        # Pages per section when TOC detection fails
VISION_LLM_ENABLED=true    # Set to false to skip image descriptions (faster but less accurate)
LLM_CONTEXT_FRACTION=0.4   # Fraction of model's max context to use (0.4 = 40%, safe default)
```

---

## 2. Build and Start Services

From the repo root directory:

```bash
# Build the pipeline image and start both services (postgres + pipelines)
# The --build flag forces a fresh image build
docker compose up -d --build
```

This starts two containers:
- **postgres** — pgvector-enabled PostgreSQL on port `5432`. Stores documents, sections,
  pages, embeddings, and LangGraph checkpoints for conversation persistence.
- **pipelines** — FastAPI server on port `9099`. Runs the RAG agent and serves the
  OpenAI-compatible API that Open WebUI connects to.

The pipeline container will:
1. Wait for postgres to be healthy (via healthcheck)
2. Run database migrations automatically on startup
3. Initialize the PostgresSaver checkpointer for conversation persistence
4. Compile the LangGraph agent and start serving requests

```bash
# Watch startup logs to verify everything initializes correctly
docker compose logs -f pipelines
```

You should see:
```
INFO: Model gpt-oss:20b: max context 131072 tokens, effective 52428 tokens (40%)
INFO: Paperless RAG pipeline started
INFO: Pipeline server ready on port 9099
```

---

## 3. Verify the Service

### Health check
```bash
curl http://<truenas-ip>:9099/health
# Expected: {"status":"ok"}
```

### Model discovery (what Open WebUI calls to find available models)
```bash
curl http://<truenas-ip>:9099/v1/models
# Expected: {"data":[{"id":"paperless-rag","name":"Paperless RAG",...}]}
```

### Quick end-to-end test (streams a response via SSE)
```bash
curl -N -X POST http://<truenas-ip>:9099/v1/chat/completions \
  -H "Authorization: Bearer <your-api-key>" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "paperless-rag",
    "messages": [{"role": "user", "content": "hello"}],
    "stream": true,
    "chat_id": "test-1"
  }'
# Expected: SSE stream with a greeting response (routed to general_chat)
```

### Test a document query
```bash
curl -N -X POST http://<truenas-ip>:9099/v1/chat/completions \
  -H "Authorization: Bearer <your-api-key>" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "paperless-rag",
    "messages": [{"role": "user", "content": "Find my MSI PSU invoice"}],
    "stream": true,
    "chat_id": "test-2"
  }'
# Expected: SSE stream showing search → routing → section navigation → answer
```

---

## 4. Connect Open WebUI

1. Open **Open WebUI** in your browser (`http://<truenas-ip>:3000`)
2. Go to **Admin Panel** → **Settings** → **Connections**
3. Under **OpenAI API** connections, click **Add Connection**:
   - **URL**: `http://<truenas-ip>:9099`
   - **API Key**: `<your-api-key>` (must match `PIPELINES_API_KEY` in your `.env`)
4. Click **Verify Connection** — should show a green checkmark
5. Click **Save**
6. Return to the chat interface — **"Paperless RAG"** should appear in the model dropdown
7. Select it and start asking questions about your documents

---

## Architecture Overview

```
┌─ TrueNAS ──────────────────────────────────────────────────────┐
│                                                                  │
│  Open WebUI (:3000)                                             │
│       │                                                          │
│       │  POST /v1/chat/completions (SSE streaming)              │
│       ▼                                                          │
│  Pipelines Server (:9099)                                       │
│       │                                                          │
│       ├── classify_query → general_chat (greetings, thanks)     │
│       ├── classify_query → search_agent → tier1 → tier2 → tier3 │
│       └── classify_query → follow_up (reuses prior docs)        │
│       │                                                          │
│       ├──→ Postgres + pgvector (:5432)                          │
│       │      Documents, sections, pages, embeddings,            │
│       │      conversation checkpoints                           │
│       │                                                          │
│       ├──→ Ollama (:11434)                                      │
│       │      gpt-oss:20b (reasoning)                            │
│       │      llava:13b (image descriptions)                     │
│       │      nomic-embed-text (embeddings)                      │
│       │                                                          │
│       └──→ Paperless-ngx (:8000)                                │
│              Document search, download, metadata                │
│                                                                  │
└──────────────────────────────────────────────────────────────────┘
```

---

## Common Operations

### Rebuild after code changes
```bash
# Rebuild only the pipelines container (postgres stays running)
docker compose up -d --build pipelines
```

### View logs
```bash
# All services
docker compose logs -f

# Just the pipeline
docker compose logs -f pipelines

# Last 50 lines
docker compose logs pipelines --tail 50
```

### Reset the database (WARNING: deletes all indexed documents)
```bash
docker compose down -v    # Removes containers AND the postgres volume
docker compose up -d --build
```

### Stop everything
```bash
docker compose down       # Stops containers, preserves data volume
```

### Check service status
```bash
docker compose ps
```

---

## Troubleshooting

### Pipeline fails to start
- Check `docker compose logs pipelines` for the error
- Most common: Ollama not reachable → verify `OLLAMA_URL` is correct and Ollama is running
- Postgres not ready → the healthcheck should handle this, but check `docker compose ps`

### Open WebUI doesn't show "Paperless RAG" model
- Verify the connection URL and API key in Open WebUI admin settings
- Test manually: `curl http://<truenas-ip>:9099/v1/models`
- Check that port 9099 is accessible from where Open WebUI is running

### Queries return empty or error responses
- Check if Ollama models are loaded: `curl http://<ollama-ip>:11434/api/tags`
- Verify Paperless token: `curl -H "Authorization: Token <your-token>" http://<paperless-ip>:8000/api/documents/`
- Check pipeline logs for specific error messages

### Slow first response
- First query after startup may be slow (~30-60s) as Ollama loads the model into VRAM
- Subsequent queries will be much faster
- If consistently slow, check Ollama GPU utilization and model size vs available VRAM

---

## External Services (NOT in docker-compose)

All on TrueNAS at LAN IP (from `.env`):
- **Ollama** (`:30068`) — models: `gpt-oss:20b`, `gemma4:26b`, `nomic-embed-text`
- **Paperless-ngx** (`:30070`) — document source, token auth
- **Open WebUI** (`:3000`) — chat UI, connects to pipelines server as OpenAI-compatible endpoint
- **PaddleOCR** (`:8100`) — custom PPStructureV3 service
- **LiteParse PaddleOCR** (`:8829`) — LiteParse-compatible OCR service
- **Crawl4AI** (`:11235`) — self-hosted web crawler for WebFetch tool

---

## Local Development (without Docker)

For testing on your local machine without Docker:

```bash
# 1. Start a local postgres with pgvector
docker run -d --name rag-postgres \
  -e POSTGRES_USER=rag -e POSTGRES_PASSWORD=secret -e POSTGRES_DB=ragdb \
  -p 5432:5432 pgvector/pgvector:pg16

# 2. Set POSTGRES_DSN to localhost (not "postgres" service name)
#    In your .env: POSTGRES_DSN=postgresql+asyncpg://rag:secret@localhost:5432/ragdb

# 3. Run migrations
uv run python scripts/run_migrations.py

# 4. Check service connectivity
uv run python scripts/check_health.py

# 5. Test the agent directly (without the FastAPI server)
uv run python scripts/test_agent.py "What warranty do I have for my dishwasher?"

# 6. Or start the FastAPI server locally
uv run uvicorn main:app --host 0.0.0.0 --port 9099 --app-dir pipelines
```
