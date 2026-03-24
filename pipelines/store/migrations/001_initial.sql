CREATE EXTENSION IF NOT EXISTS vector;

-- Tier 1: Document summaries (loaded entirely for routing, must stay lightweight)
CREATE TABLE IF NOT EXISTS documents (
    doc_id               TEXT PRIMARY KEY,
    title                TEXT NOT NULL,
    doc_type             TEXT,
    tags                 TEXT[],
    correspondent        TEXT,
    summary              TEXT NOT NULL,
    page_count           INT,
    is_scanned           BOOLEAN,
    paperless_updated_at TIMESTAMPTZ,
    indexed_at           TIMESTAMPTZ DEFAULT NOW()
);

-- Tier 2: Section summaries (loaded per-doc during navigation)
CREATE TABLE IF NOT EXISTS sections (
    id               UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    doc_id           TEXT REFERENCES documents(doc_id) ON DELETE CASCADE,
    label            TEXT NOT NULL,
    page_start       INT NOT NULL,
    page_end         INT NOT NULL,
    summary          TEXT NOT NULL,
    summary_embedding VECTOR(768)
);

-- Tier 3: Full page content (loaded only for selected sections)
CREATE TABLE IF NOT EXISTS pages (
    id                  UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    doc_id              TEXT REFERENCES documents(doc_id) ON DELETE CASCADE,
    section_id          UUID REFERENCES sections(id) ON DELETE CASCADE,
    page_num            INT NOT NULL,
    text_content        TEXT,
    image_descriptions  TEXT[],
    source              TEXT,
    content_embedding   VECTOR(768),
    UNIQUE (doc_id, page_num)
);

CREATE INDEX IF NOT EXISTS idx_documents_tags      ON documents USING GIN(tags);
CREATE INDEX IF NOT EXISTS idx_documents_type      ON documents(doc_type);
CREATE INDEX IF NOT EXISTS idx_sections_doc        ON sections(doc_id);
CREATE INDEX IF NOT EXISTS idx_pages_section       ON pages(section_id);
CREATE INDEX IF NOT EXISTS idx_pages_doc_num       ON pages(doc_id, page_num);
CREATE INDEX IF NOT EXISTS idx_pages_embedding     ON pages USING hnsw (content_embedding vector_cosine_ops);
CREATE INDEX IF NOT EXISTS idx_sections_embedding  ON sections USING hnsw (summary_embedding vector_cosine_ops);
