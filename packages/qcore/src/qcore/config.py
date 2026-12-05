"""Configuration: environment variables (secrets) + YAML files (behaviour).

Secrets (API tokens, DB passwords) come ONLY from environment variables / .env and are
never written to logs, the audit trail, or the API. YAML holds non-secret behaviour.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[4]  # quantforge/
CONFIG_DIR = ROOT / "config"
DATA_DIR = ROOT / "data"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="QF_", env_file=str(ROOT / ".env"), env_file_encoding="utf-8", extra="ignore")

    env: str = "dev"
    database_url: str = Field(default=f"sqlite:///{DATA_DIR / 'quantforge.db'}")
    redis_url: str | None = None
    account_currency: str = "USD"
    initial_balance: float = 100_000.0
    trading_mode: str = "SIMULATION"  # SIMULATION | PAPER | LIVE
    live_trading_enabled: bool = False  # second key; LIVE also needs config/live_authorization.yaml
    risk_signing_key: SecretStr = SecretStr("dev-only-change-me")
    api_token: SecretStr | None = None  # if set, terminal API requires 'Authorization: Bearer <token>'
    log_level: str = "INFO"
    log_json: bool = False

    # Broker / data credentials (all optional; features report "credentials missing" if absent)
    oanda_token: SecretStr | None = None
    oanda_account_id: str | None = None
    oanda_environment: str = "practice"  # practice | live
    ibkr_host: str = "127.0.0.1"
    ibkr_port: int = 7497  # 7497 = TWS paper, 4002 = Gateway paper
    ibkr_client_id: int = 17
    telegram_bot_token: SecretStr | None = None
    telegram_chat_id: str | None = None

    config_dir: Path = CONFIG_DIR
    data_dir: Path = DATA_DIR


def load_yaml(name: str, config_dir: Path = CONFIG_DIR) -> dict[str, Any]:
    p = config_dir / name
    if not p.exists():
        example = config_dir / name.replace(".yaml", ".example.yaml")
        p = example if example.exists() else p
    if not p.exists():
        return {}
    return yaml.safe_load(p.read_text()) or {}


def get_settings() -> Settings:
    return Settings()
