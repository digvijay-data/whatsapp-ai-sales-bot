"""Runtime settings, read from environment variables (or a .env file)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

PACKAGE_DIR = Path(__file__).resolve().parent
DEFAULT_BUSINESS_DIR = PACKAGE_DIR / "data" / "business"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # demo: no WhatsApp/LLM credentials needed, replies are stored instead of sent.
    # live: replies go out through the WhatsApp Cloud API.
    wabot_mode: str = "demo"
    database_url: str = "sqlite:///./wabot.db"
    business_dir: Path = DEFAULT_BUSINESS_DIR

    # WhatsApp Cloud API
    whatsapp_token: str = ""
    whatsapp_phone_number_id: str = ""
    whatsapp_verify_token: str = "change-me"
    whatsapp_app_secret: str = ""
    graph_api_version: str = "v26.0"
    owner_wa_id: str = ""

    # LLM (optional). Without a key the bot uses its local NLU + extractive answers.
    anthropic_api_key: str = ""
    llm_model: str = "claude-opus-5-5"
    llm_effort: str = "low"

    # Lead sinks: comma separated list of csv, sheets, webhook
    lead_sinks: str = "csv"
    leads_csv_path: Path = Path("data/leads.csv")
    google_sheet_id: str = ""
    google_service_account_file: str = ""
    crm_webhook_url: str = ""

    # Admin API key for the REST endpoints (required in live mode)
    admin_api_key: str = ""

    @property
    def live(self) -> bool:
        return self.wabot_mode.lower() == "live"

    @property
    def llm_enabled(self) -> bool:
        return bool(self.anthropic_api_key)


@lru_cache
def get_settings() -> Settings:
    return Settings()
