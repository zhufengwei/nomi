"""Durable scan-job queue primitives.

Claims use expiring leases. A worker crash can therefore be recovered by
another worker, while the provider idempotency key remains stable for the
same scan attempt. These functions never approve attachments.

All writes go through controlled SECURITY DEFINER functions so the runtime
database role never mutates scan-job evidence directly, including jobs that
are bound only to an immutable file version (no supplier attachment).
"""

import hashlib
from typing import Any
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


def scan_job_idempotency_key(
    *, provider_id: str, attachment_id: UUID, file_asset_version_id: UUID, attempt_number: int
) -> str:
    normalized_provider = provider_id.strip()
    if not normalized_provider or normalized_provider.casefold() == "unavailable":
        raise ValueError("A configured scanner provider identity is required")
    if attempt_number < 1:
        raise ValueError("attempt_number must be positive")
    material = (
        f"{normalized_provider}:{attachment_id}:{file_asset_version_id}:{attempt_number}"
    ).encode()
    return hashlib.sha256(material).hexdigest()


async def enqueue_scan_job(
    session: AsyncSession,
    *,
    attachment_id: UUID,
    file_asset_version_id: UUID,
    object_sha256: str,
    provider_id: str,
    attempt_number: int = 1,
) -> dict[str, Any]:
    """Insert one immutable attachment-version scan attempt idempotently."""
    if len(object_sha256) != 64 or any(c not in "0123456789abcdef" for c in object_sha256):
        raise ValueError("object_sha256 must be a lowercase SHA-256 digest")
    normalized_provider = provider_id.strip()
    key = scan_job_idempotency_key(
        provider_id=normalized_provider,
        attachment_id=attachment_id,
        file_asset_version_id=file_asset_version_id,
        attempt_number=attempt_number,
    )
    result = await session.execute(
        text(
            """
            SELECT id, attachment_id, file_asset_version_id, object_sha256,
                   provider_id, status, attempt_number, idempotency_key,
                   dispatch_attempts, lease_expires_at
            FROM nomi_enqueue_scan_job(
                CAST(:attachment_id AS uuid),
                CAST(:version_id AS uuid),
                :object_sha256,
                :provider_id,
                :attempt_number
            )
            """
        ),
        {
            "attachment_id": attachment_id,
            "version_id": file_asset_version_id,
            "object_sha256": object_sha256,
            "provider_id": normalized_provider,
            "attempt_number": attempt_number,
        },
    )
    job = result.mappings().one_or_none()
    if job is None:
        raise ValueError("Attachment version is not eligible for a scan job")
    if (
        str(job["idempotency_key"]) != key
        or str(job["attachment_id"]) != str(attachment_id)
        or str(job["file_asset_version_id"]) != str(file_asset_version_id)
        or job["object_sha256"] != object_sha256
        or job["provider_id"] != normalized_provider
    ):
        raise RuntimeError("Idempotency key resolved to a conflicting scan job")
    return dict(job)


async def claim_scan_jobs(
    session: AsyncSession,
    *,
    provider_id: str,
    batch_size: int = 20,
    lease_seconds: int = 90,
    max_dispatch_attempts: int = 5,
) -> list[dict[str, Any]]:
    """Claim queued or expired-lease jobs with bounded, recoverable delivery."""
    normalized_provider = provider_id.strip()
    if not normalized_provider or normalized_provider.casefold() == "unavailable":
        return []
    if batch_size < 1 or batch_size > 100:
        raise ValueError("batch_size must be between 1 and 100")
    if lease_seconds < 15 or lease_seconds > 900:
        raise ValueError("lease_seconds must be between 15 and 900")
    if max_dispatch_attempts < 1 or max_dispatch_attempts > 20:
        raise ValueError("max_dispatch_attempts must be between 1 and 20")

    result = await session.execute(
        text(
            """
            SELECT id, attachment_id, file_asset_version_id, object_sha256,
                   provider_id, attempt_number, idempotency_key, dispatch_attempts,
                   lease_expires_at
            FROM nomi_claim_scan_jobs(
                :provider_id,
                :batch_size,
                :lease_seconds,
                :max_dispatch_attempts
            )
            """
        ),
        {
            "provider_id": normalized_provider,
            "batch_size": batch_size,
            "lease_seconds": lease_seconds,
            "max_dispatch_attempts": max_dispatch_attempts,
        },
    )
    return [dict(row) for row in result.mappings().all()]


async def release_scan_job_dispatch_failure(
    session: AsyncSession,
    *,
    job_id: UUID,
    provider_id: str,
    error_code: str,
    max_dispatch_attempts: int = 5,
) -> bool:
    """Release a failed delivery for retry, or terminate after the bounded limit."""
    normalized_provider = provider_id.strip()
    if not normalized_provider or normalized_provider.casefold() == "unavailable":
        raise ValueError("A configured scanner provider identity is required")
    if max_dispatch_attempts < 1 or max_dispatch_attempts > 20:
        raise ValueError("max_dispatch_attempts must be between 1 and 20")
    safe_error = "".join(ch for ch in error_code if ch.isalnum() or ch in "._-")[:80]
    safe_error = safe_error or "dispatch_failed"
    result = await session.execute(
        text(
            """
            SELECT nomi_release_scan_job_dispatch_failure(
                CAST(:job_id AS uuid),
                :provider_id,
                :error_code,
                :max_dispatch_attempts
            ) AS released
            """
        ),
        {
            "job_id": job_id,
            "provider_id": normalized_provider,
            "error_code": safe_error,
            "max_dispatch_attempts": max_dispatch_attempts,
        },
    )
    return bool(result.scalar_one())
