from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

LEGAL_DISCLAIMER = (
    "Análise automatizada de apoio à decisão; não substitui revisão jurídica por "
    "advogado nem constitui promessa ou garantia de retorno financeiro."
)

PLAN_LIMITS: dict[str, dict[str, int]] = {
    "free": {
        "monthly_analyses": 5,
        "max_pdf_pages": 60,
        "max_members": 2,
    },
    "starter": {
        "monthly_analyses": 40,
        "max_pdf_pages": 150,
        "max_members": 5,
    },
    "pro": {
        "monthly_analyses": 250,
        "max_pdf_pages": 300,
        "max_members": 25,
    },
}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=(
            str(Path(__file__).resolve().parents[4] / ".env"),
            ".env",
        ),
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_env: str = "development"
    app_name: str = "Analista de Leilões"
    api_v1_prefix: str = "/api/v1"
    api_cors_origins: str = "http://localhost:3000"

    # Database (PostgreSQL 16 in Docker/prod; SQLite async fallback for local dev)
    database_url: str = "sqlite+aiosqlite:///./local_dev.db"

    # Redis
    redis_url: str = "redis://localhost:6379/0"

    # Private Object Storage (LGPD)
    storage_backend: Literal["local", "s3"] = "local"
    local_storage_dir: str = "./local_storage"
    s3_endpoint_url: str = "http://localhost:9000"
    s3_access_key: str = "minioadmin"
    s3_secret_key: str = "minioadmin"
    s3_bucket_name: str = "leiloes-docs-private"
    s3_region: str = "us-east-1"

    # Security & JWT
    jwt_secret_key: str = Field(
        default="dev-insecure-secret-change-in-production-64-chars-minimum-key"
    )
    jwt_algorithm: str = "HS256"
    jwt_access_token_expire_minutes: int = 60
    jwt_refresh_token_expire_days: int = 7

    # Caixa collector
    caixa_default_uf: str = "SP"
    caixa_user_agent: str = "AnalistaLeiloesBot/0.1 (+respeitando-termos-e-robots)"

    # LLM Providers (Dual Independent Reading)
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"

    openai_api_key: str = ""
    openai_model: str = "gpt-4.1-mini"

    # DataJud CNJ Public API (rotatable public key)
    datajud_api_key: str = ""
    datajud_timeout_seconds: float = 15.0

    # LGPD & Upload limits
    default_data_retention_days: int = 90
    max_upload_mb: int = 50

    @property
    def cors_origins_list(self) -> list[str]:
        return [o.strip() for o in self.api_cors_origins.split(",") if o.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
