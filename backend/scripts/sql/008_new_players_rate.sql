-- A6: доля новых игроков темы за последние 3 месяца — новая метрика
-- (не входит в формулу TrendStrength, только для досье/будущей калибровки).
ALTER TABLE time_series_points
  ADD COLUMN IF NOT EXISTS new_players_rate FLOAT;
