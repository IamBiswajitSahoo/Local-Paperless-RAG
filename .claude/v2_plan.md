# PaperlessRAG v2 — Architecture Restructure Plan

## Topic

Restructure PaperlessRAG with a major breaking change: replace the current extraction pipeline with **LiteParse**-based PDF parsing, shift document storage from Postgres to an **Obsidian-style 3-layer vault** (`raw/` immutable source PDFs, `wiki/` LLM-generated markdown with hierarchical indexing and backlinks, and a schema config for ingest/query/lint workflows), and maintain a lazy-loaded local cache of LiteParse documentation.

This is a **guide-along project** — Claude provides step-by-step guidance; the user writes the code. Scope of Phase 4 Stage 1: planning + the search→download→extract workflow and the 5 core functions (`search_paperless`, `download_paperless`, `classify_pdf`, `extract_digital_pdf`, `extract_scanned_pdf`).

---

## Skeleton

- [x] 1. Archive affected codebase folders and document what's being replaced
- [x] 2. Set up LiteParse documentation cache (lazy-load pattern for `docs/liteparse.md`)
- [x] 3. Design the 3-layer vault structure (`raw/`, `wiki/`, schema config) with directory conventions and metadata frontmatter
- [x] 4. Plan the revised extraction flow (classify → extract via LiteParse with local PaddleOCR service on TrueNAS)
- [ ] 5. Agent tool implementation (supersedes original 5–6) — 16 tools across 6 modules (5A–5F)
- [x] 7. Outline ingest/query/lint workflows that the schema config will govern
- [x] 8. Map the database's new role (thin index only, no document content) and migration strategy

---

## 1. Archive affected codebase folders

**Why.** The new pipeline is a breaking change, not an incremental edit. You want the old extraction stack (LLaVA vision, sectioner, embedding, ocr service, raw PaddleOCR in-process) intact as a read-only reference: old failure modes, prompts, and heuristics will come up again during the rewrite, and re-deriving them from `git log` is slower than `ls archive/`. Archiving also stops the new code from accidentally importing old modules while you refactor — a real risk when module names overlap.

**Steps.**
- Create `/Users/biswajit/_Work/PersonalProjects/AI/PaperlessRAG/archive/2026-04-17-pre-liteparse/`.
- Move (not copy) the folders you're about to gut: `pipelines/extraction/` (entire folder — `digital.py`, `scanned.py`, `ocr.py`, `vision.py`, `embedding.py`, `sectioner.py`, `router.py`, `models.py`), and the parts of `pipelines/store/document_store.py` + `pipelines/store/models.py` that store page/section content.
- Add `archive/README.md` with a table: original path → reason archived → replacement (even if "TBD"). This is the map future-you needs.
- Add `archive/` to `.gitignore`? **Decision point:** *no* — commit it. Git is already storage; duplicating in `.gitignore` hides the reference from grep/IDE. If size is a concern, archive *paths* in a markdown note and rely on `git show` to retrieve.
- **Do not** archive `paperless/client.py`, `agent/graph.py`, `agent/state.py`, `main.py`, or the 5 keeper functions — those stay live and get surgically modified.

---

## 2. Set up LiteParse documentation cache

**Why.** LiteParse is new and fast-moving; the model's training data won't cover it. You don't want to re-fetch `https://developers.llamaindex.ai/liteparse/` on every question, and you don't want to dump the whole site into context either. A local markdown cache with a lazy-fill discipline keeps context small *and* accumulates a project-specific reference over time — the exact sections you hit become the durable knowledge.

**Steps.**
- Create `/Users/biswajit/_Work/PersonalProjects/AI/PaperlessRAG/docs/liteparse.md` with an empty TOC skeleton: `## Installation`, `## Parse API`, `## OCR backend config`, `## Output schema`, `## Image handling`, `## Errors & limits`.
- Add a one-line contract at the top: *"Cache of https://developers.llamaindex.ai/liteparse/. Grow lazily — fetch on miss, append section, never overwrite."*
- Codify the lookup rule in `CLAUDE.md` under a new `## LiteParse docs` heading so every future session follows it: (1) grep `docs/liteparse.md` first; (2) if absent, `WebFetch` the URL, extract the relevant section + one level of adjacent context, append; (3) cite the anchor you pulled from in the appended block.
- **Decision point:** do you want a single flat `liteparse.md` or a folder `docs/liteparse/*.md` split by topic? Start flat — easier to grep. Split only when the file passes ~500 lines.

---

## 3. Design the 3-layer vault structure

**Why.** This is the architectural backbone. The vault is what makes the system a "knowledge compiler" rather than a search index — `raw/` is the source of truth (never mutated), `wiki/` is the compiled artifact (LLM-maintained), and the schema is the *compiler spec*. Getting the conventions right now prevents link rot and duplicate entities later.

**Steps.**
- Pick the vault root. **Decision point:** inside the repo (`./vault/`) vs. outside (`/mnt/vault/`). Outside is right — the vault is *data*, not code; Docker mounts it as a volume, Obsidian opens it directly, and `git` on the repo stays clean. Put the path in `.env` as `VAULT_ROOT`.
- Lay out the tree:
  ```
  $VAULT_ROOT/
  ├── raw/                    # immutable PDFs, named {paperless_id}-{slug}.pdf
  ├── raw/images/{doc_slug}/page-{N}/img-{M}.png
  ├── wiki/
  │   ├── index.md            # master catalog, hierarchical bullets with [[wikilinks]]
  │   ├── log.md              # append-only: date | doc_id | action | reason
  │   ├── entities/           # one .md per person/org/vendor
  │   └── documents/          # one .md per ingested doc, with frontmatter
  └── schema.md               # the "CLAUDE.md for Ollama"
  ```
- Lock naming: slugs are `lowercase-kebab`; document files `documents/{YYYY}-{doc_slug}.md`; entity files `entities/{entity-slug}.md`. Frontmatter keys: `paperless_id`, `doc_type`, `correspondent`, `created`, `ingested_at`, `raw_path`, `image_dir`, `tags`, `related` (list of wikilinks).
- **Decision point:** where do images live — inside `raw/images/` (parallel to the PDF) or `wiki/attachments/`? Put them in `raw/images/`: images are extracted *from* the raw PDF and are as immutable as the PDF itself; `wiki/` stays LLM-owned.

---

## 4. Plan the revised extraction flow

**Why.** LiteParse replaces PyMuPDF + PaddleOCR + LLaVA + sectioner as one call. But LiteParse's OCR needs a backend, and you want that backend to be *your* PaddleOCR service on TrueNAS (RTX 3060) — not a cloud LlamaParse key, not a CPU fallback. The flow you design here is the contract between the agent and the GPU box.

**Steps.**
- Map the new pipeline end-to-end on paper before any code: `paperless_id` → `download_paperless` (bytes) → write to `raw/{id}-{slug}.pdf` → `classify_pdf` (digital/scanned/mixed) → `extract_digital_pdf` *or* `extract_scanned_pdf` (both now thin wrappers over LiteParse) → markdown + image manifest → writer into `wiki/documents/...md`.
- Stand up the PaddleOCR service separately. **Decision point:** expose it as (a) HTTP (FastAPI on TrueNAS, JSON in/out), (b) gRPC, or (c) shared volume drop-zone. Pick HTTP — simplest, debuggable with curl, LiteParse's custom-OCR hook expects a callable that returns text, and a thin HTTP client satisfies that. Define the endpoint now: `POST /ocr` with `multipart image` → `{ "text": str, "boxes": [...] }`.
- Document the service contract in `docs/paddleocr-service.md` before writing either side — request/response schema, timeout, GPU memory budget, healthcheck path.
- For digital PDFs: LiteParse gives you markdown directly; extract images via PyMuPDF *only* and save to `raw/images/{slug}/page-{N}/img-{M}.png`. For scanned PDFs: LiteParse calls your PaddleOCR HTTP endpoint per page. **No LLaVA** — images are saved as files and referenced in markdown as `![page 2 img 1](../raw/images/.../img-1.png)`.
- Cap the markdown size per doc (**decision point**: 50KB? 200KB?) and split across `documents/{slug}/part-N.md` if exceeded, linked from the parent `documents/{slug}.md`.

---

## 5. Agent Tool Implementation (supersedes original phases 5–6)

**Why.** The v1 `paperless_tools.py` bundles search, download, extract, and index into two megatools that import archived modules — it's fully broken. The v2 architecture needs 15 granular tools organized by domain, matching the vault workflows. Each tool does one thing: the agent composes them via ReAct steps (`SearchIndex → SearchPaperless → DownloadPaperless → ExtractDocument → Write → UpsertIndex`).

**Implementation reference:** `docs/tool-patterns.md` — patterns extracted from Claude Code's TypeScript tools (path scoping, staleness guards, edit algorithm, grep modes, ToolSearch scoring, shared utilities). Read this before building any tool module.

**Tool architecture.** All tools are LangGraph `@tool` functions in `pipelines/agent/tools/`, grouped into 6 modules:

| Module | Tools | Purpose |
|--------|-------|---------|
| `file_tools.py` | `Read`, `Write`, `Edit`, `Glob`, `Grep` | Generic vault file I/O, scoped to `$VAULT_ROOT` |
| `vault_tools.py` | `ReadFrontmatter`, `WriteFrontmatter` | YAML frontmatter parsing/writing without touching body |
| `index_tools.py` | `SearchIndex`, `UpsertIndex` | Postgres `wiki_index` thin presence index |
| `paperless_tools.py` | `SearchPaperless`, `DownloadPaperless` | Paperless-ngx API (search hits, PDF download) |
| `extraction_tools.py` | `ExtractDocument` | LiteParse service + PaddleOCR backend via `PdfParser` protocol |
| `utilities.py` | `Bash`, `WebFetch`, `ToolSearch` | Shell, HTTP fetch (Crawl4AI), tool discovery. `WebSearch` deferred |

**Key decisions:**
- Tools return structured data (dicts/lists), not formatted strings
- File tools are scoped to `$VAULT_ROOT` — no arbitrary filesystem access
- `ExtractDocument` returns markdown in memory; writing to vault is a separate tool call
- `classify_pdf` dropped — LiteParse auto-detects digital vs scanned pages internally
- `DownloadPaperless` is idempotent by default (`force=True` to re-download)
- `WebFetch` proxied through Crawl4AI on TrueNAS; `WebSearch` deferred (no workflow needs it)
- Extraction uses **protocol pattern**: `PdfParser` protocol in `pipelines/extraction/protocol.py`, concrete `LiteParseParser` HTTP client in `pipelines/extraction/liteparse.py`, factory in `pipelines/extraction/__init__.py` reads `PARSE_BACKEND` env var. Swap parser by deploying a new service + changing the env var — zero changes to tool code.
- LiteParse runs as a **separate FastAPI service** (`services/liteparse/`) — Python server wrapping the `liteparse` Python package (which shells out to the Node `lit` CLI). Dockerfile installs Node.js + `@llamaindex/liteparse` alongside Python. Same pattern as `services/liteparse-paddleocr/`.
- Service contract: `POST /parse` (multipart PDF upload) → `{text, pages, page_count, method}`, `GET /health` → `{status, device}`. The service configures OCR internally via `PADDLEOCR_URL` env var passed to `LiteParse(ocr_server_url=...)`.
- `LITEPARSE_URL` env var points the main app at the LiteParse service (e.g. `http://192.168.29.3:8200`)

**Implementation phases:** 5A (file) → 5B (vault) → 5C (index) → 5D (paperless) → 5E (extraction) → 5F (utilities) → 5G (wiring). See `v2_progress_tracker.md` for the detailed checklist.

---

## 7. Outline ingest/query/lint workflows

**Why.** The schema file (`$VAULT_ROOT/schema.md`) is what makes the LLM behave consistently across sessions. It's the *runbook* that gets prepended to every Ollama call — analogous to `CLAUDE.md` for Claude Code. Without explicit workflows, the LLM will invent paths, forget log entries, and duplicate entities.

**Steps.** Draft `schema.md` with exactly three workflow sections:

- **ingest(paperless_id)** — (1) `search_index` for duplicate; (2) `download_paperless`; (3) `extract_document`; (4) derive entities (correspondent, people named in content, products); (5) for each entity, upsert `entities/{slug}.md` with a backlink to the new document; (6) write `documents/{slug}.md` with frontmatter + content + `related:` wikilinks; (7) update `index.md` under the correct hierarchical path (e.g., `Biswajit Sahoo > Aadhaar Card > [[documents/2026-04-aadhaar-biswajit]]`); (8) append one line to `log.md`: `2026-04-17 | paperless:42 | ingest | new doc`.
- **query(user_question)** — (1) `search_index` (DB) for candidate doc_ids; (2) read their `documents/*.md`; (3) follow `related:` wikilinks one hop for context; (4) answer citing wikilinks, never raw DB rows.
- **lint(doc_slug)** — on ingest of a *related* doc, re-read the existing entity's documents and flag contradictions (old address vs. new address, expired ID numbers, superseded invoices). Emit `log.md` entries tagged `lint:` with the contradiction; do not auto-edit the older doc — surface it to the user.
- **Decision point:** should `lint` run synchronously inside `ingest`, or as a separate deferred pass? Synchronously for now — keeps the workflow linear and matches your "compile" metaphor. Move it async only if ingest latency becomes a problem.

---

## 8. Map the database's new role

**Why.** Postgres was the content store; now it's a *presence index*. Its only job is answering "has paperless_id N been ingested, and if so where's its markdown file?" fast enough that the agent can skip `search_paperless` on repeat queries. Embeddings, page text, sections, image descriptions — all gone from the DB.

**Steps.**
- New single table `wiki_index`:
  ```
  paperless_id       INT PK
  slug               TEXT
  title              TEXT
  doc_type           TEXT
  correspondent      TEXT
  tags               TEXT[]
  raw_path           TEXT
  wiki_path          TEXT            -- relative to $VAULT_ROOT
  ingested_at        TIMESTAMPTZ
  paperless_modified TIMESTAMPTZ     -- for staleness detection
  ```
- Drop `documents.summary`, `documents.page_count` duplication, the `sections` table, the `pages` table, and the `vector(768)` columns. Search in the new world is SQL ILIKE on title/tags/correspondent + full-text on the *wiki* files, not on DB content.
- Migration path. **Decision point:** (a) write a `002_vault_migration.sql` that drops tables and reshapes `documents`, run against a fresh DB; (b) export current DB content to `wiki/` first, then migrate. Pick (a) — current content was extracted with the *old* pipeline whose quality you're explicitly rejecting; re-ingesting through LiteParse is the point of the rewrite. Keep the old DB as a dump file in `archive/` for retrieval if ever needed.
- Add a tool `search_index(query)` that hits `wiki_index` only, returning `(paperless_id, wiki_path)` hits. This is step 1 of both `ingest` and `query` workflows.

---

## Sequence (dependency order)

- **Serial, must be first:** 1 (archive) → 2 (docs cache) → 3 (vault layout) → 8 (DB schema).
- **Parallel after 3+8:** 4 (extraction flow design) ‖ 7 (schema.md draft). These are both design docs and don't block each other.
- **Depends on 4:** PaddleOCR HTTP service on TrueNAS (sub-task of 4) — can be built in parallel with 5 once the contract is fixed.
- **Last:** 5 (tool refactor) and 6 (function signatures locked) — these are the code changes that consume everything above.

---

## Next checkpoint (end of Phase 4 Stage 1)

You will have:
- `archive/` populated
- `docs/liteparse.md` + `docs/paddleocr-service.md` + `docs/core-functions.md` written
- vault tree created at `$VAULT_ROOT`
- empty `schema.md` draft
- new `wiki_index` table migrated
- PaddleOCR HTTP service running on TrueNAS
- the 5 keeper functions re-implemented against LiteParse

— enough to run `search_paperless → download_paperless → extract_document` end-to-end and see a real `wiki/documents/*.md` file appear.

**Remaining for later stages:** `index.md` auto-maintenance logic, entity extraction + `entities/*.md` auto-upsert, the `lint` workflow contradiction detector, Obsidian graph tuning, and the agent-side swap from the current 3 tools to `search_index / search_paperless / download_paperless / extract_document / read_wiki`.

---

## 9. Tool-Driven Routing (supersedes single ReAct loop)

**Why.** The single ReAct loop with one monolithic system prompt fails on ingestion for large documents. After `ExtractDocument` returns a big markdown payload, gemma4:26b loses track of the mandatory `IngestDocument` call — the competing query instructions and large tool set cause "lost in the middle" degradation. Stricter prompt wording was tried and didn't reliably fix it. The root cause is architectural: one prompt trying to govern two fundamentally different workflows (read-only query vs. multi-step stateful ingestion).

**Pattern.** Tool-driven conditional routing — the main agent's tool choices trigger transitions to focused subgraphs via conditional edges on `AgentState`. No supervisor LLM call; the agent *is* the router through the tools it picks. Routing signals are lightweight tool calls (`RequestIngest`, `RequestWebSearch`) that set state flags and hand off to a subgraph with its own prompt and tool set. Each subgraph is a `create_react_agent` with a focused tool set. When the subgraph completes, control returns to the main agent which can answer the user.

**Rejected alternative:** Supervisor pattern (`langgraph-supervisor`). Adds an extra LLM classification call on every turn, more moving parts, and the intent is already expressed by the tool the agent picks. Supervisor is better when intent is ambiguous and tool selection can't disambiguate, or when there are many agents that need orchestration. With 2-3 clear subgraphs, tool-driven routing is simpler and faster.

### Graph topology

```
User → MainAgent (query tools bound)
           │
           ├─ tools_condition → query_tool_node → MainAgent (normal ReAct loop)
           │
           ├─ RequestIngest called → route_after_tools →
           │     IngestSubgraph (ingest tools, focused prompt)
           │         → set ingestion_done=True → MainAgent → answer user
           │
           ├─ RequestWebSearch called → route_after_tools →
           │     WebSubgraph (web tools, focused prompt)
           │         → set web_done=True → MainAgent → answer user
           │
           └─ no tool calls → END (direct text response)
```

### State design

```python
class AgentState(TypedDict):
    messages: Annotated[list[BaseMessage], operator.add]
    route_to: str           # "" | "ingest" | "web" — set by routing edge, cleared after subgraph
```

The `route_to` field is the routing signal. Routing tools (`RequestIngest`, `RequestWebSearch`) are thin wrappers that return a confirmation message to the LLM and set `route_to` via a `Command(update=...)`. The conditional edge after `query_tool_node` checks `route_to`:
- `""` → back to `MainAgent` (normal ReAct loop)
- `"ingest"` → `IngestSubgraph`
- `"web"` → `WebSubgraph`

### Routing tools

These are NOT real tools that do work — they're intent signals that trigger graph transitions.

| Tool | Sets `route_to` | Parameters | When to call |
|------|-----------------|------------|--------------|
| `RequestIngest` | `"ingest"` | `paperless_id: int`, `reason: str` | SearchIndex found no vault entry, or user explicitly asks to ingest |
| `RequestWebSearch` | `"web"` | `query: str`, `reason: str` | Query not answerable from vault, needs external information |

The main agent prompt instructs the LLM to call these tools when it determines the query needs routing. The `reason` parameter helps the subgraph understand the context.

### Tool distribution

| Node | Eager Tools | Deferred (via ToolSearch + CallTool) | Prompt Focus |
|------|-------------|--------------------------------------|--------------|
| **MainAgent** | SearchIndex, Read, ReadFrontmatter, Grep, Glob, SearchPaperless, PreviewDocument, RequestIngest, RequestWebSearch, AskUser, ToolSearch, CallTool | Bash | "Answer from vault. SearchIndex first, SearchPaperless second. Read-only — never download or write. If document not in vault, call RequestIngest. If external info needed, call RequestWebSearch." |
| **IngestSubgraph** | DownloadPaperless, ExtractDocument, IngestDocument, SearchIndex, AskUser | Read, ReadFrontmatter | "Download, extract, ingest. Pipeline: DownloadPaperless → ExtractDocument → IngestDocument. NEVER exit before IngestDocument completes." |
| **WebSubgraph** | WebFetch, AskUser | — | "Fetch external information to answer the query. Summarize findings." |

### PreviewDocument tool

Returns a markdown image URL for inline rendering in Open WebUI. Does not fetch the image — the existing HTTP endpoint (`GET /preview/{doc_id}/{page_num}` in `main.py`) does the heavy lifting when the browser requests it.

- **Input:** `doc_id: int`, `page_num: int = 0`
- **Output:** `{url, markdown}` — markdown is `![Page {page_num} of document {doc_id}]({base_url}/preview/{doc_id}/{page_num})`
- **Base URL:** derived per-request via `context.get_preview_base_url()` (already implemented)
- **Node:** MainAgent only (read-only operation)

### Why this solves the problem

1. **Zero extra LLM calls for routing** — the intent is implicit in the tool the agent picks. No supervisor classification step on every turn.
2. **Focused subgraph prompts** — IngestSubgraph's prompt only describes the ingest pipeline. No competing query instructions to distract the LLM after a large extraction result.
3. **Smaller tool sets per subgraph** — IngestSubgraph sees 5 tools instead of 17. Can't "just answer" because it doesn't have Read/Grep for arbitrary vault browsing.
4. **Mandatory completion is structurally enforced** — IngestSubgraph's tool set makes download→extract→ingest the only viable path.
5. **Same LLM, no extra cost** — all nodes use the same `ChatOllama(model="gemma4:26b")` instance with different `bind_tools()` calls.
6. **Scales naturally** — adding web search (or any future subgraph) is just another routing tool + subgraph, not a supervisor rule.

### Implementation sketch

```python
from langgraph.graph import END, StateGraph
from langgraph.prebuilt import create_react_agent, ToolNode, tools_condition

model = get_llm(thinking=True)

# Main agent — query-focused with routing tools
main_agent = create_react_agent(
    model=model,
    tools=MAIN_TOOLS,          # SearchIndex, Read, Grep, ..., RequestIngest, RequestWebSearch
    name="main_agent",
    prompt=MAIN_SYSTEM_PROMPT,
)

# Ingest subgraph — focused pipeline
ingest_subgraph = create_react_agent(
    model=model,
    tools=INGEST_TOOLS,        # DownloadPaperless, ExtractDocument, IngestDocument, SearchIndex, AskUser
    name="ingest_agent",
    prompt=INGEST_SYSTEM_PROMPT,
)

# Web subgraph — external search
web_subgraph = create_react_agent(
    model=model,
    tools=WEB_TOOLS,           # WebFetch, AskUser
    name="web_agent",
    prompt=WEB_SYSTEM_PROMPT,
)

def route_after_main(state: AgentState) -> str:
    route = state.get("route_to", "")
    if route == "ingest":
        return "ingest_subgraph"
    elif route == "web":
        return "web_subgraph"
    return END

def clear_route(state: AgentState) -> dict:
    return {"route_to": ""}

graph = StateGraph(AgentState)
graph.add_node("main_agent", main_agent)
graph.add_node("ingest_subgraph", ingest_subgraph)
graph.add_node("web_subgraph", web_subgraph)
graph.add_node("clear_route", clear_route)

graph.set_entry_point("main_agent")
graph.add_conditional_edges("main_agent", route_after_main)
graph.add_edge("ingest_subgraph", "clear_route")
graph.add_edge("web_subgraph", "clear_route")
graph.add_edge("clear_route", "main_agent")

app = graph.compile(checkpointer=checkpointer)
```

### Design decisions

1. **Routing tools as intent signals.** `RequestIngest` and `RequestWebSearch` are thin tools that set `route_to` on state and return a confirmation string. They don't do real work — the subgraph does. This keeps the routing mechanism simple and testable.

2. **AskUser interrupt propagation.** `interrupt()` propagates up through subgraphs in LangGraph. Each subgraph is compiled as a **subgraph node** (not a plain function node), so the checkpointer automatically routes `Command(resume=...)` back to the interrupted subgraph.

3. **Query-then-ingest fallback.** MainAgent searches vault, finds nothing, calls `RequestIngest(paperless_id, reason="not in vault")` → IngestSubgraph runs the full pipeline → control returns to MainAgent → answers the user's original query from the now-ingested document.

4. **Explicit ingest requests.** User says "download and ingest document 42" → MainAgent calls `RequestIngest(paperless_id=42, reason="user requested")` → same IngestSubgraph path. No separate intent classification needed.

5. **Max iterations.** MainAgent: 10 (search + read cycles). IngestSubgraph: 20 (download + extract + ingest is 3 minimum, but retries and AskUser add steps). WebSubgraph: 5. Iteration limits are set via `create_react_agent(recursion_limit=...)`.

6. **General chat.** No separate GeneralAgent node. If the user sends a greeting or general question, MainAgent responds directly without tool calls → `route_after_main` returns END. One fewer node in the graph.

### Files to change

- `pipelines/agent/state.py` — add `route_to` field
- `pipelines/agent/tools/routing_tools.py` — new file: `RequestIngest`, `RequestWebSearch`
- `pipelines/agent/tools/paperless_tools.py` — add `PreviewDocument`
- `pipelines/agent/tools/__init__.py` — define `MAIN_TOOLS`, `INGEST_TOOLS`, `WEB_TOOLS`
- `pipelines/agent/prompts/` — split into `main.py`, `ingest.py`, `web.py` (3 files, not 4)
- `pipelines/agent/graph.py` — rewrite with conditional routing + subgraphs
- `pipelines/agent/nodes/search_node.py` — remove (replaced by `create_react_agent`)
- **Files unchanged:** all tool implementations, `pipelines/main.py`, `pipelines/pipelines/paperless_rag_pipeline.py`

### Sequence

1. Extend `AgentState` with routing fields
2. Implement routing tools (`RequestIngest`, `RequestWebSearch`)
3. Implement `PreviewDocument` tool
4. Split prompts into `main.py`, `ingest.py`, `web.py`
5. Define per-node tool groups in `tools/__init__.py`
6. Rewrite `graph.py` with conditional routing + `create_react_agent` subgraphs
7. Remove `search_node.py`
8. Test: greeting → direct response (no subgraph)
9. Test: vault query → MainAgent answers from vault
10. Test: "ingest document X" → RequestIngest → IngestSubgraph → MainAgent confirms
11. Test: query-not-in-vault → RequestIngest fallback → IngestSubgraph → MainAgent answers
12. Test: AskUser interrupt propagates through subgraph and resumes correctly
13. Test: large document ingestion completes full pipeline without skipping IngestDocument
14. Test: PreviewDocument returns inline image markdown
