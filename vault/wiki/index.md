# Document Index

Book-style numbered catalog of all ingested documents, grouped by entity
then document type. The LLM reads this file first to locate relevant
documents without loading their full content.

## Format

```
{N}. {Entity Name}
  {N}.{M} {Document Type}
    {N}.{M}.{K} [[{slug}]] — {summary from frontmatter}
```

For page-split documents (4+ pages), list each page:

```
  {N}.{M}.{K} {Document Title}
    1. [[{slug}-page-1]] — {page 1 summary}
    2. [[{slug}-page-2]] — {page 2 summary}
```

## Index

<!-- Entries below are maintained by the ingest workflow. -->
