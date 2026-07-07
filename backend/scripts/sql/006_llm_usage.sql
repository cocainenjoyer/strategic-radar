CREATE TABLE IF NOT EXISTS llm_usage (
  id BIGSERIAL PRIMARY KEY,
  called_at TIMESTAMP DEFAULT NOW(),
  operation VARCHAR(64) NOT NULL,      -- extract | recommend | embeddings | duplicate_arbitration
  model VARCHAR(64) NOT NULL,
  prompt_tokens INT NOT NULL,
  completion_tokens INT DEFAULT 0,
  total_tokens INT NOT NULL,
  latency_sec FLOAT,
  is_estimate BOOLEAN DEFAULT FALSE,   -- true: оценка без вызова API (dry-run)
  correlation_id VARCHAR(256),         -- url документа / signal_id — трассировка через слои
  error TEXT
);

CREATE INDEX IF NOT EXISTS ix_llm_usage_called_at ON llm_usage(called_at DESC);
CREATE INDEX IF NOT EXISTS ix_llm_usage_operation ON llm_usage(operation);
