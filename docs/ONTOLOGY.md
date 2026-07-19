# Онтология Strategic Radar

Онтология — **фиксированный** набор типов сущностей, связей и сигналов. LLM при извлечении может создавать любые узлы, но **только этих типов**.

Живёт в `data/seed/ontology.yaml`. Здесь — документация и обоснование.

---

## Типы сущностей (узлы в Neo4j)

### Внешний мир (граф знаний)

| Тип                | Идентификатор              | Ключевые атрибуты                                       |
|--------------------|----------------------------|---------------------------------------------------------|
| `Competitor`       | `canonical_name`           | `aliases`, `country`, `type` (bank/fintech/other)       |
| `Product`          | `canonical_name` + `owner` | `category`, `rate`, `terms`, `first_seen_at`            |
| `Segment`          | `name`                     | `description`                                           |
| `NumericFact`      | UUID                       | `kind` (rate/fee/limit), `value`, `unit`                |
| `Regulator`        | `canonical_name`           | `country`, `type`                                       |
| `Person`           | `canonical_name`           | `role`, `affiliation`                                   |
| `Signal`           | `signal_id` (UUID)         | `type`, `date`, `source_url`, `sentiment`, `raw_snippet` |
| `Source`           | `url`                      | `source_type`, `credibility`                            |
| `MarketTheme`      | `slug`                     | `name`, `description`                                   |

### Внутренний мир (граф целей)

| Тип                 | Идентификатор     | Ключевые атрибуты                                    |
|---------------------|-------------------|------------------------------------------------------|
| `ManagementLevel`   | `code` (B, B-1, B-2) | `description`                                     |
| `Manager`           | `emp_code`        | `full_name`, `position`, `department`                |
| `Goal`              | `goal_id`         | `name`, `goal_type` (КПЭ/Цель/КР/Метрика), `weight`, `polarity` |
| `KeyResult`         | `key_result_id`   | `name`                                               |
| `Metric`            | `metric_id`       | `name`, `plan`, `fact`, `polarity` (higher_is_better/lower_is_better) |
| `OwnCompany`        | fixed             | `name`                                               |

---

## Типы связей

### Во внешнем мире

- `(Signal)-[:MENTIONS]->(Competitor|Product|Segment|Person|Regulator)`
- `(Competitor)-[:LAUNCHED]->(Product)`
- `(Competitor)-[:PARTNERED_WITH]->(Competitor)`
- `(Product)-[:HAS_RATE]->(NumericFact)` — если нужна история изменений; иначе `rate` как атрибут `Product`
- `(Product)-[:TARGETS]->(Segment)`
- `(Regulator)-[:REGULATES]->(Product|Segment)`
- `(Regulator)-[:SET_RATE]->(NumericFact)` — регулятор установил числовое значение параметра (ставка, лимит, норматив); макрособытия вида "ЦБ повысил ключевую ставку" (T4, гибкий обход, 2026-07-17)
- `(Signal)-[:BELONGS_TO_THEME]->(MarketTheme)`
- `(Signal)-[:CAME_FROM]->(Source)`

### Внутренний мир

- `(Manager)-[:HAS_LEVEL]->(ManagementLevel)`
- `(Manager)-[:OWNS_GOAL]->(Goal)`
- `(Goal)-[:HAS_KEY_RESULT]->(KeyResult)`
- `(Goal|KeyResult)-[:MEASURED_BY]->(Metric)`
- `(Goal)-[:CONTRIBUTES_TO]->(Goal)` — декомпозиция между уровнями; **восстанавливается системой**, не из выгрузки

### Сшивка миров

- `(Product{owner=OwnCompany})-[:TARGETS]->(Segment)` — тот же сегмент, что и у Competitor.Product
- `(Product{owner=OwnCompany})-[:CONTRIBUTES_TO]->(Goal)` — свои продукты влияют на свои цели
- `(Product{owner=OwnCompany})-[:SUBSTITUTES]->(Product{owner=OwnCompany})` — пары каннибализации
- `(MarketTheme)-[:RELATES_TO]->(Goal)` — темы связаны со стратегическими целями (уровень B)

---

## Типы сигналов

Фиксированный список. LLM выбирает **ровно один** тип из списка. Если не подходит ни один — `other` с текстовым описанием.

- `product_launch` — конкурент запустил новый продукт
- `rate_change` — изменение ставки, комиссии, лимита
- `regulatory` — регуляторное изменение (акт, требование, ограничение)
- `m_and_a` — слияние, поглощение, продажа доли
- `personnel` — назначение, увольнение ключевого руководителя
- `partnership` — партнёрство, интеграция
- `strategy_announcement` — озвученная стратегия, планы
- `financial_results` — публикация отчётности
- `other` — не подпадает под категории

---

## Темы (`MarketTheme`) для стратегического контура

Задаются в `data/seed/themes.yaml`. На MVP — 5-8 тем для банковского ритейла.

Примеры:

```yaml
themes:
  - slug: deposit_rates_competition
    name: Конкуренция по ставкам вкладов
    description: Изменения ставок по накопительным и срочным продуктам конкурентов
    related_goals: [B-1_прирост_розничных_пассивов]

  - slug: digital_channels_shift
    name: Переход в цифровые каналы обслуживания
    description: Динамика перехода клиентов из отделений в мобильные приложения и веб
    related_goals: [B_устойчивое_лидерство_розница]

  - slug: cashback_competition
    name: Конкуренция по кэшбэку и лояльности
    description: Изменения программ лояльности, кэшбэка, привилегий
    related_goals: [B-1_розничная_маржа]

  - slug: regulatory_pressure
    name: Регуляторное давление на комиссии
    description: Инициативы ЦБ и Минфина по ограничению комиссий, ставок, льготным программам
    related_goals: [B_рентабельность_розницы]

  - slug: sme_credit_dynamics
    name: Кредитование МСП
    description: Динамика условий и объёмов кредитования малого и среднего бизнеса
    related_goals: [B-1_прирост_кредитного_портфеля_мсп]

  - slug: ecosystem_expansion
    name: Экосистемное расширение банков
    description: Выход банков в небанковские сервисы (телеком, ритейл, доставка)
    related_goals: [B_стратегия_экосистемы]
```

---

## Полярность метрик

**Критично для тактического скоринга.** Для каждой продуктовой категории заранее задекларирована полярность её главной метрики.

`data/seed/own_products.yaml`:

```yaml
own_products:
  - canonical_name: накопительный счёт
    category: savings_account
    metric: rate
    polarity: higher_is_threat  # выше ставка конкурента = угроза нам
    current_rate: 14.0
    margin: 0.02
    substitutes: [срочный вклад]  # каннибализирует наш вклад
    contributes_to_goals:
      - goal_id: XXX  # KPI прирост розничных пассивов
        weight: 0.3

  - canonical_name: срочный вклад
    category: term_deposit
    metric: rate
    polarity: higher_is_threat
    current_rate: 12.0
    margin: 0.03
    substitutes: [накопительный счёт]

  - canonical_name: потребительский кредит
    category: consumer_loan
    metric: rate
    polarity: lower_is_threat  # ниже ставка конкурента = угроза (клиенты уйдут за дешевле)
    current_rate: 22.0
    margin: 0.05

  - canonical_name: кредитная карта
    category: credit_card
    metric: cashback_rate
    polarity: higher_is_threat  # выше кэшбэк конкурента = угроза
    ...
```

---

## Что делать с непредусмотренными типами

**Новая сущность известного типа:** свободно попадает в граф (Т-Банк запустил «инвесткопилку» — просто новый узел `Product`).

**Новый тип сигнала, не покрытый списком:** LLM ставит `type: other` с текстовым описанием в `raw_snippet`. Такие сигналы копятся, раз в неделю просматриваются, если тема повторяется — добавляем новый тип в онтологию.

**Новый тип сущности:** редко случается. Требует ручного расширения `ontology.yaml` и обновления писателя. TODO комментарий, обсуждение с командой.

Это то, о чём была речь в презентации: «жёсткая онтология — осознанный трейд-офф MVP; непредусмотренное падает в `other` и триггерит ревью, а не теряется».
