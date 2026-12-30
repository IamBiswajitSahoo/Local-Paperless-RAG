# Run Instructions — Paperless RAG v2 Pipeline

## Prerequisites

- **Docker** and **Docker Compose** installed
- The following services already running on TrueNAS:
  - **Ollama** with model: `gpt-oss:20b` (or your configured `LLM_MODEL`)
  - **Paperless-ngx** with an API token configured
  - **Open WebUI** for the chat interface
  - **LiteParse** + **PaddleOCR** for PDF extraction
  - **Crawl4AI** for web fetching (optional, only needed for WebFetch tool)

---

## 1. Configure Environment Variables

```bash
cp .env.example .env
```

Key variables:

```env
# ── External services (TrueNAS LAN IP) ───────────────────────
OLLAMA_URL=http://<server-ip>:30068
PAPERLESS_URL=http://<server-ip>:30070
PAPERLESS_TOKEN=<your-token>
LITEPARSE_URL=http://<server-ip>:8200
CRAWL4AI_URL=http://<server-ip>:11235

# ── Internal services (docker-compose network) ───────────────
POSTGRES_DSN=postgresql+asyncpg://rag:secret@postgres:5432/ragdb

# ── Model + auth ─────────────────────────────────────────────
LLM_MODEL=gpt-oss:20b
PIPELINES_API_KEY=<your-api-key>
PREVIEW_SECRET=<openssl rand -hex 32>   # signs preview image links
POSTGRES_PASSWORD=<openssl rand -hex 32> # used by docker-compose.truenas.yml only
PIPELINES_URL=https://rag.example.com

# ── Vault ────────────────────────────────────────────────────
VAULT_ROOT=./vault
PARSE_BACKEND=liteparse
LLM_CONTEXT_FRACTION=0.4
```

---

## 2. TrueNAS Deployment (production)

Uses a pre-built image from Docker Hub. Deploy via Dockge or `docker compose`:

```bash
# On TrueNAS — uses docker-compose.truenas.yml
docker compose -f docker-compose.truenas.yml up -d
```

To update after a new image push:

```bash
docker compose -f docker-compose.truenas.yml pull pipelines
docker compose -f docker-compose.truenas.yml up -d
```

---

## 3. Local Development

### Quick test (Makefile)

```bash
# First run — spins up postgres, runs migrations, sends query
make run-test q="hello" reset=1

# Subsequent queries — reuses existing postgres
make run-test q="Find my Aadhaar card"

# Rebuild DB index from vault wiki files (after DB reset)
make rebuild-index
```

### Full stack locally

```bash
# Option A: docker-compose (builds from source)
docker compose up -d --build

# Option B: just postgres + local Python
docker run -d --name rag-postgres \
  -e POSTGRES_USER=rag -e POSTGRES_PASSWORD=secret -e POSTGRES_DB=ragdb \
  -p 5432:5432 pgvector/pgvector:pg16

# Set in .env: POSTGRES_DSN=postgresql+asyncpg://rag:secret@localhost:5432/ragdb

uv run python scripts/run_migrations.py
uv run python scripts/rebuild_index.py          # populate DB from vault
uv run python scripts/test_agent.py "hello"     # test agent directly

# Or start the full FastAPI server
uv run uvicorn main:app --host 0.0.0.0 --port 9099 --app-dir pipelines
```

### Unit tests

```bash
make test          # all tests (spins up test postgres)
make test-unit     # tests without DB (skips index_tools tests)
```

---

## 4. Build and Push Docker Image

```bash
# Build + push pipeline image to Docker Hub
make push

# Build + push all services (pipeline + OCR services)
make push-services
```

---

## 5. Connect Open WebUI

1. Open **Open WebUI** → **Admin Panel** → **Settings** → **Connections**
2. Under **OpenAI API** connections, click **Add Connection**:
   - **URL**: `http://<truenas-ip>:9099`
   - **API Key**: `<your-api-key>` (must match `PIPELINES_API_KEY`)
3. Click **Verify Connection** → green checkmark
4. **"Paperless RAG"** appears in the model dropdown

---

## 6. Verify the Service

```bash
# Health check
curl http://<host>:9099/health

# Model discovery
curl http://<host>:9099/v1/models

# End-to-end test (SSE stream)
curl -N -X POST http://<host>:9099/v1/chat/completions \
  -H "Authorization: Bearer <your-api-key>" \
  -H "Content-Type: application/json" \
  -d '{"model":"paperless-rag","messages":[{"role":"user","content":"hello"}],"stream":true,"chat_id":"test-1"}'
```

---

## 7. Common Operations

```bash
# Rebuild pipeline container after code changes
docker compose up -d --build pipelines

# View logs
docker compose logs -f pipelines

# Rebuild DB index from vault files (no data loss)
make rebuild-index

# Reset database (WARNING: deletes all index entries, rebuild from vault)
docker compose down -v
docker compose up -d --build
make rebuild-index

# Run unit tests
make test
```

---

## 8. Troubleshooting

| Problem | Check |
|---------|-------|
| Pipeline fails to start | `docker compose logs pipelines` — usually Ollama unreachable |
| Model not in Open WebUI | `curl <host>:9099/v1/models` — verify connection URL + API key |
| Empty search results | `make rebuild-index` — DB may be empty, vault files are source of truth |
| Slow first response | Normal — Ollama loads model into VRAM on first query (~30-60s) |
| Ingestion skips documents | Check LiteParse + PaddleOCR services are running |

---

## External Services (NOT in docker-compose)

All on TrueNAS at LAN IP:

| Service | Port | Purpose |
|---------|------|---------|
| Ollama | `:30068` | LLM inference (`gpt-oss:20b`) |
| Paperless-ngx | `:30070` | Document source, search, download |
| Open WebUI | `:3000` | Chat UI |
| LiteParse | `:8200` | PDF → markdown extraction |
| PaddleOCR | `:8100` | OCR for scanned documents |
| LiteParse-PaddleOCR | `:8829` | LiteParse-compatible OCR bridge |
| Crawl4AI | `:11235` | Web page fetching for WebFetch tool |
