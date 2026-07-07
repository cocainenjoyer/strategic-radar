CREATE TABLE IF NOT EXISTS recommendations (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  signal_id VARCHAR(64) NOT NULL,
  goal_id VARCHAR(64) NOT NULL,
  score FLOAT NOT NULL,
  impact FLOAT,
  freshness FLOAT,
  credibility FLOAT,
  proximity FLOAT,
  portfolio_effect FLOAT,
  headline TEXT,
  variants JSONB NOT NULL,        -- 2-3 варианта действий
  raw_context JSONB NOT NULL,     -- полный контекст, отправленный в LLM
  created_at TIMESTAMP DEFAULT NOW(),
  status VARCHAR(32) DEFAULT 'new' -- new, viewed, useful, not_useful, ignored
);

CREATE INDEX IF NOT EXISTS ix_rec_created_at ON recommendations(created_at DESC);
CREATE INDEX IF NOT EXISTS ix_rec_status ON recommendations(status);
