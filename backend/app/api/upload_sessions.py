"""Enterprise-generic upload sessions (Issue #7).

An upload session is a short-lived, single-use, enterprise-scoped intent that
is independent of supplier applications. The bearer token is returned once;
only its SHA-256 digest is stored. Artifact creation and the canonical scan
state transition are performed by controlled SECURITY DEFINER database
functions so the runtime DB role never writes protected upload tables.
"""

import hashlib
import hmac
import json
import secrets
import tempfile
from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Any, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Header, HTTPException, UploadFile, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.api.supplier_attachments import _detect_mime, _safe_filename
from app.api.upload_errors import upload_http_error
from app.api.workbench_products import _require_writer
from app.core.auth import get_current_account
from app.core.config import get_settings
from app.db.session import get_db_session
from app.storage.factory import get_private_storage

router = APIRouter(prefix="/workbench/upload-sessions", tags=["enterprise-upload-sessions"])

AttachmentStep = Literal[
    "enterprise",
    "factory",
    "products",
    "equipment_capacity",
    "quality_qualification",
    "site_media",
]


class GenericUploadPurpose(StrEnum):
    product_image = "product_image"
    enterprise_file = "enterprise_file"


class UploadSessionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    purpose: GenericUploadPurpose
    product_id: UUID | None = None
    model_id: UUID | None = None
    variant_id: UUID | None = None
    step_code: AttachmentStep | None = None
    filename: str = Field(min_length=1, max_length=255)
    mime_type: Literal["application/pdf", "image/jpeg", "image/png"]
    size_bytes: int = Field(gt=0, le=20 * 1024 * 1024)
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def validate_target(self):
        if self.variant_id is not None and self.model_id is None:
            raise ValueError("variant_id requires model_id")
        if self.purpose == GenericUploadPurpose.product_image:
            if self.product_id is None:
                raise ValueError("product_id is required for product_image uploads")
            if self.mime_type not in {"image/jpeg", "image/png"}:
                raise ValueError("product_image uploads require image/jpeg or image/png")
            if self.step_code is not None:
                raise ValueError("step_code is not allowed for product_image uploads")
        else:
            if self.product_id is not None or self.model_id is not None or self.variant_id is not None:
                raise ValueError("enterprise_file uploads cannot include product IDs")
        return self


class UploadSessionRevoke(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID


def normalized_scanner_provider_id() -> str:
    """Return the configured provider id, or '' when scanning is unavailable.

    An empty or ``unavailable`` provider produces no scan job and a pending
    canonical scan state. It never fabricates a clean verdict.
    """
    raw = get_settings().supplier_scanner_provider_id.strip()
    if not raw or raw.casefold() == "unavailable":
        return ""
    return raw


async def assert_model_variant(
    session: AsyncSession,
    product_id: UUID,
    model_id: UUID | None,
    variant_id: UUID | None,
) -> None:
    if model_id is None:
        if variant_id is not None:
            raise HTTPException(status_code=422, detail="variant_id requires model_id")
        return
    model = await session.execute(
        text("SELECT 1 FROM product_model WHERE id = :model_id AND product_id = :product_id"),
        {"model_id": model_id, "product_id": product_id},
    )
    if model.scalar_one_or_none() is None:
        raise HTTPException(status_code=422, detail="model_id does not belong to this product")
    if variant_id is not None:
        variant = await session.execute(
            text(
                """
                SELECT 1 FROM product_variant
                WHERE id = :variant_id AND model_id = :model_id AND product_id = :product_id
                """
            ),
            {"variant_id": variant_id, "model_id": model_id, "product_id": product_id},
        )
        if variant.scalar_one_or_none() is None:
            raise HTTPException(status_code=422, detail="variant_id does not belong to this model")


async def _audit(
    session: AsyncSession,
    *,
    account_id: str,
    action: str,
    resource_type: str,
    resource_id: UUID | str,
    outcome: str,
    metadata: dict[str, Any] | None = None,
) -> None:
    await session.execute(
        text(
            """
            INSERT INTO platform_audit_event
                (actor_account_id, actor_type, action, resource_type, resource_id,
                 outcome, metadata)
            VALUES
                (CAST(:account_id AS uuid), 'enterprise_user', :action,
                 :resource_type, CAST(:resource_id AS uuid), :outcome, CAST(:metadata AS jsonb))
            """
        ),
        {
            "account_id": account_id,
            "action": action,
            "resource_type": resource_type,
            "resource_id": str(resource_id),
            "outcome": outcome,
            "metadata": json.dumps(metadata or {}, ensure_ascii=False),
        },
    )


async def create_upload_session(
    session: AsyncSession,
    account_id: str,
    *,
    enterprise_id: UUID,
    purpose: str,
    filename: str,
    mime_type: str,
    size_bytes: int,
    sha256: str | None = None,
    product_id: UUID | None = None,
    model_id: UUID | None = None,
    variant_id: UUID | None = None,
    step_code: str | None = None,
    target_file_asset_id: UUID | None = None,
) -> dict[str, Any]:
    settings = get_settings()
    if size_bytes > settings.supplier_attachment_max_bytes:
        raise HTTPException(status_code=413, detail="File exceeds the configured upload limit")
    if purpose not in {
        GenericUploadPurpose.product_image,
        GenericUploadPurpose.enterprise_file,
        "enterprise_file_version",
    }:
        raise HTTPException(status_code=422, detail="Unsupported upload session purpose")
    if variant_id is not None and model_id is None:
        raise HTTPException(status_code=422, detail="variant_id requires model_id")
    if purpose == "enterprise_file_version":
        if target_file_asset_id is None:
            raise HTTPException(
                status_code=422,
                detail="target_file_asset_id is required for enterprise_file_version uploads",
            )
        if product_id is not None or model_id is not None or variant_id is not None:
            raise HTTPException(
                status_code=422,
                detail="enterprise_file_version uploads cannot include product IDs",
            )
        step_code = None
    elif purpose == GenericUploadPurpose.product_image:
        if target_file_asset_id is not None:
            raise HTTPException(
                status_code=422,
                detail="target_file_asset_id is only valid for enterprise_file_version uploads",
            )
        if product_id is None:
            raise HTTPException(status_code=422, detail="product_id is required for product_image uploads")
        if mime_type not in {"image/jpeg", "image/png"}:
            raise HTTPException(status_code=422, detail="product_image uploads require image/jpeg or image/png")
        step_code = None
    else:
        if target_file_asset_id is not None:
            raise HTTPException(
                status_code=422,
                detail="target_file_asset_id is only valid for enterprise_file_version uploads",
            )
        if product_id is not None or model_id is not None or variant_id is not None:
            raise HTTPException(status_code=422, detail="enterprise_file uploads cannot include product IDs")
        step_code = step_code or "site_media"

    safe_name = _safe_filename(filename, mime_type)
    provider_id = normalized_scanner_provider_id()
    if len(provider_id) > 120:
        raise HTTPException(status_code=500, detail="Configured scanner provider id is too long")
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode("ascii")).hexdigest()
    session_id = uuid4()
    storage_key = f"enterprise-uploads/{enterprise_id}/{uuid4().hex}"

    async with session.begin():
        await _require_writer(session, account_id, enterprise_id)
        if purpose == GenericUploadPurpose.product_image:
            product = await session.execute(
                text(
                    """
                    SELECT 1 FROM product
                    WHERE id = :product_id AND enterprise_id = :enterprise_id
                    """
                ),
                {"product_id": product_id, "enterprise_id": enterprise_id},
            )
            if product.scalar_one_or_none() is None:
                raise HTTPException(status_code=404, detail="Product not found")
            await assert_model_variant(session, product_id, model_id, variant_id)
        membership = await session.execute(
            text(
                """
                SELECT id::text AS id, membership_role
                FROM enterprise_membership
                WHERE enterprise_id = CAST(:enterprise_id AS uuid)
                  AND user_account_id = CAST(:account_id AS uuid)
                  AND membership_status = 'active'
                  AND membership_role IN ('owner', 'admin', 'editor')
                ORDER BY joined_at NULLS LAST, id
                LIMIT 1
                """
            ),
            {"enterprise_id": enterprise_id, "account_id": account_id},
        )
        membership_row = membership.mappings().one_or_none()
        if membership_row is None:
            raise HTTPException(status_code=403, detail="Enterprise editor membership required")
        membership_id = membership_row["id"]
        if purpose == "enterprise_file_version":
            target = await session.execute(
                text(
                    """
                    SELECT owner_enterprise_id::text AS owner_enterprise_id,
                           ownership_scope, visibility, archived_at
                    FROM file_asset
                    WHERE id = CAST(:asset_id AS uuid)
                    """
                ),
                {"asset_id": target_file_asset_id},
            )
            target_asset = target.mappings().one_or_none()
            if (
                target_asset is None
                or target_asset["owner_enterprise_id"] != str(enterprise_id)
                or target_asset["ownership_scope"] != "enterprise_owned"
                or target_asset["archived_at"] is not None
            ):
                raise HTTPException(status_code=404, detail="Enterprise file not found")
            if target_asset["visibility"] == "restricted" and membership_row["membership_role"] not in {
                "owner",
                "admin",
            }:
                raise HTTPException(
                    status_code=403,
                    detail="Restricted file requires owner/admin access",
                )

        await session.execute(
            text(
                """
                INSERT INTO upload_session
                    (id, owner_kind, owner_enterprise_id, purpose, product_id, model_id,
                     variant_id, application_id, step_code, attachment_category,
                     target_file_asset_id,
                     token_hash, provider_id, storage_key, expected_size_bytes,
                     expected_sha256, declared_mime_type, original_name,
                     created_by_account_id, created_by_membership_id, expires_at)
                VALUES
                    (CAST(:id AS uuid), 'enterprise', CAST(:enterprise_id AS uuid), :purpose,
                     CAST(:product_id AS uuid), CAST(:model_id AS uuid),
                     CAST(:variant_id AS uuid), NULL, :step_code, NULL,
                     CAST(:target_file_asset_id AS uuid),
                     :token_hash, :provider_id, :storage_key, :size_bytes,
                     :expected_sha256, :declared_mime_type, :original_name,
                     CAST(:account_id AS uuid), CAST(:membership_id AS uuid),
                     now() + (:ttl_seconds * interval '1 second'))
                """
            ),
            {
                "id": session_id,
                "enterprise_id": enterprise_id,
                "purpose": str(purpose),
                "product_id": product_id,
                "model_id": model_id,
                "variant_id": variant_id,
                "step_code": step_code,
                "target_file_asset_id": target_file_asset_id,
                "token_hash": token_hash,
                "provider_id": provider_id,
                "storage_key": storage_key,
                "size_bytes": size_bytes,
                "expected_sha256": sha256,
                "declared_mime_type": mime_type,
                "original_name": safe_name,
                "account_id": account_id,
                "membership_id": membership_id,
                "ttl_seconds": settings.supplier_upload_intent_ttl_seconds,
            },
        )
        await _audit(
            session,
            account_id=account_id,
            action="upload_session.created",
            resource_type="upload_session",
            resource_id=session_id,
            outcome="success",
            metadata={
                "purpose": str(purpose),
                "enterprise_id": str(enterprise_id),
                "product_id": str(product_id) if product_id is not None else None,
                "step_code": step_code,
                "target_file_asset_id": (
                    str(target_file_asset_id) if target_file_asset_id is not None else None
                ),
            },
        )

    return {
        "upload_session_id": str(session_id),
        "upload_token": token,
        "expires_in_seconds": settings.supplier_upload_intent_ttl_seconds,
        "upload_path": f"/api/v1/workbench/upload-sessions/{session_id}/content",
        "purpose": str(purpose),
    }


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_generic_upload_session(
    payload: UploadSessionCreate,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    result = await create_upload_session(
        session,
        account["id"],
        enterprise_id=payload.enterprise_id,
        purpose=payload.purpose.value,
        filename=payload.filename,
        mime_type=payload.mime_type,
        size_bytes=payload.size_bytes,
        sha256=payload.sha256,
        product_id=payload.product_id,
        model_id=payload.model_id,
        variant_id=payload.variant_id,
        step_code=payload.step_code,
    )
    return {
        **result,
        "upload_instructions": (
            "Upload to upload_path with the X-Upload-Token header. The artifact remains "
            "unavailable until the canonical security scan becomes clean."
        ),
    }


@router.post("/{session_id}/content", status_code=status.HTTP_201_CREATED)
async def upload_session_content(
    session_id: UUID,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    upload_token: Annotated[str, Header(alias="X-Upload-Token", min_length=20, max_length=200)],
    file: Annotated[UploadFile, File()],
) -> dict[str, Any]:
    settings = get_settings()
    token_hash = hashlib.sha256(upload_token.encode("utf-8")).hexdigest()
    stored_key: str | None = None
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
            digest = actual_sha256.hexdigest()

            async with session.begin():
                # Serialize concurrent completions of the same session without
                # taking row locks the hardened runtime role is not granted.
                await session.execute(
                    text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                    {"key": f"upload-session:{session_id}"},
                )
                row_result = await session.execute(
                    text(
                        """
                        SELECT id::text AS id, purpose, owner_kind, owner_enterprise_id::text AS owner_enterprise_id,
                               storage_key, original_name, declared_mime_type,
                               expected_size_bytes, expected_sha256,
                               token_hash, provider_id,
                               created_by_account_id::text AS created_by_account_id,
                               expires_at, revoked_at, consumed_at
                        FROM upload_session
                        WHERE id = CAST(:session_id AS uuid)
                        """
                    ),
                    {"session_id": session_id},
                )
                row = row_result.mappings().one_or_none()
                if row is None or not hmac.compare_digest(row["token_hash"], token_hash):
                    raise HTTPException(status_code=401, detail="Invalid upload credential")
                if row["created_by_account_id"] != account["id"]:
                    raise HTTPException(
                        status_code=403, detail="Upload credential belongs to another account"
                    )
                if row["revoked_at"] is not None:
                    raise HTTPException(status_code=409, detail="Upload credential has been revoked")
                if row["consumed_at"] is None and row["expires_at"] <= datetime.now(UTC):
                    raise HTTPException(status_code=410, detail="Upload credential has expired")
                if actual_size != row["expected_size_bytes"]:
                    raise HTTPException(
                        status_code=422, detail="Uploaded file size does not match the upload intent"
                    )
                if detected_mime != row["declared_mime_type"]:
                    raise HTTPException(
                        status_code=415, detail="Detected file type does not match the upload intent"
                    )
                if row["expected_sha256"] and digest != row["expected_sha256"]:
                    raise HTTPException(
                        status_code=422,
                        detail="Uploaded file checksum does not match the upload intent",
                    )

                if row["consumed_at"] is None:
                    storage = get_private_storage(settings)
                    stored = await run_in_threadpool(
                        storage.put,
                        row["storage_key"],
                        spool,
                        max_bytes=settings.supplier_attachment_max_bytes,
                    )
                    stored_key = stored.key
                    if stored.size_bytes != actual_size or stored.sha256 != digest:
                        raise HTTPException(status_code=500, detail="Stored file integrity verification failed")

                try:
                    completed_result = await session.execute(
                        text(
                            """
                            SELECT asset_id::text AS asset_id,
                                   version_id::text AS version_id,
                                   scan_job_id::text AS scan_job_id,
                                   attachment_id::text AS attachment_id,
                                   purpose
                            FROM nomi_complete_upload_session(
                                :raw_token,
                                CAST(:account_id AS uuid),
                                :object_sha256,
                                :storage_key,
                                :byte_size,
                                :detected_mime_type,
                                :original_name
                            )
                            """
                        ),
                        {
                            "raw_token": upload_token,
                            "account_id": account["id"],
                            "object_sha256": digest,
                            "storage_key": row["storage_key"],
                            "byte_size": actual_size,
                            "detected_mime_type": detected_mime,
                            "original_name": row["original_name"],
                        },
                    )
                except SQLAlchemyError as exc:
                    mapped = upload_http_error(exc)
                    if mapped is not None:
                        raise mapped from exc
                    raise
                completed = completed_result.mappings().one()
                await _audit(
                    session,
                    account_id=account["id"],
                    action="upload_session.completed",
                    resource_type="upload_session",
                    resource_id=session_id,
                    outcome="success",
                    metadata={
                        "file_asset_id": completed["asset_id"],
                        "file_asset_version_id": completed["version_id"],
                        "scan_job_id": completed["scan_job_id"],
                        "attachment_id": completed["attachment_id"],
                        "purpose": completed["purpose"],
                        "size_bytes": actual_size,
                        "detected_mime_type": detected_mime,
                        "sha256": digest,
                    },
                )
    except Exception:
        if stored_key is not None:
            storage = get_private_storage(settings)
            await run_in_threadpool(storage.delete, stored_key)
        raise
    finally:
        await file.close()

    state_result = await session.execute(
        text(
            """
            SELECT scan_status, availability_status
            FROM file_asset_version_scan_state
            WHERE file_asset_version_id = CAST(:version_id AS uuid)
            """
        ),
        {"version_id": completed["version_id"]},
    )
    state = state_result.mappings().one_or_none()
    return {
        "upload_session_id": str(session_id),
        "purpose": completed["purpose"],
        "file_asset_id": completed["asset_id"],
        "file_asset_version_id": completed["version_id"],
        "scan_job_id": completed["scan_job_id"],
        "attachment_id": completed["attachment_id"],
        "filename": row["original_name"],
        "mime_type": detected_mime,
        "size_bytes": actual_size,
        "sha256": digest,
        "scan_status": state["scan_status"] if state is not None else "pending",
        "availability_status": state["availability_status"] if state is not None else "unavailable",
    }


@router.post("/{session_id}/revoke")
async def revoke_upload_session(
    session_id: UUID,
    payload: UploadSessionRevoke,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    async with session.begin():
        await _require_writer(session, account["id"], payload.enterprise_id)
        result = await session.execute(
            text(
                """
                UPDATE upload_session
                SET revoked_at = now()
                WHERE id = CAST(:session_id AS uuid)
                  AND owner_kind = 'enterprise'
                  AND owner_enterprise_id = CAST(:enterprise_id AS uuid)
                  AND revoked_at IS NULL
                RETURNING id::text AS upload_session_id, revoked_at
                """
            ),
            {"session_id": session_id, "enterprise_id": payload.enterprise_id},
        )
        row = result.mappings().one_or_none()
        if row is not None:
            await _audit(
                session,
                account_id=account["id"],
                action="upload_session.revoked",
                resource_type="upload_session",
                resource_id=session_id,
                outcome="success",
                metadata={"enterprise_id": str(payload.enterprise_id)},
            )
            return {
                "upload_session_id": row["upload_session_id"],
                "revoked": True,
                "revoked_at": row["revoked_at"].isoformat(),
            }
        existing = await session.execute(
            text(
                """
                SELECT id::text AS upload_session_id, revoked_at
                FROM upload_session
                WHERE id = CAST(:session_id AS uuid)
                  AND owner_kind = 'enterprise'
                  AND owner_enterprise_id = CAST(:enterprise_id AS uuid)
                """
            ),
            {"session_id": session_id, "enterprise_id": payload.enterprise_id},
        )
        existing_row = existing.mappings().one_or_none()
        if existing_row is None:
            raise HTTPException(status_code=404, detail="Upload session not found")
        if existing_row["revoked_at"] is None:
            raise HTTPException(status_code=409, detail="Upload session could not be revoked")
        return {
            "upload_session_id": existing_row["upload_session_id"],
            "revoked": True,
            "revoked_at": existing_row["revoked_at"].isoformat(),
        }
