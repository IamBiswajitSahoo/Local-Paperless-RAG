# Workflow: Lint

Check for contradictions or stale information between documents belonging
to the same entity. Specific rules will be defined once the RAG pipeline
is in use and real document patterns emerge.

## Steps

1. **Identify scope** — determine which entity's documents to compare.

2. **Load documents incrementally** — read frontmatter summaries first;
   only load full bodies for documents that share overlapping facts.
   Never load all related documents at once (context window constraint).

3. **Compare key facts** — look for conflicts in fields like addresses,
   ID numbers, dates, amounts, or account numbers across documents of
   the same entity and document type.

4. **Report findings** — if contradictions found, append to `wiki/log.md`
   and report to the user. Do NOT auto-edit any document.

## Rules (TBD)

Placeholder — linting rules will be added here as patterns emerge from
real document ingestion and query usage.
