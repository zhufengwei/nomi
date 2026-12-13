from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_account
from app.db.session import get_db_session

NOMI_SCHEME_CODE = "NOMI"
NOMI_SCHEME_VERSION = "v1"
WRITER_ROLES = frozenset({"owner", "admin", "editor"})
CapabilityScope = Literal["self_performed", "outsourced", "partner_supported", "mixed"]
PRIMARY_CATEGORY_CONSTRAINT = "uq_product_primary_gnb_category"


def _constraint_name(orig: object) -> str | None:
    """Read the violated constraint from psycopg diag or the wrapped asyncpg error."""
    for source in (orig, getattr(orig, "orig", None)):
        if source is None:
            continue
        name = getattr(source, "constraint_name", None)
        if name:
            return str(name)
        diag = getattr(source, "diag", None)
        name = getattr(diag, "constraint_name", None)
        if name:
            return str(name)
    return None


def _is_primary_category_conflict(exc: IntegrityError) -> bool:
    """Only the primary-category partial unique index is a concurrency conflict.

    Other integrity failures (foreign keys, future checks) must keep their own
    server-side error instead of being misreported as "retry the request".
    """
    orig = exc.orig
    sqlstate = getattr(orig, "sqlstate", None) or getattr(orig, "pgcode", None)
    if sqlstate is None:
        inner = getattr(orig, "orig", None)
        sqlstate = getattr(inner, "sqlstate", None) or getattr(inner, "pgcode", None)
    if sqlstate != "23505":
        return False
    return _constraint_name(orig) == PRIMARY_CATEGORY_CONSTRAINT


categories_router = APIRouter(
    prefix="/workbench/product-categories",
    tags=["workbench-product-taxonomy"],
)
products_router = APIRouter(
    prefix="/workbench/products",
    tags=["workbench-product-taxonomy"],
)
capabilities_router = APIRouter(
    prefix="/workbench/enterprise-product-capabilities",
    tags=["workbench-product-taxonomy"],
)


class ProductClassificationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    primary_category_id: UUID
    expected_configuration_version: int | None = Field(default=None, ge=1)


class EnterpriseCapabilityCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    category_id: UUID
    capability_scope: CapabilityScope = "self_performed"
    declaration_note: str | None = Field(default=None, max_length=2000)
    factory_ids: list[UUID]

    @field_validator("declaration_note")
    @classmethod
    def normalize_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None


class EnterpriseCapabilityUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    capability_scope: CapabilityScope = "self_performed"
    declaration_note: str | None = Field(default=None, max_length=2000)
    factory_ids: list[UUID]

    @field_validator("declaration_note")
    @classmethod
    def normalize_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None


async def _membership_role(
    session: AsyncSession,
    account_id: str,
    enterprise_id: UUID,
) -> str:
    result = await session.execute(
        text(
            """
            SELECT membership_role
            FROM enterprise_membership
            WHERE user_account_id = CAST(:account_id AS uuid)
              AND enterprise_id = :enterprise_id
              AND membership_status = 'active'
            """
        ),
        {"account_id": account_id, "enterprise_id": enterprise_id},
    )
    role = result.scalar_one_or_none()
    if role is None:
        raise HTTPException(status_code=403, detail="Active enterprise membership required")
    return role


async def _require_writer(
    session: AsyncSession,
    account_id: str,
    enterprise_id: UUID,
) -> None:
    role = await _membership_role(session, account_id, enterprise_id)
    if role not in WRITER_ROLES:
        raise HTTPException(status_code=403, detail="Enterprise editor membership required")


async def _ensure_product(
    session: AsyncSession,
    enterprise_id: UUID,
    product_id: UUID,
) -> None:
    result = await session.execute(
        text("SELECT 1 FROM product WHERE id = :product_id AND enterprise_id = :enterprise_id"),
        {"product_id": product_id, "enterprise_id": enterprise_id},
    )
    if result.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="Product not found for this enterprise")


async def _require_active_nomi_category(
    session: AsyncSession,
    category_id: UUID,
) -> dict[str, Any]:
    result = await session.execute(
        text(
            """
            SELECT id::text AS category_id,
                   scheme_code,
                   scheme_version,
                   category_code,
                   category_name
            FROM gnb_product_category
            WHERE id = :category_id
              AND scheme_code = :scheme_code
              AND scheme_version = :scheme_version
              AND is_active = TRUE
            FOR SHARE
            """
        ),
        {
            "category_id": category_id,
            "scheme_code": NOMI_SCHEME_CODE,
            "scheme_version": NOMI_SCHEME_VERSION,
        },
    )
    row = result.mappings().one_or_none()
    if row is None:
        raise HTTPException(
            status_code=422,
            detail="Category must be an active NOMI v1 category",
        )
    return dict(row)


async def _claim_classification_version(
    session: AsyncSession,
    product_id: UUID,
    enterprise_id: UUID,
    expected_configuration_version: int | None,
) -> dict[str, Any]:
    """Bump the product revision in the same transaction as the classification write.

    Classification is part of the product configuration, so it must advance
    ``configuration_version`` and ``updated_at`` just like structure and
    commercial terms. An optional expected version lets clients opt into
    optimistic concurrency without breaking existing callers.
    """
    conditions = "id = :product_id AND enterprise_id = :enterprise_id"
    params: dict[str, Any] = {
        "product_id": product_id,
        "enterprise_id": enterprise_id,
    }
    if expected_configuration_version is not None:
        conditions += " AND configuration_version = :expected_version"
        params["expected_version"] = expected_configuration_version
    result = await session.execute(
        text(
            f"""
            UPDATE product
            SET updated_at = now(),
                configuration_version = configuration_version + 1
            WHERE {conditions}
            RETURNING configuration_version, updated_at
            """
        ),
        params,
    )
    row = result.mappings().one_or_none()
    if row is not None:
        return dict(row)
    current = await session.execute(
        text(
            """
            SELECT configuration_version
            FROM product
            WHERE id = :product_id AND enterprise_id = :enterprise_id
            """
        ),
        {"product_id": product_id, "enterprise_id": enterprise_id},
    )
    current_version = current.scalar_one_or_none()
    if current_version is None:
        raise HTTPException(
            status_code=404, detail="Product not found for this enterprise"
        )
    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail={
            "code": "product_version_conflict",
            "message": "Product configuration changed; reload before saving",
            "current_configuration_version": current_version,
        },
    )


async def _resolve_owned_factories(
    session: AsyncSession,
    enterprise_id: UUID,
    factory_ids: list[UUID],
) -> dict[UUID, UUID]:
    """Map each factory to the exact active enterprise relation row.

    The capability link stores that relation id, so the composite foreign key
    proves the factory belongs to the same enterprise at write time.
    """
    if len(set(factory_ids)) != len(factory_ids):
        raise HTTPException(status_code=422, detail="Duplicate factory ids are not allowed")
    if not factory_ids:
        return {}
    result = await session.execute(
        text(
            """
            SELECT DISTINCT ON (factory_profile_id)
                   factory_profile_id,
                   id AS enterprise_factory_relation_id
            FROM enterprise_factory_relation
            WHERE enterprise_id = :enterprise_id
              AND factory_profile_id = ANY(:factory_ids)
              AND relation_status = 'active'
            ORDER BY factory_profile_id, created_at, id
            """
        ),
        {"enterprise_id": enterprise_id, "factory_ids": factory_ids},
    )
    relations = {
        row["factory_profile_id"]: row["enterprise_factory_relation_id"]
        for row in result.mappings().all()
    }
    if set(relations) != set(factory_ids):
        raise HTTPException(
            status_code=422,
            detail="Every factory must have an active relation with this enterprise",
        )
    return relations


@categories_router.get("")
async def list_product_categories(
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    scheme_code: Annotated[str, Query(min_length=1, max_length=80)] = NOMI_SCHEME_CODE,
    scheme_version: Annotated[str, Query(min_length=1, max_length=40)] = NOMI_SCHEME_VERSION,
    parent_id: UUID | None = None,
    q: Annotated[str | None, Query(max_length=120)] = None,
    include_inactive: bool = False,
) -> dict[str, Any]:
    if scheme_code != NOMI_SCHEME_CODE or scheme_version != NOMI_SCHEME_VERSION:
        raise HTTPException(
            status_code=422,
            detail="Only the published NOMI v1 taxonomy is available to enterprise clients",
        )
    pattern = f"%{q.strip()}%" if q and q.strip() else None
    result = await session.execute(
        text(
            """
            SELECT id::text AS category_id,
                   scheme_code,
                   scheme_version,
                   category_code,
                   category_name,
                   parent_id::text AS parent_id,
                   description,
                   is_active,
                   sort_order
            FROM gnb_product_category
            WHERE scheme_code = :scheme_code
              AND scheme_version = :scheme_version
              AND (CAST(:parent_id AS uuid) IS NULL OR parent_id = CAST(:parent_id AS uuid))
              AND (:include_inactive OR is_active)
              AND (
                    CAST(:pattern AS text) IS NULL
                    OR category_name ILIKE CAST(:pattern AS text)
                    OR category_code ILIKE CAST(:pattern AS text)
                  )
            ORDER BY sort_order, category_name, category_code
            """
        ),
        {
            "scheme_code": scheme_code,
            "scheme_version": scheme_version,
            "parent_id": parent_id,
            "include_inactive": include_inactive,
            "pattern": pattern,
        },
    )
    return {
        "scheme_code": scheme_code,
        "scheme_version": scheme_version,
        "items": [dict(row) for row in result.mappings().all()],
    }


@products_router.get("/{product_id}/classification")
async def get_product_classification(
    product_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _membership_role(session, account["id"], enterprise_id)
    await _ensure_product(session, enterprise_id, product_id)
    product_result = await session.execute(
        text(
            """
            SELECT configuration_version, updated_at
            FROM product
            WHERE id = :product_id AND enterprise_id = :enterprise_id
            """
        ),
        {"product_id": product_id, "enterprise_id": enterprise_id},
    )
    product = product_result.mappings().one_or_none()
    if product is None:
        raise HTTPException(
            status_code=404, detail="Product not found for this enterprise"
        )
    platform_result = await session.execute(
        text(
            """
            SELECT category.id::text AS category_id,
                   category.scheme_code,
                   category.scheme_version,
                   category.category_code,
                   category.category_name,
                   link.is_primary,
                   link.confirmed_by_enterprise,
                   link.confirmed_at
            FROM product_gnb_category link
            JOIN gnb_product_category category ON category.id = link.category_id
            WHERE link.product_id = :product_id
            ORDER BY link.is_primary DESC, category.category_code
            """
        ),
        {"product_id": product_id},
    )
    platform_categories = [dict(row) for row in platform_result.mappings().all()]
    enterprise_result = await session.execute(
        text(
            """
            SELECT category.id::text AS category_id, category.category_name
            FROM product_enterprise_category link
            JOIN enterprise_product_category category
              ON category.id = link.category_id
             AND category.enterprise_id = link.enterprise_id
            WHERE link.product_id = :product_id
              AND link.enterprise_id = :enterprise_id
            ORDER BY category.sort_order, category.category_name
            """
        ),
        {"product_id": product_id, "enterprise_id": enterprise_id},
    )
    enterprise_categories = [dict(row) for row in enterprise_result.mappings().all()]
    primary = next(
        (row for row in platform_categories if row["is_primary"]),
        None,
    ) or next(
        (
            row
            for row in platform_categories
            if row["scheme_code"] == NOMI_SCHEME_CODE
            and row["scheme_version"] == NOMI_SCHEME_VERSION
        ),
        None,
    )
    if primary is not None:
        classification_status = "platform_classified"
    elif enterprise_categories:
        classification_status = "enterprise_only"
    else:
        classification_status = "unclassified"
    return {
        "product_id": str(product_id),
        "enterprise_id": str(enterprise_id),
        "primary_platform_category": primary,
        "platform_categories": platform_categories,
        "enterprise_categories": enterprise_categories,
        "classification_status": classification_status,
        "configuration_version": product["configuration_version"],
        "updated_at": product["updated_at"],
    }


@products_router.put("/{product_id}/classification")
async def update_product_classification(
    product_id: UUID,
    payload: ProductClassificationUpdate,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], payload.enterprise_id)
    await _ensure_product(session, payload.enterprise_id, product_id)
    await session.commit()
    try:
        async with session.begin():
            # Validation and write share one transaction; FOR SHARE makes a
            # concurrent deactivation wait, so a category that turns inactive
            # cannot be linked after this check.
            await _require_active_nomi_category(session, payload.primary_category_id)
            await session.execute(
                text(
                    """
                    UPDATE product_gnb_category
                    SET is_primary = FALSE,
                        confirmed_by_enterprise = FALSE,
                        confirmed_at = NULL
                    WHERE product_id = :product_id
                      AND category_id <> :category_id
                      AND is_primary = TRUE
                    """
                ),
                {
                    "product_id": product_id,
                    "category_id": payload.primary_category_id,
                },
            )
            confirmed = await session.execute(
                text(
                    """
                    INSERT INTO product_gnb_category
                        (product_id, category_id, is_primary,
                         confirmed_by_enterprise, confirmed_at)
                    VALUES
                        (:product_id, :category_id, TRUE, TRUE, now())
                    ON CONFLICT (product_id, category_id) DO UPDATE
                    SET is_primary = TRUE,
                        confirmed_by_enterprise = TRUE,
                        confirmed_at = now()
                    RETURNING confirmed_at
                    """
                ),
                {
                    "product_id": product_id,
                    "category_id": payload.primary_category_id,
                },
            )
            confirmed_at = confirmed.scalar_one()
            # The revision bump is the last write in the same transaction. It
            # keeps the product-row lock after the classification locks, so a
            # concurrent product deletion still hits the foreign key first (and
            # is not misreported as a retryable conflict), while a failed
            # category validation or unique conflict still rolls the bump back.
            claimed = await _claim_classification_version(
                session,
                product_id,
                payload.enterprise_id,
                payload.expected_configuration_version,
            )
    except IntegrityError as exc:
        if _is_primary_category_conflict(exc):
            raise HTTPException(
                status_code=409,
                detail="Primary category changed concurrently; retry the request",
            ) from exc
        # Any other integrity failure is a real server-side error (for example a
        # product deleted between the tenant check and the write); the `begin()`
        # block has already rolled the transaction back.
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Classification update failed",
        ) from exc
    return {
        "product_id": str(product_id),
        "primary_category_id": str(payload.primary_category_id),
        "confirmed_by_enterprise": True,
        "confirmed_at": confirmed_at,
        "configuration_version": claimed["configuration_version"],
        "updated_at": claimed["updated_at"],
    }


@capabilities_router.get("")
async def list_enterprise_capabilities(
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    include_withdrawn: bool = False,
) -> dict[str, Any]:
    await _membership_role(session, account["id"], enterprise_id)
    result = await session.execute(
        text(
            """
            SELECT c.id::text AS capability_id,
                   c.enterprise_id::text AS enterprise_id,
                   c.category_id::text AS category_id,
                   category.scheme_code,
                   category.scheme_version,
                   category.category_code,
                   category.category_name,
                   c.capability_scope,
                   c.declaration_note,
                   c.source_kind,
                   c.status,
                   c.declared_at,
                   c.updated_at,
                   COALESCE(factories.ids, '[]'::jsonb) AS factory_ids,
                   COALESCE(factories.items, '[]'::jsonb) AS factory_relations
            FROM enterprise_product_capability c
            JOIN gnb_product_category category ON category.id = c.category_id
            LEFT JOIN LATERAL (
                SELECT jsonb_agg(
                           efr.factory_profile_id::text
                           ORDER BY efr.factory_profile_id
                       ) AS ids,
                       jsonb_agg(
                           jsonb_build_object(
                               'factory_profile_id', efr.factory_profile_id::text,
                               'enterprise_factory_relation_id', efr.id::text,
                               'relation_status', efr.relation_status
                           )
                           ORDER BY efr.factory_profile_id
                       ) AS items
                FROM enterprise_product_capability_factory cf
                JOIN enterprise_factory_relation efr
                  ON efr.id = cf.enterprise_factory_relation_id
                WHERE cf.capability_id = c.id
            ) factories ON TRUE
            WHERE c.enterprise_id = :enterprise_id
              AND (:include_withdrawn OR c.status <> 'withdrawn')
            ORDER BY c.declared_at DESC, c.id
            """
        ),
        {"enterprise_id": enterprise_id, "include_withdrawn": include_withdrawn},
    )
    return {"items": [dict(row) for row in result.mappings().all()]}


@capabilities_router.post("", status_code=status.HTTP_201_CREATED)
async def create_enterprise_capability(
    payload: EnterpriseCapabilityCreate,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], payload.enterprise_id)
    await session.commit()
    async with session.begin():
        category = await _require_active_nomi_category(session, payload.category_id)
        relations = await _resolve_owned_factories(
            session, payload.enterprise_id, payload.factory_ids
        )
        inserted = await session.execute(
            text(
                """
                INSERT INTO enterprise_product_capability
                    (enterprise_id, category_id, capability_scope,
                     declaration_note, source_kind, status)
                VALUES
                    (:enterprise_id, :category_id, :capability_scope,
                     :declaration_note, 'enterprise_declared', 'active')
                RETURNING id::text AS capability_id,
                          declared_at,
                          updated_at
                """
            ),
            {
                "enterprise_id": payload.enterprise_id,
                "category_id": payload.category_id,
                "capability_scope": payload.capability_scope,
                "declaration_note": payload.declaration_note,
            },
        )
        row = dict(inserted.mappings().one())
        for factory_id in payload.factory_ids:
            await session.execute(
                text(
                    """
                    INSERT INTO enterprise_product_capability_factory
                        (capability_id, enterprise_id,
                         enterprise_factory_relation_id)
                    VALUES
                        (CAST(:capability_id AS uuid), :enterprise_id,
                         :enterprise_factory_relation_id)
                    """
                ),
                {
                    "capability_id": row["capability_id"],
                    "enterprise_id": payload.enterprise_id,
                    "enterprise_factory_relation_id": relations[factory_id],
                },
            )
    return {
        "capability_id": row["capability_id"],
        "enterprise_id": str(payload.enterprise_id),
        "category_id": str(payload.category_id),
        "scheme_code": category["scheme_code"],
        "scheme_version": category["scheme_version"],
        "category_code": category["category_code"],
        "category_name": category["category_name"],
        "capability_scope": payload.capability_scope,
        "declaration_note": payload.declaration_note,
        "source_kind": "enterprise_declared",
        "status": "active",
        "declared_at": row["declared_at"],
        "updated_at": row["updated_at"],
        "factory_ids": [str(factory_id) for factory_id in payload.factory_ids],
    }


@capabilities_router.put("/{capability_id}")
async def update_enterprise_capability(
    capability_id: UUID,
    payload: EnterpriseCapabilityUpdate,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], payload.enterprise_id)
    await session.commit()
    async with session.begin():
        existing = await session.execute(
            text(
                """
                SELECT c.id::text AS capability_id,
                       c.category_id::text AS category_id,
                       c.status,
                       category.scheme_code,
                       category.scheme_version,
                       category.category_code,
                       category.category_name
                FROM enterprise_product_capability c
                JOIN gnb_product_category category ON category.id = c.category_id
                WHERE c.id = :capability_id
                  AND c.enterprise_id = :enterprise_id
                FOR UPDATE OF c
                """
            ),
            {"capability_id": capability_id, "enterprise_id": payload.enterprise_id},
        )
        existing_row = existing.mappings().one_or_none()
        if existing_row is None:
            raise HTTPException(status_code=404, detail="Capability declaration not found")
        if existing_row["status"] == "withdrawn":
            raise HTTPException(
                status_code=409,
                detail="Withdrawn capability declarations cannot be updated",
            )
        relations = await _resolve_owned_factories(
            session, payload.enterprise_id, payload.factory_ids
        )
        updated = await session.execute(
            text(
                """
                UPDATE enterprise_product_capability
                SET capability_scope = :capability_scope,
                    declaration_note = :declaration_note,
                    updated_at = now()
                WHERE id = :capability_id AND enterprise_id = :enterprise_id
                RETURNING updated_at
                """
            ),
            {
                "capability_id": capability_id,
                "enterprise_id": payload.enterprise_id,
                "capability_scope": payload.capability_scope,
                "declaration_note": payload.declaration_note,
            },
        )
        updated_at = updated.scalar_one()
        await session.execute(
            text(
                """
                DELETE FROM enterprise_product_capability_factory
                WHERE capability_id = :capability_id AND enterprise_id = :enterprise_id
                """
            ),
            {"capability_id": capability_id, "enterprise_id": payload.enterprise_id},
        )
        for factory_id in payload.factory_ids:
            await session.execute(
                text(
                    """
                    INSERT INTO enterprise_product_capability_factory
                        (capability_id, enterprise_id,
                         enterprise_factory_relation_id)
                    VALUES
                        (:capability_id, :enterprise_id,
                         :enterprise_factory_relation_id)
                    """
                ),
                {
                    "capability_id": capability_id,
                    "enterprise_id": payload.enterprise_id,
                    "enterprise_factory_relation_id": relations[factory_id],
                },
            )
    return {
        "capability_id": str(capability_id),
        "enterprise_id": str(payload.enterprise_id),
        "category_id": existing_row["category_id"],
        "scheme_code": existing_row["scheme_code"],
        "scheme_version": existing_row["scheme_version"],
        "category_code": existing_row["category_code"],
        "category_name": existing_row["category_name"],
        "capability_scope": payload.capability_scope,
        "declaration_note": payload.declaration_note,
        "source_kind": "enterprise_declared",
        "status": existing_row["status"],
        "updated_at": updated_at,
        "factory_ids": [str(factory_id) for factory_id in payload.factory_ids],
    }


@capabilities_router.delete("/{capability_id}", status_code=status.HTTP_204_NO_CONTENT)
async def withdraw_enterprise_capability(
    capability_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> None:
    await _require_writer(session, account["id"], enterprise_id)
    await session.commit()
    async with session.begin():
        result = await session.execute(
            text(
                """
                UPDATE enterprise_product_capability
                SET status = 'withdrawn', updated_at = now()
                WHERE id = :capability_id AND enterprise_id = :enterprise_id
                RETURNING id
                """
            ),
            {"capability_id": capability_id, "enterprise_id": enterprise_id},
        )
        if result.scalar_one_or_none() is None:
            raise HTTPException(status_code=404, detail="Capability declaration not found")
