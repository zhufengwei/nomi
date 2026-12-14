from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: str = "development"
    app_name: str = "Nomi Supplier Platform API"
    api_v1_prefix: str = "/api/v1"
    database_url: str = Field(
        default="postgresql+asyncpg://gnb:gnb_local_change_me@localhost:5432/gnb",
        repr=False,
    )
    cors_origins: list[str] = []
    oidc_provider_id: str = "nomi_oidc"
    oidc_issuer: str | None = None
    oidc_audience: str | None = None
    oidc_jwks_url: str | None = None
    # Logto signs access tokens with ES384; RS256 remains allowed for the
    # previous provider so the integration can be rolled back by configuration.
    oidc_signing_algorithms: list[str] = Field(
        default_factory=lambda: ["RS256", "ES256", "ES384", "PS256"]
    )
    private_storage_root: str = "var/private-uploads"
    supplier_attachment_max_bytes: int = Field(default=20 * 1024 * 1024, ge=1, le=100 * 1024 * 1024)
    supplier_upload_intent_ttl_seconds: int = Field(default=600, ge=60, le=1800)
    supplier_scanner_provider_id: str = ""
    supplier_scanner_webhook_secret: str = Field(default="", repr=False)


@lru_cache
def get_settings() -> Settings:
    return Settings()
