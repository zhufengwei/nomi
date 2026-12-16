"""Authenticated scanner callback endpoint with durable replay and object binding."""

import hashlib
import json
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.db.session import get_db_session
from app.storage.scanning_webhook import verify_scanner_webhook

router = APIRouter(prefix="/internal/scanner", tags=["scanner-callbacks"])


class ScannerCallback(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)

    event_id: str = Field(min_length=1, max_length=160, pattern=r"^\S+$")
    job_id: UUID
    attachment_id: UUID | None = None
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

    async with session.begin():
        result = await session.execute(
            text(
                """
                SELECT nomi_apply_scan_verdict(
                    :provider_id,
                    CAST(:job_id AS uuid),
                    CAST(:attachment_id AS uuid),
                    CAST(:version_id AS uuid),
                    :object_sha256,
                    :verdict,
                    :failure_code,
                    :event_id,
                    CAST(:callback_timestamp AS bigint),
                    :body_sha256
                )::text AS outcome
                """
            ),
            {
                "provider_id": configured_provider,
                "job_id": callback.job_id,
                "attachment_id": callback.attachment_id,
                "version_id": callback.file_asset_version_id,
                "object_sha256": callback.object_sha256,
                "verdict": callback.verdict,
                "failure_code": callback.failure_code,
                "event_id": callback.event_id,
                "callback_timestamp": issued_at,
                "body_sha256": body_sha256,
            },
        )
        outcome = json.loads(result.scalar_one())

    code = outcome.get("code")
    if code == "duplicate":
        return {"accepted": True, "duplicate": True}
    if code == "event_conflict":
        raise HTTPException(status_code=409, detail="Scanner event ID was already used")
    if code == "evidence_conflict":
        raise HTTPException(status_code=409, detail="Scanner event conflicts with existing evidence")
    if code == "not_found":
        raise HTTPException(status_code=404, detail="Scan job not found")
    if code == "mismatch":
        raise HTTPException(status_code=409, detail="Scanner callback does not match the scan job")
    if code == "not_awaiting":
        raise HTTPException(status_code=409, detail="Scan job is not awaiting a live dispatch lease")
    if code == "attachment_not_awaiting":
        raise HTTPException(status_code=409, detail="Attachment is not awaiting this scan result")
    if code == "attachment_state":
        raise HTTPException(
            status_code=409,
            detail="Attachment is no longer awaiting this scan result",
        )
    if code != "ok":
        raise HTTPException(status_code=500, detail="Scanner verdict could not be applied")
    return {"accepted": True, "duplicate": False, "verdict": callback.verdict}
