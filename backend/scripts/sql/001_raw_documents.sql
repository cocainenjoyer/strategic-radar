CREATE TABLE IF NOT EXISTS raw_documents (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  source_id VARCHAR(64) NOT NULL,
  source_type VARCHAR(64) NOT NULL,
  url TEXT NOT NULL,
  url_hash VARCHAR(64) NOT NULL UNIQUE,
  date_published DATE,
  date_fetched TIMESTAMP DEFAULT NOW(),
  title TEXT,
  raw_text TEXT NOT NULL,
  processed BOOLEAN DEFAULT FALSE,
  processing_error TEXT
);

CREATE INDEX IF NOT EXISTS ix_raw_documents_processed ON raw_documents(processed);
CREATE INDEX IF NOT EXISTS ix_raw_documents_date_published ON raw_documents(date_published);
CREATE INDEX IF NOT EXISTS ix_raw_documents_source_id ON raw_documents(source_id);
