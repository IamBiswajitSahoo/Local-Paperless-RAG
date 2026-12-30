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

## Phase 5 — Agent Tool Implementation ✓

> All tools are `@tool`-decorated async functions in `pipelines/agent/tools/`.
> Build order follows dependency: file → vault → index → paperless → extraction → utilities.
> **Patterns reference:** `docs/tool-patterns.md` — path scoping, staleness guards, edit algorithm, grep modes, shared utilities.

### Phase 5A — File Tools (`file_tools.py`) ✓

- [x] `Read`, `Write`, `Edit`, `Glob`, `Grep` — all vault-scoped
- [x] Shared utilities: `_vault.py`, `_state.py`, `_edit.py`
- [x] 45 unit tests
- [x] **Commit:** `c6356c7`

### Phase 5B — Vault Tools (`vault_tools.py`) ✓

- [x] `ReadFrontmatter`, `WriteFrontmatter`
- [x] 28 unit tests
- [x] **Commit:** `f389b07`

### Phase 5C — Index Tools (`index_tools.py`) ✓

- [x] `SearchIndex`, `UpsertIndex`, `DeleteIndex`
- [x] SearchIndex: DB-first with index.md fallback when DB returns no results
- [x] 18 unit tests
- [x] **Commit:** `d82f59b`

### Phase 5D — Paperless Tools (`paperless_tools.py`) ✓

- [x] `SearchPaperless`, `DownloadPaperless`
- [x] 30 unit tests
- [x] **Commit:** `929745f`

### Phase 5E — Extraction Tools ✓

- [x] LiteParse service (`services/liteparse/`)
- [x] PdfParser protocol (`pipelines/extraction/`)
- [x] `ExtractDocument` tool
- [x] **Commits:** `ab9c338`, `17a72bd`, `dfe785a`

### Phase 5F — Utilities (`utilities.py`) ✓

- [x] `Bash`, `WebFetch`, `ToolSearch`, `CallTool`, `AskUser`
- [x] 32 unit tests + 3 integration tests
- [x] **Commit:** `224decf`

### Phase 5G — Tool Registration + Wiring ✓

- [x] Per-node tool groups: `MAIN_TOOLS`, `MAIN_DEFERRED`, `INGEST_TOOLS`, `WEB_TOOLS`, `ALL_TOOLS`
- [x] `CallTool` proxy + `register_callable_tools()`
- [x] 162 total tests pass
- [x] **Commit:** superseded by Phase 7 commits

---

## Phase 7 — Tool-Driven Routing ✓

> Replaces the monolithic ReAct loop with conditional routing via tool-driven state flags + focused subgraphs.
> No supervisor LLM call — the main agent's tool choices trigger graph transitions.
> Plan reference: `.claude/v2_plan.md` § 9.

### Phase 7A — State & Routing Tools ✓

- [x] `AgentState.route_to: str` field
- [x] `RequestIngest(paperless_id, reason)` and `RequestWebSearch(query, reason)` routing tools
- [x] **Commit:** `4bd90f0`

### Phase 7B — PreviewDocument Tool ✓

- [x] `PreviewDocument(doc_id, page_num?)` → `{url, markdown}`
- [ ] Unit tests for PreviewDocument
- [x] **Commit:** `4bd90f0`

### Phase 7C — Prompt Split ✓

- [x] `prompts/main.py` — read-only vault search + routing + post-ingest continuation
- [x] `prompts/ingest.py` — download → extract → ingest pipeline, ingestion-only (no answering)
- [x] `prompts/web.py` — external web search + summarization
- [x] Deleted `prompts/decomposition.py`
- [x] **Commit:** `4bd90f0`

### Phase 7D — Per-Node Tool Groups ✓

- [x] `MAIN_TOOLS` (12), `MAIN_DEFERRED` (1), `INGEST_TOOLS` (5), `WEB_TOOLS` (2)
- [x] Removed legacy `EAGER_TOOLS`/`DEFERRED_TOOLS`
- [x] **Commit:** `4bd90f0`

### Phase 7E — Graph Rewrite ✓

- [x] `graph.py` rewritten — manual main agent ReAct loop + `create_react_agent` subgraphs
- [x] `after_main_tools` conditional edge: routes directly to subgraph when `route_to` is set
- [x] `after_main_agent` conditional edge: tool calls → main_tools, else → END
- [x] `clear_route` node resets `route_to` after subgraph completes
- [x] Iteration counting scoped to main agent tools only (subgraph calls don't count)
- [x] Deleted `nodes/search_node.py`
- [x] Pipeline no longer injects system prompt (each node handles its own)
- [x] SearchIndex: index.md fallback when DB is empty
- [x] `scripts/rebuild_index.py` — repopulate DB from vault wiki frontmatter
- [x] `make rebuild-index` Makefile target
- [x] **Commit:** `586ca69`

### Phase 7F — Integration Testing

- [x] Test: greeting → direct response from MainAgent (no subgraph)
- [x] Test: vault query → MainAgent answers from vault (index.md fallback works)
- [x] Test: "ingest document X" → RequestIngest → IngestSubgraph → MainAgent reads and answers
- [~] Test: multi-document ingest — works but LLM sometimes only requests one document
- [ ] Test: AskUser interrupt propagates through subgraph and resumes correctly
- [ ] Test: large document ingestion completes full pipeline without skipping IngestDocument
- [x] Preview links signed and expiring; chat auth rejects when the API key is unset
- [ ] Test: PreviewDocument returns inline image markdown renderable in Open WebUI
- [ ] **Commit:** pending

---

## Phase 8 — End-to-end Validation

- [ ] Write `scripts/v2_smoke.py` that runs ingest on a known paperless_id via the agent
- [ ] Run against a digital PDF — confirm `wiki/documents/*.md` + images + index entry
- [ ] Run against a scanned PDF — confirm PaddleOCR was called, markdown has text
- [ ] Run a query against an ingested doc — confirm frontmatter-first reading pattern
- [ ] Run a preview request — confirm inline image renders in Open WebUI
- [ ] Verify `wiki/index.md` has correct book-style numbered entries
- [ ] Verify `wiki/log.md` has ingest log lines
- [ ] Update `CLAUDE.md` **Current Status** section
- [ ] **Commit:** pending

---

## Carry-over to later stages (not tracked here yet)

- Entity extraction + `entities/*.md` auto-upsert with wikilinks
- `lint` workflow implementation (rules TBD — see `vault/workflows/lint.md`)
- Obsidian graph tuning, vault maintenance commands
- Message summarization for long conversations (optimize `full_history` mode)
