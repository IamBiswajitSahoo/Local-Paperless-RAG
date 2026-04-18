# Architecture Decisions (v2)

## Vault (replaces Postgres content storage)

- `raw/` is immutable — PDFs and extracted images never modified after write
- `wiki/` is LLM-maintained — markdown files with YAML frontmatter and `[[wikilinks]]`
- `schema.md` is the agent's runbook — dispatches to per-workflow instruction files
- Progressive disclosure keeps system prompt small for smaller LLMs (gemma4:26b, gpt-oss:20b)

## Database (thin presence index)

- Single `wiki_index` table — no document content, no embeddings, no sections/pages
- `search_index()` uses ILIKE with weighted scoring: title 3x, correspondent 2x, tags 1x
- Tags searched via `array_to_string` + ILIKE
- `upsert_index` uses `pg_insert(WikiIndex.__table__)` with `on_conflict_do_update`

## Two PaddleOCR Services

- `services/paddleocr/` — custom service using PPStructureV3, returns structured markdown + raw texts. Used directly by the pipeline for table-heavy documents.
- `services/liteparse-paddleocr/` — LiteParse-compatible service, returns `{text, bbox, confidence}` per region. Used by LiteParse's `--ocr-server-url` flag.
- Both auto-detect GPU via `paddle.device.is_compiled_with_cuda()`, CPU on Mac, GPU on TrueNAS (RTX 3060)
- Dockerfiles override CPU paddlepaddle with `paddlepaddle-gpu` for CUDA 12.6

## Graph Flow (agent/graph.py)

```
agent_node ←→ tool_node (ReAct loop)
     ↓
    END (when LLM responds without tool calls)
```

## Extraction Flow (planned, not yet implemented)

1. `DownloadPaperless(id)` → save PDF to `raw/{id}-{slug}.pdf`
2. `classify_pdf(bytes)` → digital/scanned/mixed (internal helper)
3. Digital → LiteParse direct; Scanned → LiteParse + PaddleOCR backend
4. Write markdown to `wiki/documents/{slug}.md` (or page-split files for 4+ pages)
5. Upsert entities, update index.md, append log.md
