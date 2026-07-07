// Схема Neo4j — constraints и индексы (см. docs/DATA_SCHEMA.md).
// Идемпотентно: IF NOT EXISTS везде.

// Уникальность канонических имён во внешнем графе
CREATE CONSTRAINT competitor_canonical_name IF NOT EXISTS
  FOR (c:Competitor) REQUIRE c.canonical_name IS UNIQUE;

CREATE CONSTRAINT product_id IF NOT EXISTS
  FOR (p:Product) REQUIRE (p.canonical_name, p.owner) IS UNIQUE;

CREATE CONSTRAINT segment_name IF NOT EXISTS
  FOR (s:Segment) REQUIRE s.name IS UNIQUE;

CREATE CONSTRAINT regulator_canonical_name IF NOT EXISTS
  FOR (r:Regulator) REQUIRE r.canonical_name IS UNIQUE;

CREATE CONSTRAINT theme_slug IF NOT EXISTS
  FOR (t:MarketTheme) REQUIRE t.slug IS UNIQUE;

CREATE CONSTRAINT signal_id IF NOT EXISTS
  FOR (sig:Signal) REQUIRE sig.signal_id IS UNIQUE;

CREATE CONSTRAINT source_url IF NOT EXISTS
  FOR (src:Source) REQUIRE src.url IS UNIQUE;

// Уникальность в графе целей
CREATE CONSTRAINT level_code IF NOT EXISTS
  FOR (l:ManagementLevel) REQUIRE l.code IS UNIQUE;

CREATE CONSTRAINT manager_emp_code IF NOT EXISTS
  FOR (m:Manager) REQUIRE m.emp_code IS UNIQUE;

CREATE CONSTRAINT goal_id IF NOT EXISTS
  FOR (g:Goal) REQUIRE g.goal_id IS UNIQUE;

CREATE CONSTRAINT key_result_id IF NOT EXISTS
  FOR (kr:KeyResult) REQUIRE kr.key_result_id IS UNIQUE;

// Индексы для быстрого поиска
CREATE INDEX signal_date IF NOT EXISTS FOR (s:Signal) ON (s.date);
CREATE INDEX signal_type IF NOT EXISTS FOR (s:Signal) ON (s.type);
CREATE INDEX goal_level IF NOT EXISTS FOR (g:Goal) ON (g.level);
