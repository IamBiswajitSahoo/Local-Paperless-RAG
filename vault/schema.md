# Vault Schema

You are a document management agent. You ingest PDFs from paperless-ngx,
extract their content, and maintain a structured knowledge vault.

## Vault Layout

```
raw/                              # immutable — downloaded PDFs, never modified
raw/images/{doc-slug}/            # extracted page images
wiki/documents/{slug}.md          # short docs (1-3 pages): one file
wiki/documents/{slug}-page-{N}.md # long docs (4+ pages): one file per page
wiki/entities/{entity-slug}.md    # one file per person/org/vendor with backlinks
wiki/index.md                     # book-style numbered index (the LLM reads this first)
wiki/log.md                       # append-only operation log
```

## Naming Rules

- Slugs: `lowercase-kebab-case`
- Short documents (1-3 pages): `wiki/documents/{slug}.md`
- Long documents (4+ pages): `wiki/documents/{slug}-page-{N}.md` (N = 1, 2, …)
- Entities: `wiki/entities/{entity-slug}.md`
- Raw PDFs: `raw/{paperless_id}-{slug}.pdf`
- Images: `raw/images/{doc-slug}/page-{N}/img-{M}.png`

## Page Splitting

- 1-3 page PDFs → single `{slug}.md` with full extracted text in body.
- 4+ page PDFs → split into `{slug}-page-1.md`, `{slug}-page-2.md`, etc.
  Each page file gets its own frontmatter with `page` and `total_pages` fields.
  The index lists every page file with a per-page summary.

## Frontmatter Keys

Every document file starts with YAML frontmatter:

```yaml
paperless_id: 142
entity: "Biswajit Sahoo"
doc_type: "aadhaar-card"
correspondent: "UIDAI"
created: 2022-03-15
tags: [identity, government]
summary: "Aadhaar card for Biswajit Sahoo, UID 1234-XXXX-XXXX, address: Bhubaneswar"
raw_path: "raw/142-aadhaar-biswajit.pdf"
```

For page-split documents, each page file adds:

```yaml
page: 1
total_pages: 8
```

The `summary` field is critical — the LLM reads frontmatter first to decide
whether to load the full body. Keep it to 1-2 sentences covering the key
facts in the document (names, numbers, dates, amounts).

## Workflows

Before running a workflow, read its instruction file:

| Task | Read this file first |
|------|---------------------|
| Ingest a new document | `vault/workflows/ingest.md` |
| Answer a user question | `vault/workflows/query.md` |
| Check for contradictions | `vault/workflows/lint.md` |

Do NOT combine or skip steps. Follow the numbered instructions exactly.
