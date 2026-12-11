from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    bot_token: str
    bot_username: str = "propisnoibot"

    polza_api_key: str
    polza_base_url: str = "https://api.polza.ai/v1"

    admin_id: int

    fast_model: str = "openai/gpt-4o-mini"
    pro_model: str = "anthropic/claude-sonnet-4-6"

    enable_web_search: bool = True

    db_path: str = "propis.db"
    history_limit: int = 20


settings = Settings()


# ─── Тарифы Stars ───
STARS_PACKAGES: list[tuple[int, int, str]] = [
    (100, 30, "Стартовый"),
    (350, 80, "Оптимальный"),
    (1000, 160, "Максимальный"),
]

# ─── Стоимость запросов ───
COST_FAST_SEARCH = 4      # Fast + поиск (было 2)
COST_FAST_PLAIN = 2       # Fast без поиска
COST_PRO = 10             # Pro (было 6)

# ─── Ограничения ───
MAX_ANSWER_TOKENS = 800
MAX_INPUT_CHARS = 700

# ─── Доплата за длинный контекст в Pro ───
# Базовая история: 2000 токенов включено в цену.
# За каждые следующие 1000 токенов истории — +1 кредит.
PRO_CONTEXT_FREE_TOKENS = 2000
PRO_CONTEXT_EXTRA_COST = 3


# ─── Бесплатные запросы ───
# Работают ТОЛЬКО в Fast-режиме.
FREE_REQUESTS_ON_START = 3
FREE_REQUESTS_PER_MONTH = 3

MODE_FAST = "fast"
MODE_PRO = "pro"
