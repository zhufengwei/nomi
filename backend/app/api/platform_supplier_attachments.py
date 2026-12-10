import json
import re
from typing import Annotated, Any
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool
from starlette.responses import StreamingResponse

from app.core.config import get_settings
from app.core.platform_permissions import require_platform_permission
from app.db.session import get_db_session
from app.storage.local import LocalPrivateStorage

router = APIRouter(
    prefix="/platform/supplier-applications",
    tags=["platform-supplier-attachments"],
)


async def _audit_platform_attachment(
    session: AsyncSession,
    *,
    account_id: str,
    action: str,
    application_id: UUID,
    attachment_id: UUID,
    request_id: str | None,
    resource_type: str = "supplier_application_attachment",
    outcome: str = "success",
    metadata: dict[str, Any] | None = None,
) -> None:
    payload = {
        "application_id": str(application_id),
        **(metadata or {}),
    }
    await session.execute(
        text(
            """
            INSERT INTO platform_audit_event
                (actor_account_id, actor_type, action, resource_type, resource_id,
                 outcome, request_id, metadata)
            VALUES
                (CAST(:account_id AS uuid), 'platform_operator', :action,
                  :resource_type, :attachment_id,
                 :outcome, :request_id, CAST(:metadata AS jsonb))
            """
        ),
        {
            "account_id": account_id,
            "action": action,
            "attachment_id": attachment_id,
            "resource_type": resource_type,
            "outcome": outcome,
            "request_id": request_id,
            "metadata": json.dumps(payload, ensure_ascii=False),
        },
    )


@router.get("/{application_id}/attachments")
async def list_platform_supplier_attachments(
    application_id: UUID,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    account: Annotated[
        dict[str, Any],
        Depends(require_platform_permission("supplier_application.read")),
    ],
) -> dict[str, Any]:
    exists = await session.execute(
        text("SELECT current_revision_no FROM supplier_application WHERE id=:application_id"),
        {"application_id": application_id},
    )
    revision_no = exists.scalar_one_or_none()
    if revision_no is None:
        raise HTTPException(status_code=404, detail="Supplier application not found")

    result = await session.execute(
        text(
            """
            SELECT a.id::text AS id, a.step_code, a.file_name, a.detected_mime_type,
                   a.file_size_bytes, a.sha256, a.attachment_status, a.scan_status, a.created_at
            FROM supplier_application_attachment a
            JOIN supplier_application sa ON sa.id = a.application_id
            JOIN supplier_application_revision r
              ON r.application_id = sa.id AND r.revision_no = sa.current_revision_no
            JOIN LATERAL jsonb_array_elements(
                COALESCE(r.payload->'attachments', '[]'::jsonb)
            ) AS snapshot(item)
              ON snapshot.item->>'id' = a.id::text
             AND snapshot.item->>'file_asset_id' = a.file_asset_id::text
             AND snapshot.item->>'file_asset_version_id' = a.file_asset_version_id::text
             AND snapshot.item->>'sha256' = a.sha256
            WHERE sa.id=:application_id AND a.deleted_at IS NULL
            ORDER BY a.created_at, a.id
            """
        ),
        {"application_id": application_id},
    )
    items = [dict(row) for row in result.mappings().all()]
    await _audit_platform_attachment(
        session,
        account_id=account["id"],
        action="supplier_attachment.platform_listed",
        application_id=application_id,
        attachment_id=application_id,
        request_id=request.headers.get("x-request-id"),
        resource_type="supplier_application",
        metadata={"revision_no": revision_no, "attachment_count": len(items)},
    )
    await session.commit()
    return {"items": items}


@router.get("/{application_id}/attachments/{attachment_id}/download")
async def download_platform_supplier_attachment(
    application_id: UUID,
    attachment_id: UUID,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    account: Annotated[
        dict[str, Any],
        Depends(require_platform_permission("supplier_application.read")),
    ],
) -> StreamingResponse:
    result = await session.execute(
        text(
            """
            SELECT a.storage_key, a.file_name, a.detected_mime_type,
                   a.file_size_bytes, a.sha256, a.file_asset_version_id::text AS version_id
            FROM supplier_application_attachment a
            JOIN supplier_application sa ON sa.id=a.application_id
            JOIN supplier_application_revision r
              ON r.application_id = sa.id AND r.revision_no = sa.current_revision_no
            JOIN LATERAL jsonb_array_elements(
                COALESCE(r.payload->'attachments', '[]'::jsonb)
            ) AS snapshot(item)
              ON snapshot.item->>'id' = a.id::text
             AND snapshot.item->>'file_asset_id' = a.file_asset_id::text
             AND snapshot.item->>'file_asset_version_id' = a.file_asset_version_id::text
             AND snapshot.item->>'sha256' = a.sha256
            WHERE a.id=:attachment_id
              AND a.application_id=:application_id
              AND a.deleted_at IS NULL
              AND a.attachment_status='available'
              AND a.scan_status='clean'
            """
        ),
        {"attachment_id": attachment_id, "application_id": application_id},
    )
    attachment = result.mappings().one_or_none()
    if attachment is None:
        raise HTTPException(status_code=404, detail="Verified attachment not found")

    storage = LocalPrivateStorage(get_settings().private_storage_root)
    try:
        handle = await run_in_threadpool(storage.open, attachment["storage_key"])
    except (FileNotFoundError, ValueError, OSError) as exc:
        await _audit_platform_attachment(
            session,
            account_id=account["id"],
            action="supplier_attachment.platform_download_failed",
            application_id=application_id,
            attachment_id=attachment_id,
            request_id=request.headers.get("x-request-id"),
            outcome="failure",
            metadata={"reason": "object_unavailable"},
        )
        await session.commit()
        raise HTTPException(status_code=404, detail="Attachment object is unavailable") from exc

    await _audit_platform_attachment(
        session,
        account_id=account["id"],
        action="supplier_attachment.platform_downloaded",
        application_id=application_id,
        attachment_id=attachment_id,
        request_id=request.headers.get("x-request-id"),
        metadata={
            "file_asset_version_id": attachment["version_id"],
            "size_bytes": attachment["file_size_bytes"],
            "mime_type": attachment["detected_mime_type"],
            "sha256": attachment["sha256"],
        },
    )
    await session.commit()

    filename = attachment["file_name"] or "attachment"
    filename = re.sub(r"[^A-Za-z0-9._-]", "_", filename).strip("._") or "attachment"
    ascii_name = re.sub(r"[^A-Za-z0-9._-]", "_", filename)
    encoded_name = quote(filename, safe="")

    def stream_file():
        try:
            while chunk := handle.read(1024 * 1024):
                yield chunk
        finally:
            handle.close()

    return StreamingResponse(
        stream_file(),
        media_type=attachment["detected_mime_type"] or "application/octet-stream",
        headers={
            "Content-Length": str(attachment["file_size_bytes"]),
            "Content-Disposition": (
                f'attachment; filename="{ascii_name}"; filename*=UTF-8\'\'{encoded_name}'
            ),
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
