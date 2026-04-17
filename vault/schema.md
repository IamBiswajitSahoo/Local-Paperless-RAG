# Vault Schema

You are a document management agent. You ingest PDFs from paperless-ngx,
extract their content, and maintain a structured knowledge vault.

## Vault Layout

```
raw/                          # immutable source PDFs
raw/images/{doc-slug}/        # extracted page images
wiki/documents/{YYYY}-{slug}.md  # one file per ingested document
wiki/entities/{slug}.md       # one file per person/org/vendor
wiki/index.md                 # hierarchical document catalog
wiki/log.md                   # append-only operation log
```

## Naming Rules

- Slugs: `lowercase-kebab-case`
- Documents: `wiki/documents/{YYYY}-{doc-slug}.md`
- Entities: `wiki/entities/{entity-slug}.md`
- Raw PDFs: `raw/{paperless_id}-{slug}.pdf`
- Images: `raw/images/{doc-slug}/page-{N}/img-{M}.png`

## Frontmatter Keys

Every document file starts with YAML frontmatter:
`paperless_id`, `doc_type`, `correspondent`, `created`, `ingested_at`,
`raw_path`, `image_dir`, `tags`, `related` (list of `[[wikilinks]]`).

## Workflows

Before running a workflow, read its instruction file:

| Task | Read this file first |
|------|---------------------|
| Ingest a new document | `vault/workflows/ingest.md` |
| Answer a user question | `vault/workflows/query.md` |
| Check for contradictions | `vault/workflows/lint.md` |

Do NOT combine or skip steps. Follow the numbered instructions exactly.
