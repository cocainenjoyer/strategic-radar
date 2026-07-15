from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    # Базы данных
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_user: str = "neo4j"
    neo4j_password: str = "changeme"
    # 5433 — хост-порт compose-постгреса (5432 занят локальным PostgreSQL)
    postgres_url: str = "postgresql+asyncpg://sr_user:changeme@localhost:5433/strategic_radar"
    redis_url: str = "redis://localhost:6379/0"

    # GigaChat
    gigachat_credentials: str = ""
    gigachat_scope: str = "GIGACHAT_API_PERS"
    gigachat_model: str = "GigaChat-Pro"
    gigachat_embeddings_model: str = "Embeddings"
    gigachat_verify_ssl: bool = False
    # Бюджеты токенов (см. layer2_extract/usage.py enforce_budget).
    # Суммарный за всё время — жёсткий предел на весь пилот.
    gigachat_token_budget: int = 5_000_000
    # На один прогон (демо, один цикл пайплайна) — страховка от разового
    # неконтролируемого расхода. Карточка ~2к, документ ~4к токенов.
    gigachat_run_token_budget: int = 100_000

    # Приложение
    app_env: str = "development"
    log_level: str = "INFO"
    cors_origins: str = "http://localhost:5173"

    # Пороги скоринга
    tactical_threshold: float = 0.6
    strategic_threshold: float = 0.7

    # Планировщик
    scheduler_enabled: bool = True
    scheduler_timezone: str = "Europe/Moscow"
    # Раз в час — для наглядности демо; в проде раз в неделю (T3.7)
    strategic_run_interval_minutes: int = 60


settings = Settings()
