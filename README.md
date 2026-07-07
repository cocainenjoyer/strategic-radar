# Strategic Radar — MVP

Система стратегического мониторинга внешнего инфополя для банка. Проект летнего модуля Product Management, Сбер.

**Что это делает:**
- Тактические карточки: быстрая реакция на действия конкурентов
- Стратегические досье: обнаружение медленных устойчивых трендов
- Отчёт рассинхрона: осиротевшие и конфликтующие цели в системе целеполагания

---

## Как читать этот репозиторий

**Если ты — Claude Code:** читай сначала `CLAUDE.md`, потом `docs/ROADMAP.md`, потом спецификации по своему слою. Не начинай код без чтения соответствующего `docs/*.md`.

**Если ты — новый разработчик в команде:** читай в порядке:
1. `docs/CONCEPT.md` — что за продукт, зачем, какие принципы
2. `docs/ROADMAP.md` — что делаем сейчас
3. `docs/ONTOLOGY.md`, `docs/DATA_SCHEMA.md` — модель данных
4. Дальше — по слою, над которым работаешь

---

## Быстрый старт

### 1. Клонировать и настроить

```bash
git clone <repo>
cd strategic-radar
cp .env.example .env
# GIGACHAT_CREDENTIALS нужен для LLM-извлечения; всё остальное работает без него
make bootstrap   # venv backend (uv) + npm install frontend
```

### 2. Положить исходные данные

- `data/raw/goals_export.xlsx` — выгрузка целей (формат см. `docs/DATA_SCHEMA.md`;
  уровень читается из колонки `board`, если `entity` пустая).
- Конфиги уже в репозитории: `data/seed/{ontology,themes,own_products,sources,aliases,scoring_config}.yaml`.

### 3. Демо одной командой

```bash
make demo
```

Поднимает БД (`--wait` до healthy), инициализирует схему, импортирует цели,
сеет онтологию, собирает документы из трёх живых источников, создаёт
тактическую карточку (сквозной прогон без LLM) и стратегическое досье
на синтетической `[DEMO]`-теме, запускает backend + frontend.

Открой:
- Фронтенд: http://localhost:5173
- API: http://localhost:8000/docs (Swagger)
- Neo4j Browser: http://localhost:7474
- PostgreSQL с хоста: localhost:**5433** (5432 часто занят локальным постгресом)

Пошагово то же самое: `make up` → `make schema` → `make data` → `make fetch` →
`make demo-data` → `make run`. Остановить всё: `make stop`.

### 4. Восстановить связи между уровнями целей

```bash
cd backend
.venv/bin/python -m scripts.link_goals_across_levels --stage=propose  # без GigaChat
#   → эмбеддинги считает локальная модель (extra local-embeddings);
#     для неё рабочий порог --threshold 0.5
# Проверить и вручную подтвердить пары в data/generated/goal_links_candidates.csv
.venv/bin/python -m scripts.link_goals_across_levels --stage=apply
```

### 5. Полярность метрик (для детектора конфликтов, нужен GigaChat)

```bash
.venv/bin/python -m scripts.classify_metric_polarity --stage=propose
# Проверить строки с confidence < 0.8 в data/generated/metric_polarity.csv
.venv/bin/python -m scripts.classify_metric_polarity --stage=apply
```

---

## Как работать с Claude Code

Claude Code настроен через `CLAUDE.md` в корне. Он автоматически подхватывает контекст.

Итеративный цикл работы:

```
1. Открой Claude Code в репозитории
2. Скажи ему конкретную задачу из docs/ROADMAP.md, например: "Сделай T2.2 — парсер Frank Media"
3. Claude Code прочитает CLAUDE.md, ROADMAP.md, SOURCES.md, напишет код
4. Запусти тесты: pytest backend/tests/layer1_ingest/
5. Проверь вручную: python -m scripts.test_parser --source-id frank_media
6. Если ok — коммить, переходи к следующей задаче
```

Не давай Claude Code задачи типа «сделай весь MVP». Работает **пошагово по T-задачам из ROADMAP**.

---

## Структура

```
strategic-radar/
├── CLAUDE.md                    # контекст для Claude Code
├── docs/                        # спецификации
├── backend/                     # FastAPI + аналитика
├── frontend/                    # React + TypeScript
├── data/
│   ├── raw/                     # исходные Excel-выгрузки
│   ├── seed/                    # yaml-конфиги
│   ├── historical/              # исторические архивы (для ретро-валидации)
│   └── generated/               # промежуточные файлы (кандидаты связей и т.д.)
├── docker-compose.yml
└── .env.example
```

---

## Тесты

```bash
cd backend
pytest                                        # все тесты
pytest tests/layer4_analytics/ -v             # тесты аналитики
pytest tests/layer4_analytics/test_scoring.py::test_impact_higher_is_threat  # один тест
```

Обязательно покрыть тестами:
- Тактический скоринг (все факторы)
- Портфельный фильтр
- Тренд-тесты (на синтетических рядах)
- Три детектора рассинхрона (на синтетических графах)

---

## Известные ограничения MVP

- Аутентификации нет
- Один пользователь на всех
- GigaChat через публичный API — только на неконфиденциальных данных
- Whitelist из 5-10 источников
- Веса скоринга заданы экспертно, не обучаются
- UI — минимальный, не product-ready

Это всё **сознательные решения**, см. `docs/CONCEPT.md`. Они не в долге, они в roadmap.

---

## Полезные команды

Все скрипты запускаются из `backend/` через `.venv/bin/python`.

```bash
# Прогнать один парсер и посмотреть/сохранить результат
python -m scripts.test_parser --source-id frank_media --limit 5 [--save]

# Сквозной тактический прогон без LLM: пресс-релиз → граф → скоринг → карточка
python -m scripts.demo_tactical

# Демо расхода токенов GigaChat на один проход (работает без креденшелов)
python -m scripts.demo_llm_usage

# Синтетическая история для стратегического демо (создаёт [DEMO]-тему)
python -m scripts.seed_demo_history [--wipe]

# Ретро-валидация тренд-детектора «по состоянию на дату»
python -m scripts.backtest_strategic --up-to 2026-01-01 [--theme slug]
# → отчёт в data/generated/backtest_report.md

# Мониторинг потребления токенов
curl localhost:8000/api/admin/llm-usage?days=7
```

---

## Что делать, если сломалось

- **Neo4j не поднимается** → `docker-compose logs neo4j`, обычно проблема с памятью или паролем в `.env`
- **PostgreSQL «порт занят»** → compose публикует его на 5433, локальные скрипты ходят туда же (дефолт в `app/config.py`)
- **GigaChat 401** → перевыпустить credentials, они живут ограниченное время
- **Парсер вернул 0 документов** → сайт мог поменять вёрстку, посмотри HTML вручную
- **LLM возвращает не-JSON** → проверь промпт, добавь пример в few-shot
- **Extraction precision упал** → см. цикл улучшения качества в `docs/PROMPTS.md`

Известные блокировки источников (2026-07):
- `tbank.ru`, `alfabank.ru` — обрывают TLS-хендшейк не-браузерным клиентам; нужен headless-браузер или прокси (парсер `html_press_center` готов)
- `banki.ru` — JS-челлендж антибота вместо RSS
- Frank Media переехал на `frankmedia.ru` (старый `frankrg.com/feed` — 404)

---

## Команда

TBD

## Лицензия

TBD
