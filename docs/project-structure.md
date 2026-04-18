# Project Structure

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
│   ├── query.md              # 5-step query workflow
│   └── lint.md               # 4-step skeleton (rules TBD)
├── raw/                      # Immutable source PDFs + extracted images
│   └── images/               # {doc-slug}/page-{N}/img-{M}.png
└── wiki/                     # LLM-maintained knowledge layer
    ├── index.md              # Book-style numbered catalog with [[wikilinks]]
    ├── log.md                # Append-only operation log
    ├── documents/            # One .md per ingested document (with frontmatter)
    └── entities/             # One .md per person/org/vendor (with backlinks)

archive/v1/                   # Pre-v2 code and CLAUDE.md for reference
docs/                         # Project documentation (read on demand)
```
