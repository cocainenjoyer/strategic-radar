# Strategic Radar — команды разработки и демо.
# Требования: docker, uv (https://docs.astral.sh/uv/), node 20+.

BACKEND=cd backend && .venv/bin/python

.PHONY: bootstrap up schema data fetch demo-data run demo test lint stop

## Разовая настройка: venv + зависимости backend и frontend
bootstrap:
	cd backend && uv venv .venv && uv pip install -p .venv -e '.[dev]'
	cd frontend && npm install

## Инфраструктура: Neo4j, PostgreSQL (хост-порт 5433), Redis
up:
	docker compose up -d --wait neo4j postgres redis

## Схема обеих БД (идемпотентно)
schema: up
	$(BACKEND) -m scripts.init_schema

## Импорт целей + онтология (goals_export.xlsx должен лежать в data/raw/)
data: schema
	$(BACKEND) -m scripts.import_goals
	$(BACKEND) -m scripts.seed_ontology

## Разовый сбор документов из включённых источников
fetch:
	$(BACKEND) -m scripts.test_parser --source-id frank_media --save --limit 0
	$(BACKEND) -m scripts.test_parser --source-id rbc_finance --save --limit 0
	$(BACKEND) -m scripts.test_parser --source-id cbr_press --save --limit 0

## Наполнение для демо: реальное извлечение всей очереди (тактика на живых
## новостях через GigaChat) + синтетическое стратегическое досье.
## Оба шага идемпотентны — повторный запуск не плодит дубли.
## Нужен GIGACHAT_CREDENTIALS в backend/.env. Без ключа тактику можно показать
## на синтетике: заменить process_queue на demo_tactical (тоже идемпотентен).
demo-data: data fetch
	$(BACKEND) -m scripts.process_queue
	$(BACKEND) -m scripts.seed_demo_history

## Backend (uvicorn) + frontend (vite) локально
run:
	cd backend && .venv/bin/uvicorn app.main:app --port 8000 --reload & \
	cd frontend && npm run dev

## Полное демо одной командой: инфраструктура → данные → приложение
demo: demo-data run

test:
	cd backend && .venv/bin/pytest

lint:
	cd backend && .venv/bin/ruff check app scripts tests && .venv/bin/mypy app scripts

stop:
	-pkill -f "uvicorn app.main:app"
	docker compose down
