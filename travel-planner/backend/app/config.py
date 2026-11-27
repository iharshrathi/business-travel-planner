"""Application settings.

Every secret and switch comes from environment variables (see .env.example).
Nothing sensitive is hardcoded here.
"""
import logging
import os
import secrets
from dataclasses import dataclass

logger = logging.getLogger("travel")


def _flag(name: str, default: bool = False) -> bool:
    return os.environ.get(name, str(default)).strip().lower() in ("1", "true", "yes", "on")


@dataclass
class Settings:
    # --- Platform ---
    database_url: str
    jwt_secret: str
    jwt_minutes: int
    cors_origins: list
    company_name: str

    # --- LLM (optional: without a key the agents use rule-based fallbacks) ---
    anthropic_api_key: str
    anthropic_model: str

    # --- Travel data providers (optional: missing keys => labelled mock adapters) ---
    amadeus_client_id: str
    amadeus_client_secret: str
    amadeus_base_url: str
    opentripmap_key: str
    ors_key: str
    weather_live: bool  # Open-Meteo needs no key; set WEATHER_LIVE=false to disable
    force_mock: bool  # TRAVEL_FORCE_MOCK=1 turns every live adapter off (used by tests)

    # --- Reliability ---
    tool_timeout_s: float
    tool_retries: int
    agent_retries: int

    @classmethod
    def from_env(cls) -> "Settings":
        secret = os.environ.get("JWT_SECRET", "")
        if not secret:
            secret = secrets.token_urlsafe(32)
            logger.warning("JWT_SECRET is not set - using a random one. Logins reset on restart.")
        amadeus_env = os.environ.get("AMADEUS_ENV", "test").lower()
        amadeus_url = "https://api.amadeus.com" if amadeus_env == "production" else "https://test.api.amadeus.com"
        return cls(
            database_url=os.environ.get("DATABASE_URL", "sqlite:///./travel_dev.db"),
            jwt_secret=secret,
            jwt_minutes=int(os.environ.get("JWT_MINUTES", "720")),
            cors_origins=[o.strip() for o in os.environ.get("CORS_ORIGINS", "http://localhost:5173").split(",")],
            company_name=os.environ.get("COMPANY_NAME", "Your Company"),
            anthropic_api_key=os.environ.get("ANTHROPIC_API_KEY", ""),
            anthropic_model=os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-5-5"),
            amadeus_client_id=os.environ.get("AMADEUS_CLIENT_ID", ""),
            amadeus_client_secret=os.environ.get("AMADEUS_CLIENT_SECRET", ""),
            amadeus_base_url=amadeus_url,
            opentripmap_key=os.environ.get("OPENTRIPMAP_API_KEY", ""),
            ors_key=os.environ.get("ORS_API_KEY", ""),
            weather_live=_flag("WEATHER_LIVE", True),
            force_mock=_flag("TRAVEL_FORCE_MOCK", False),
            tool_timeout_s=float(os.environ.get("TOOL_TIMEOUT_S", "10")),
            tool_retries=int(os.environ.get("TOOL_RETRIES", "2")),
            agent_retries=int(os.environ.get("AGENT_RETRIES", "1")),
        )

    @property
    def has_amadeus(self) -> bool:
        return bool(self.amadeus_client_id and self.amadeus_client_secret) and not self.force_mock
