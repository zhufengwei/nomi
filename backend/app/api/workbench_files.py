from typing import Annotated, Any, Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool
from starlette.responses import StreamingResponse

from app.api.supplier_attachments import UploadIntentCreate, create_supplier_upload_intent
from app.api.upload_sessions import create_upload_session
from app.api.workbench_products import _require_writer
from app.core.auth import get_current_account
from app.core.config import get_settings
from app.core.enterprise_access import find_active_enterprise_membership_role
from app.db.session import get_db_session
from app.storage.factory import get_private_storage
from app.storage.streaming import iter_file_chunks

router = APIRouter(prefix="/workbench/files", tags=["enterprise-file-center"])


class FileUploadIntentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    application_id: UUID | None = None
    step_code: Literal["enterprise", "factory", "products", "equipment_capacity", "quality_qualification", "site_media"] = "site_media"
    filename: str = Field(min_length=1, max_length=255)
    mime_type: Literal["application/pdf", "image/jpeg", "image/png"]
    size_bytes: int = Field(gt=0, le=20 * 1024 * 1024)
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class FileVersionUploadIntentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    filename: str = Field(min_length=1, max_length=255)
    mime_type: Literal["application/pdf", "image/jpeg", "image/png"]
    size_bytes: int = Field(gt=0, le=20 * 1024 * 1024)
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")


class FileRelationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    relation_type: Literal["enterprise_document", "factory_document", "product_document"]
    factory_profile_id: UUID | None = None
    product_id: UUID | None = None

    @model_validator(mode="after")
    def validate_relation_target(self):
        if self.relation_type == "enterprise_document" and (
            self.factory_profile_id is not None or self.product_id is not None
        ):
            raise ValueError("enterprise_document cannot include factory or product IDs")
        if self.relation_type == "factory_document" and (
            self.factory_profile_id is None or self.product_id is not None
        ):
            raise ValueError("factory_document requires only factory_profile_id")
        if self.relation_type == "product_document" and (
            self.product_id is None or self.factory_profile_id is not None
        ):
            raise ValueError("product_document requires only product_id")
        return self



class FileVisibilityUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    visibility: Literal["private", "restricted", "shared"]


# Canonical owner enterprise: file_asset.owner_enterprise_id, with a
# deterministic fallback to the legacy application attachment projection for
# rows created before the canonical owner column was populated.
OWNER_ENTERPRISE_SQL = """COALESCE(
    fa.owner_enterprise_id,
    (
        SELECT owner_application.enterprise_id
        FROM supplier_application_attachment owner_attachment
        JOIN supplier_application owner_application
          ON owner_application.id = owner_attachment.application_id
        WHERE owner_attachment.file_asset_id = fa.id
          AND owner_attachment.deleted_at IS NULL
          AND owner_application.enterprise_id IS NOT NULL
        ORDER BY owner_attachment.created_at DESC, owner_attachment.id DESC
        LIMIT 1
    )
)"""

# Direct ownership: the canonical owner enterprise, or legacy evidence naming
# this enterprise when the owner column is not yet populated.
DIRECT_FILE_OWNER_SQL = """
    (
        fa.owner_enterprise_id = :enterprise_id
        OR (
            fa.owner_enterprise_id IS NULL
            AND (
                EXISTS (
                    SELECT 1
                    FROM supplier_application_attachment owner_attachment
                    JOIN supplier_application owner_application
                      ON owner_application.id = owner_attachment.application_id
                    WHERE owner_attachment.file_asset_id = fa.id
                      AND owner_application.enterprise_id = :enterprise_id
                )
                OR EXISTS (
                    SELECT 1 FROM file_asset_relation owner_relation
                    WHERE owner_relation.file_asset_id = fa.id
                      AND owner_relation.enterprise_id = :enterprise_id
                )
            )
        )
    )
"""

# A shared file is readable by another enterprise only when all of these hold:
# the file is explicitly marked shared, the reader has an active relation to the
# linked factory, the file owner has an active relation to that factory, and the
# two enterprises have an active cooperation relationship. Cooperation is scoped
# to the enterprise pair, not to an individual factory.
SHARED_FILE_READER_SQL = f"""
    fa.visibility = 'shared'
    AND EXISTS (
        SELECT 1
        FROM file_asset_relation shared_relation
        JOIN enterprise_factory_relation reader_factory
          ON reader_factory.factory_profile_id = shared_relation.factory_profile_id
         AND reader_factory.enterprise_id = :enterprise_id
         AND reader_factory.relation_status = 'active'
        JOIN enterprise_factory_relation owner_factory
          ON owner_factory.factory_profile_id = shared_relation.factory_profile_id
         AND owner_factory.enterprise_id = ({OWNER_ENTERPRISE_SQL})
         AND owner_factory.relation_status = 'active'
        JOIN enterprise owner_enterprise
          ON owner_enterprise.id = ({OWNER_ENTERPRISE_SQL})
         AND owner_enterprise.record_status = 'active'
        JOIN enterprise_cooperation_relationship cooperation
          ON cooperation.relationship_status = 'active'
         AND (
             (
                 cooperation.initiator_enterprise_id = ({OWNER_ENTERPRISE_SQL})
                 AND cooperation.recipient_enterprise_id = :enterprise_id
             )
             OR (
                 cooperation.initiator_enterprise_id = :enterprise_id
                 AND cooperation.recipient_enterprise_id = ({OWNER_ENTERPRISE_SQL})
             )
         )
        WHERE shared_relation.file_asset_id = fa.id
    )
"""



async def _membership_role(
    session: AsyncSession,
    account_id: str,
    enterprise_id: UUID,
) -> str:
    role = await find_active_enterprise_membership_role(session, account_id, enterprise_id)
    if role is None:
        raise HTTPException(status_code=403, detail="Active enterprise membership required")
    return role


async def _require_member(
    session: AsyncSession,
    account_id: str,
    enterprise_id: UUID,
) -> None:
    await _membership_role(session, account_id, enterprise_id)


async def _require_file_visibility(
    role: str,
    asset: dict[str, Any],
) -> None:
    if asset["visibility"] == "restricted" and role not in {"owner", "admin"}:
        raise HTTPException(status_code=403, detail="Restricted file requires owner/admin access")


async def _get_enterprise_asset(
    session: AsyncSession,
    asset_id: UUID,
    enterprise_id: UUID,
    *,
    include_shared: bool = True,
) -> dict[str, Any]:
    # Read access may come from an explicit shared file, but only the owning
    # enterprise may mutate the asset. Mutating endpoints pass include_shared=False.
    shared_scope = ""
    if include_shared:
        shared_scope = f"OR ({SHARED_FILE_READER_SQL})"
    result = await session.execute(
        text(
            f"""
            SELECT fa.id::text AS file_asset_id, fa.original_name,
                   fa.mime_type, fa.byte_size, fa.sha256, fa.visibility,
                   fa.created_at, fa.archived_at,
                   ({DIRECT_FILE_OWNER_SQL}) AS is_owner,
                   CASE WHEN ({DIRECT_FILE_OWNER_SQL})
                        THEN COALESCE(ua.display_name, ua.email)
                        ELSE NULL
                   END AS uploaded_by
            FROM file_asset fa
            LEFT JOIN user_account ua ON ua.id = fa.uploaded_by_account_id
            WHERE fa.id = :asset_id
              AND fa.ownership_scope = 'enterprise_owned'
              AND fa.archived_at IS NULL
              AND (
                  ({DIRECT_FILE_OWNER_SQL})
                  {shared_scope}
              )
            """
        ),
        {"asset_id": asset_id, "enterprise_id": enterprise_id},
    )
    row = result.mappings().one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Enterprise file not found")
    return dict(row)


# A shared reader may only see and download the asset's current highest version.
# Older versions stay owner-only. Resolving "latest + its scan state" inside one
# statement is deliberate: if a newer version is not clean/available the reader
# gets an explicit failure instead of falling back to an older clean version, and
# a version committed after this statement does not change the in-flight request.
SHARED_READER_LATEST_VERSION_SQL = """
    WITH latest AS (
        SELECT v.id, v.version_no, v.storage_key, v.sha256, v.byte_size, v.created_at,
               v.original_name, v.detected_mime_type
        FROM file_asset_version v
        WHERE v.file_asset_id = :asset_id
        ORDER BY v.version_no DESC, v.id DESC
        LIMIT 1
    )
    SELECT latest.id::text AS file_asset_version_id, latest.version_no,
           latest.sha256, latest.byte_size, latest.created_at,
           latest.storage_key,
           COALESCE(latest.detected_mime_type, attachment.detected_mime_type)
               AS detected_mime_type,
           COALESCE(latest.original_name, attachment.file_name) AS file_name,
           CASE
               WHEN scan_state.file_asset_version_id IS NOT NULL THEN
                   CASE scan_state.availability_status
                       WHEN 'available' THEN 'available'
                       WHEN 'quarantined' THEN 'quarantined'
                       ELSE 'pending_validation'
                   END
               ELSE attachment.attachment_status
           END AS attachment_status,
           COALESCE(scan_state.scan_status, attachment.scan_status) AS scan_status,
           attachment.deleted_at
    FROM latest
    LEFT JOIN file_asset_version_scan_state scan_state
      ON scan_state.file_asset_version_id = latest.id
    LEFT JOIN LATERAL (
        SELECT a.detected_mime_type, a.file_name,
               a.attachment_status, a.scan_status, a.deleted_at
        FROM supplier_application_attachment a
        WHERE a.file_asset_id = :asset_id
          AND a.file_asset_version_id = latest.id
        ORDER BY a.created_at DESC, a.id DESC
        LIMIT 1
    ) attachment ON TRUE
"""


def _is_shared_reader(asset: dict[str, Any]) -> bool:
    return not bool(asset["is_owner"])


async def _shared_reader_latest_version(
    session: AsyncSession,
    asset_id: UUID,
) -> dict[str, Any] | None:
    result = await session.execute(
        text(SHARED_READER_LATEST_VERSION_SQL),
        {"asset_id": asset_id},
    )
    row = result.mappings().one_or_none()
    return dict(row) if row is not None else None


async def _require_clean_version(
    session: AsyncSession,
    asset_id: UUID,
    version_id: UUID,
    enterprise_id: UUID,
) -> dict[str, Any]:
    result = await session.execute(
        text(
            """
            SELECT fav.id::text AS file_asset_version_id, fav.storage_key,
                   fav.version_no, fav.sha256, fav.byte_size,
                   COALESCE(fav.detected_mime_type, a.detected_mime_type) AS detected_mime_type,
                   COALESCE(fav.original_name, a.file_name) AS file_name
            FROM file_asset_version fav
            LEFT JOIN file_asset_version_scan_state ss
              ON ss.file_asset_version_id = fav.id
            LEFT JOIN LATERAL (
                SELECT a.detected_mime_type, a.file_name,
                       a.attachment_status, a.scan_status, a.deleted_at
                FROM supplier_application_attachment a
                WHERE a.file_asset_id = fav.file_asset_id
                  AND a.file_asset_version_id = fav.id
                  AND a.deleted_at IS NULL
                ORDER BY a.created_at DESC, a.id DESC
                LIMIT 1
            ) a ON TRUE
            WHERE fav.file_asset_id = :asset_id
              AND fav.id = :version_id
              AND (
                  (
                      ss.file_asset_version_id IS NOT NULL
                      AND ss.scan_status = 'clean'
                      AND ss.availability_status = 'available'
                  )
                  OR (
                      ss.file_asset_version_id IS NULL
                      AND a.attachment_status = 'available'
                      AND a.scan_status = 'clean'
                  )
              )
            LIMIT 1
            """
        ),
        {
            "asset_id": asset_id,
            "version_id": version_id,
        },
    )
    row = result.mappings().one_or_none()
    if row is None:
        raise HTTPException(status_code=409, detail="Only clean and available file versions can be used")
    return dict(row)




async def _require_latest_clean_file(
    session: AsyncSession,
    asset_id: UUID,
    enterprise_id: UUID,
    *,
    for_update: bool = False,
) -> dict[str, Any]:
    result = await session.execute(
        text(
            """
            SELECT fav.id, fav.version_no
            FROM file_asset_version fav
            LEFT JOIN file_asset_version_scan_state ss
              ON ss.file_asset_version_id = fav.id
            LEFT JOIN LATERAL (
                SELECT a.attachment_status, a.scan_status, a.deleted_at
                FROM supplier_application_attachment a
                WHERE a.file_asset_id = fav.file_asset_id
                  AND a.file_asset_version_id = fav.id
                  AND a.deleted_at IS NULL
                ORDER BY a.created_at DESC, a.id DESC
                LIMIT 1
            ) a ON TRUE
            WHERE fav.file_asset_id = :asset_id
              AND (
                  (
                      ss.file_asset_version_id IS NOT NULL
                      AND ss.scan_status = 'clean'
                      AND ss.availability_status = 'available'
                  )
                  OR (
                      ss.file_asset_version_id IS NULL
                      AND a.attachment_status = 'available'
                      AND a.scan_status = 'clean'
                  )
              )
            ORDER BY fav.version_no DESC
            LIMIT 1
            """
        ),
        {"asset_id": asset_id},
    )
    row = result.mappings().one_or_none()
    if row is None:
        raise HTTPException(status_code=409, detail="File has no clean and available version")
    return dict(row)


@router.post("/upload-intents", status_code=status.HTTP_201_CREATED)
async def create_file_upload_intent(
    payload: FileUploadIntentCreate,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    if payload.application_id is None:
        result = await create_upload_session(
            session,
            account["id"],
            enterprise_id=payload.enterprise_id,
            purpose="enterprise_file",
            step_code=payload.step_code,
            filename=payload.filename,
            mime_type=payload.mime_type,
            size_bytes=payload.size_bytes,
            sha256=payload.sha256,
        )
        return {
            **result,
            "upload_instructions": (
                "Upload to upload_path with X-Upload-Token. Files remain unavailable until the scan is clean."
            ),
        }

    # Legacy compatibility: an explicit supplier application keeps using the
    # application-bound intent while existing clients migrate.
    await _require_writer(session, account["id"], payload.enterprise_id)
    application = await session.execute(
        text(
            """
            SELECT id FROM supplier_application
            WHERE id = :application_id AND enterprise_id = :enterprise_id
            """
        ),
        {"application_id": payload.application_id, "enterprise_id": payload.enterprise_id},
    )
    if application.scalar_one_or_none() is None:
        raise HTTPException(status_code=422, detail="A supplier application from this enterprise is required")
    await session.commit()
    intent = UploadIntentCreate(
        step_code=payload.step_code,
        filename=payload.filename,
        mime_type=payload.mime_type,
        size_bytes=payload.size_bytes,
        sha256=payload.sha256,
    )
    result = await create_supplier_upload_intent(
        payload.application_id,
        intent,
        session,
        account,
    )
    return {
        **result,
        "upload_instructions": (
            "Upload to upload_path with X-Upload-Token. Files remain unavailable until the scan is clean."
        ),
    }


@router.get("")
async def list_enterprise_files(
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    q: Annotated[str | None, Query(max_length=160)] = None,
    scan_status: Annotated[
        Literal["not_scanned", "pending", "clean", "infected", "error", "unknown"] | None,
        Query(),
    ] = None,
    attachment_status: Annotated[
        Literal[
            "pending_validation",
            "available",
            "quarantined",
            "rejected",
            "deleted",
            "legacy_unverified",
        ]
        | None,
        Query(),
    ] = None,
    visibility: Annotated[
        Literal["private", "shared", "restricted"] | None, Query()
    ] = None,
    sort: Annotated[Literal["created_at", "original_name", "byte_size"], Query()] = "created_at",
    order: Annotated[Literal["asc", "desc"], Query()] = "desc",
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> dict[str, Any]:
    role = await _membership_role(session, account["id"], enterprise_id)
    sort_sql = {
        "created_at": "fa.created_at",
        "original_name": "lower(COALESCE(fa.original_name, ''))",
        "byte_size": "fa.byte_size",
    }[sort]
    order_sql = "ASC" if order == "asc" else "DESC"
    params = {
        "enterprise_id": enterprise_id,
        "is_manager": role in {"owner", "admin"},
        "like": f"%{q.strip()}%" if q and q.strip() else None,
        "scan_status": scan_status,
        "attachment_status": attachment_status,
        "visibility": visibility,
        "limit": limit,
        "offset": offset,
    }
    scope = f"""
        FROM file_asset fa
        LEFT JOIN user_account ua ON ua.id = fa.uploaded_by_account_id
        LEFT JOIN LATERAL (
            SELECT
                CASE
                    WHEN ss.file_asset_version_id IS NOT NULL THEN
                        CASE ss.availability_status
                            WHEN 'available' THEN 'available'
                            WHEN 'quarantined' THEN 'quarantined'
                            ELSE 'pending_validation'
                        END
                    ELSE a.attachment_status
                END AS attachment_status,
                COALESCE(ss.scan_status, a.scan_status) AS scan_status
            FROM (
                SELECT v.id
                FROM file_asset_version v
                WHERE v.file_asset_id = fa.id
                ORDER BY v.version_no DESC, v.id DESC
                LIMIT 1
            ) latest_version
            LEFT JOIN file_asset_version_scan_state ss
              ON ss.file_asset_version_id = latest_version.id
            LEFT JOIN LATERAL (
                SELECT a.attachment_status, a.scan_status
                FROM supplier_application_attachment a
                WHERE a.file_asset_id = fa.id
                  AND a.file_asset_version_id = latest_version.id
                  AND a.deleted_at IS NULL
                ORDER BY a.created_at DESC, a.id DESC
                LIMIT 1
            ) a ON TRUE
        ) latest ON TRUE
        WHERE fa.ownership_scope = 'enterprise_owned'
          AND fa.archived_at IS NULL
          AND (:is_manager OR fa.visibility <> 'restricted')
          AND (
              ({DIRECT_FILE_OWNER_SQL})
              OR ({SHARED_FILE_READER_SQL})
          )
          AND (
              CAST(:like AS text) IS NULL
              OR COALESCE(fa.original_name, '') ILIKE CAST(:like AS text)
          )
          AND (CAST(:scan_status AS text) IS NULL
               OR latest.scan_status = CAST(:scan_status AS text))
          AND (CAST(:attachment_status AS text) IS NULL
               OR latest.attachment_status = CAST(:attachment_status AS text))
          AND (CAST(:visibility AS text) IS NULL
               OR fa.visibility = CAST(:visibility AS text))
    """
    total = (await session.execute(text(f"SELECT count(*) {scope}"), params)).scalar_one()
    result = await session.execute(
        text(
            f"""
            SELECT fa.id::text AS file_asset_id, fa.original_name, fa.mime_type,
                   fa.byte_size, fa.sha256, fa.visibility, fa.created_at,
                   ({DIRECT_FILE_OWNER_SQL}) AS is_owner,
                   CASE WHEN ({DIRECT_FILE_OWNER_SQL})
                        THEN COALESCE(ua.display_name, ua.email)
                        ELSE NULL
                   END AS uploaded_by,
                   (SELECT count(*) FROM file_asset_version v WHERE v.file_asset_id = fa.id)
                       AS version_count,
                   latest.attachment_status,
                   latest.scan_status
            {scope}
            ORDER BY {sort_sql} {order_sql}, fa.id
            LIMIT :limit OFFSET :offset
            """
        ),
        params,
    )
    return {
        "items": [dict(row) for row in result.mappings().all()],
        "total": int(total),
        "limit": limit,
        "offset": offset,
    }


@router.post("/{asset_id}/versions/upload-intents", status_code=status.HTTP_201_CREATED)
async def create_file_version_upload_intent(
    asset_id: UUID,
    payload: FileVersionUploadIntentCreate,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    result = await create_upload_session(
        session,
        account["id"],
        enterprise_id=payload.enterprise_id,
        purpose="enterprise_file_version",
        target_file_asset_id=asset_id,
        filename=payload.filename,
        mime_type=payload.mime_type,
        size_bytes=payload.size_bytes,
        sha256=payload.sha256,
    )
    return {
        **result,
        "file_asset_id": str(asset_id),
        "upload_instructions": (
            "Upload to upload_path with X-Upload-Token to add a new immutable file version. "
            "The new version remains unavailable until its security scan is clean."
        ),
    }


@router.get("/{asset_id}")
async def get_enterprise_file(
    asset_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    role = await _membership_role(session, account["id"], enterprise_id)
    asset = await _get_enterprise_asset(session, asset_id, enterprise_id)
    await _require_file_visibility(role, asset)
    if _is_shared_reader(asset):
        # Shared readers never learn older version IDs or metadata. Only the
        # asset's current highest version is projected, whatever its scan state.
        latest = await _shared_reader_latest_version(session, asset_id)
        if latest is not None:
            # Asset-level content identity describes the original upload, which
            # is an older version for a shared reader; project the current
            # version's identity instead.
            asset["original_name"] = latest["file_name"] or asset["original_name"]
            asset["mime_type"] = latest["detected_mime_type"] or asset["mime_type"]
            asset["byte_size"] = latest["byte_size"]
            asset["sha256"] = latest["sha256"]
        version_rows = [] if latest is None else [{
            "file_asset_version_id": latest["file_asset_version_id"],
            "version_no": latest["version_no"],
            "sha256": latest["sha256"],
            "byte_size": latest["byte_size"],
            "created_at": latest["created_at"],
            "attachment_status": latest["attachment_status"],
            "scan_status": latest["scan_status"],
        }]
    else:
        versions = await session.execute(
            text(
                """
                SELECT v.id::text AS file_asset_version_id, v.version_no, v.sha256,
                       v.byte_size, v.created_at,
                       COALESCE(v.original_name, fa.original_name) AS original_name,
                       COALESCE(v.detected_mime_type, fa.mime_type) AS detected_mime_type,
                       CASE
                           WHEN ss.file_asset_version_id IS NOT NULL THEN
                               CASE ss.availability_status
                                   WHEN 'available' THEN 'available'
                                   WHEN 'quarantined' THEN 'quarantined'
                                   ELSE 'pending_validation'
                               END
                           ELSE a.attachment_status
                       END AS attachment_status,
                       COALESCE(ss.scan_status, a.scan_status) AS scan_status
                FROM file_asset_version v
                JOIN file_asset fa ON fa.id = v.file_asset_id
                LEFT JOIN file_asset_version_scan_state ss
                  ON ss.file_asset_version_id = v.id
                LEFT JOIN LATERAL (
                    SELECT a.attachment_status, a.scan_status
                    FROM supplier_application_attachment a
                    WHERE a.file_asset_id = v.file_asset_id
                      AND a.file_asset_version_id = v.id
                    ORDER BY a.created_at DESC, a.id DESC
                    LIMIT 1
                ) a ON TRUE
                WHERE v.file_asset_id = :asset_id
                ORDER BY v.version_no DESC
                """
            ),
            {"asset_id": asset_id},
        )
        version_rows = [dict(row) for row in versions.mappings().all()]
    relations = await session.execute(
        text(
            f"""
            SELECT r.id::text AS relation_id, r.relation_type,
                   r.enterprise_id::text AS enterprise_id,
                   r.factory_profile_id::text AS factory_profile_id,
                   r.product_id::text AS product_id, r.created_at,
                   re.legal_name AS enterprise_name,
                   rfp.profile_name AS factory_name,
                   rp.product_name AS product_name
            FROM file_asset_relation r
            JOIN file_asset fa ON fa.id = r.file_asset_id
            LEFT JOIN enterprise re ON re.id = r.enterprise_id
            LEFT JOIN factory_profile rfp ON rfp.id = r.factory_profile_id
            LEFT JOIN product rp ON rp.id = r.product_id
            WHERE r.file_asset_id = :asset_id
              AND (
                  :is_owner
                  OR r.enterprise_id = :enterprise_id
                  OR EXISTS (
                      SELECT 1 FROM product p
                      WHERE p.enterprise_id = :enterprise_id AND p.id = r.product_id
                  )
                  OR (
                      fa.visibility = 'shared'
                      AND EXISTS (
                          SELECT 1
                          FROM enterprise_factory_relation viewer_factory
                          JOIN enterprise_factory_relation owner_factory
                            ON owner_factory.factory_profile_id = r.factory_profile_id
                           AND owner_factory.enterprise_id = ({OWNER_ENTERPRISE_SQL})
                           AND owner_factory.relation_status = 'active'
                          JOIN enterprise_cooperation_relationship cooperation
                            ON cooperation.relationship_status = 'active'
                           AND (
                               (
                                   cooperation.initiator_enterprise_id = ({OWNER_ENTERPRISE_SQL})
                                   AND cooperation.recipient_enterprise_id = :enterprise_id
                               )
                               OR (
                                   cooperation.initiator_enterprise_id = :enterprise_id
                                   AND cooperation.recipient_enterprise_id = ({OWNER_ENTERPRISE_SQL})
                               )
                           )
                          WHERE viewer_factory.enterprise_id = :enterprise_id
                            AND viewer_factory.factory_profile_id = r.factory_profile_id
                            AND viewer_factory.relation_status = 'active'
                      )
                  )
              )
            ORDER BY r.created_at
            """
        ),
        {
            "asset_id": asset_id,
            "enterprise_id": enterprise_id,
            "is_owner": bool(asset["is_owner"]),
        },
    )
    asset["versions"] = version_rows
    asset["relations"] = [dict(row) for row in relations.mappings().all()]
    return asset


@router.post("/{asset_id}/relations", status_code=status.HTTP_201_CREATED)
async def create_file_relation(
    asset_id: UUID,
    payload: FileRelationCreate,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], payload.enterprise_id)
    role = await _membership_role(session, account["id"], payload.enterprise_id)
    asset = await _get_enterprise_asset(
        session, asset_id, payload.enterprise_id, include_shared=False
    )
    await _require_file_visibility(role, asset)
    await _require_latest_clean_file(session, asset_id, payload.enterprise_id)
    if payload.relation_type == "factory_document":
        target = await session.execute(
            text(
                """
                SELECT 1 FROM enterprise_factory_relation
                WHERE enterprise_id = :enterprise_id
                  AND factory_profile_id = :factory_id
                  AND relation_status = 'active'
                """
            ),
            {"enterprise_id": payload.enterprise_id, "factory_id": payload.factory_profile_id},
        )
        if target.scalar_one_or_none() is None:
            raise HTTPException(status_code=422, detail="Factory does not belong to this enterprise")
    if payload.relation_type == "product_document":
        target = await session.execute(
            text("SELECT 1 FROM product WHERE id = :product_id AND enterprise_id = :enterprise_id"),
            {"product_id": payload.product_id, "enterprise_id": payload.enterprise_id},
        )
        if target.scalar_one_or_none() is None:
            raise HTTPException(status_code=422, detail="Product does not belong to this enterprise")
    await session.commit()
    async with session.begin():
        await _require_writer(session, account["id"], payload.enterprise_id)
        role = await _membership_role(session, account["id"], payload.enterprise_id)
        asset = await _get_enterprise_asset(
            session, asset_id, payload.enterprise_id, include_shared=False
        )
        await _require_file_visibility(role, asset)
        await _require_latest_clean_file(
            session, asset_id, payload.enterprise_id
        )
        if payload.relation_type == "factory_document":
            target = await session.execute(
                text(
                    """
                    SELECT 1 FROM enterprise_factory_relation
                    WHERE enterprise_id = :enterprise_id
                      AND factory_profile_id = :factory_id
                      AND relation_status = 'active'
                    """
                ),
                {"enterprise_id": payload.enterprise_id, "factory_id": payload.factory_profile_id},
            )
            if target.scalar_one_or_none() is None:
                raise HTTPException(status_code=422, detail="Factory does not belong to this enterprise")
        if payload.relation_type == "product_document":
            target = await session.execute(
                text("SELECT 1 FROM product WHERE id = :product_id AND enterprise_id = :enterprise_id"),
                {"product_id": payload.product_id, "enterprise_id": payload.enterprise_id},
            )
            if target.scalar_one_or_none() is None:
                raise HTTPException(status_code=422, detail="Product does not belong to this enterprise")
        duplicate = await session.execute(
            text(
                """
                SELECT id FROM file_asset_relation
                WHERE file_asset_id = :asset_id
                  AND relation_type = :relation_type
                  AND enterprise_id IS NOT DISTINCT FROM :enterprise_id
                  AND factory_profile_id IS NOT DISTINCT FROM :factory_id
                  AND product_id IS NOT DISTINCT FROM :product_id
                LIMIT 1
                """
            ),
            {
                "asset_id": asset_id,
                "relation_type": payload.relation_type,
                "enterprise_id": payload.enterprise_id if payload.relation_type == "enterprise_document" else None,
                "factory_id": payload.factory_profile_id,
                "product_id": payload.product_id,
            },
        )
        if duplicate.scalar_one_or_none() is not None:
            raise HTTPException(status_code=409, detail="File is already linked to this target")
        result = await session.execute(
            text(
                """
                INSERT INTO file_asset_relation
                    (file_asset_id, relation_type, enterprise_id, factory_profile_id, product_id)
                VALUES
                    (:asset_id, :relation_type, :enterprise_id, :factory_id, :product_id)
                RETURNING id::text AS relation_id, relation_type,
                          enterprise_id::text AS enterprise_id,
                          factory_profile_id::text AS factory_profile_id,
                          product_id::text AS product_id, created_at
                """
            ),
            {
                "asset_id": asset_id,
                "relation_type": payload.relation_type,
                "enterprise_id": payload.enterprise_id if payload.relation_type == "enterprise_document" else None,
                "factory_id": payload.factory_profile_id,
                "product_id": payload.product_id,
            },
        )
        return dict(result.mappings().one())


@router.delete("/{asset_id}/relations/{relation_id}")
async def delete_file_relation(
    asset_id: UUID,
    relation_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], enterprise_id)
    role = await _membership_role(session, account["id"], enterprise_id)
    asset = await _get_enterprise_asset(session, asset_id, enterprise_id, include_shared=False)
    await _require_file_visibility(role, asset)
    await session.commit()
    async with session.begin():
        await _require_writer(session, account["id"], enterprise_id)
        role = await _membership_role(session, account["id"], enterprise_id)
        asset = await _get_enterprise_asset(
            session, asset_id, enterprise_id, include_shared=False
        )
        await _require_file_visibility(role, asset)
        result = await session.execute(
            text(
                """
                DELETE FROM file_asset_relation r
                WHERE r.id = :relation_id AND r.file_asset_id = :asset_id
                  AND (
                      r.enterprise_id = :enterprise_id
                      OR EXISTS (
                          SELECT 1 FROM enterprise_factory_relation efr
                          WHERE efr.enterprise_id = :enterprise_id
                            AND efr.factory_profile_id = r.factory_profile_id
                            AND efr.relation_status = 'active'
                      )
                      OR EXISTS (
                          SELECT 1 FROM product p
                          WHERE p.enterprise_id = :enterprise_id AND p.id = r.product_id
                      )
                  )
                RETURNING id::text AS relation_id
                """
            ),
            {
                "relation_id": relation_id,
                "asset_id": asset_id,
                "enterprise_id": enterprise_id,
            },
        )
        row = result.mappings().one_or_none()
        if row is None:
            raise HTTPException(status_code=404, detail="File relation not found")
        return dict(row)


@router.patch("/{asset_id}/visibility")
async def update_file_visibility(
    asset_id: UUID,
    payload: FileVisibilityUpdate,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    role = await _membership_role(session, account["id"], payload.enterprise_id)
    if role not in {"owner", "admin"}:
        raise HTTPException(status_code=403, detail="Enterprise owner or admin required")
    await _get_enterprise_asset(
        session, asset_id, payload.enterprise_id, include_shared=False
    )
    await session.commit()
    async with session.begin():
        role = await _membership_role(session, account["id"], payload.enterprise_id)
        if role not in {"owner", "admin"}:
            raise HTTPException(status_code=403, detail="Enterprise owner or admin required")
        await _get_enterprise_asset(
            session, asset_id, payload.enterprise_id, include_shared=False
        )
        result = await session.execute(
            text(
                """
                UPDATE file_asset
                SET visibility = :visibility
                WHERE id = :asset_id
                  AND ownership_scope = 'enterprise_owned'
                  AND archived_at IS NULL
                RETURNING id::text AS file_asset_id, visibility
                """
            ),
            {"asset_id": asset_id, "visibility": payload.visibility},
        )
        row = result.mappings().one_or_none()
        if row is None:
            raise HTTPException(status_code=404, detail="Enterprise file not found")
        return dict(row)


@router.get("/{asset_id}/content")
async def download_enterprise_file(
    asset_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    version_id: UUID | None = None,
) -> StreamingResponse:
    role = await _membership_role(session, account["id"], enterprise_id)
    asset = await _get_enterprise_asset(session, asset_id, enterprise_id)
    await _require_file_visibility(role, asset)
    if _is_shared_reader(asset):
        # Authorization and version resolution happen in one statement. A shared
        # reader may only fetch the current highest version, and only when that
        # exact version is clean and available; there is no fallback to an older
        # clean version when the newest one is pending, infected or deleted.
        latest = await _shared_reader_latest_version(session, asset_id)
        if latest is None:
            raise HTTPException(status_code=404, detail="File version not found")
        if version_id is not None and str(version_id) != latest["file_asset_version_id"]:
            raise HTTPException(status_code=404, detail="File version not found")
        if (
            latest["attachment_status"] != "available"
            or latest["scan_status"] != "clean"
            or latest["deleted_at"] is not None
        ):
            raise HTTPException(
                status_code=409,
                detail="Latest file version is not clean and available",
            )
        version = latest
    else:
        if version_id is None:
            latest = await session.execute(
                text(
                    """
                    SELECT v.id
                    FROM file_asset_version v
                    LEFT JOIN file_asset_version_scan_state ss
                      ON ss.file_asset_version_id = v.id
                    LEFT JOIN LATERAL (
                        SELECT a.attachment_status, a.scan_status, a.deleted_at
                        FROM supplier_application_attachment a
                        WHERE a.file_asset_id = v.file_asset_id
                          AND a.file_asset_version_id = v.id
                          AND a.deleted_at IS NULL
                        ORDER BY a.created_at DESC, a.id DESC
                        LIMIT 1
                    ) a ON TRUE
                    WHERE v.file_asset_id = :asset_id
                      AND (
                          (
                              ss.file_asset_version_id IS NOT NULL
                              AND ss.scan_status = 'clean'
                              AND ss.availability_status = 'available'
                          )
                          OR (
                              ss.file_asset_version_id IS NULL
                              AND a.attachment_status = 'available'
                              AND a.scan_status = 'clean'
                          )
                      )
                    ORDER BY v.version_no DESC
                    LIMIT 1
                    """
                ),
                {"asset_id": asset_id},
            )
            version_id = latest.scalar_one_or_none()
            if version_id is None:
                raise HTTPException(status_code=409, detail="No clean and available file version exists")
        version = await _require_clean_version(session, asset_id, version_id, enterprise_id)
    storage = get_private_storage(get_settings())
    try:
        file_obj = await run_in_threadpool(storage.open, version["storage_key"])
    except (FileNotFoundError, ValueError, OSError):
        raise HTTPException(status_code=404, detail="File content not found") from None
    filename = quote(version["file_name"] or asset["original_name"] or "enterprise-file")
    return StreamingResponse(
        iter_file_chunks(file_obj),
        media_type=version["detected_mime_type"],
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{filename}",
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )
