# PaperlessRAG v2 — Progress Tracker

Companion to `.claude/v2_plan.md`. Check items off as you complete them. Each phase ends with a commit checkbox — don't skip it; the commit boundary is what lets you roll back a phase cleanly.

**Legend:** `[ ]` todo · `[x]` done · `[~]` in progress · `[-]` skipped (note why inline)

---

## Phase 1 — Archive affected codebase folders ✓

- [x] Create `archive/v1/` at repo root
- [x] Move `pipelines/extraction/` (9 files + `__init__.py`) into `archive/v1/extraction/`
- [x] Copy `pipelines/store/document_store.py` + `pipelines/store/models.py` into `archive/v1/store/`
- [x] Write `archive/README.md` with mapping table: original path → v2 replacement
- [x] Archive previous `CLAUDE.md` to `archive/v1/CLAUDE.md`
- [x] **Decision logged:** `archive/` committed to git (not gitignored)
- [x] **Commit:** `a3cc857` — phases 1-3 initial commit

---

## Phase 2 — LiteParse documentation cache ✓

- [x] Create `docs/liteparse/liteparse.md` with TOC skeleton + LiteParse research findings
- [x] Add one-line contract at top of the file (cache URL + lazy-fill rule)
- [x] Add `## LiteParse docs` section to `CLAUDE.md` codifying the lookup rule
- [x] **Decision logged:** started flat (`docs/liteparse/liteparse.md`)
- [x] **Commit:** `a3cc857` — included in phases 1-3 commit

---

## Phase 3 — 3-layer vault structure ✓

- [x] **Decision logged:** `VAULT_ROOT=./vault` (inside repo for now, Docker mounts as volume)
- [x] Add `VAULT_ROOT` to `.env` and `.env.example`
- [x] Create directory tree: `vault/raw/`, `vault/wiki/`, `vault/wiki/entities/`, `vault/wiki/documents/`
- [x] Create `vault/schema.md`, `vault/wiki/index.md`, `vault/wiki/log.md`
- [x] Naming conventions documented in `vault/schema.md` (not a separate file)
- [x] **Decision logged:** images live in `raw/images/{slug}/page-{N}/img-{M}.png`
- [x] Updated `.gitignore` with vault exceptions (track `*.md`, ignore `*.pdf`)
- [x] **Commit:** `1439d18` — vault workflows + liteparse-paddleocr service
- [x] **Revised:** `66445d6` — book-style index, page splitting, summary-first queries, skeleton lint

---

## Phase 4 — Database role: thin index ✓

- [x] Consolidated into `pipelines/store/migrations/001_initial.sql` — `wiki_index` table + GIN index on tags
- [x] Columns: `paperless_id` PK, `slug`, `title`, `doc_type`, `correspondent`, `tags[]`, `raw_path`, `wiki_path`, `ingested_at`, `paperless_modified`
- [x] Updated `pipelines/store/models.py` — replaced multi-table ORM with single `WikiIndex`
- [x] Rewritten `pipelines/store/document_store.py` — three methods: `upsert_index`, `search_index`, `get_by_paperless_id`
- [x] **Decision logged:** fresh DB migration — old content is rejected quality
- [x] **Commit:** `b636f46` — DB schema, `38da2be` — migration consolidation

---

## Phase 4a — PaddleOCR Services ✓

> Originally part of plan phase 4 (extraction flow) and phase 8 (implementation).

- [x] `services/paddleocr/` — custom PPStructureV3 service: `POST /ocr` → `{text, texts}`
- [x] `services/liteparse-paddleocr/` — LiteParse-compatible service: `POST /ocr` → `{results: [{text, bbox, confidence}]}`
- [x] Both auto-detect GPU via `paddle.device.is_compiled_with_cuda()`
- [x] Dockerfiles with `paddlepaddle-gpu` CUDA 12.6 override + layer caching
- [x] `docs/paddleocr-service.md` — HTTP service contract
- [x] `PADDLEOCR_URL` added to `.env` and `.env.example`
- [x] Root `pyproject.toml` updated with workspace members
- [x] Test tooling: `Makefile`, `test.sh`, test images for both services
- [x] **Commits:** `6d498e6`, `72e6cad`, `1439d18`, `21bb08a`

---

## Phase 4b — Vault Workflows (schema.md) ✓

> Originally plan phase 7.

- [x] `vault/schema.md` — dispatch table with vault layout, naming rules, page splitting, frontmatter keys
- [x] `vault/workflows/ingest.md` — 9-step ingest workflow with page-splitting logic
- [x] `vault/workflows/query.md` — 5-step query workflow with frontmatter-first reading
- [x] `vault/workflows/lint.md` — 4-step skeleton, rules TBD
- [x] `vault/wiki/index.md` — book-style numbered format with per-page listings
- [x] `vault/wiki/log.md` — append-only table
- [x] CLAUDE.md fully rewritten for v2 architecture
- [x] **Commits:** `1439d18`, `8487aec`, `66445d6`

---

## Phase 5 — Agent Tool Implementation (supersedes original phases 5–6)

> All tools are `@tool`-decorated async functions in `pipelines/agent/tools/`.
> Build order follows dependency: file → vault → index → paperless → extraction → utilities.
> **Patterns reference:** `docs/tool-patterns.md` — path scoping, staleness guards, edit algorithm, grep modes, shared utilities.

### Phase 5A — File Tools (`file_tools.py`)

Foundation tools for vault file I/O, scoped to `$VAULT_ROOT`.

- [x] `Read(file_path, offset?, limit?)` → `{content: str, line_count: int}`
- [x] `Write(file_path, content)` → `{success: bool, path: str}`
- [x] `Edit(file_path, old_string, new_string, replace_all?)` → `{success: bool}`
- [x] `Glob(pattern, path?)` → `list[str]` of matching paths
- [x] `Grep(pattern, path?, glob?, output_mode?)` → `list[{file, line, content}]`
- [x] All tools validate paths are under `$VAULT_ROOT` — reject escapes
- [x] Unit tests for each tool (happy path + path-escape rejection) — 45 tests
- [x] Shared utilities: `_vault.py` (path scoping), `_state.py` (staleness), `_edit.py` (string replacement)
- [x] Grep falls back to Python `re` when ripgrep is not installed
- [x] **Commit:** `c6356c7` — v2: Add Phase 5A file tools

### Phase 5B — Vault Tools (`vault_tools.py`)

Domain-specific frontmatter operations for context-window conservation.

- [x] `ReadFrontmatter(file_path)` → `dict` of YAML frontmatter keys
- [x] `WriteFrontmatter(file_path, frontmatter)` → `{success: bool, path: str}`
  - If file exists: replace frontmatter, preserve body
  - If file is new: write frontmatter + empty body
- [x] Handle edge cases: no frontmatter in file, malformed YAML, empty file
- [x] Unit tests for read/write/round-trip/edge cases — 28 tests
- [x] **Commit:** `f389b07` — v2: Add Phase 5B vault tools

### Phase 5C — Index Tools (`index_tools.py`)

Postgres `wiki_index` operations, wrapping `store.document_store`.

- [x] `SearchIndex(query?, paperless_id?)` → `list[{paperless_id, slug, title, correspondent, tags, doc_type, entity, wiki_path, score}]`
  - Query mode: ILIKE weighted search (title 3x, correspondent 2x, tags 1x)
  - ID mode: exact lookup by `paperless_id`, returns single result or null
- [x] `UpsertIndex(paperless_id, slug, title, correspondent, tags, doc_type, entity, wiki_path, raw_path, page_count)` → `{success: bool, action: "insert"|"update"}`
- [x] `DeleteIndex(paperless_id)` → `{success: bool, found: bool}`
- [x] Added `entity` and `page_count` columns to `WikiIndex` model + migration
- [x] Added `delete_by_paperless_id` method to `DocumentStore`
- [x] Wire up `async_session` from `store.db`
- [x] Test DB infra: `docker-compose.test.yml` (Postgres on port 5433), DB fixtures in conftest
- [x] Unit tests with test DB — 18 tests
- [x] **Commit:** `d82f59b` — v2: Add Phase 5C index tools

### Phase 5D — Paperless Tools (`paperless_tools.py`)

Paperless-ngx API tools. Rewrite — salvage search logic from v1, drop download-and-index bundle.

- [x] `SearchPaperless(query, limit?)` → `list[{id, title, correspondent, tags, doc_type, created}]`
  - Thin wrapper over `PaperlessClient.search_documents`
  - Resolves tag/correspondent/doc_type IDs to names (reuse v1 metadata cache)
- [x] `DownloadPaperless(paperless_id, force?)` → `{raw_path, slug, title, correspondent, tags, created, paperless_modified, already_present}`
  - Downloads PDF to `$VAULT_ROOT/raw/{id}-{slug}.pdf`
  - Idempotent: skips if file exists and `force=False`
  - Returns full metadata for downstream tools
- [-] Pydantic models: `PaperlessHit`, `DownloadResult` in `models.py` — tools return plain dicts (consistent with 5A–5C pattern)
- [x] Unit tests (mock PaperlessClient) — 30 tests
- [x] **Commit:** `929745f` — v2: Add Phase 5D paperless tools

### Phase 5E — Extraction Tools

LiteParse service + PdfParser protocol + ExtractDocument tool. Depends on 5A, 5D.

#### 5E-1: LiteParse service (`services/liteparse/`)

Deploy LiteParse as a standalone FastAPI service, same pattern as `services/liteparse-paddleocr/`.

- [x] `services/liteparse/server.py` — FastAPI app wrapping `liteparse` Python package
  - `POST /parse` — accepts multipart PDF, returns `{text, pages: [{page_num, text}], page_count, method}`
  - `GET /health` — returns `{status, parse_backend, ocr_url}`
  - Configures OCR via `PADDLEOCR_URL` env var → `parser.parse(..., ocr_server_url=...)`
- [x] `services/liteparse/pyproject.toml` — deps: `liteparse`, `fastapi`, `uvicorn`, `python-multipart`
- [x] `services/liteparse/Dockerfile` — Python base + Node.js 22 install + `npm i -g @llamaindex/liteparse`
- [x] `services/liteparse/README.md` — build/run instructions, service contract
- [x] Test locally: parsed scanned Aadhaar card PDF (2 pages) with PaddleOCR backend — text extracted
- [x] Add `LITEPARSE_URL` and `PARSE_BACKEND` to `.env` and `.env.example`
- [x] Fix: added ISO 639-3 language aliases to `liteparse-paddleocr/server.py` (`eng→en`, `fra→fr`, etc.)
- [x] **Commit:** `ab9c338` — v2: Add LiteParse service + fix PaddleOCR language aliases

#### 5E-2: PdfParser protocol (`pipelines/extraction/`)

Pluggable parser interface — swap LiteParse for another backend by deploying a new service and changing an env var.

- [x] `pipelines/extraction/protocol.py` — `PdfParser` Protocol with `async parse(pdf_path: Path) -> ParseResult`
  - `ParseResult` dataclass: `text` (full markdown), `pages` (list of `PageResult`), `page_count`, `method` (backend name)
  - `PageResult` dataclass: `page_num`, `text`
- [x] `pipelines/extraction/liteparse.py` — `LiteParseParser` class implementing `PdfParser`
  - HTTP client: uploads PDF to `$LITEPARSE_URL/parse`, maps response to `ParseResult`
  - Constructor takes `service_url` (from env) and `timeout`
- [x] `pipelines/extraction/__init__.py` — `get_parser(backend?)` factory
  - Reads `PARSE_BACKEND` env var (default `"liteparse"`), returns configured `PdfParser`
- [x] Unit tests (mock HTTP responses) — 13 tests
- [x] **Commit:** `17a72bd` — v2: Add PdfParser protocol + LiteParseParser client

#### 5E-3: ExtractDocument tool (`pipelines/agent/tools/extraction_tools.py`)

- [x] `ExtractDocument(raw_path)` → `{text, pages, page_count, method}`
  - Calls `get_parser().parse(vault_path)` — delegates to the configured backend
  - Validates `raw_path` is under `$VAULT_ROOT` and exists
  - Returns markdown + per-page content — does NOT write to vault
  - No `classify_pdf` needed — LiteParse auto-detects digital vs scanned pages
- [x] Unit tests (mock parser) — 7 tests
- [x] Integration test: scanned Aadhaar card PDF extracted via live LiteParse+PaddleOCR services (5E-1)
- [x] **Commit:** `dfe785a` — v2: Add Phase 5E extraction tool — ExtractDocument

### Phase 5F — Utilities (`utilities.py`)

Shell, web, and tool discovery. Independent of other phases.

- [x] `Bash(command, timeout?)` → `{stdout, stderr, exit_code}`
  - Sandboxed: disallow destructive commands, cap timeout at 120s
- [x] `WebFetch(url)` → `{status, content, content_type}`
  - Proxied through Crawl4AI on TrueNAS (`$CRAWL4AI_URL`)
- [-] `WebSearch(query, limit?)` → deferred — no workflow needs it yet; revisit when a use case emerges (SearXNG or DuckDuckGo API)
- [x] `ToolSearch(query)` → `list[{name, description, parameters}]`
  - Returns matching tool definitions from the registered tool list
  - Used for deferred tool loading — agent discovers tools at runtime
  - `register_tools_for_search()` populates registry from LangChain tool list
- [x] Add `CRAWL4AI_URL` to `.env.example`
- [x] Unit tests — 32 tests + 3 integration tests (live Crawl4AI)
- [x] **Commit:** `224decf` — v2: Add Phase 5F utility tools — Bash, WebFetch, ToolSearch

### Phase 5G — Tool Registration + Wiring

Connect all tools to the LangGraph agent via eager/deferred split with CallTool proxy.

- [x] Update `tools/__init__.py` — export EAGER_TOOLS (8), DEFERRED_TOOLS (9), ALL_TOOLS (17)
- [x] Update `agent/graph.py` — ToolNode uses only eager tools
- [x] Update `agent/nodes/search_node.py` — bind eager tools, register all for ToolSearch + CallTool
- [-] Delete v1 tool code from `paperless_tools.py` — v1 functions (search_database, preview_document) already absent; only v2 tools remain
- [x] Update `agent/prompts/decomposition.py` — v2 system prompt with eager/deferred tool docs + ingest/query workflows
- [x] Eager/deferred split implemented:
  - Eager: SearchIndex, SearchPaperless, Read, ReadFrontmatter, Glob, Grep, ToolSearch, CallTool
  - Deferred: DownloadPaperless, ExtractDocument, Write, WriteFrontmatter, Edit, UpsertIndex, DeleteIndex, Bash, WebFetch
- [x] Added `CallTool` proxy tool to `utilities.py` — dispatches to deferred tools by name + JSON args
- [x] Added `register_callable_tools()` to populate CallTool dispatch registry
- [x] Fixed relative imports (`from ...` → absolute) in extraction_tools, paperless_tools, index_tools
- [x] Updated test module loading for absolute import compatibility (test_extraction_tools, test_paperless_tools, test_index_tools)
- [x] Unit tests — 7 new CallTool tests (162 total pass, 3 skipped)
- [x] MAX_ITERATIONS raised from 8 to 12 (more tools = more steps for ingest workflow)
- [ ] Smoke test: run full ingest workflow end-to-end via agent
- [ ] Smoke test: run query workflow via agent
- [ ] **Commit:** pending

---

## Phase 7 — Tool-Driven Routing (supersedes single ReAct loop)

> Replaces the monolithic ReAct loop with conditional routing via tool-driven state flags + focused subgraphs.
> No supervisor LLM call — the main agent's tool choices trigger graph transitions.
> Plan reference: `.claude/v2_plan.md` § 9.

### Phase 7A — State & Routing Tools ✓

- [x] Extend `AgentState` in `state.py` with `route_to: str`
- [x] Create `pipelines/agent/tools/routing_tools.py` with `RequestIngest(paperless_id, reason)` and `RequestWebSearch(query, reason)`
  - Thin intent-signal tools — return confirmation string to the LLM
  - Graph's conditional edge detects their names in tool call history to route
- [x] **Commit:** `4bd90f0` — v2: Tool-driven routing (Phase 7A–7D)

### Phase 7B — PreviewDocument Tool ✓

- [x] Implement `PreviewDocument(doc_id, page_num?)` in `pipelines/agent/tools/paperless_tools.py`
  - Returns `{url, markdown}` — markdown image tag using `context.get_preview_base_url()`
  - Leverages existing `GET /preview/{doc_id}/{page_num}` endpoint in `main.py`
- [ ] Unit tests for PreviewDocument (happy path, invalid doc_id, page_num bounds)
- [x] **Commit:** `4bd90f0`

### Phase 7C — Prompt Split ✓

Split monolithic `decomposition.py` into 3 focused prompt files.

- [x] `pipelines/agent/prompts/main.py` — read-only vault search + answer + preview + routing tool instructions
- [x] `pipelines/agent/prompts/ingest.py` — download → extract → ingest pipeline, mandatory completion
- [x] `pipelines/agent/prompts/web.py` — external web search + summarization
- [x] **Commit:** `4bd90f0`

### Phase 7D — Per-Node Tool Groups ✓

- [x] Define in `tools/__init__.py`: `MAIN_TOOLS`, `MAIN_DEFERRED`, `INGEST_TOOLS`, `WEB_TOOLS`
- [x] `MAIN_TOOLS`: SearchIndex, Read, ReadFrontmatter, Grep, Glob, SearchPaperless, PreviewDocument, RequestIngest, RequestWebSearch, AskUser, ToolSearch, CallTool
- [x] `INGEST_TOOLS`: DownloadPaperless, ExtractDocument, IngestDocument, SearchIndex, AskUser
- [x] `WEB_TOOLS`: WebFetch, AskUser
- [x] `ALL_TOOLS` computed as union of new groups
- [x] Legacy `EAGER_TOOLS`/`DEFERRED_TOOLS` kept for backward compat until 7E
- [x] **Commit:** `4bd90f0`

### Phase 7E — Graph Rewrite

- [ ] Rewrite `graph.py` — `create_react_agent` for main agent + ingest/web subgraphs
- [ ] Conditional edge `route_after_main`: checks `route_to` → routes to ingest_subgraph, web_subgraph, or END
- [ ] `clear_route` node after each subgraph resets `route_to` to `""` before returning to main agent
- [ ] Subgraphs compiled as **subgraph nodes** for interrupt propagation
- [ ] Max iterations: MainAgent 10, IngestSubgraph 20, WebSubgraph 5
- [ ] Remove `search_node.py` (replaced by `create_react_agent`)
- [ ] **Commit:** pending

### Phase 7F — Integration Testing

- [ ] Test: greeting → direct response from MainAgent (no subgraph, no routing)
- [ ] Test: vault query → MainAgent answers from vault
- [ ] Test: "ingest document X" → RequestIngest → IngestSubgraph → MainAgent confirms
- [ ] Test: query-not-in-vault → RequestIngest fallback → IngestSubgraph → MainAgent answers
- [ ] Test: AskUser interrupt propagates through subgraph and resumes correctly
- [ ] Test: large document ingestion completes full pipeline without skipping IngestDocument
- [ ] Test: PreviewDocument returns inline image markdown renderable in Open WebUI
- [ ] **Commit:** pending

---

## Phase 8 — End-to-end Validation (renumbered from Phase 6)

- [ ] Write `scripts/v2_smoke.py` that runs ingest on a known paperless_id via the agent
- [ ] Run against a digital PDF — confirm `wiki/documents/*.md` + images + index entry
- [ ] Run against a scanned PDF — confirm PaddleOCR was called, markdown has text
- [ ] Run a query against an ingested doc — confirm frontmatter-first reading pattern
- [ ] Run a preview request — confirm inline image renders in Open WebUI
- [ ] Verify `wiki/index.md` has correct book-style numbered entries
- [ ] Verify `wiki/log.md` has ingest log lines
- [ ] Update `CLAUDE.md` **Current Status** section
- [ ] **Commit:** `feat(v2): end-to-end ingest + query + preview validated`

---

## Carry-over to later stages (not tracked here yet)

- Entity extraction + `entities/*.md` auto-upsert with wikilinks
- `lint` workflow implementation (rules TBD — see `vault/workflows/lint.md`)
- Obsidian graph tuning, vault maintenance commands
- Message summarization for long conversations (optimize `full_history` mode)
