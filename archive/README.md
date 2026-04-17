# Archive

Pre-v2 code preserved as read-only reference during the LiteParse rewrite.

## v1/ — Original Extraction Pipeline + CLAUDE.md

`v1/CLAUDE.md` — snapshot of project instructions before the v2 rewrite. Contains
the original project structure, architecture decisions, bug patterns, and code
conventions from the v1 pipeline. Reference this when you need context on how
things worked before the vault/LiteParse restructure.

| Original Path | What It Did | Replacement |
|---|---|---|
| `pipelines/extraction/digital.py` | PyMuPDF text + image extraction + vector diagram rasterization | LiteParse digital mode |
| `pipelines/extraction/scanned.py` | pdf2image + PaddleOCR in-process | LiteParse + remote PaddleOCR HTTP service |
| `pipelines/extraction/ocr.py` | PaddleOCRService singleton (PPStructureV3, GPU auto-detect) | Remote PaddleOCR HTTP service on TrueNAS |
| `pipelines/extraction/vision.py` | LLaVA image descriptions via Ollama | Removed — images saved as files, referenced in markdown |
| `pipelines/extraction/embedding.py` | nomic-embed-text embeddings via Ollama | Removed — no embeddings in v2 |
| `pipelines/extraction/sectioner.py` | TOC → LLM boundaries → fixed groups, image-enriched summaries | Removed — LiteParse produces markdown directly |
| `pipelines/extraction/router.py` | Image-coverage classification + LLM legibility check | `classify_pdf` kept as standalone helper |
| `pipelines/extraction/models.py` | ExtractedPage + SectionInfo Pydantic models | `ExtractResult` Pydantic model |
| `pipelines/store/document_store.py` | CRUD + SQL ILIKE search + batched page commits (copy — original still live) | Rewritten for thin `wiki_index` table |
| `pipelines/store/models.py` | ORM: Document, Section, Page with Vector(768) (copy — original still live) | Rewritten — single `wiki_index` model |
