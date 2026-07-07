CREATE TABLE IF NOT EXISTS time_series_points (
  id BIGSERIAL PRIMARY KEY,
  theme_slug VARCHAR(128) NOT NULL,
  month DATE NOT NULL,
  source_type VARCHAR(64) NOT NULL,  -- разбивка по типам источников для SourceAgreement
  mention_count INT DEFAULT 0,
  mention_share FLOAT,
  sentiment_avg FLOAT,
  unique_players INT DEFAULT 0,
  UNIQUE (theme_slug, month, source_type)
);

CREATE INDEX IF NOT EXISTS ix_ts_theme_month ON time_series_points(theme_slug, month);
