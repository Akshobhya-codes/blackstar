"""Server-side configuration. Secrets live only here (loaded from env / .env)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[3]  # repo root (Blackstar/)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(ROOT / ".env", ROOT / "backend" / ".env"),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    # --- App ---
    app_env: str = "development"
    api_host: str = "127.0.0.1"
    api_port: int = 8800
    api_token: str = ""  # if set, mutating endpoints require `Authorization: Bearer <token>`
    data_dir: Path = ROOT / "data"
    http_user_agent: str = "Blackstar/0.1 (market-intelligence research; contact via repo)"
    cors_origins: list[str] = ["http://localhost:5173", "http://127.0.0.1:5173"]

    # --- Reasoning (LLM) ---
    openai_api_key: str = ""
    openai_model: str = "gpt-6.2-sol"
    openai_base_url: str = ""  # optional, for OpenAI-compatible gateways (e.g. ASI:One, AIsa)

    # --- Fetch.ai ---
    agentverse_api_key: str = ""
    agent_seed_prefix: str = ""  # REQUIRED for stable agent addresses; any long random string
    agents_mailbox: bool = True
    agents_base_port: int = 8101
    agents_enabled: bool = True  # backend calls agents over uAgents; falls back to in-process

    # --- Physical / official data ---
    eia_api_key: str = ""
    firms_map_key: str = ""
    copernicus_client_id: str = ""
    copernicus_client_secret: str = ""

    # --- News / search ---
    serper_api_key: str = ""
    gdelt_enabled: bool = True
    sec_edgar_enabled: bool = True
    sec_user_agent: str = ""  # SEC requires "Name email@domain" identifying the requester

    # --- Market data ---
    finnhub_api_key: str = ""
    yahoo_unofficial_enabled: bool = False  # opt-in: unofficial endpoint, personal research use only
    coinbase_enabled: bool = True

    # --- Execution (testnet only unless explicitly enabled) ---
    execution_mode: str = Field("paper", pattern="^(paper|testnet|production)$")
    allow_production: bool = False  # second key that must ALSO be true for production
    riverbit_base_url: str = "https://pre-api.riverbit.io"
    riverbit_agent_private_key: str = ""  # API/agent wallet key (trade-only), authorised by master wallet
    riverbit_master_address: str = ""
    onex_base_url: str = "https://api-testnet-stable.1024ex.com"
    onex_api_key: str = ""
    onex_api_secret: str = ""

    # --- Risk limits (hard caps; Risk Guardian can only go lower) ---
    risk_max_position_usd: float = 100.0
    risk_max_leverage: float = 2.0
    risk_max_loss_usd: float = 20.0
    risk_min_confidence: float = 0.6
    risk_paper_equity_usd: float = 10_000.0

    # --- Sponsors / marketplace extras ---
    glasser_api_key: str = ""
    aisa_api_key: str = ""


@lru_cache
def get_settings() -> Settings:
    s = Settings()
    s.data_dir.mkdir(parents=True, exist_ok=True)
    (s.data_dir / "imagery").mkdir(exist_ok=True)
    (s.data_dir / "cache").mkdir(exist_ok=True)
    return s
