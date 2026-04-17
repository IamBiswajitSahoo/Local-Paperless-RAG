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
- [ ] 5. Refactor `search_paperless` and `download_paperless` to integrate with the new vault + PaddleOCR discovery
- [ ] 6. Define the 5 core functions — signatures and responsibilities in the new architecture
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

## 5. Refactor `search_paperless` and `download_paperless`

**Why.** Today `search_paperless` does three jobs — search, download, extract, index — and returns a giant string of page content. In the new world, those are separate tools with different side effects: search hits paperless, download writes to `raw/`, extract writes to `wiki/`. Separating them also gives the agent cleaner ReAct steps (search → pick → download → extract) instead of one megatool.

**Steps.**
- Split `search_paperless` into two tools: `search_paperless(query)` → returns hits only (id, title, tags, created) as a compact list; `download_paperless(paperless_id)` → fetches bytes, writes to `$VAULT_ROOT/raw/{id}-{slug}.pdf`, returns `{raw_path, already_present: bool}`. No extraction inside download.
- Add a third tool `extract_document(raw_path)` that runs the LiteParse flow from point 4 and writes to `wiki/documents/...`. This is the new verb the agent calls after download.
- Update the index-check order: before calling `search_paperless`, the agent should call `search_index` (new thin DB lookup, point 8) to see if the doc is already in the wiki. If yes → skip straight to reading `wiki/documents/{slug}.md`.
- **Decision point:** should `download_paperless` be idempotent (no-op if file exists) or always re-download? Idempotent by default, with a `force=True` param for when the paperless-side content has changed (detect via `modified` timestamp).
- Keep `classify_pdf` as a pure byte-in / enum-out helper — same signature as today. It's called by `extract_document`, not exposed as an agent tool.

---

## 6. Define the 5 core functions — signatures and responsibilities

**Why.** These 5 survive the rewrite; everything around them changes. Locking their signatures now makes the refactor a local edit rather than a cascading one — the agent-side contract stays stable while the internals swap from PyMuPDF/PaddleOCR-in-process to LiteParse + remote PaddleOCR.

**Steps.** Write these contracts into `docs/core-functions.md` before touching code:

| Function | Signature | Side effects | Notes |
|---|---|---|---|
| `search_paperless(query: str) -> list[PaperlessHit]` | pure — HTTP to paperless | none | returns metadata only; no content |
| `download_paperless(paperless_id: int, force: bool=False) -> DownloadResult` | writes `$VAULT_ROOT/raw/{id}-{slug}.pdf` | idempotent unless `force` | |
| `classify_pdf(pdf_bytes: bytes) -> tuple[DocType, dict[int, DocType]]` | pure | | same as today, keep as-is |
| `extract_digital_pdf(pdf_bytes, image_dir: Path) -> ExtractResult` | writes images to `image_dir` | | wraps LiteParse digital mode + PyMuPDF image dump |
| `extract_scanned_pdf(pdf_bytes, image_dir: Path) -> ExtractResult` | writes images, calls remote PaddleOCR | | wraps LiteParse with custom OCR hook pointing at `PADDLEOCR_URL` |

- `ExtractResult` is a new Pydantic model: `{markdown: str, pages: list[PageMeta], images: list[ImageRef]}`. It replaces the old `ExtractedPage` list. No embeddings, no summaries — that's downstream.
- **Decision point:** should `extract_*` return markdown in memory or write directly to `wiki/`? Return in memory. Writing to the vault is a separate concern (a `vault_writer` function) so extraction stays testable without a vault.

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
