# Paperless RAG

Self-hosted document Q&A for [Paperless-ngx](https://github.com/paperless-ngx/paperless-ngx), using local models through [Ollama](https://ollama.com). Ask a question in [Open WebUI](https://github.com/open-webui/open-webui), and the agent finds the document, reads it and answers with a citation.

Document text is processed only by services you host. The agent reaches the internet only when a question needs a web page.

> **Status:** the v2 rewrite is working, but integration testing is still in progress. See [Status](#status).

## Architecture

```mermaid
flowchart TD
    UI[Open WebUI] -->|OpenAI-compatible API| API[FastAPI server]
    API --> MAIN[LangGraph main agent]
    MAIN -->|document not in vault| ING[Ingestion subagent]
    MAIN -->|needs outside information| WEB[Web-search subagent]
    ING --> MAIN
    WEB --> MAIN

    MAIN --> VAULT[(Markdown vault)]
    MAIN --> PG[(PostgreSQL index)]
    MAIN --> PL[Paperless-ngx]
    ING --> PL
    ING --> LP[LiteParse]
    LP -->|scanned pages| OCR[PaddleOCR]
    ING --> VAULT
    ING --> PG
    WEB --> C4[Crawl4AI]
```

All three agents use a local Ollama model and call their tools through standard LLM tool calling. There is no separate classifier: the main agent hands work to a subagent by calling a routing tool.

## How it works

### Ingestion

Ingestion runs on request, not on a schedule. When a question needs a document that is not in the vault yet, the ingestion subagent:

1. Downloads the PDF from Paperless-ngx.
2. Extracts the text with LiteParse, which uses a PaddleOCR service for scanned pages.
3. Writes Markdown files with YAML frontmatter, including a summary. Documents of four or more pages get one file per page.
4. Updates the vault catalog, the entity page and the PostgreSQL index.
5. Deletes its local PDF copy. Paperless-ngx keeps the original.

### Storage

- **Markdown vault:** the source of truth. Obsidian-style files linked with `[[wikilinks]]`.
- **PostgreSQL:** a thin index of titles, tags, correspondents and file paths. `make rebuild-index` recreates it from the vault. Conversation state is stored here too.

### Retrieval

1. **Keyword search** over the index, weighting title matches 3, correspondent 2 and tags 1. If the database has no match, it searches the vault catalog.
2. **Summaries** from the catalog and frontmatter, to pick the right document or page.
3. **Full pages**, read only when needed to answer.

There is no vector search yet.

### Page previews

The agent can show a document page as an image in the chat. Preview links are signed and expire after an hour, so images in older chats stop loading. Ask again for a new one.

## Setup

You need these services running and reachable:

| Service | Purpose |
|---------|---------|
| Ollama | Runs the language model (default `gpt-oss:20b`) |
| Paperless-ngx | Document source |
| Open WebUI | Chat interface |
| LiteParse and PaddleOCR | PDF extraction; see `docker-compose.ocr.truenas.yml` and `services/` |
| Crawl4AI | Web pages (optional) |

### 1. Configure

```bash
cp .env.example .env
openssl rand -hex 32   # run once for each secret below
```

| Variable | Description |
|----------|-------------|
| `OLLAMA_URL` | Ollama server |
| `LLM_MODEL` | Ollama chat model |
| `PAPERLESS_URL`, `PAPERLESS_TOKEN` | Paperless-ngx server and API token |
| `LITEPARSE_URL`, `PARSE_BACKEND` | PDF extraction service and backend (`liteparse`) |
| `CRAWL4AI_URL` | Crawl4AI server (optional) |
| `PIPELINES_URL` | Address where browsers can reach this server, used in preview links |
| `PIPELINES_API_KEY` | **Secret.** Open WebUI must send this key. If it is empty, every chat request is rejected |
| `PREVIEW_SECRET` | **Secret.** Signs preview links |
| `POSTGRES_PASSWORD` | **Secret.** Database password for `docker-compose.truenas.yml` |
| `POSTGRES_DSN` | Database connection for running scripts outside Docker. Both compose files set their own |
| `VAULT_ROOT` | Vault folder. Both compose files set their own |

`.env` is ignored by Git. Never commit real values.

### 2. Start

| File | Use |
|------|-----|
| `docker-compose.yml` | Local development; builds the image from source |
| `docker-compose.truenas.yml` | Server deployment; uses the published image. Change the vault volume path to suit your server |

```bash
docker compose up -d --build                             # local
docker compose -f docker-compose.truenas.yml up -d       # server
```

### 3. Connect Open WebUI

In the admin settings, under **Connections**, add an OpenAI API connection to `http://<server-ip>:9099` with your `PIPELINES_API_KEY`. **Paperless RAG** then appears in the model list.

## Development

```bash
uv sync
make test                           # full suite; starts a temporary PostgreSQL in Docker
make test-unit                      # skips the database tests
make run-test q="your question"     # ask the agent from the command line
```

```
pipelines/
├── main.py            FastAPI server
├── preview_auth.py    Signed preview links
├── agent/             LangGraph graph, prompts and tools
├── extraction/        LiteParse client
├── paperless/         Paperless-ngx API client
├── pipelines/         Streaming adapter for Open WebUI
└── store/             PostgreSQL index
services/              LiteParse and PaddleOCR services
vault/                 Vault schema and workflows
archive/v1/            Previous design, kept for reference
```

More detail: [architecture](.claude/v2_architecture.md) and [run instructions](.claude/run_instructions.md).

## Status

- **Working:** vault questions, on-request ingestion and signed previews at the API level.
- **Still being tested:** pausing to ask the user a question, large documents, and previews inside Open WebUI.
- **Known issue:** when asked for several documents at once, the model sometimes ingests only one.

## License

Private project.
