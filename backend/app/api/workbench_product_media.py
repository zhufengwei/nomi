from typing import Annotated, Any, Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool
from starlette.responses import StreamingResponse

from app.api.supplier_attachments import UploadIntentCreate, create_supplier_upload_intent
from app.api.upload_sessions import assert_model_variant, create_upload_session
from app.api.workbench_products import _require_writer
from app.core.auth import get_current_account
from app.core.config import get_settings
from app.core.enterprise_access import find_active_enterprise_membership_role
from app.db.session import get_db_session
from app.storage.local import LocalPrivateStorage
from app.storage.streaming import iter_file_chunks

router = APIRouter(prefix="/workbench/products", tags=["factory-workbench-product-media"])


class ProductImageUploadIntent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    application_id: UUID | None = None
    model_id: UUID | None = None
    variant_id: UUID | None = None
    filename: str = Field(min_length=1, max_length=255)
    mime_type: Literal["image/jpeg", "image/png"]
    size_bytes: int = Field(gt=0, le=20 * 1024 * 1024)
    sha256: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")

    @model_validator(mode="after")
    def validate_variant_parent(self):
        if self.variant_id is not None and self.model_id is None:
            raise ValueError("variant_id requires model_id")
        return self


class ProductImageBind(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    file_asset_id: UUID
    file_asset_version_id: UUID
    model_id: UUID | None = None
    variant_id: UUID | None = None
    caption: str | None = Field(default=None, max_length=300)
    sort_order: int = Field(default=0, ge=0)
    is_primary: bool = False

    @model_validator(mode="after")
    def validate_variant_parent(self):
        if self.variant_id is not None and self.model_id is None:
            raise ValueError("variant_id requires model_id")
        return self


class ProductImageUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    caption: str | None = Field(default=None, max_length=300)
    sort_order: int | None = Field(default=None, ge=0)
    is_primary: bool | None = None

    @model_validator(mode="after")
    def require_update(self):
        if not self.model_fields_set:
            raise ValueError("At least one image field must be updated")
        for field in ("sort_order", "is_primary"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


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


async def _product_row(
    session: AsyncSession,
    product_id: UUID,
    enterprise_id: UUID,
) -> dict[str, Any]:
    result = await session.execute(
        text(
            """
            SELECT id, enterprise_id
            FROM product
            WHERE id = :product_id AND enterprise_id = :enterprise_id
            """
        ),
        {"product_id": product_id, "enterprise_id": enterprise_id},
    )
    row = result.mappings().one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Product not found")
    return dict(row)




_IMAGE_OWNERSHIP_SQL = """
    (
        fa.owner_enterprise_id = :enterprise_id
        OR (
            fa.owner_enterprise_id IS NULL
            AND legacy.attachment_status IS NOT NULL
        )
    )
"""


async def _get_clean_image_asset(
    session: AsyncSession,
    enterprise_id: UUID,
    file_asset_id: UUID,
    file_asset_version_id: UUID,
) -> dict[str, Any]:
    result = await session.execute(
        text(
            f"""
            SELECT fa.id, fav.id AS version_id, fav.storage_key,
                   fa.original_name, fa.mime_type, fav.byte_size, fav.sha256,
                   COALESCE(fav.detected_mime_type, legacy.detected_mime_type) AS detected_mime_type
            FROM file_asset fa
            JOIN file_asset_version fav
              ON fav.file_asset_id = fa.id AND fav.id = :version_id
            LEFT JOIN file_asset_version_scan_state ss
              ON ss.file_asset_version_id = fav.id
            LEFT JOIN LATERAL (
                SELECT a.detected_mime_type, a.attachment_status, a.scan_status, a.deleted_at
                FROM supplier_application_attachment a
                JOIN supplier_application sa ON sa.id = a.application_id
                WHERE a.file_asset_id = fa.id
                  AND a.file_asset_version_id = fav.id
                  AND sa.enterprise_id = :enterprise_id
                ORDER BY a.created_at DESC, a.id DESC
                LIMIT 1
            ) legacy ON TRUE
            WHERE fa.id = :file_asset_id
              AND fa.ownership_scope = 'enterprise_owned'
              AND fa.archived_at IS NULL
              AND {_IMAGE_OWNERSHIP_SQL}
              AND (
                  (
                      ss.file_asset_version_id IS NOT NULL
                      AND ss.scan_status = 'clean'
                      AND ss.availability_status = 'available'
                  )
                  OR (
                      ss.file_asset_version_id IS NULL
                      AND legacy.attachment_status = 'available'
                      AND legacy.scan_status = 'clean'
                      AND legacy.deleted_at IS NULL
                  )
              )
              AND COALESCE(fav.detected_mime_type, legacy.detected_mime_type)
                  IN ('image/jpeg', 'image/png')
            LIMIT 1
            """
        ),
        {
            "enterprise_id": enterprise_id,
            "file_asset_id": file_asset_id,
            "version_id": file_asset_version_id,
        },
    )
    asset = result.mappings().one_or_none()
    if asset is None:
        state_result = await session.execute(
            text(
                """
                SELECT COALESCE(ss.scan_status, legacy.scan_status) AS scan_status,
                       CASE
                           WHEN ss.file_asset_version_id IS NOT NULL THEN
                               CASE ss.availability_status
                                   WHEN 'available' THEN 'available'
                                   WHEN 'quarantined' THEN 'quarantined'
                                   ELSE 'pending_validation'
                               END
                           ELSE legacy.attachment_status
                       END AS attachment_status
                FROM file_asset fa
                JOIN file_asset_version fav
                  ON fav.file_asset_id = fa.id AND fav.id = :version_id
                LEFT JOIN file_asset_version_scan_state ss
                  ON ss.file_asset_version_id = fav.id
                LEFT JOIN LATERAL (
                    SELECT a.attachment_status, a.scan_status
                    FROM supplier_application_attachment a
                    JOIN supplier_application sa ON sa.id = a.application_id
                    WHERE a.file_asset_id = fa.id
                      AND a.file_asset_version_id = fav.id
                      AND sa.enterprise_id = :enterprise_id
                      AND a.deleted_at IS NULL
                    ORDER BY a.created_at DESC, a.id DESC
                    LIMIT 1
                ) legacy ON TRUE
                WHERE fa.id = :file_asset_id
                  AND fa.ownership_scope = 'enterprise_owned'
                  AND fa.archived_at IS NULL
                  AND (
                      fa.owner_enterprise_id = :enterprise_id
                      OR (
                          fa.owner_enterprise_id IS NULL
                          AND legacy.attachment_status IS NOT NULL
                      )
                  )
                LIMIT 1
                """
            ),
            {
                "enterprise_id": enterprise_id,
                "file_asset_id": file_asset_id,
                "version_id": file_asset_version_id,
            },
        )
        state = state_result.mappings().one_or_none()
        detail = (
            "Only an image asset from this enterprise with a clean scan can be attached"
        )
        if state is not None:
            scan_status = state["scan_status"]
            attachment_status = state["attachment_status"]
            if attachment_status == "quarantined" or scan_status == "infected":
                detail = "Image asset was quarantined by the security scan"
            elif attachment_status == "rejected":
                detail = "Image asset was rejected by security validation"
            elif scan_status in {"pending", "not_scanned"}:
                detail = "Image asset is awaiting the security scan"
            elif scan_status in {"error", "unknown"}:
                detail = "Image asset scan status could not be confirmed"
        raise HTTPException(status_code=409, detail=detail)
    return dict(asset)


async def _assert_model_variant(
    session: AsyncSession,
    product_id: UUID,
    model_id: UUID | None,
    variant_id: UUID | None,
) -> None:
    await assert_model_variant(session, product_id, model_id, variant_id)


@router.post("/{product_id}/images/upload-intents", status_code=status.HTTP_201_CREATED)
async def create_product_image_upload_intent(
    product_id: UUID,
    payload: ProductImageUploadIntent,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    if payload.application_id is None:
        result = await create_upload_session(
            session,
            account["id"],
            enterprise_id=payload.enterprise_id,
            purpose="product_image",
            product_id=product_id,
            model_id=payload.model_id,
            variant_id=payload.variant_id,
            filename=payload.filename,
            mime_type=payload.mime_type,
            size_bytes=payload.size_bytes,
            sha256=payload.sha256,
        )
        return {
            **result,
            "upload_instructions": (
                "Upload the image to upload_path with the X-Upload-Token header. "
                "After the scan status becomes clean, bind the returned file_asset_id and "
                "file_asset_version_id to this product."
            ),
        }

    # Legacy compatibility: an explicit supplier application keeps using the
    # application-bound intent while existing clients migrate.
    await _require_writer(session, account["id"], payload.enterprise_id)
    await _product_row(session, product_id, payload.enterprise_id)
    application = await session.execute(
        text(
            """
            SELECT id
            FROM supplier_application
            WHERE id = :application_id AND enterprise_id = :enterprise_id
            """
        ),
        {
            "application_id": payload.application_id,
            "enterprise_id": payload.enterprise_id,
        },
    )
    if application.scalar_one_or_none() is None:
        raise HTTPException(
            status_code=422,
            detail="A supplier application belonging to this enterprise is required for secure upload",
        )
    await session.commit()
    intent = UploadIntentCreate(
        step_code="products",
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
            "Upload the image to upload_path with the X-Upload-Token header. "
            "After the scan status becomes clean, bind the returned file_asset_id and "
            "file_asset_version_id to this product."
        ),
    }


@router.post("/{product_id}/images", status_code=status.HTTP_201_CREATED)
async def bind_product_image(
    product_id: UUID,
    payload: ProductImageBind,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], payload.enterprise_id)
    await _product_row(session, product_id, payload.enterprise_id)
    await _assert_model_variant(
        session, product_id, payload.model_id, payload.variant_id
    )
    await _get_clean_image_asset(
        session,
        payload.enterprise_id,
        payload.file_asset_id,
        payload.file_asset_version_id,
    )
    await session.commit()
    async with session.begin():
        await _require_writer(session, account["id"], payload.enterprise_id)
        await _product_row(session, product_id, payload.enterprise_id)
        await _assert_model_variant(
            session, product_id, payload.model_id, payload.variant_id
        )
        asset = await _get_clean_image_asset(
            session,
            payload.enterprise_id,
            payload.file_asset_id,
            payload.file_asset_version_id,
        )
        duplicate = await session.execute(
            text("SELECT 1 FROM product_image WHERE file_asset_id = :file_asset_id"),
            {"file_asset_id": payload.file_asset_id},
        )
        if duplicate.scalar_one_or_none() is not None:
            raise HTTPException(status_code=409, detail="This image asset is already attached to a product")
        if payload.is_primary:
            await session.execute(
                text("UPDATE product_image SET is_primary = FALSE WHERE product_id = :product_id"),
                {"product_id": product_id},
            )
        try:
            result = await session.execute(
                text(
                    """
                    INSERT INTO product_image
                        (product_id, enterprise_id, model_id, variant_id,
                         file_asset_id, file_asset_version_id, storage_key,
                         original_filename, mime_type, size_bytes, checksum_sha256,
                         caption, sort_order, is_primary)
                    VALUES
                        (:product_id, :enterprise_id, :model_id, :variant_id,
                         :file_asset_id, :file_asset_version_id, :storage_key,
                         :filename, :mime_type, :size_bytes, :sha256,
                         :caption, :sort_order, :is_primary)
                    RETURNING id::text AS image_id, product_id::text AS product_id,
                              model_id::text AS model_id, variant_id::text AS variant_id,
                              original_filename, mime_type, size_bytes, checksum_sha256,
                              caption, sort_order, is_primary, created_at
                    """
                ),
                {
                    "product_id": product_id,
                    "enterprise_id": payload.enterprise_id,
                    "model_id": payload.model_id,
                    "variant_id": payload.variant_id,
                    "file_asset_id": payload.file_asset_id,
                    "file_asset_version_id": payload.file_asset_version_id,
                    "storage_key": asset["storage_key"],
                    "filename": asset["original_name"],
                    "mime_type": asset["detected_mime_type"],
                    "size_bytes": asset["byte_size"],
                    "sha256": asset["sha256"],
                    "caption": payload.caption,
                    "sort_order": payload.sort_order,
                    "is_primary": payload.is_primary,
                },
            )
        except IntegrityError:
            raise HTTPException(
                status_code=409,
                detail="This image asset is already attached to a product",
            ) from None
        relation = await session.execute(
            text(
                """
                SELECT id FROM file_asset_relation
                WHERE file_asset_id = :file_asset_id
                  AND product_id = :product_id
                  AND relation_type = 'product_image'
                LIMIT 1
                """
            ),
            {"file_asset_id": payload.file_asset_id, "product_id": product_id},
        )
        if relation.scalar_one_or_none() is None:
            await session.execute(
                text(
                    """
                    INSERT INTO file_asset_relation (file_asset_id, relation_type, product_id)
                    VALUES (:file_asset_id, 'product_image', :product_id)
                    """
                ),
                {"file_asset_id": payload.file_asset_id, "product_id": product_id},
            )
        return {
            **dict(result.mappings().one()),
            "file_asset_id": str(payload.file_asset_id),
            "file_asset_version_id": str(payload.file_asset_version_id),
        }


@router.get("/{product_id}/images")
async def list_product_images(
    product_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    role = await _membership_role(session, account["id"], enterprise_id)
    await _product_row(session, product_id, enterprise_id)
    result = await session.execute(
        text(
            """
            SELECT pi.id::text AS image_id, pi.model_id::text AS model_id,
                   pi.variant_id::text AS variant_id, pi.original_filename,
                   pi.mime_type, pi.size_bytes, pi.checksum_sha256, pi.caption,
                   pi.sort_order, pi.is_primary, pi.created_at,
                   fa.id::text AS file_asset_id, fav.id::text AS file_asset_version_id
            FROM product_image pi
            JOIN file_asset_version fav
              ON fav.id = pi.file_asset_version_id
             AND fav.file_asset_id = pi.file_asset_id
            JOIN file_asset fa ON fa.id = pi.file_asset_id
            WHERE pi.product_id = :product_id
              AND pi.enterprise_id = :enterprise_id
              AND fa.ownership_scope = 'enterprise_owned'
              AND fa.archived_at IS NULL
              AND (:is_manager OR fa.visibility <> 'restricted')
              AND (
                  EXISTS (
                      SELECT 1 FROM file_asset_version_scan_state ss
                      WHERE ss.file_asset_version_id = fav.id
                        AND ss.scan_status = 'clean'
                        AND ss.availability_status = 'available'
                        AND COALESCE(
                            fav.detected_mime_type,
                            (SELECT a.detected_mime_type
                             FROM supplier_application_attachment a
                             WHERE a.file_asset_id = fa.id
                               AND a.file_asset_version_id = fav.id
                               AND a.deleted_at IS NULL
                             ORDER BY a.created_at DESC, a.id DESC
                             LIMIT 1)
                        ) IN ('image/jpeg', 'image/png')
                  )
                  OR (
                      NOT EXISTS (
                          SELECT 1 FROM file_asset_version_scan_state ss
                          WHERE ss.file_asset_version_id = fav.id
                      )
                      AND EXISTS (
                          SELECT 1
                          FROM supplier_application_attachment a
                          JOIN supplier_application sa ON sa.id = a.application_id
                          WHERE a.file_asset_id = fa.id
                            AND a.file_asset_version_id = fav.id
                            AND sa.enterprise_id = :enterprise_id
                            AND a.attachment_status = 'available'
                            AND a.scan_status = 'clean'
                            AND a.deleted_at IS NULL
                            AND a.detected_mime_type IN ('image/jpeg', 'image/png')
                      )
                  )
              )
              AND (
                  fa.owner_enterprise_id = :enterprise_id
                  OR (
                      fa.owner_enterprise_id IS NULL
                      AND EXISTS (
                          SELECT 1
                          FROM supplier_application_attachment owner_attachment
                          JOIN supplier_application owner_application
                            ON owner_application.id = owner_attachment.application_id
                          WHERE owner_attachment.file_asset_id = fa.id
                            AND owner_attachment.file_asset_version_id = fav.id
                            AND owner_application.enterprise_id = :enterprise_id
                            AND owner_attachment.deleted_at IS NULL
                      )
                  )
              )
            """
        ),
        {
            "product_id": product_id,
            "enterprise_id": enterprise_id,
            "is_manager": role in {"owner", "admin"},
        },
    )
    return {"items": [dict(row) for row in result.mappings().all()]}


@router.patch("/{product_id}/images/{image_id}")
async def update_product_image(
    product_id: UUID,
    image_id: UUID,
    enterprise_id: UUID,
    payload: ProductImageUpdate,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], enterprise_id)
    await _product_row(session, product_id, enterprise_id)
    values = payload.model_dump(exclude_unset=True)
    if "caption" in values and values["caption"] is not None:
        values["caption"] = values["caption"].strip() or None
    await session.commit()
    async with session.begin():
        await _require_writer(session, account["id"], enterprise_id)
        await _product_row(session, product_id, enterprise_id)
        if values.get("is_primary") is True:
            await session.execute(
                text("UPDATE product_image SET is_primary = FALSE WHERE product_id = :product_id"),
                {"product_id": product_id},
            )
        assignments = [f"{field} = :{field}" for field in values]
        result = await session.execute(
            text(
                f"""
                UPDATE product_image
                SET {", ".join(assignments)}
                WHERE id = :image_id AND product_id = :product_id
                RETURNING id::text AS image_id, caption, sort_order, is_primary
                """
            ),
            {**values, "image_id": image_id, "product_id": product_id},
        )
        row = result.mappings().one_or_none()
        if row is None:
            raise HTTPException(status_code=404, detail="Product image not found")
        return dict(row)


@router.delete("/{product_id}/images/{image_id}")
async def delete_product_image(
    product_id: UUID,
    image_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], enterprise_id)
    await _product_row(session, product_id, enterprise_id)
    await session.commit()
    async with session.begin():
        await _require_writer(session, account["id"], enterprise_id)
        await _product_row(session, product_id, enterprise_id)
        result = await session.execute(
            text(
                """
                DELETE FROM product_image
                WHERE id = :image_id
                  AND product_id = :product_id
                  AND enterprise_id = :enterprise_id
                RETURNING file_asset_id
                """
            ),
            {
                "image_id": image_id,
                "product_id": product_id,
                "enterprise_id": enterprise_id,
            },
        )
        row = result.mappings().one_or_none()
        if row is None:
            raise HTTPException(status_code=404, detail="Product image not found")
        await session.execute(
            text(
                """
                DELETE FROM file_asset_relation
                WHERE product_id = :product_id
                  AND relation_type = 'product_image'
                  AND file_asset_id = :file_asset_id
                """
            ),
            {
                "product_id": product_id,
                "file_asset_id": row["file_asset_id"],
            },
        )
        return {"image_id": str(image_id), "unbound": True}


@router.get("/{product_id}/images/{image_id}/content")
async def download_product_image(
    product_id: UUID,
    image_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> StreamingResponse:
    role = await _membership_role(session, account["id"], enterprise_id)
    result = await session.execute(
        text(
            """
            SELECT fav.storage_key, pi.original_filename, pi.mime_type, fa.visibility
            FROM product_image pi
            JOIN product p ON p.id = pi.product_id AND p.enterprise_id = :enterprise_id
            JOIN file_asset_version fav
              ON fav.id = pi.file_asset_version_id
             AND fav.file_asset_id = pi.file_asset_id
            JOIN file_asset fa ON fa.id = pi.file_asset_id
            WHERE pi.id = :image_id AND pi.product_id = :product_id
              AND pi.enterprise_id = :enterprise_id
              AND fa.ownership_scope = 'enterprise_owned'
              AND fa.archived_at IS NULL
              AND (
                  EXISTS (
                      SELECT 1 FROM file_asset_version_scan_state ss
                      WHERE ss.file_asset_version_id = fav.id
                        AND ss.scan_status = 'clean'
                        AND ss.availability_status = 'available'
                        AND COALESCE(
                            fav.detected_mime_type,
                            (SELECT a.detected_mime_type
                             FROM supplier_application_attachment a
                             WHERE a.file_asset_id = fa.id
                               AND a.file_asset_version_id = fav.id
                               AND a.deleted_at IS NULL
                             ORDER BY a.created_at DESC, a.id DESC
                             LIMIT 1)
                        ) IN ('image/jpeg', 'image/png')
                  )
                  OR (
                      NOT EXISTS (
                          SELECT 1 FROM file_asset_version_scan_state ss
                          WHERE ss.file_asset_version_id = fav.id
                      )
                      AND EXISTS (
                          SELECT 1
                          FROM supplier_application_attachment a
                          JOIN supplier_application sa ON sa.id = a.application_id
                          WHERE a.file_asset_id = fa.id
                            AND a.file_asset_version_id = fav.id
                            AND sa.enterprise_id = :enterprise_id
                            AND a.attachment_status = 'available'
                            AND a.scan_status = 'clean'
                            AND a.deleted_at IS NULL
                            AND a.detected_mime_type IN ('image/jpeg', 'image/png')
                      )
                  )
              )
              AND (
                  fa.owner_enterprise_id = :enterprise_id
                  OR (
                      fa.owner_enterprise_id IS NULL
                      AND EXISTS (
                          SELECT 1
                          FROM supplier_application_attachment owner_attachment
                          JOIN supplier_application owner_application
                            ON owner_application.id = owner_attachment.application_id
                          WHERE owner_attachment.file_asset_id = fa.id
                            AND owner_attachment.file_asset_version_id = fav.id
                            AND owner_application.enterprise_id = :enterprise_id
                            AND owner_attachment.deleted_at IS NULL
                      )
                  )
              )
            """
        ),
        {
            "image_id": image_id,
            "product_id": product_id,
            "enterprise_id": enterprise_id,
        },
    )
    image = result.mappings().one_or_none()
    if image is None:
        raise HTTPException(status_code=404, detail="Product image not found")
    if image["visibility"] == "restricted" and role not in {"owner", "admin"}:
        raise HTTPException(status_code=403, detail="Restricted image requires owner/admin access")
    settings = get_settings()
    storage = LocalPrivateStorage(settings.private_storage_root)
    try:
        file_obj = await run_in_threadpool(storage.open, image["storage_key"])
    except (FileNotFoundError, ValueError):
        raise HTTPException(status_code=404, detail="Product image content not found") from None
    filename = quote(image["original_filename"] or "product-image")
    return StreamingResponse(
        iter_file_chunks(file_obj),
        media_type=image["mime_type"],
        headers={
            "Content-Disposition": f"inline; filename*=UTF-8''{filename}",
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


