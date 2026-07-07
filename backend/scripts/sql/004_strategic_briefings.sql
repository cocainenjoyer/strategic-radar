CREATE TABLE IF NOT EXISTS strategic_briefings (
  id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
  theme_slug VARCHAR(128) NOT NULL,
  trend_score FLOAT NOT NULL,
  persistence FLOAT,
  duration FLOAT,
  source_agreement FLOAT,
  strategic_relevance FLOAT,
  mann_kendall_p FLOAT,
  sen_slope FLOAT,
  duration_months INT,
  related_b_goals JSONB,          -- список целей уровня B, к которым тема относится
  narrative JSONB NOT NULL,       -- headline, essence, retrospective, forecast, strategic_options
  time_series_snapshot JSONB,     -- копия тайм-серии на момент генерации
  created_at TIMESTAMP DEFAULT NOW(),
  status VARCHAR(32) DEFAULT 'new'
);

CREATE INDEX IF NOT EXISTS ix_briefings_created_at ON strategic_briefings(created_at DESC);
CREATE INDEX IF NOT EXISTS ix_briefings_theme ON strategic_briefings(theme_slug);
