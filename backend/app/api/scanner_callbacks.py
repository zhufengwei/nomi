"""Authenticated scanner callback endpoint with durable replay and object binding."""

import hashlib
from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.session import get_db_session
from app.storage.scanning_webhook import verify_scanner_webhook

router = APIRouter(prefix="/internal/scanner", tags=["scanner-callbacks"])


class ScannerCallback(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    event_id: str = Field(min_length=1, max_length=160, pattern=r"^\S+$")
    job_id: UUID
    attachment_id: UUID
    file_asset_version_id: UUID
    object_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    verdict: Literal["clean", "malicious", "error"]
    failure_code: str | None = Field(default=None, max_length=80)


@router.post("/{provider_id}/callback")
async def receive_scanner_callback(
    provider_id: str,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    timestamp: Annotated[str | None, Header(alias="X-Scanner-Timestamp")] = None,
    signature: Annotated[str | None, Header(alias="X-Scanner-Signature")] = None,
) -> dict[str, object]:
    settings = get_settings()
    configured_provider = settings.supplier_scanner_provider_id.strip()
    secret = settings.supplier_scanner_webhook_secret.encode("utf-8")
    if (
        not configured_provider
        or configured_provider.casefold() == "unavailable"
        or provider_id != configured_provider
        or len(secret) < 32
    ):
        raise HTTPException(status_code=404, detail="Scanner callback is not configured")

    body = await request.body()
    if len(body) > 64 * 1024:
        raise HTTPException(status_code=413, detail="Scanner callback is too large")
    if timestamp is None or signature is None or not verify_scanner_webhook(
        body=body,
        timestamp=timestamp,
        signature=signature,
        secret=secret,
    ):
        raise HTTPException(status_code=401, detail="Invalid scanner callback signature")

    try:
        callback = ScannerCallback.model_validate_json(body)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail="Invalid scanner callback payload") from exc

    body_sha256 = hashlib.sha256(body).hexdigest()
    issued_at = int(timestamp)
    try:
        async with session.begin():
            existing_event = await session.execute(
                text(
                    """
                    SELECT id, callback_body_sha256, callback_timestamp
                    FROM supplier_attachment_scan_job
                    WHERE callback_event_id = :event_id
                    """
                ),
                {"event_id": callback.event_id},
            )
            replay = existing_event.mappings().one_or_none()
            if replay is not None:
                if (
                    str(replay["id"]) == str(callback.job_id)
                    and replay["callback_body_sha256"] == body_sha256
                    and replay["callback_timestamp"] == issued_at
                ):
                    return {"accepted": True, "duplicate": True}
                raise HTTPException(status_code=409, detail="Scanner event ID was already used")

            job_result = await session.execute(
                text(
                    """
                    SELECT id, attachment_id, file_asset_version_id, object_sha256,
                           provider_id, status, lease_expires_at
                    FROM supplier_attachment_scan_job
                    WHERE id = :job_id
                    FOR UPDATE
                    """
                ),
                {"job_id": callback.job_id},
            )
            job = job_result.mappings().one_or_none()
            if job is None:
                raise HTTPException(status_code=404, detail="Scan job not found")
            if (
                job["provider_id"] != configured_provider
                or job["provider_id"] != provider_id
                or str(job["attachment_id"]) != str(callback.attachment_id)
                or str(job["file_asset_version_id"]) != str(callback.file_asset_version_id)
                or job["object_sha256"] != callback.object_sha256
            ):
                raise HTTPException(status_code=409, detail="Scanner callback does not match the scan job")
            if (
                job["status"] != "submitted"
                or job["lease_expires_at"] is None
                or job["lease_expires_at"] <= datetime.now(UTC)
            ):
                raise HTTPException(status_code=409, detail="Scan job is not awaiting a live dispatch lease")

            attachment_result = await session.execute(
                text(
                    """
                    SELECT id, attachment_status, scan_status
                    FROM supplier_application_attachment
                    WHERE id = :attachment_id
                      AND file_asset_version_id = :version_id
                      AND sha256 = :object_sha256
                      AND deleted_at IS NULL
                    FOR UPDATE
                    """
                ),
                {
                    "attachment_id": callback.attachment_id,
                    "version_id": callback.file_asset_version_id,
                    "object_sha256": callback.object_sha256,
                },
            )
            attachment = attachment_result.mappings().one_or_none()
            if (
                attachment is None
                or attachment["attachment_status"] != "pending_validation"
                or attachment["scan_status"] != "pending"
            ):
                raise HTTPException(status_code=409, detail="Attachment is not awaiting this scan result")

            if callback.verdict == "clean":
                job_status, attachment_status, scan_status, verdict = (
                    "clean", "available", "clean", "clean"
                )
            elif callback.verdict == "malicious":
                job_status, attachment_status, scan_status, verdict = (
                    "infected", "quarantined", "infected", "malicious"
                )
            else:
                job_status, attachment_status, scan_status, verdict = (
                    "error", "pending_validation", "error", "error"
                )

            await session.execute(
                text(
                    """
                    UPDATE supplier_attachment_scan_job
                    SET status = :status, verdict = :verdict, failure_code = :failure_code,
                        callback_event_id = :event_id, callback_received_at = now(),
                        callback_timestamp = :callback_timestamp,
                        callback_body_sha256 = :body_sha256, lease_expires_at = NULL, updated_at = now()
                    WHERE id = :job_id
                    """
                ),
                {
                    "status": job_status,
                    "verdict": verdict,
                    "failure_code": callback.failure_code,
                    "event_id": callback.event_id,
                    "callback_timestamp": issued_at,
                    "body_sha256": body_sha256,
                    "job_id": callback.job_id,
                },
            )
            attachment_update = await session.execute(
                text(
                    """
                    UPDATE supplier_application_attachment
                    SET attachment_status = :attachment_status,
                        scan_status = :scan_status,
                        verified_at = CASE WHEN :is_clean THEN now() ELSE NULL END
                    WHERE id = :attachment_id
                      AND file_asset_version_id = :version_id
                      AND sha256 = :object_sha256
                    RETURNING id
                    """
                ),
                {
                    "attachment_status": attachment_status,
                    "scan_status": scan_status,
                    # A separate boolean bind keeps the CASE condition unambiguously
                    # boolean for asyncpg; :scan_status is only assigned to a varchar
                    # column, so PostgreSQL never has to reconcile two inferred types.
                    "is_clean": callback.verdict == "clean",
                    "attachment_id": callback.attachment_id,
                    "version_id": callback.file_asset_version_id,
                    "object_sha256": callback.object_sha256,
                },
            )
            updated_attachment_ids = attachment_update.scalars().all()
            if (
                attachment_update.rowcount != 1
                or len(updated_attachment_ids) != 1
                or str(updated_attachment_ids[0]) != str(callback.attachment_id)
            ):
                raise HTTPException(
                    status_code=409,
                    detail="Attachment is no longer awaiting this scan result",
                )
    except IntegrityError as exc:
        await session.rollback()
        raise HTTPException(status_code=409, detail="Scanner event conflicts with existing evidence") from exc

    return {"accepted": True, "duplicate": False, "verdict": callback.verdict}
