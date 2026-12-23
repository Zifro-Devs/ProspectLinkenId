from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "si", "sí", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return int(raw.strip())
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        return float(raw.strip())
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    apify_token: str
    apify_actor_id: str
    apify_api_base: str
    apify_instant_url: str
    database_url: str
    profile_price_per_1000_usd: float
    default_execution_mode: str
    default_requested_count: int
    max_requested_count: int
    run_timeout_seconds: int
    poll_interval_seconds: float
    cost_settle_attempts: int
    cost_settle_seconds: float
    openrouter_api_key: str
    openrouter_model: str
    openrouter_base_url: str
    ai_prompt_path: str
    ai_criteria_path: str
    ai_batch_size: int
    ai_max_profiles_per_run: int
    ai_max_output_tokens: int
    ai_temperature: float
    ai_max_profile_chars: int
    ai_reasoning_enabled: bool
    openrouter_input_price_per_1m: float
    openrouter_output_price_per_1m: float
    ai_timeout_seconds: float
    app_username: str
    app_password: str
    auth_secret: str
    auth_session_hours: float
    instant_cap: int
    profile_tier_cap: int
    max_exclude_person_ids: int
    log_level: str
    host: str
    port: int

    @property
    def apify_configured(self) -> bool:
        return bool(self.apify_token)

    @property
    def database_configured(self) -> bool:
        return bool(self.database_url)

    @property
    def openrouter_configured(self) -> bool:
        return bool(self.openrouter_api_key)

    @property
    def auth_enabled(self) -> bool:
        return bool(self.app_password)

    @property
    def actor_slug(self) -> str:
        return self.apify_actor_id.replace("/", "~")


def load_settings() -> Settings:
    mode = os.getenv("DEFAULT_EXECUTION_MODE", "run").strip().lower()
    if mode not in {"run", "instant"}:
        mode = "run"
    return Settings(
        apify_token=os.getenv("APIFY_API_TOKEN", "").strip(),
        apify_actor_id=os.getenv("APIFY_ACTOR_ID", "b2bsearch/people-database-search").strip(),
        apify_api_base=os.getenv("APIFY_API_BASE", "https://api.apify.com").rstrip("/"),
        apify_instant_url=os.getenv(
            "APIFY_INSTANT_URL",
            "https://b2bsearch--people-database-search.apify.actor/",
        ).strip(),
        database_url=os.getenv("DATABASE_URL", "").strip(),
        profile_price_per_1000_usd=_env_float("APIFY_PROFILE_PRICE_PER_1000", 6.0),
        default_execution_mode=mode,
        default_requested_count=_env_int("DEFAULT_REQUESTED_COUNT", 25),
        max_requested_count=max(1, _env_int("MAX_REQUESTED_COUNT", 25)),
        run_timeout_seconds=_env_int("APIFY_RUN_TIMEOUT_SECONDS", 900),
        poll_interval_seconds=_env_float("APIFY_POLL_INTERVAL_SECONDS", 3.0),
        cost_settle_attempts=_env_int("APIFY_COST_SETTLE_ATTEMPTS", 8),
        cost_settle_seconds=_env_float("APIFY_COST_SETTLE_SECONDS", 2.0),
        openrouter_api_key=os.getenv("OPENROUTER_API_KEY", "").strip(),
        openrouter_model=os.getenv("OPENROUTER_MODEL", "deepseek/deepseek-v4.1-flash").strip(),
        openrouter_base_url=os.getenv("OPENROUTER_BASE_URL", "https://openrouter.ai/api/v1").strip().rstrip("/"),
        ai_prompt_path=os.getenv("AI_PROMPT_PATH", "prompts/evaluation_criteria.md").strip(),
        ai_criteria_path=os.getenv("AI_CRITERIA_PATH", "prompts/criteria_answers.json").strip(),
        ai_batch_size=max(1, _env_int("AI_BATCH_SIZE", 5)),
        ai_max_profiles_per_run=max(1, _env_int("AI_MAX_PROFILES_PER_RUN", 100)),
        ai_max_output_tokens=max(800, _env_int("AI_MAX_OUTPUT_TOKENS", 6000)),
        ai_temperature=_env_float("AI_TEMPERATURE", 0.1),
        ai_max_profile_chars=max(2000, _env_int("AI_MAX_PROFILE_CHARS", 12000)),
        ai_reasoning_enabled=_env_bool("AI_REASONING_ENABLED", False),
        openrouter_input_price_per_1m=_env_float("OPENROUTER_INPUT_PRICE_PER_1M", 0.13),
        openrouter_output_price_per_1m=_env_float("OPENROUTER_OUTPUT_PRICE_PER_1M", 0.59),
        ai_timeout_seconds=_env_float("AI_TIMEOUT_SECONDS", 120.0),
        app_username=os.getenv("APP_USERNAME", "admin").strip() or "admin",
        app_password=os.getenv("APP_PASSWORD", "").strip(),
        auth_secret=os.getenv("AUTH_SECRET", "").strip(),
        auth_session_hours=_env_float("AUTH_SESSION_HOURS", 24.0),
        instant_cap=_env_int("INSTANT_API_MAX_RESULTS", 25),
        profile_tier_cap=_env_int("PROFILE_TIER_MAX_RESULTS", 10000),
        max_exclude_person_ids=_env_int("MAX_EXCLUDE_PERSON_IDS", 10000),
        log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
        host=os.getenv("HOST", "127.0.0.1"),
        port=_env_int("PORT", 8000),
    )


settings = load_settings()
