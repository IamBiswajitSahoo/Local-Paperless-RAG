# Workflow: Query

Run these steps when answering a user question about their documents.

## Steps

1. Call `search_index(query)` to find candidate documents.
   - Returns matches ranked by title (3x), correspondent (2x), tags (1x).
   - If no results → tell the user, suggest `search_paperless` to check
     for documents not yet ingested.

2. Read `wiki/index.md` and scan for entries matching the search results.
   - Use the index summaries to decide which documents are relevant.
   - This avoids loading full document bodies unnecessarily.

3. For relevant documents, read frontmatter first (not the full file).
   - The `summary` field tells you whether this document answers the question.
   - Only read the full body if the frontmatter confirms relevance.
   - For page-split documents, use the per-page summaries in `index.md`
     to load only the pages you need — never load all pages at once.

4. Follow entity backlinks ONE hop for additional context.
   - Read linked entity files (`wiki/entities/*.md`).
   - Check backlinked documents if the entity context is relevant.
   - Do NOT follow links beyond one hop.

5. Answer the question.
   - Cite sources using `[[wikilinks]]`.
   - Never expose raw database rows, file paths, or internal IDs.
   - If the answer requires a document not yet ingested, say so and
     offer to ingest it.

## No Results

If `search_index` returns nothing and the user's question implies a
specific document exists, call `search_paperless(query)` to check
paperless-ngx directly. If found, offer to ingest it first.
