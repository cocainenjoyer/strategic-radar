# Схема данных: Neo4j и PostgreSQL

Полная спецификация обеих БД, миграций и формата входного Excel-файла с целями.

---

## Neo4j — граф

### Constraints (уникальность и индексы)

Запускается один раз при инициализации схемы:

```cypher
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
```

### Атрибуты узлов

**Signal:**
- `signal_id: string` (UUID)
- `type: string` (`product_launch`, `rate_change`, ...)
- `date: date`
- `source_url: string`
- `sentiment: string` (`aggressive_move`, `defensive_move`, `neutral`, `opportunity`)
- `raw_snippet: string` (1-2 предложения из первоисточника)
- `theme_slugs: [string]` (для быстрой фильтрации без обхода; уверенность по
  каждой теме — на ребре `BELONGS_TO_THEME.confidence`, не здесь)
- `theme_status: string` (`classified` / `unclassified`)
- `theme_confidence: float` (максимум confidence по темам, для сортировки/фильтра)
- `extracted_at: datetime` (A1: момент LLM-извлечения, не путать с `date` — датой события)
- `extractor_version: string` (A1: короткий хеш `extract.md` на момент извлечения —
  трассируемость, каким промптом извлечён сигнал)
- `is_duplicate_of: string | null` (A2: signal_id сигнала-оригинала, если это дубль
  по fingerprint; физически не удаляется, для трассируемости)
- `excluded_from_timeseries: boolean` (A2: не учитывается при пересчёте тайм-серий —
  низкая уверенность темы или дубль)

**BELONGS_TO_THEME** (Signal → MarketTheme):
- `confidence: float` (A1: уверенность LLM именно по этой теме — сигнал может
  относиться к нескольким темам с разной уверенностью, не только к одной с максимумом)

**Competitor:**
- `canonical_name: string`
- `aliases: [string]`
- `type: string` (`bank`, `fintech`, `payment_system`)

**Product:**
- `canonical_name: string`
- `owner: string` (`Т-Банк`, `OwnCompany`, ...)
- `category: string` (`savings_account`, `term_deposit`, `consumer_loan`, `credit_card`)
- `rate: float` (текущее значение основной метрики)
- `polarity: string` (для своих продуктов: `higher_is_threat` / `lower_is_threat`)
- `margin: float` (только для своих: 0.0-1.0)

**Goal:**
- `goal_id: int` (из выгрузки)
- `name: string`
- `goal_type: string` (`КПЭ`, `Цель`, `Ключевой результат`, `Метрика`)
- `level: string` (`B`, `B-1`, `B-2`)
- `weight: int` (из колонки `goal_weight`)
- `polarity: string` (для метрик, используется в детекторе конфликтов)

**Metric:**
- `metric_id: string`
- `name: string`
- `plan: float`
- `fact: float`
- `plan_fact_ratio: float`

---

## PostgreSQL — реляционные данные

Всё, что плохо ложится в граф: сырые тексты документов, тайм-серии, обратная связь пользователей, сохранённые рекомендации.

### Миграция 001: сырые документы

```sql
CREATE TABLE raw_documents (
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

CREATE INDEX ix_raw_documents_processed ON raw_documents(processed);
CREATE INDEX ix_raw_documents_date_published ON raw_documents(date_published);
CREATE INDEX ix_raw_documents_source_id ON raw_documents(source_id);
```

### Миграция 002: тайм-серии для стратегического контура

```sql
CREATE TABLE time_series_points (
  id BIGSERIAL PRIMARY KEY,
  theme_slug VARCHAR(128) NOT NULL,
  month DATE NOT NULL,
  source_type VARCHAR(64) NOT NULL,  -- разбивка по типам источников для SourceAgreement
  mention_count INT DEFAULT 0,
  mention_share FLOAT,
  sentiment_avg FLOAT,
  unique_players INT DEFAULT 0,
  new_players_rate FLOAT,  -- миграция 008 (A6): доля новых игроков темы за
                            -- 3 мес; не разбит по source_type (свойство темы
                            -- целиком, одинаков во всех строках месяца);
                            -- НЕ входит в формулу TrendStrength, справочно
  UNIQUE (theme_slug, month, source_type)
);

CREATE INDEX ix_ts_theme_month ON time_series_points(theme_slug, month);
```

### Миграция 003: рекомендации

```sql
CREATE TABLE recommendations (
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

CREATE INDEX ix_rec_created_at ON recommendations(created_at DESC);
CREATE INDEX ix_rec_status ON recommendations(status);
```

### Миграция 004: стратегические досье

```sql
CREATE TABLE strategic_briefings (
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

CREATE INDEX ix_briefings_created_at ON strategic_briefings(created_at DESC);
CREATE INDEX ix_briefings_theme ON strategic_briefings(theme_slug);
```

### Миграция 005: обратная связь

```sql
CREATE TABLE feedback (
  id BIGSERIAL PRIMARY KEY,
  entity_type VARCHAR(32) NOT NULL,  -- recommendation | briefing | orphan_finding | ...
  entity_id UUID NOT NULL,
  user_id VARCHAR(64),
  action VARCHAR(32) NOT NULL,       -- useful | not_useful | ignore | acted_on
  comment TEXT,
  created_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX ix_feedback_entity ON feedback(entity_type, entity_id);
```

---

## Формат Excel-выгрузки целей

Файл живёт в `data/raw/goals_export.xlsx`. Ожидаемые колонки (из реальной выгрузки Сбера):

| Колонка              | Тип       | Описание                                                     |
|----------------------|-----------|--------------------------------------------------------------|
| `emp_code`           | string    | Уникальный идентификатор сотрудника                          |
| `fio`                | string    | ФИО руководителя                                             |
| `post`               | string    | Должность                                                    |
| `entity`             | string    | Уровень: `B`, `B-1`, `B-2`                                   |
| `department`         | string    | Департамент                                                  |
| `goal_id`            | int       | ID цели                                                      |
| `goal_name`          | string    | Название цели                                                |
| `goal_type`          | string    | `КПЭ`, `Цель`, `Ключевой результат`, `Метрика`               |
| `goal_weight`        | int       | Вес цели в итоговой оценке (%)                               |
| `key_result_id`      | int       | ID ключевого результата (может быть null)                    |
| `key_result_name`    | string    | Название ключевого результата                                |
| `result_plan`        | float     | План                                                         |
| `result_fact`        | float     | Факт                                                         |
| `prozt_fact`         | float     | % выполнения                                                 |
| `tracking_system`    | string    | Система отслеживания (Jira, SberDocs, ...)                   |
| `tracking_link`      | string    | Ссылка на артефакт                                           |

**Одна строка = один ключевой результат в контексте одной цели одного руководителя.** У одной цели может быть несколько строк (несколько ключевых результатов). При импорте нужна дедупликация целей по `goal_id`.

### Алгоритм импорта

Псевдокод скрипта `import_goals.py`:

```python
df = pd.read_excel("data/raw/goals_export.xlsx")

# Шаг 1: уровни менеджмента (уникальные значения entity)
for level_code in df['entity'].unique():
    MERGE (:ManagementLevel {code: level_code})

# Шаг 2: руководители (уникальные по emp_code)
for emp_code, group in df.groupby('emp_code'):
    row = group.iloc[0]
    MERGE (m:Manager {emp_code: emp_code})
      SET m.full_name = row['fio'], m.position = row['post']
    MERGE (l:ManagementLevel {code: row['entity']})
    MERGE (m)-[:HAS_LEVEL]->(l)

# Шаг 3: цели (уникальные по goal_id)
for goal_id, group in df.groupby('goal_id'):
    row = group.iloc[0]
    MERGE (g:Goal {goal_id: goal_id})
      SET g.name = row['goal_name'],
          g.goal_type = row['goal_type'],
          g.level = row['entity'],
          g.weight = row['goal_weight']
    MERGE (m:Manager {emp_code: row['emp_code']})
    MERGE (m)-[:OWNS_GOAL]->(g)

# Шаг 4: ключевые результаты и метрики
for _, row in df.iterrows():
    if pd.notna(row['key_result_id']):
        MERGE (kr:KeyResult {key_result_id: row['key_result_id']})
          SET kr.name = row['key_result_name']
        MERGE (g:Goal {goal_id: row['goal_id']})
        MERGE (g)-[:HAS_KEY_RESULT]->(kr)

        if pd.notna(row['result_plan']) or pd.notna(row['result_fact']):
            metric_id = f"metric_{row['key_result_id']}"
            MERGE (met:Metric {metric_id: metric_id})
              SET met.name = row['key_result_name'],
                  met.plan = row['result_plan'],
                  met.fact = row['result_fact']
            MERGE (kr)-[:MEASURED_BY]->(met)
```

**Важно:** связи `CONTRIBUTES_TO` между уровнями целей **НЕ создаются на этом шаге** — их выгрузка не содержит. Это отдельный скрипт `link_goals_across_levels.py` (см. T1.5 в ROADMAP.md).
