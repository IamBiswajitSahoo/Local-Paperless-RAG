# Architecture Decisions (v2)

## Vault (replaces Postgres content storage)

- `raw/` is immutable — PDFs and extracted images never modified after write
- `wiki/` is LLM-maintained — markdown files with YAML frontmatter and `[[wikilinks]]`
- `schema.md` is the agent's runbook — dispatches to per-workflow instruction files
- Progressive disclosure keeps system prompt small for smaller LLMs (gemma4:26b, gpt-oss:20b)

## Database (thin presence index, rebuildable cache)

- Single `wiki_index` table — no document content, no embeddings, no sections/pages
- `search_index()` uses ILIKE with weighted scoring: title 3x, correspondent 2x, tags 1x
- Tags searched via `array_to_string` + ILIKE
- `upsert_index` uses `pg_insert(WikiIndex.__table__)` with `on_conflict_do_update`
- Vault files (frontmatter + index.md) are source of truth — DB is rebuildable via `scripts/rebuild_index.py`
- SearchIndex falls back to parsing `wiki/index.md` when DB returns no results

## Two PaddleOCR Services

- `services/paddleocr/` — custom service using PPStructureV3, returns structured markdown + raw texts. Used directly by the pipeline for table-heavy documents.
- `services/liteparse-paddleocr/` — LiteParse-compatible service, returns `{text, bbox, confidence}` per region. Used by LiteParse's `--ocr-server-url` flag.
- Both auto-detect GPU via `paddle.device.is_compiled_with_cuda()`, CPU on Mac, GPU on TrueNAS (RTX 3060)
- Dockerfiles override CPU paddlepaddle with `paddlepaddle-gpu` for CUDA 12.6

## Graph Flow (agent/graph.py) — Tool-Driven Routing

```
[entry] → main_agent ←→ main_tools (ReAct loop)
                              ↓ (route_to set by routing tool)
                         ingest_subgraph / web_subgraph
                              ↓
                         clear_route → main_agent (resume)
                              ↓ (no tool calls + route_to empty)
                             END
```

- No supervisor LLM — routing tools (`RequestIngest`, `RequestWebSearch`) set `route_to` on state
- `after_main_tools` conditional edge routes directly to subgraph when `route_to` is set
- Subgraphs use `create_react_agent` with focused tool sets and prompts
- Main agent iteration limit (10) scoped to main agent tools only — subgraph calls don't count

## Extraction Flow

1. `DownloadPaperless(id)` → save PDF to `raw/{id}-{slug}.pdf`
2. `ExtractDocument(raw_path)` → LiteParse service auto-detects digital vs scanned pages
3. Scanned pages → LiteParse delegates to PaddleOCR backend via `--ocr-server-url`
4. `IngestDocument(...)` → write markdown to `wiki/documents/{slug}.md`, upsert index, append log
