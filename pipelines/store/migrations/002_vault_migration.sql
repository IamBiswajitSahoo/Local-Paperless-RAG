-- Drop old content tables (order matters: pages → sections → documents due to FKs)
DROP TABLE IF EXISTS pages;
DROP TABLE IF EXISTS sections;
DROP TABLE IF EXISTS documents;

-- Thin presence index for the vault
CREATE TABLE IF NOT EXISTS wiki_index (
    paperless_id         INT PRIMARY KEY,
    slug                 TEXT NOT NULL,
    title                TEXT NOT NULL,
    doc_type             TEXT,
    correspondent        TEXT,
    tags                 TEXT[],
    raw_path             TEXT NOT NULL,
    wiki_path            TEXT,
    paperless_modified   TIMESTAMPTZ,
    indexed_at           TIMESTAMPTZ DEFAULT NOW()
);