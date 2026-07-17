-- Демо-подготовка: явный флаг синтетических точек тайм-серии, чтобы не
-- смешивать демо-данные с реальными, накопленными сигналами (T4, 2026-07-17).
ALTER TABLE time_series_points
  ADD COLUMN IF NOT EXISTS is_demo_data BOOLEAN DEFAULT false;
