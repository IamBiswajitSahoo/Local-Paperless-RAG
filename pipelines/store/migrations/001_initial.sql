-- Thin presence index for the vault
CREATE TABLE IF NOT EXISTS wiki_index (
    paperless_id         INT PRIMARY KEY,
    slug                 TEXT NOT NULL,
    title                TEXT NOT NULL,
    doc_type             TEXT,
    correspondent        TEXT,
    tags                 TEXT[],
    entity               TEXT,
    raw_path             TEXT NOT NULL,
    wiki_path            TEXT,
    page_count           INT,
    paperless_modified   TIMESTAMPTZ,
    indexed_at           TIMESTAMPTZ DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_wiki_index_tags ON wiki_index USING GIN(tags);
