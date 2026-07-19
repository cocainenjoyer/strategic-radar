# Скоринг: тактический и стратегический

Здесь — все формулы, объяснимо и с кодом.

Веса — в `data/seed/scoring_config.yaml`, чтобы менять без деплоя.

---

## Тактический скоринг угрозы

Считается для каждого нового сигнала, дошедшего до наших целей через граф.

### Формула

```
Score = w1 · Impact + w2 · Freshness + w3 · Credibility + w4 · Proximity
```

Все факторы нормированы в [0, 1]. Стартовые веса:

```yaml
tactical_weights:
  impact: 0.4
  freshness: 0.2
  credibility: 0.2
  proximity: 0.2

tactical_threshold: 0.6
```

### Impact

Зависит от типа сигнала и полярности метрики продукта (из `own_products.yaml`).

```python
def compute_impact(signal_type, competitor_value, our_value, polarity, max_gap):
    """
    signal_type: 'rate_change' | 'product_launch' | ...
    competitor_value, our_value: числовые значения метрики
    polarity: 'higher_is_threat' | 'lower_is_threat'
    max_gap: масштаб, за пределами которого impact = 1.0
    """
    raw_gap = competitor_value - our_value

    if polarity == 'higher_is_threat':
        threat = raw_gap  # конкурент выше — угроза
    elif polarity == 'lower_is_threat':
        threat = -raw_gap  # конкурент ниже — угроза

    if threat <= 0:
        return 0.0  # это не угроза, а возможность

    normalized = min(threat / max_gap, 1.0)
    return normalized
```

Для сигналов без числовой метрики — Impact задаётся эвристикой по типу сигнала (`data/seed/scoring_config.yaml`, `impact_heuristics`):
- `regulatory` → `0.7`, если тема прямо в наших целях, иначе `0.4`
- `m_and_a` крупного игрока → `0.6`
- `product_launch` → `0.5` (конкурент запустил продукт — конкретная угроза, даже без цифр)
- `strategy_announcement` → `0.45` (заявленная стратегия/выход в новый сегмент)
- `partnership` → `0.35`
- `financial_results` → `0.3`
- `personnel` → обычно `0.2`, кроме случая назначения C-level в прямого конкурента
- всё остальное (включая `other`) → `default: 0.3`

### Возрастной потолок (is_stale)

Freshness сама по себе не отсекает старые новости — экспоненциальное затухание
даёт число около нуля, но большой Impact легко компенсирует его в сумме
взвешенных факторов. Поэтому отдельно, независимо от score: сигнал старше
`max_signal_age_days` (по умолчанию 45 дней) никогда не проходит порог —
`passed_threshold = score >= tactical_threshold AND NOT is_stale`.

### Freshness

```python
import math

def compute_freshness(signal_date, now, lambda_=0.03):
    """
    Экспоненциальное затухание. lambda=0.03 → за 30 дней падает до ~0.4.
    """
    days_ago = (now - signal_date).days
    return math.exp(-lambda_ * days_ago)
```

### Credibility

Из `data/seed/sources.yaml`, поле `credibility` у каждого источника:

```yaml
sources:
  - id: tbank_press
    credibility: 1.0     # официальный пресс-релиз
  - id: cbr_press
    credibility: 1.0
  - id: frank_media
    credibility: 0.8     # авторитетное отраслевое СМИ
  - id: rbc_finance
    credibility: 0.7
  - id: telegram_channel_X
    credibility: 0.5     # зависит от канала
```

### Proximity

Длина пути от сигнала до цели по графу.

```python
def compute_proximity(path_length):
    """
    Прямой путь (2 ребра: signal->competitor->our_product): score = 1.0
    Каждое дополнительное ребро уменьшает.
    """
    return 1.0 / (1.0 + 0.2 * max(path_length - 2, 0))
```

### Обход графа — гибкий, переменной длины (2026-07-17, архитектурное ревью)

Раньше здесь был один жёсткий Cypher-шаблон под единственный сценарий
("конкурент запустил похожий продукт") плюс отдельный "fallback"-запрос по
совпадению категории. Оба заменены одним гибким запросом переменной длины —
он находит путь для ЛЮБОГО состава графа (конкурентный сценарий, сценарий с
регулятором и т.д.), не предполагая заранее конкретную топологию:

```cypher
MATCH path = (sig:Signal {signal_id: $signal_id})-[*1..5]-(goal:Goal)
WHERE NONE(n IN nodes(path) WHERE n:ManagementLevel OR n:Manager)
  AND ALL(n IN nodes(path)[1..-1] WHERE NOT n:Signal)
RETURN [n IN nodes(path) | {labels: labels(n), props: properties(n)}] AS path_nodes,
       [r IN relationships(path) | type(r)] AS path_rel_types,
       length(path) AS path_length
ORDER BY path_length ASC
```

Состав найденного пути (`PathContext`, `backend/app/layer4_analytics/tactical_scorer.py`)
определяет формулу Impact — конкурентная (`compute_competitive_impact`),
регуляторная (Часть B) или средний балл 0.5, если специфичной формулы для
такого состава пока нет (путь найден, но не отсекаем сигнал целиком).

**Категорийное обогащение — доменное правило, не топология.** LLM часто не
извлекает `TARGETS→Segment` для продукта конкурента, тогда честный обход по
рёбрам не находит пути через общий сегмент — и это корректно, такого пути в
графе действительно нет. Прежний "fallback"-запрос маскировал этот пробел,
но НЕ был реальным путём в графе: он склеивал два несвязанных `MATCH` через
совпадение `category` в `WHERE`. При этом он также не проверял, что продукт
конкурента упомянут ИМЕННО в этом сигнале — конкурент, упомянутый в сигнале
по одному поводу, подтягивал ЛЮБОЙ его продукт, запущенный по совсем другому
сигналу когда-либо (на реальных данных это давало карточки вида "ВТБ запустил
QR-оплату в Аргентине → угроза нашей ипотеке" — конкурент реальный, но
продукт из другого события целиком). Новое обогащение (см.
`_MENTIONED_COMPETITOR_PRODUCTS_QUERY`) сохраняет само доменное правило
("сравнивать по категории, если сегмента нет"), но требует, чтобы САМ сигнал
упоминал и конкурента, и его продукт — `(sig)-[:MENTIONS]->(cprod)` — и не
выдаёт эту точечную догрузку за найденный путь по рёбрам.

---

## Портфельный фильтр

После вычисления Score, но до формулировки рекомендации.

### Логика

1. Найти в графе своих продуктов те, что связаны с нашим продуктом через `SUBSTITUTES`.
2. Оценить ожидаемый переток при действии (простая эвристика на MVP: пропорция от общего притока).
3. Посчитать чистый эффект: (приток от конкурента × наша маржа) − (потерянный доход с каннибализированных продуктов).
4. Если положительный — вариант проходит. Если отрицательный — помечается как «нежелательный», формируется предложение искать неценовые варианты.

### Cypher

```cypher
MATCH (our_product:Product {owner: 'OwnCompany', canonical_name: $our_product_name})
      -[:SUBSTITUTES]-(sub:Product {owner: 'OwnCompany'})
RETURN sub.canonical_name, sub.margin, sub.rate
```

### Расчёт (упрощённо для MVP)

```python
def portfolio_effect(action_delta_rate, our_product, substitutes,
                     expected_inflow=100.0, self_cannibalization_share=0.4):
    """
    action_delta_rate: на сколько поднимаем свою ставку
    expected_inflow: ожидаемый приток (условные единицы)
    self_cannibalization_share: какая доля пришедших — из наших же продуктов
    """
    inflow_from_competitor = expected_inflow * (1 - self_cannibalization_share)
    inflow_from_own = expected_inflow * self_cannibalization_share

    gain = inflow_from_competitor * our_product.margin
    # Потеря маржи по каннибализированному продукту:
    weighted_sub_margin = sum(s.margin for s in substitutes) / len(substitutes)
    loss = inflow_from_own * (weighted_sub_margin - our_product.margin)

    net_effect = gain - loss
    return net_effect
```

**Это грубая эвристика для MVP.** В промышленной версии — модель эластичности спроса, реальные данные по переходам клиентов между продуктами и т.д.

---

## Стратегический скоринг тренда

Считается по расписанию (раз в час на MVP для наглядности, раз в неделю в проде) для каждой темы.

### Формула

```
TrendScore = w1 · Persistence + w2 · Duration + w3 · SourceAgreement + w4 · StrategicRelevance
```

Веса:

```yaml
strategic_weights:
  persistence: 0.35
  duration: 0.2
  source_agreement: 0.3
  strategic_relevance: 0.15

strategic_threshold: 0.7
```

**Обрати внимание:** свежести и интенсивности здесь нет. Скоринг **перевёрнут** относительно тактического — награждаются старые, медленные, устойчивые движения.

### Persistence — устойчивость тренда

```python
import pymannkendall as mk

def compute_persistence(time_series):
    """
    time_series: DataFrame с колонкой value, отсортированный по дате.
    """
    result = mk.original_test(time_series['value'])
    # result.p — p-value; result.trend — 'increasing'/'decreasing'/'no trend'
    if result.trend == 'no trend':
        return 0.0
    return 1.0 - result.p
```

### Duration — длительность без слома

Момент последнего слома тренда через CUSUM:

```python
import ruptures as rpt

def compute_duration(time_series, total_months):
    """
    Ищет точки слома. Duration = месяцев от последнего слома до последнего месяца.
    """
    signal = time_series['value'].values
    algo = rpt.Pelt(model="rbf").fit(signal)
    breakpoints = algo.predict(pen=5)

    if not breakpoints or breakpoints[-1] == len(signal):
        months_since_break = len(signal)
    else:
        months_since_break = len(signal) - breakpoints[-1]

    return min(months_since_break / total_months, 1.0)
```

### SourceAgreement — согласованность независимых источников

Ключевой антишумовой фильтр.

```python
def compute_source_agreement(theme, source_type_series):
    """
    source_type_series: dict[source_type_name -> tayм-серия по этому типу]
    Каждый тип источника прогоняем через Манна-Кендалла.
    SourceAgreement = доля типов, где тест значим и направление совпадает.
    """
    signals = {}
    for source_type, series in source_type_series.items():
        result = mk.original_test(series['value'])
        if result.p < 0.05 and result.trend != 'no trend':
            signals[source_type] = result.trend

    if not signals:
        return 0.0

    # Считаем самое частое направление
    from collections import Counter
    trends = Counter(signals.values())
    dominant_trend, dominant_count = trends.most_common(1)[0]

    total_source_types = len(source_type_series)
    return dominant_count / total_source_types
```

### StrategicRelevance — связь с целями уровня B

Обход графа от узла темы вверх:

```cypher
MATCH (theme:MarketTheme {slug: $theme_slug})
      -[:RELATES_TO]->(goal:Goal {level: 'B'})
RETURN count(DISTINCT goal) AS matched_b_goals
```

```python
def compute_strategic_relevance(matched_b_goals, total_b_goals):
    """
    Простая пропорция: доля целей уровня B, которых тема касается.
    Нижний порог: если хотя бы 1 — минимум 0.3.
    """
    if matched_b_goals == 0:
        return 0.0
    return max(0.3, min(matched_b_goals / total_b_goals, 1.0))
```

---

## Как калибровать

Пока данных немного, калибровка — экспертная:

1. Тактический порог настрой так, чтобы из ~50 сигналов в день проходили 3-10.
2. Стратегический порог настрой так, чтобы на исторических данных ретроспективно ловились известные тренды, но не всякий шум.
3. Веса — начинай с приведённых, корректируй по обратной связи пользователей.

Обучаемый скоринг — это roadmap, не MVP. На MVP главное — прозрачные формулы, которые можно защитить: «вот такие веса, вот почему».

---

## Тестируемость

**Тактический скоринг:** unit-тесты на функции `compute_impact`, `compute_freshness`, `compute_proximity`, `portfolio_effect`. Все с синтетическими входами.

**Стратегический скоринг:** integration-тест на синтетической тайм-серии — «монотонный рост 20 месяцев без выбросов» должен давать TrendScore > threshold; «шум с одним пиком» — не должен.

**Cypher-запросы:** тесты на разворачиваемом Neo4j с фикстурой из нескольких узлов.
