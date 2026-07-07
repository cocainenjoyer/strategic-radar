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
# Заполни .env: GIGACHAT_CREDENTIALS обязателен
```

### 2. Положить исходные данные

- `data/raw/goals_export.xlsx` — выгрузка целей из системы целеполагания (формат см. `docs/DATA_SCHEMA.md`).
- `data/seed/ontology.yaml`, `data/seed/themes.yaml`, `data/seed/own_products.yaml`, `data/seed/sources.yaml`, `data/seed/aliases.yaml` — конфиги (шаблоны в `data/seed/_examples/`).

### 3. Поднять инфраструктуру

```bash
docker-compose up -d neo4j postgres redis
docker-compose logs -f neo4j   # дождись "Started."
```

### 4. Инициализировать схему и наполнить

```bash
cd backend
python -m scripts.init_schema
python -m scripts.import_goals
python -m scripts.seed_ontology
```

После этого граф целей загружен, онтология и свои продукты в графе. Детектор рассинхрона уже работает.

### 5. Восстановить связи между уровнями целей

```bash
python -m scripts.link_goals_across_levels --stage=propose
# Проверить и вручную подтвердить пары в data/generated/goal_links_candidates.csv
python -m scripts.link_goals_across_levels --stage=apply
```

### 6. Запустить приложение

```bash
docker-compose up backend frontend
```

Открой:
- Фронтенд: http://localhost:5173
- API: http://localhost:8000/docs (Swagger)
- Neo4j Browser: http://localhost:7474

### 7. Демо-режим

```bash
make demo
```

Одна команда: поднимает всё, наполняет тестовыми данными, парсит несколько источников, запускает бэкфилл истории, показывает три работающих раздела в UI.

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

```bash
# Neo4j — открыть Browser
open http://localhost:7474

# Прогнать один парсер и посмотреть результат
python -m scripts.test_parser --source-id tbank_press --limit 5

# Обработать один документ через LLM и посмотреть JSON
python -m scripts.test_extraction --url https://t-bank.ru/news/12345

# Прогнать тренд-детектор на исторических данных
python -m scripts.backtest_strategic --up-to 2022-01-01

# Оценка качества извлечения на размеченной выборке
python -m scripts.evaluate_extraction --sample data/eval/extraction_ground_truth.json
```

---

## Что делать, если сломалось

- **Neo4j не поднимается** → `docker-compose logs neo4j`, обычно проблема с памятью или паролем в `.env`
- **GigaChat 401** → перевыпустить credentials, они живут ограниченное время
- **Парсер вернул 0 документов** → сайт мог поменять вёрстку, посмотри HTML вручную
- **LLM возвращает не-JSON** → проверь промпт, добавь пример в few-shot
- **Extraction precision упал** → см. цикл улучшения качества в `docs/PROMPTS.md`

---

## Команда

TBD

## Лицензия

TBD
