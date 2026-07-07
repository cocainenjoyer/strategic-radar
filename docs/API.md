# REST API

Контракт между FastAPI-бэкендом и React-фронтендом. Все ответы — JSON. Все даты — ISO 8601 (UTC).

Базовый префикс: `/api`.

---

## Служебные

### `GET /health`

Проверяет доступность Neo4j и PostgreSQL. Используется для health-check контейнера.

**Ответ 200:**
```json
{
  "status": "ok",
  "neo4j": "ok",
  "postgres": "ok",
  "version": "0.1.0"
}
```

**Ответ 503:** если одна из БД недоступна.

---

## Детектор рассинхрона целей

### `GET /api/sync/orphans`

Осиротевшие цели уровня B-1 без связи вверх.

**Query-параметры:**
- `level` (опционально) — по умолчанию `B-1`
- `min_weight` (опционально) — минимальный вес цели

**Ответ:**
```json
{
  "items": [
    {
      "goal_id": 2235643,
      "name": "Единая витрина планов/фактов",
      "owner_name": "Новиков Корней Аникиевич",
      "owner_position": "Управляющий директор",
      "weight": 5,
      "level": "B-1",
      "metrics_count": 3
    }
  ],
  "total": 12
}
```

### `GET /api/sync/conflicts`

Конфликтующие цели: две цели с разной полярностью на одной метрике у разных владельцев.

**Ответ:**
```json
{
  "items": [
    {
      "metric_name": "Объём выдач кредитов",
      "goal_a": {
        "goal_id": 111,
        "name": "Рост кредитного портфеля",
        "owner_name": "Иванов И.И.",
        "polarity": "higher_is_better"
      },
      "goal_b": {
        "goal_id": 222,
        "name": "Снижение уровня просрочки",
        "owner_name": "Петров П.П.",
        "polarity": "lower_is_better"
      }
    }
  ],
  "total": 4
}
```

### `GET /api/sync/duplicates`

Подозрительно похожие цели (по эмбеддингам + LLM-арбитражу).

**Ответ:**
```json
{
  "items": [
    {
      "goal_a": {"goal_id": 111, "name": "...", "owner_name": "..."},
      "goal_b": {"goal_id": 222, "name": "...", "owner_name": "..."},
      "cosine_similarity": 0.92,
      "llm_verdict": {
        "is_duplicate": true,
        "confidence": 0.85,
        "reason": "Обе цели описывают одно и то же направление...",
        "recommendation": "merge"
      }
    }
  ],
  "total": 8
}
```

---

## Тактический контур

### `GET /api/tactical/feed`

Лента карточек с рекомендациями.

**Query-параметры:**
- `limit` (default: 20)
- `offset` (default: 0)
- `min_score` (опционально)
- `goal_id` (опционально) — фильтр по конкретной цели
- `competitor` (опционально) — фильтр по конкуренту
- `status` (опционально) — `new`, `viewed`, `useful`

**Ответ:**
```json
{
  "items": [
    {
      "id": "uuid-...",
      "signal_id": "sig_2026_07_02_tbank_001",
      "created_at": "2026-07-02T09:16:00Z",
      "headline": "Т-Банк объявил ставку 18% по накопительному счёту — угроза притоку розничных пассивов",
      "score": 0.88,
      "score_class": "high",
      "affected_goal": {
        "goal_id": 12345,
        "name": "Прирост розничных пассивов",
        "level": "B-1"
      },
      "competitor": "Т-Банк",
      "signal_type": "product_launch",
      "status": "new"
    }
  ],
  "total": 47
}
```

### `GET /api/tactical/{recommendation_id}`

Полная карточка со всеми деталями.

**Ответ:**
```json
{
  "id": "uuid-...",
  "signal_id": "sig_2026_07_02_tbank_001",
  "created_at": "2026-07-02T09:16:00Z",
  "headline": "...",
  "score": 0.88,
  "score_breakdown": {
    "impact": 0.9,
    "freshness": 1.0,
    "credibility": 1.0,
    "proximity": 0.6
  },
  "affected_goal": {
    "goal_id": 12345,
    "name": "Прирост розничных пассивов",
    "level": "B-1",
    "owner": "..."
  },
  "signal_details": {
    "type": "product_launch",
    "date": "2026-07-02",
    "sentiment": "aggressive_move",
    "raw_snippet": "Т-Банк объявил о запуске...",
    "source_url": "https://t-bank.ru/news/12345",
    "entities": [...]
  },
  "portfolio_analysis": {
    "substitutes": ["срочный вклад"],
    "net_effect": 0.8,
    "verdict": "прямое повышение ставки каннибализирует более маржинальный вклад"
  },
  "variants": [
    {
      "label": "Неценовое удержание",
      "description": "...",
      "pros": "...",
      "cons": "...",
      "is_recommended": true
    }
  ],
  "status": "new"
}
```

### `POST /api/tactical/{recommendation_id}/feedback`

Обратная связь пользователя.

**Тело:**
```json
{
  "action": "useful",
  "comment": "опционально"
}
```

`action` ∈ `useful`, `not_useful`, `acted_on`, `ignore`.

**Ответ 204:** без тела.

---

## Стратегический контур

### `GET /api/strategic/briefings`

Список актуальных досье (последние 30 дней).

**Query-параметры:**
- `limit` (default: 10)
- `theme` (опционально) — фильтр по slug темы
- `min_score` (опционально)

**Ответ:**
```json
{
  "items": [
    {
      "id": "uuid-...",
      "created_at": "2026-07-08T04:00:00Z",
      "theme": {
        "slug": "deposit_rates_competition",
        "name": "Конкуренция по ставкам вкладов"
      },
      "trend_score": 0.85,
      "duration_months": 19,
      "sen_slope": 1.4,
      "related_b_goal_names": ["Устойчивое лидерство в розничном сегменте"],
      "headline": "Обострение конкуренции за розничные пассивы: устойчивый рост 19 месяцев"
    }
  ],
  "total": 3
}
```

### `GET /api/strategic/{briefing_id}`

Полное досье с тайм-серией.

**Ответ:**
```json
{
  "id": "uuid-...",
  "created_at": "2026-07-08T04:00:00Z",
  "theme": {...},
  "trend_score": 0.85,
  "score_breakdown": {
    "persistence": 0.99,
    "duration": 0.79,
    "source_agreement": 0.8,
    "strategic_relevance": 0.85
  },
  "trend_stats": {
    "mann_kendall_p": 0.0008,
    "sen_slope": 1.4,
    "duration_months": 19,
    "source_agreement_details": [
      {"source_type": "official_press", "trend": "increasing", "p_value": 0.001},
      {"source_type": "industry_media", "trend": "increasing", "p_value": 0.02},
      {"source_type": "financial_results", "trend": "increasing", "p_value": 0.005},
      {"source_type": "regulator_press", "trend": "no trend", "p_value": 0.4}
    ]
  },
  "narrative": {
    "headline": "...",
    "essence": "...",
    "retrospective": "...",
    "forecast": "...",
    "strategic_options": [...],
    "risks_of_ignoring": "..."
  },
  "time_series": {
    "labels": ["2024-06", "2024-07", ..., "2026-06"],
    "values": [10, 10.6, 11.3, ..., 26.5],
    "unit": "mentions per month"
  },
  "related_signals": [
    {
      "signal_id": "sig_2026_07_02_tbank_001",
      "date": "2026-07-02",
      "raw_snippet": "...",
      "source_url": "..."
    }
  ],
  "related_b_goals": [
    {"goal_id": 999, "name": "Устойчивое лидерство в розничном сегменте", "owner_name": "..."}
  ]
}
```

### `POST /api/strategic/{briefing_id}/feedback`

Аналогично тактическому: `useful`, `not_useful`, `acted_on`, `ignore`.

---

## Админка (опционально, если успеваем)

### `GET /api/admin/sources/health`

Здоровье парсеров источников.

**Ответ:**
```json
{
  "items": [
    {
      "id": "tbank_press",
      "name": "Т-Банк — пресс-центр",
      "status": "healthy",
      "last_success_at": "2026-07-02T09:00:00Z",
      "docs_last_24h": 5,
      "docs_total": 342
    },
    {
      "id": "cbr_press",
      "status": "unhealthy",
      "last_error": "HTTP 503",
      "failed_at": "2026-07-02T08:30:00Z",
      "consecutive_failures": 4
    }
  ]
}
```

### `GET /api/admin/stats`

Общая статистика системы.

**Ответ:**
```json
{
  "raw_documents_total": 1247,
  "raw_documents_last_24h": 38,
  "signals_in_graph": 892,
  "recommendations_today": 6,
  "briefings_this_week": 2,
  "extraction_success_rate": 0.94,
  "average_extraction_latency_sec": 3.2
}
```

---

## Общие соглашения

**Пагинация:** `limit` / `offset`. Всегда возвращать `total` в ответе.

**Ошибки:** стандартный формат FastAPI:
```json
{
  "detail": "message here"
}
```

**Коды:**
- `200` — ok
- `204` — ok, без тела (обычно после POST feedback)
- `400` — плохой запрос
- `404` — не найдено
- `422` — ошибка валидации входа
- `500` — что-то сломалось внутри
- `503` — база недоступна

**CORS:** для MVP разрешить `localhost:5173` (dev-порт Vite) и `localhost:3000`.

**Auth:** для MVP аутентификации нет. В production — bearer token, но это roadmap.
