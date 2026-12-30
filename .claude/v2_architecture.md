# PaperlessRAG v2 — Architecture

## Overview

Local RAG agent for **paperless-ngx** documents. Users interact via **Open WebUI**, which calls the pipeline server's OpenAI-compatible API. The pipeline runs a **LangGraph** agent that searches a local **Obsidian-style vault**, downloads and extracts documents from Paperless on demand, and answers questions with cited sources.

## System Topology

```
┌─ User ────────────────────────────────────────────────────────────┐
│  Open WebUI (:3000)                                               │
│       │  POST /v1/chat/completions (SSE streaming)                │
│       ▼                                                           │
│  Pipelines Server (:9099)   ←── FastAPI, OpenAI-compatible API    │
│       │                                                           │
│       ├──→ LangGraph Agent (tool-driven routing)                  │
│       │       ├── main_agent (search, read, route)                │
│       │       ├── ingest_subgraph (download, extract, ingest)     │
│       │       └── web_subgraph (external web search)              │
│       │                                                           │
│       ├──→ Postgres (:5432)  — thin wiki_index (rebuildable cache)│
│       ├──→ Ollama (:30068)   — qwen3.5:9b  (reasoning)           │
│       ├──→ Paperless-ngx (:30070) — document search + download   │
│       ├──→ LiteParse (:8200) — PDF → markdown extraction         │
│       │       └──→ PaddleOCR (:8100) — OCR for scanned pages     │
│       └──→ Crawl4AI (:11235) — web page fetching                 │
│                                                                   │
│  Vault ($VAULT_ROOT)         ←── Obsidian-style local filesystem  │
│       ├── raw/               — immutable PDFs from Paperless      │
│       ├── wiki/documents/    — LLM-generated markdown + frontmatter│
│       ├── wiki/entities/     — entity pages (future)              │
│       ├── wiki/index.md      — book-style numbered catalog        │
│       └── wiki/log.md        — append-only ingest log             │
└───────────────────────────────────────────────────────────────────┘
```

## Graph Architecture

The agent is a **LangGraph StateGraph** with tool-driven routing. No supervisor LLM — the main agent's tool choices trigger graph transitions.

```
[entry] → main_agent ←→ main_tools (ReAct loop)
                              ↓ (route_to set by routing tool)
                         ingest_subgraph / web_subgraph
                              ↓
                         clear_route → main_agent (resume)
                              ↓ (no tool calls + route_to empty)
                             END
```

### Nodes

| Node | Type | Description |
|------|------|-------------|
| `main_agent` | Custom async function | Invokes LLM with MAIN_TOOLS. Prepends system prompt + time context per call. |
| `main_tools` | Custom wrapper around `ToolNode` | Executes tool calls. Detects `RequestIngest`/`RequestWebSearch` and sets `route_to` on state. |
| `ingest_subgraph` | `create_react_agent` | Focused pipeline: DownloadPaperless → ExtractDocument → IngestDocument. Own prompt, own tool set. |
| `web_subgraph` | `create_react_agent` | Web search: WebFetch + summarize. Own prompt, own tool set. |
| `clear_route` | Simple function | Resets `route_to = ""` after subgraph completes, returns control to main agent. |

### Conditional Edges

| From | Condition | Destination |
|------|-----------|-------------|
| `main_agent` | AIMessage has tool_calls | `main_tools` |
| `main_agent` | No tool calls | `END` |
| `main_tools` | `route_to == "ingest"` | `ingest_subgraph` |
| `main_tools` | `route_to == "web"` | `web_subgraph` |
| `main_tools` | No routing signal | `main_agent` |
| `ingest_subgraph` | Always | `clear_route` |
| `web_subgraph` | Always | `clear_route` |
| `clear_route` | Always | `main_agent` |

### State

```python
class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], operator.add]
    route_to: str  # "" | "ingest" | "web"
```

## Tool Distribution

### MAIN_TOOLS (12) — bound to main agent

| Tool | Purpose |
|------|---------|
| SearchIndex | Search DB wiki_index, falls back to index.md |
| Read | Read vault files |
| ReadFrontmatter | Read YAML frontmatter (context-window efficient) |
| Grep | Search file contents |
| Glob | Find files by pattern |
| SearchPaperless | Search paperless-ngx API |
| PreviewDocument | Inline document page preview (signed markdown image URL, expires after 1 hour) |
| RequestIngest | **Routing tool** — triggers ingest subgraph |
| RequestWebSearch | **Routing tool** — triggers web subgraph |
| AskUser | Interrupt for user clarification |
| ToolSearch | Runtime tool discovery |
| CallTool | Proxy for deferred tools (Bash) |

### MAIN_DEFERRED (1) — available via ToolSearch + CallTool

| Tool | Purpose |
|------|---------|
| Bash | Sandboxed shell execution |

### INGEST_TOOLS (5) — bound to ingest subgraph

| Tool | Purpose |
|------|---------|
| DownloadPaperless | Download PDF from paperless-ngx to vault/raw/ |
| ExtractDocument | PDF → markdown via LiteParse + PaddleOCR |
| IngestDocument | Write wiki markdown, update index, log ingestion |
| SearchIndex | Check for duplicates before ingesting |
| AskUser | Ask user about entity/doc_type if unsure |

### WEB_TOOLS (2) — bound to web subgraph

| Tool | Purpose |
|------|---------|
| WebFetch | Fetch web page via Crawl4AI, return as markdown |
| AskUser | Ask user for different URL/query |

## Vault Structure

The vault is an Obsidian-style filesystem at `$VAULT_ROOT`:

```
vault/
├── raw/                           # Immutable PDFs from Paperless
│   ├── {id}-{slug}.pdf
│   └── images/{slug}/page-{N}/    # Extracted images (future)
├── wiki/
│   ├── documents/                 # LLM-generated markdown per document
│   │   └── {slug}.md             # YAML frontmatter + extracted content
│   ├── entities/                  # Entity pages with wikilinks (future)
│   ├── index.md                  # Book-style numbered catalog
│   └── log.md                    # Append-only ingest log
├── workflows/                     # Workflow definitions for the agent
│   ├── ingest.md
│   ├── query.md
│   └── lint.md
└── schema.md                     # Vault layout rules, naming conventions
```

### Document Frontmatter

Every wiki document has YAML frontmatter:

```yaml
---
paperless_id: 48
entity: Jane Doe
doc_type: Passport
correspondent: Passport Office
created: '2020-01-01'
tags: [Passport, Identity]
summary: Passport for Jane Doe, valid until 2030-01-01.
raw_path: raw/48-jane-doe-passport.pdf
---
```

### Source of Truth

The **vault files** (frontmatter + index.md) are the source of truth. Postgres is a rebuildable cache for fast structured queries. If the DB is reset, `make rebuild-index` repopulates it from vault frontmatter.

## Request Flow

### Query flow (document found in vault)

```
User → Open WebUI → POST /v1/chat/completions
  → main_agent: SearchIndex("Jane Doe")
    → DB hit (or index.md fallback) → found wiki_path
  → main_agent: Read("wiki/documents/jane-doe-passport.md")
    → reads frontmatter + content
  → main_agent: responds with answer + [[wikilinks]]
  → END → SSE stream back to Open WebUI
```

### Ingest flow (document not in vault)

```
User → "Find my CKYC card"
  → main_agent: SearchIndex → empty
  → main_agent: SearchPaperless("CKYC card") → found id=695
  → main_agent: RequestIngest(695, "not in vault")
  → main_tools: detects routing → route_to = "ingest"
  → ingest_subgraph:
      DownloadPaperless(695) → raw/695-ckyc-card.pdf
      ExtractDocument("raw/695-ckyc-card.pdf") → markdown text
      IngestDocument(...) → wiki/documents/ckyc-card.md + index + log
  → clear_route → route_to = ""
  → main_agent: Read("wiki/documents/ckyc-card.md") → answer
  → END
```

### Web search flow

```
User → "What is the current EUR to INR rate?"
  → main_agent: SearchIndex → empty (not a document question)
  → main_agent: RequestWebSearch("EUR to INR exchange rate")
  → main_tools: detects routing → route_to = "web"
  → web_subgraph: WebFetch(url) → summarize
  → clear_route → main_agent: responds with web results
  → END
```

## File Layout

```
pipelines/
├── main.py                        # FastAPI entrypoint (OpenAI-compatible API)
├── preview_auth.py                # Signed, expiring preview URLs (PREVIEW_SECRET)
├── pipelines/
│   └── paperless_rag_pipeline.py  # Open WebUI pipeline adapter
├── agent/
│   ├── __init__.py                # exports compile_graph()
│   ├── graph.py                   # LangGraph StateGraph assembly
│   ├── state.py                   # AgentState (messages + route_to)
│   ├── llm.py                     # ChatOllama factory (auto-detects context)
│   ├── context.py                 # Preview base URL context
│   ├── prompts/
│   │   ├── main.py                # Main agent system prompt
│   │   ├── ingest.py              # Ingest subgraph system prompt
│   │   └── web.py                 # Web subgraph system prompt
│   ├── nodes/
│   │   └── __init__.py            # (empty — nodes are in graph.py)
│   └── tools/
│       ├── __init__.py            # Tool group exports
│       ├── _vault.py              # Shared vault path utilities
│       ├── _state.py              # Staleness guard helpers
│       ├── _edit.py               # String replacement algorithm
│       ├── file_tools.py          # Read, Write, Edit, Glob, Grep
│       ├── vault_tools.py         # ReadFrontmatter, WriteFrontmatter
│       ├── index_tools.py         # SearchIndex, UpsertIndex, DeleteIndex
│       ├── paperless_tools.py     # SearchPaperless, DownloadPaperless, PreviewDocument
│       ├── extraction_tools.py    # ExtractDocument
│       ├── ingest_tools.py        # IngestDocument
│       ├── routing_tools.py       # RequestIngest, RequestWebSearch
│       └── utilities.py           # Bash, WebFetch, ToolSearch, CallTool, AskUser
├── extraction/
│   ├── __init__.py                # get_parser() factory
│   ├── protocol.py                # PdfParser protocol + ParseResult
│   └── liteparse.py               # LiteParseParser HTTP client
├── paperless/
│   ├── client.py                  # PaperlessClient (search, download, metadata)
│   └── models.py                  # Paperless API models
└── store/
    ├── db.py                      # SQLAlchemy async engine + session
    ├── document_store.py          # DocumentStore (upsert, search, delete)
    ├── models.py                  # WikiIndex ORM model
    └── migrations/
        └── 001_initial.sql        # wiki_index table DDL

services/
├── liteparse/                     # LiteParse PDF extraction service
├── liteparse-paddleocr/           # LiteParse-compatible OCR bridge
└── paddleocr/                     # PPStructureV3 OCR service

scripts/
├── test_agent.py                  # CLI agent tester with streaming output
├── rebuild_index.py               # Repopulate DB from vault frontmatter
├── run_migrations.py              # Run DB migrations
├── check_health.py                # Service connectivity checker
└── check_db.py                    # DB inspection utility
```

## Docker Deployment

### Local development

```yaml
# docker-compose.yml — builds from source
services:
  pipelines:   # FastAPI server, built from pipelines/Dockerfile
  postgres:    # pgvector/pgvector:pg16
```

### TrueNAS production

```yaml
# docker-compose.truenas.yml — pre-built image from Docker Hub
services:
  pipelines:   # iambiswajit/paperless-rag:latest
  postgres:    # pgvector/pgvector:pg16
```

Build and push: `make push`

## Key Design Decisions

1. **Tool-driven routing over supervisor agent.** The main agent's tool choices (`RequestIngest`, `RequestWebSearch`) trigger subgraph transitions via conditional edges. No extra LLM call to classify intent — the routing is already expressed in the tool call.

2. **Vault as source of truth, DB as rebuildable cache.** The Obsidian vault (markdown files with YAML frontmatter + index.md) is authoritative. Postgres `wiki_index` is a fast lookup cache that can be rebuilt from vault files via `scripts/rebuild_index.py`.

3. **SearchIndex with index.md fallback.** When the DB returns no results (empty/reset), SearchIndex parses `vault/wiki/index.md` to find documents. This makes the system resilient to DB state loss.

4. **Focused subgraphs with own prompts and tools.** Each subgraph sees only the tools it needs. The ingest subgraph can't search the web; the web subgraph can't download from Paperless. This prevents confused tool usage.

5. **System prompt per node, not in state.** Each node prepends its own system prompt when calling the LLM. The shared `messages` state contains only conversation messages — no prompt duplication across nodes.

6. **Pluggable PDF extraction.** The `PdfParser` protocol lets you swap LiteParse for another backend by deploying a new service and changing `PARSE_BACKEND`. Currently only LiteParse is implemented.
