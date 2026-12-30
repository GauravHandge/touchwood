import os
from functools import lru_cache
from pathlib import Path
from typing import List
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
ROOT_DIR = BACKEND_DIR.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(str(ROOT_DIR / ".env"), str(BACKEND_DIR / ".env")),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "Touchwood World RMS"
    ENVIRONMENT: str = "development"
    DEBUG: bool = True
    APP_BASE_URL: str = "http://localhost:8000"

    DATABASE_URL: str = "postgresql+psycopg2://postgres:postgres@localhost:5432/touchwood_rms"

    JWT_SECRET_KEY: str = "dev-only-secret-change-in-production-touchwood-world-rms-2026"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 480

    CEO_FULL_NAME: str = "Aarav Mehta"
    CEO_EMPLOYEE_ID: str = "TW-0001"
    CEO_EMAIL: str = "ceo@touchwoodworld.com"
    CEO_PHONE: str = "+91 98000 00001"
    CEO_PASSWORD: str = "TouchwoodCEO@2026"

    GROQ_API_KEY: str = ""
    GROQ_MODEL: str = "openai/gpt-oss-120b"

    EMAIL_PROVIDER: str = "none"
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM_EMAIL: str = "recruitment@touchwoodworld.com"
    SMTP_USE_TLS: bool = True
    RESEND_API_KEY: str = ""

    REDIS_URL: str = "redis://localhost:6379/0"

    UPLOAD_DIR: str = str(BACKEND_DIR / "uploads")
    MAX_UPLOAD_MB: int = 10
    RATE_LIMIT_PER_MIN: int = 180
    CORS_ORIGINS: str = "http://localhost:8000,http://127.0.0.1:8000"

    SEED_DEMO_DATA: bool = False

    @property
    def cors_origins_list(self) -> List[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]

    @property
    def upload_path(self) -> Path:
        p = Path(self.UPLOAD_DIR)
        if not p.is_absolute():
            p = BACKEND_DIR / p
        p.mkdir(parents=True, exist_ok=True)
        return p


@lru_cache
def get_settings() -> Settings:
    return Settings()

