CREATE TABLE IF NOT EXISTS feedback (
  id BIGSERIAL PRIMARY KEY,
  entity_type VARCHAR(32) NOT NULL,  -- recommendation | briefing | orphan_finding | ...
  entity_id UUID NOT NULL,
  user_id VARCHAR(64),
  action VARCHAR(32) NOT NULL,       -- useful | not_useful | ignore | acted_on
  comment TEXT,
  created_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS ix_feedback_entity ON feedback(entity_type, entity_id);
