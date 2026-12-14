import hashlib
import json
import re
import secrets
import tempfile
from datetime import UTC, datetime
from pathlib import PurePath
from typing import Annotated, Any, Literal
from urllib.parse import quote
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Header, HTTPException, UploadFile, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool
from starlette.responses import StreamingResponse

from app.core.auth import get_current_account
from app.core.config import get_settings
from app.db.session import get_db_session
from app.storage.local import LocalPrivateStorage
from app.storage.scan_jobs import enqueue_scan_job

router = APIRouter(prefix="/supplier-applications", tags=["supplier-attachments"])

AttachmentStep = Literal[
    "enterprise",
    "factory",
    "products",
    "equipment_capacity",
    "quality_qualification",
    "site_media",
]
_ALLOWED_MIME = {
    "application/pdf": (".pdf",),
    "image/jpeg": (".jpg", ".jpeg"),
    "image/png": (".png",),
}


class UploadIntentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    step_code: AttachmentStep
    filename: str = Field(min_length=1, max_length=255)
    mime_type: Literal["application/pdf", "image/jpeg", "image/png"]
    size_bytes: int = Field(gt=0, le=100 * 1024 * 1024)
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


def _safe_filename(filename: str, mime_type: str) -> str:
    leaf = PurePath(filename.replace("\\", "/")).name
    cleaned = re.sub(r"[^A-Za-z0-9._-]", "_", leaf).strip("._")
    if not cleaned or cleaned in {".", ".."}:
        raise HTTPException(status_code=422, detail="A valid file name is required")
    if PurePath(cleaned).suffix.lower() not in _ALLOWED_MIME[mime_type]:
        raise HTTPException(status_code=422, detail="File extension does not match the declared MIME type")
    return cleaned[:255]


async def _get_uploadable_application(
    session: AsyncSession,
    account_id: str,
    application_id: UUID,
    *,
    for_update: bool = False,
) -> dict[str, Any]:
    lock = "FOR UPDATE OF sa" if for_update else ""
    result = await session.execute(
        text(
            f"""
            SELECT sa.id::text AS id, sa.enterprise_id::text AS enterprise_id,
                   sa.status, sa.applicant_account_id::text AS applicant_account_id
            FROM supplier_application sa
            WHERE sa.id = :application_id
              AND (
                (sa.enterprise_id IS NULL
                 AND sa.applicant_account_id = CAST(:account_id AS uuid))
                OR
                (sa.enterprise_id IS NOT NULL AND EXISTS (
                    SELECT 1
                    FROM enterprise_membership em
                    JOIN enterprise e ON e.id = em.enterprise_id
                    WHERE em.enterprise_id = sa.enterprise_id
                      AND em.user_account_id = CAST(:account_id AS uuid)
                      AND em.membership_status = 'active'
                      AND em.membership_role IN ('owner', 'admin', 'editor')
                      AND e.record_status = 'active'
                ))
              )
            {lock}
            """
        ),
        {"application_id": application_id, "account_id": account_id},
    )
    application = result.mappings().one_or_none()
    if application is None:
        raise HTTPException(status_code=404, detail="Supplier application not found")
    return dict(application)


async def _get_readable_application(
    session: AsyncSession,
    account_id: str,
    application_id: UUID,
) -> dict[str, Any]:
    result = await session.execute(
        text(
            """
            SELECT sa.id::text AS id, sa.enterprise_id::text AS enterprise_id,
                   sa.status, sa.applicant_account_id::text AS applicant_account_id
            FROM supplier_application sa
            WHERE sa.id = :application_id
              AND (
                (sa.enterprise_id IS NULL
                 AND sa.applicant_account_id = CAST(:account_id AS uuid))
                OR
                (sa.enterprise_id IS NOT NULL AND EXISTS (
                    SELECT 1
                    FROM enterprise_membership em
                    JOIN enterprise e ON e.id = em.enterprise_id
                    WHERE em.enterprise_id = sa.enterprise_id
                      AND em.user_account_id = CAST(:account_id AS uuid)
                      AND em.membership_status = 'active'
                      AND em.membership_role IN ('owner', 'admin', 'editor', 'viewer')
                      AND e.record_status = 'active'
                ))
              )
            """
        ),
        {"application_id": application_id, "account_id": account_id},
    )
    application = result.mappings().one_or_none()
    if application is None:
        raise HTTPException(status_code=404, detail="Supplier application not found")
    return dict(application)


async def _audit(
    session: AsyncSession,
    *,
    account_id: str,
    action: str,
    resource_id: UUID,
    outcome: str,
    request_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    await session.execute(
        text(
            """
            INSERT INTO platform_audit_event
                (actor_account_id, actor_type, action, resource_type, resource_id,
                 outcome, request_id, metadata)
            VALUES
                (CAST(:account_id AS uuid), 'enterprise_user', :action,
                 'supplier_application_attachment', :resource_id,
                 :outcome, :request_id, CAST(:metadata AS jsonb))
            """
        ),
        {
            "account_id": account_id,
            "action": action,
            "resource_id": resource_id,
            "outcome": outcome,
            "request_id": request_id,
            "metadata": json.dumps(metadata or {}, ensure_ascii=False),
        },
    )


@router.post(
    "/{application_id}/upload-intents",
    status_code=status.HTTP_201_CREATED,
)
async def create_supplier_upload_intent(
    application_id: UUID,
    body: UploadIntentCreate,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    account: Annotated[dict[str, Any], Depends(get_current_account)],
) -> dict[str, Any]:
    settings = get_settings()
    if body.size_bytes > settings.supplier_attachment_max_bytes:
        raise HTTPException(status_code=413, detail="File exceeds the configured upload limit")

    filename = _safe_filename(body.filename, body.mime_type)
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
    intent_id = uuid4()
    storage_key = f"supplier-applications/{application_id}/{uuid4().hex}"

    async with session.begin():
        application = await _get_uploadable_application(
            session, account["id"], application_id, for_update=True
        )
        if application["status"] not in ("draft", "supplement_required"):
            raise HTTPException(
                status_code=409,
                detail="Attachments can only be added to editable applications",
            )
        await session.execute(
            text(
                """
                INSERT INTO supplier_attachment_upload_intent
                    (id, application_id, created_by_account_id, step_code, storage_key,
                     token_sha256, original_filename, declared_mime_type,
                     expected_size_bytes, expected_sha256, expires_at)
                VALUES
                    (:id, :application_id, CAST(:account_id AS uuid), :step_code, :storage_key,
                     :token_hash, :filename, :mime_type, :size_bytes, :expected_sha256,
                     now() + (:ttl_seconds * interval '1 second'))
                """
            ),
            {
                "id": intent_id,
                "application_id": application_id,
                "account_id": account["id"],
                "step_code": body.step_code,
                "storage_key": storage_key,
                "token_hash": token_hash,
                "filename": filename,
                "mime_type": body.mime_type,
                "size_bytes": body.size_bytes,
                "expected_sha256": body.sha256,
                "ttl_seconds": settings.supplier_upload_intent_ttl_seconds,
            },
        )
        await _audit(
            session,
            account_id=account["id"],
            action="supplier_attachment.upload_intent_created",
            resource_id=application_id,
            outcome="success",
            metadata={"intent_id": str(intent_id), "step_code": body.step_code},
        )

    return {
        "intent_id": str(intent_id),
        "upload_token": token,
        "expires_in_seconds": settings.supplier_upload_intent_ttl_seconds,
        "upload_path": f"/api/v1/supplier-applications/{application_id}/attachments",
    }


def _detect_mime(header: bytes) -> str | None:
    if header.startswith(b"%PDF-"):
        return "application/pdf"
    if header.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if header.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    return None


@router.post(
    "/{application_id}/attachments",
    status_code=status.HTTP_201_CREATED,
)
async def upload_supplier_attachment(
    application_id: UUID,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    upload_token: Annotated[str, Header(alias="X-Upload-Token", min_length=20, max_length=200)],
    file: Annotated[UploadFile, File()],
) -> dict[str, Any]:
    settings = get_settings()
    token_hash = hashlib.sha256(upload_token.encode("utf-8")).hexdigest()
    stored_key: str | None = None
    attachment_id = uuid4()
    asset_id = uuid4()
    version_id = uuid4()
    detected_mime: str | None = None
    actual_sha256 = hashlib.sha256()
    actual_size = 0

    try:
        with tempfile.SpooledTemporaryFile(max_size=2 * 1024 * 1024, mode="w+b") as spool:
            header = b""
            while chunk := await file.read(1024 * 1024):
                actual_size += len(chunk)
                if actual_size > settings.supplier_attachment_max_bytes:
                    raise HTTPException(status_code=413, detail="Uploaded file exceeds the configured limit")
                if len(header) < 16:
                    header += chunk[: 16 - len(header)]
                actual_sha256.update(chunk)
                spool.write(chunk)

            detected_mime = _detect_mime(header)
            if detected_mime is None:
                raise HTTPException(status_code=415, detail="Unsupported or unrecognized file content")
            spool.seek(0)

            async with session.begin():
                intent_result = await session.execute(
                    text(
                        """
                        SELECT intent.id, intent.application_id,
                               intent.created_by_account_id::text AS created_by_account_id,
                               intent.step_code, intent.storage_key, intent.original_filename,
                               intent.declared_mime_type, intent.expected_size_bytes,
                               intent.expected_sha256, intent.expires_at, intent.consumed_at,
                               intent.consumed_attachment_id, intent.revoked_at,
                               application.enterprise_id
                        FROM supplier_attachment_upload_intent intent
                        JOIN supplier_application application
                          ON application.id = intent.application_id
                        WHERE intent.token_sha256 = :token_hash
                          AND intent.application_id = :application_id
                        FOR UPDATE OF intent
                        """
                    ),
                    {"token_hash": token_hash, "application_id": application_id},
                )
                intent = intent_result.mappings().one_or_none()
                if intent is None:
                    raise HTTPException(status_code=401, detail="Invalid upload credential")
                if intent["created_by_account_id"] != account["id"]:
                    raise HTTPException(status_code=403, detail="Upload credential belongs to another account")
                if (
                    intent["consumed_at"] is None
                    and intent["expires_at"] <= datetime.now(UTC)
                ):
                    raise HTTPException(status_code=410, detail="Upload credential has expired")
                if intent["revoked_at"] is not None:
                    raise HTTPException(status_code=409, detail="Upload credential has been revoked")
                if actual_size != intent["expected_size_bytes"]:
                    raise HTTPException(status_code=422, detail="Uploaded file size does not match the upload intent")
                if detected_mime != intent["declared_mime_type"]:
                    raise HTTPException(status_code=415, detail="Detected file type does not match the upload intent")

                digest = actual_sha256.hexdigest()
                if intent["expected_sha256"] and digest != intent["expected_sha256"]:
                    raise HTTPException(status_code=422, detail="Uploaded file checksum does not match the upload intent")

                # A consumed token is replayable only for the exact same content
                # and only when its original attachment still matches the intent.
                # This makes a lost HTTP response safe without creating duplicates.
                if intent["consumed_at"] is not None:
                    if intent["consumed_attachment_id"] is None:
                        raise HTTPException(status_code=409, detail="Upload credential has already been used")
                    existing_result = await session.execute(
                        text(
                            """
                            SELECT id::text AS attachment_id,
                                   file_asset_id::text AS file_asset_id,
                                   file_asset_version_id::text AS file_asset_version_id,
                                   file_name, detected_mime_type, file_size_bytes,
                                   sha256, attachment_status, scan_status
                            FROM supplier_application_attachment
                            WHERE id = :attachment_id
                              AND application_id = :application_id
                              AND uploaded_by_account_id = CAST(:account_id AS uuid)
                              AND file_name = :filename
                              AND detected_mime_type = :mime_type
                              AND file_size_bytes = :size_bytes
                              AND sha256 = :sha256
                              AND deleted_at IS NULL
                            """
                        ),
                        {
                            "attachment_id": intent["consumed_attachment_id"],
                            "application_id": application_id,
                            "account_id": account["id"],
                            "filename": intent["original_filename"],
                            "mime_type": detected_mime,
                            "size_bytes": actual_size,
                            "sha256": digest,
                        },
                    )
                    existing = existing_result.mappings().one_or_none()
                    if existing is None:
                        raise HTTPException(
                            status_code=409,
                            detail="Upload credential was consumed by different or unavailable content",
                        )
                    return {
                        "attachment_id": existing["attachment_id"],
                        "file_asset_id": existing["file_asset_id"],
                        "file_asset_version_id": existing["file_asset_version_id"],
                        "filename": existing["file_name"],
                        "mime_type": existing["detected_mime_type"],
                        "size_bytes": existing["file_size_bytes"],
                        "sha256": existing["sha256"],
                        "attachment_status": existing["attachment_status"],
                        "scan_status": existing["scan_status"],
                    }

                application = await _get_uploadable_application(
                    session, account["id"], application_id, for_update=True
                )
                if application["status"] not in ("draft", "supplement_required"):
                    raise HTTPException(status_code=409, detail="Supplier application is not editable")

                storage = LocalPrivateStorage(settings.private_storage_root)
                stored = await run_in_threadpool(
                    storage.put,
                    intent["storage_key"],
                    spool,
                    max_bytes=settings.supplier_attachment_max_bytes,
                )
                stored_key = stored.key
                if stored.size_bytes != actual_size or stored.sha256 != digest:
                    raise HTTPException(status_code=500, detail="Stored file integrity verification failed")

                await session.execute(
                    text(
                        """
                        INSERT INTO file_asset
                            (id, storage_key, original_name, mime_type, byte_size, sha256,
                             uploaded_by_account_id, ownership_scope, visibility)
                        VALUES
                            (:id, :storage_key, :filename, :mime_type, :size_bytes, :sha256,
                             CAST(:account_id AS uuid), :ownership_scope, 'private')
                        """
                    ),
                    {
                        "id": asset_id,
                        "storage_key": stored_key,
                        "filename": intent["original_filename"],
                        "mime_type": detected_mime,
                        "size_bytes": actual_size,
                        "sha256": digest,
                        "account_id": account["id"],
                        "ownership_scope": (
                            "enterprise_owned" if intent["enterprise_id"] is not None else "applicant_owned"
                        ),
                    },
                )
                await session.execute(
                    text(
                        """
                        INSERT INTO file_asset_version
                            (id, file_asset_id, version_no, storage_key, sha256, byte_size)
                        VALUES (:id, :asset_id, 1, :storage_key, :sha256, :size_bytes)
                        """
                    ),
                    {
                        "id": version_id,
                        "asset_id": asset_id,
                        "storage_key": stored_key,
                        "sha256": digest,
                        "size_bytes": actual_size,
                    },
                )
                await session.execute(
                    text(
                        """
                        INSERT INTO supplier_application_attachment
                            (id, application_id, step_code, storage_key, file_name, mime_type,
                             file_size_bytes, uploaded_by_account_id, file_asset_id,
                             file_asset_version_id, attachment_category, attachment_status,
                             declared_mime_type, detected_mime_type, sha256, scan_status)
                        VALUES
                            (:id, :application_id, :step_code, :storage_key, :filename, :mime_type,
                             :size_bytes, CAST(:account_id AS uuid), :asset_id,
                             :version_id, 'evidence', 'pending_validation',
                             :declared_mime, :detected_mime, :sha256, 'pending')
                        """
                    ),
                    {
                        "id": attachment_id,
                        "application_id": application_id,
                        "step_code": intent["step_code"],
                        "storage_key": stored_key,
                        "filename": intent["original_filename"],
                        "mime_type": detected_mime,
                        "size_bytes": actual_size,
                        "account_id": account["id"],
                        "asset_id": asset_id,
                        "version_id": version_id,
                        "declared_mime": intent["declared_mime_type"],
                        "detected_mime": detected_mime,
                        "sha256": digest,
                    },
                )
                if settings.supplier_scanner_provider_id.strip():
                    await enqueue_scan_job(
                        session,
                        attachment_id=attachment_id,
                        file_asset_version_id=version_id,
                        object_sha256=digest,
                        provider_id=settings.supplier_scanner_provider_id,
                    )

                await session.execute(
                    text(
                        """
                        UPDATE supplier_attachment_upload_intent
                        SET consumed_at = now(), consumed_attachment_id = :attachment_id
                        WHERE id = :intent_id AND consumed_at IS NULL AND revoked_at IS NULL
                        """
                    ),
                    {"intent_id": intent["id"], "attachment_id": attachment_id},
                )
                await _audit(
                    session,
                    account_id=account["id"],
                    action="supplier_attachment.uploaded",
                    resource_id=attachment_id,
                    outcome="success",
                    metadata={
                        "application_id": str(application_id),
                        "file_asset_id": str(asset_id),
                        "file_asset_version_id": str(version_id),
                        "size_bytes": actual_size,
                        "detected_mime_type": detected_mime,
                        "sha256": digest,
                        "scan_status": "pending",
                    },
                )
    except Exception:
        if stored_key is not None:
            storage = LocalPrivateStorage(settings.private_storage_root)
            await run_in_threadpool(storage.delete, stored_key)
        raise
    finally:
        await file.close()

    return {
        "attachment_id": str(attachment_id),
        "file_asset_id": str(asset_id),
        "file_asset_version_id": str(version_id),
        "filename": intent["original_filename"],
        "mime_type": detected_mime,
        "size_bytes": actual_size,
        "sha256": actual_sha256.hexdigest(),
        "attachment_status": "pending_validation",
        "scan_status": "pending",
    }


@router.get("/{application_id}/attachments")
async def list_supplier_attachments(
    application_id: UUID,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    account: Annotated[dict[str, Any], Depends(get_current_account)],
) -> dict[str, Any]:
    await _get_readable_application(session, account["id"], application_id)
    result = await session.execute(
        text(
            """
            SELECT id::text AS id, step_code, file_name, detected_mime_type,
                   file_size_bytes, sha256, attachment_status, scan_status, created_at
            FROM supplier_application_attachment
            WHERE application_id = :application_id
              AND deleted_at IS NULL
            ORDER BY created_at, id
            """
        ),
        {"application_id": application_id},
    )
    return {"items": [dict(row) for row in result.mappings().all()]}


@router.get("/{application_id}/attachments/{attachment_id}/download")
async def download_supplier_attachment(
    application_id: UUID,
    attachment_id: UUID,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    request_id: Annotated[str | None, Header(alias="X-Request-ID", max_length=100)] = None,
) -> StreamingResponse:
    await _get_readable_application(session, account["id"], application_id)
    result = await session.execute(
        text(
            """
            SELECT a.storage_key, a.file_name, a.detected_mime_type,
                   a.file_size_bytes, a.sha256, a.file_asset_version_id::text AS version_id
            FROM supplier_application_attachment a
            WHERE a.id = :attachment_id
              AND a.application_id = :application_id
              AND a.deleted_at IS NULL
              AND a.attachment_status = 'available'
              AND a.scan_status = 'clean'
            """
        ),
        {"attachment_id": attachment_id, "application_id": application_id},
    )
    attachment = result.mappings().one_or_none()
    if attachment is None:
        # Pending, quarantined, legacy, deleted, or cross-application files are never served.
        raise HTTPException(status_code=404, detail="Verified attachment not found")

    settings = get_settings()
    storage = LocalPrivateStorage(settings.private_storage_root)
    try:
        handle = await run_in_threadpool(storage.open, attachment["storage_key"])
    except (FileNotFoundError, ValueError, OSError) as exc:
        await _audit(
            session,
            account_id=account["id"],
            action="supplier_attachment.download_failed",
            resource_id=attachment_id,
            outcome="failure",
            request_id=request_id,
            metadata={"application_id": str(application_id), "reason": "object_unavailable"},
        )
        await session.commit()
        raise HTTPException(status_code=404, detail="Attachment object is unavailable") from exc

    await _audit(
        session,
        account_id=account["id"],
        action="supplier_attachment.downloaded",
        resource_id=attachment_id,
        outcome="success",
        request_id=request_id,
        metadata={
            "application_id": str(application_id),
            "file_asset_version_id": attachment["version_id"],
            "size_bytes": attachment["file_size_bytes"],
            "mime_type": attachment["detected_mime_type"],
            "sha256": attachment["sha256"],
        },
    )
    await session.commit()

    filename = _safe_filename(
        attachment["file_name"] or "attachment",
        attachment["detected_mime_type"],
    )
    ascii_name = re.sub(r"[^A-Za-z0-9._-]", "_", filename) or "attachment"
    encoded_name = quote(filename, safe="")

    def stream_file():
        try:
            while chunk := handle.read(1024 * 1024):
                yield chunk
        finally:
            handle.close()

    return StreamingResponse(
        stream_file(),
        media_type=attachment["detected_mime_type"],
        headers={
            "Content-Length": str(attachment["file_size_bytes"]),
            "Content-Disposition": f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{encoded_name}",
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
