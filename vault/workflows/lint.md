# Workflow: Lint

Runs at the end of every ingest. Checks for contradictions between the
newly ingested document and existing documents linked to the same entities.

## Steps

1. For each entity in the new document's `related:` list:
   - Read `wiki/entities/{entity-slug}.md`.
   - Collect all document wikilinks from that entity file.

2. Read each linked document's frontmatter and key facts:
   - Addresses, ID numbers, dates, amounts, account numbers.
   - Skip the document that was just ingested (already in context).

3. Compare key facts across documents. Flag if you find:
   - Address changed (old vs new).
   - ID number expired or replaced.
   - Invoice superseded by a newer one.
   - Conflicting amounts or dates for the same item.

4. If contradictions found:
   - Append to `wiki/log.md`:
     `| {YYYY-MM-DD} | paperless:{id} | lint | {short description} |`
   - Do NOT auto-edit the older document.
   - Report the contradiction to the user in your response.

5. If no contradictions found, do nothing. No log entry needed.

## Scope

Only compare facts that are clearly the same field (same entity, same
document type). Do not flag differences between unrelated documents.
