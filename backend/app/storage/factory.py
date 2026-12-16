"""Select and configure the private object storage backend."""

from __future__ import annotations

import re
from functools import lru_cache
from typing import Any
from urllib.parse import urlparse

import boto3
from botocore.config import Config

from app.core.config import Settings, get_settings
from app.storage.base import StorageAdapter
from app.storage.local import LocalPrivateStorage
from app.storage.s3 import S3PrivateStorage

_ALLOWED_BACKENDS = frozenset({"local", "s3"})
_ADDRESSING_STYLES = frozenset({"auto", "path", "virtual"})
_BUCKET_NAME = re.compile(r"^[a-z0-9][a-z0-9.-]{1,61}[a-z0-9]$")


def validate_private_storage_settings(settings: Settings) -> str:
    """Validate the selected backend without touching the network or filesystem."""
    backend = (settings.private_storage_backend or "").strip().lower()
    if backend not in _ALLOWED_BACKENDS:
        raise ValueError("PRIVATE_STORAGE_BACKEND must be 'local' or 's3'")
    if backend == "local":
        if not (settings.private_storage_root or "").strip():
            raise ValueError("PRIVATE_STORAGE_ROOT must be configured for local storage")
        return backend

    endpoint = (settings.private_storage_s3_endpoint_url or "").strip()
    parsed = urlparse(endpoint)
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or parsed.username is not None
        or parsed.password is not None
        or parsed.path not in {"", "/"}
        or parsed.params
        or parsed.query
        or parsed.fragment
    ):
        raise ValueError(
            "PRIVATE_STORAGE_S3_ENDPOINT_URL must be an http(s) origin URL without credentials"
        )
    bucket = (settings.private_storage_s3_bucket or "").strip()
    if not _BUCKET_NAME.fullmatch(bucket) or ".." in bucket:
        raise ValueError("PRIVATE_STORAGE_S3_BUCKET must be a valid private bucket name")
    if not (settings.private_storage_s3_region or "").strip():
        raise ValueError("PRIVATE_STORAGE_S3_REGION must be configured")
    if not (settings.private_storage_s3_access_key_id or "").strip():
        raise ValueError("PRIVATE_STORAGE_S3_ACCESS_KEY_ID must be configured")
    if not settings.private_storage_s3_secret_access_key:
        raise ValueError("PRIVATE_STORAGE_S3_SECRET_ACCESS_KEY must be configured")
    style = (settings.private_storage_s3_addressing_style or "").strip().lower()
    if style not in _ADDRESSING_STYLES:
        raise ValueError("PRIVATE_STORAGE_S3_ADDRESSING_STYLE must be path, virtual or auto")
    return backend


def _create_s3_client(
    *,
    endpoint_url: str,
    region: str,
    access_key_id: str,
    secret_access_key: str,
    addressing_style: str,
    timeout_seconds: int,
) -> Any:
    return boto3.client(
        "s3",
        endpoint_url=endpoint_url,
        region_name=region,
        aws_access_key_id=access_key_id,
        aws_secret_access_key=secret_access_key,
        config=Config(
            connect_timeout=5,
            read_timeout=timeout_seconds,
            retries={"max_attempts": 3, "mode": "standard"},
            signature_version="s3v4",
            s3={"addressing_style": addressing_style},
        ),
    )


@lru_cache(maxsize=8)
def _cached_s3_client(
    endpoint_url: str,
    region: str,
    access_key_id: str,
    secret_access_key: str,
    addressing_style: str,
    timeout_seconds: int,
) -> Any:
    return _create_s3_client(
        endpoint_url=endpoint_url,
        region=region,
        access_key_id=access_key_id,
        secret_access_key=secret_access_key,
        addressing_style=addressing_style,
        timeout_seconds=timeout_seconds,
    )


def clear_private_storage_cache() -> None:
    _cached_s3_client.cache_clear()


def get_private_storage(
    settings: Settings | None = None, *, read_only: bool = False
) -> StorageAdapter:
    resolved = settings or get_settings()
    backend = validate_private_storage_settings(resolved)
    if backend == "local":
        return LocalPrivateStorage(resolved.private_storage_root, read_only=read_only)

    client = _cached_s3_client(
        resolved.private_storage_s3_endpoint_url.strip().rstrip("/"),
        resolved.private_storage_s3_region.strip(),
        resolved.private_storage_s3_access_key_id.strip(),
        resolved.private_storage_s3_secret_access_key,
        resolved.private_storage_s3_addressing_style.strip().lower(),
        resolved.private_storage_s3_timeout_seconds,
    )
    return S3PrivateStorage(
        client=client,
        bucket=resolved.private_storage_s3_bucket.strip(),
        read_only=read_only,
    )
