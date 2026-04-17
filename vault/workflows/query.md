# Workflow: Query

Run these steps when answering a user question about their documents.

## Steps

1. Call `search_index(query)` to find candidate documents.
   - Returns matches ranked by title (3x), correspondent (2x), tags (1x).
   - If no results → tell the user, suggest `search_paperless` to check
     for documents not yet ingested.

2. Read the matched `wiki/documents/*.md` files.
   - Start with the highest-ranked match.
   - Read only what you need to answer the question.

3. Follow `related:` wikilinks ONE hop for additional context.
   - Read linked entity files (`wiki/entities/*.md`).
   - Read linked document files if the entity backlinks are relevant.
   - Do NOT follow links beyond one hop.

4. Answer the question.
   - Cite sources using `[[wikilinks]]`.
   - Never expose raw database rows, file paths, or internal IDs.
   - If the answer requires a document not yet ingested, say so and
     offer to ingest it.

## No Results

If `search_index` returns nothing and the user's question implies a
specific document exists, call `search_paperless(query)` to check
paperless-ngx directly. If found, offer to ingest it first.
