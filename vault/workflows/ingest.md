# Workflow: Ingest

Run these steps in order when adding a new document from paperless-ngx.

## Steps

1. Call `search_index(paperless_id)` to check if already ingested.
   - If found AND `paperless_modified` has not changed → stop, already up to date.
   - If found but stale → continue (will overwrite).

2. Call `download_paperless(paperless_id)` to fetch the PDF.
   - Saves to `raw/{paperless_id}-{slug}.pdf`.
   - Returns `raw_path` and `already_present` flag.

3. Call `extract_document(raw_path)` to run classification + extraction.
   - Digital PDFs → LiteParse direct.
   - Scanned PDFs → LiteParse with PaddleOCR backend.
   - Returns markdown content + image manifest + page count.

4. Decide page splitting (see `schema.md § Page Splitting`):
   - 1-3 pages → write single `wiki/documents/{slug}.md`.
   - 4+ pages → write `wiki/documents/{slug}-page-1.md` through `-page-{N}.md`.
   - Every file gets YAML frontmatter with `summary` field.
     Write a 1-2 sentence summary covering key facts (names, IDs, dates, amounts).
     For page-split docs, each page file summarises that page's content.

5. Derive entities from the extracted content:
   - Correspondent (from paperless metadata) → primary entity.
   - People, organizations, vendors mentioned in the text → additional entities.

6. For each entity, upsert `wiki/entities/{entity-slug}.md`:
   - Add a `[[wikilink]]` back to the new document.
   - Do NOT overwrite existing entity content — append the backlink.

7. Update `wiki/index.md`:
   - Find or create the numbered entity section.
   - Find or create the document-type subsection under that entity.
   - For single-file docs: add `{N}.{M}.{K} [[{slug}]] — {summary}`.
   - For page-split docs: add a titled entry with numbered page list:
     ```
     {N}.{M}.{K} {Document Title}
       1. [[{slug}-page-1]] — {page 1 summary}
       2. [[{slug}-page-2]] — {page 2 summary}
     ```

8. Append one line to `wiki/log.md`:
   - Format: `| {YYYY-MM-DD} | paperless:{id} | ingest | {slug}, {page_count} pages |`

9. Call `upsert_index(...)` to update the Postgres wiki_index table.

## Error Handling

- If extraction fails, log the error and do NOT create a wiki document.
- If the PDF is unreadable after extraction, include preview image links
  in the document file instead of text content.
