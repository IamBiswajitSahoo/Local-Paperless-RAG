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
   - Returns markdown content + image manifest.

4. Derive entities from the extracted content:
   - Correspondent (from paperless metadata).
   - People, organizations, vendors mentioned in the text.

5. For each entity, upsert `wiki/entities/{entity-slug}.md`:
   - Add a `[[wikilink]]` back to the new document.
   - Do NOT overwrite existing entity content — append the backlink.

6. Write `wiki/documents/{YYYY}-{doc-slug}.md`:
   - Include YAML frontmatter (see schema.md for keys).
   - Include extracted markdown content.
   - Set `related:` to list all entity wikilinks.

7. Update `wiki/index.md`:
   - Add entry under the correct hierarchical path.
   - Example: `Biswajit Sahoo > Aadhaar Card > [[2026-04-aadhaar-biswajit]]`

8. Append one line to `wiki/log.md`:
   - Format: `| {YYYY-MM-DD} | paperless:{id} | ingest | new doc |`

9. Call `upsert_index(...)` to update the Postgres wiki_index table.

## Error Handling

- If extraction fails, log the error and do NOT create a wiki document.
- If the PDF is unreadable after extraction, include preview image links
  in the document file instead of text content.
