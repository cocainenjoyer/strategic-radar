-- T3.14: разделение TrendScore на две оси (STRATEGIC_V2.md §4).
-- trend_score сохраняется как приоритет/легаси (произведение осей).
ALTER TABLE strategic_briefings
  ADD COLUMN IF NOT EXISTS trend_strength FLOAT,
  ADD COLUMN IF NOT EXISTS business_impact FLOAT,
  ADD COLUMN IF NOT EXISTS structural_break_score FLOAT,
  ADD COLUMN IF NOT EXISTS addressing VARCHAR(32);
