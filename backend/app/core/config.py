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
    private_storage_backend: str = "local"
    private_storage_s3_endpoint_url: str = ""
    private_storage_s3_bucket: str = ""
    private_storage_s3_region: str = "us-east-1"
    private_storage_s3_access_key_id: str = Field(default="", repr=False)
    private_storage_s3_secret_access_key: str = Field(default="", repr=False)
    private_storage_s3_addressing_style: str = "path"
    private_storage_s3_timeout_seconds: int = Field(default=30, ge=1, le=300)
    supplier_attachment_max_bytes: int = Field(default=20 * 1024 * 1024, ge=1, le=100 * 1024 * 1024)
    supplier_upload_intent_ttl_seconds: int = Field(default=600, ge=60, le=1800)
    supplier_scanner_provider_id: str = ""
    supplier_scanner_webhook_secret: str = Field(default="", repr=False)
    supplier_scanner_callback_base_url: str = ""
    supplier_scanner_clamav_host: str = ""
    supplier_scanner_clamav_port: int = Field(default=3310, ge=1, le=65535)
    supplier_scanner_clamav_timeout_seconds: int = Field(default=30, ge=1, le=300)
    supplier_scanner_callback_timeout_seconds: int = Field(default=15, ge=1, le=120)
    supplier_scanner_worker_batch_size: int = Field(default=1, ge=1, le=100)
    supplier_scanner_worker_lease_seconds: int = Field(default=90, ge=15, le=900)
    supplier_scanner_worker_max_dispatch_attempts: int = Field(default=5, ge=1, le=20)
    supplier_scanner_worker_poll_interval_seconds: int = Field(default=5, ge=1, le=300)


@lru_cache
def get_settings() -> Settings:
    return Settings()
