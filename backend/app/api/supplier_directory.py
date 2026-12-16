"""Buyer-facing read-only supplier directory.

Every route here is a cross-enterprise read: it only exposes enterprises that
explicitly opted into the platform directory (``enterprise_directory_profile
.visibility_scope = 'platform'``) and only whitelisted display fields. No
workbench data, pricing, contracts, customer lists or inferred facts are
returned, and no per-factory buyer approval exists.
"""

from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_account
from app.db.session import get_db_session

router = APIRouter(prefix="/directory", tags=["supplier-directory"])

SortOrder = Literal["name", "recent"]
BusinessType = Literal[
    "manufacturer",
    "trader",
    "brand_owner",
    "distributor",
    "service_provider",
    "other",
]
ProductionRelationType = Literal[
    "self_manufactured",
    "oem",
    "odm",
    "contract_manufactured",
    "authorized_production",
    "other",
]
FactoryCapability = Literal["oem", "odm"]

ENTERPRISE_ORDER = {
    "name": "lower(e.legal_name), e.id",
    "recent": "e.updated_at DESC, e.id",
}
FACTORY_ORDER = {
    "name": "lower(fp.profile_name), fp.id",
    "recent": "fp.updated_at DESC, fp.id",
}
PRODUCT_ORDER = {
    "name": "lower(p.product_name), p.id",
    "recent": "p.updated_at DESC, p.id",
}

# Only enterprises that opted in, and are still active, are visible.
LISTED_ENTERPRISES = """
    SELECT
        e.id,
        e.legal_name,
        e.country_code,
        e.registered_admin_area_1,
        e.registered_city,
        e.profile_description,
        COALESCE(d.searchable_fields, '[]'::jsonb) AS searchable_fields
    FROM enterprise e
    JOIN enterprise_directory_profile d ON d.enterprise_id = e.id
    WHERE e.record_status = 'active'
      AND d.visibility_scope = 'platform'
"""


def _escaped_pattern(value: str | None) -> str | None:
    if value is None:
        return None
    escaped = value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _normalized_country_code(value: str | None) -> str | None:
    if value is None:
        return None
    normalized = value.strip().upper()
    if len(normalized) != 2 or not normalized.isalpha():
        raise HTTPException(status_code=422, detail="country_code must be a two-letter ISO code")
    return normalized


async def _fetch_page(
    session: AsyncSession,
    statement: str,
    params: dict[str, Any],
) -> dict[str, Any]:
    result = await session.execute(text(statement), params)
    rows = result.mappings().all()
    total = rows[0]["total_count"] if rows else 0
    items = [dict(row) for row in rows]
    for item in items:
        item.pop("total_count", None)
    return {"items": items, "total": total, "limit": params["limit"], "offset": params["offset"]}


@router.get("/enterprises")
async def list_directory_enterprises(
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    q: Annotated[str | None, Query(min_length=2, max_length=160)] = None,
    country_code: Annotated[str | None, Query(min_length=2, max_length=2)] = None,
    business_type: BusinessType | None = None,
    sort: SortOrder = "name",
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
) -> dict[str, Any]:
    pattern = _escaped_pattern(q.strip() if q is not None else None)
    if q is not None and pattern == "%%":
        raise HTTPException(status_code=422, detail="Search query must contain visible characters")

    statement = f"""
        WITH listed AS ({LISTED_ENTERPRISES})
        SELECT
            e.id::text AS enterprise_id,
            e.legal_name,
            e.country_code,
            CASE WHEN e.searchable_fields ? 'location'
                 THEN e.registered_city END AS registered_city,
            CASE WHEN e.searchable_fields ? 'location'
                 THEN e.registered_admin_area_1 END AS registered_admin_area_1,
            CASE WHEN e.searchable_fields ? 'business_types' THEN COALESCE((
                SELECT jsonb_agg(bt.business_type ORDER BY bt.business_type)
                FROM enterprise_business_type bt
                WHERE bt.enterprise_id = e.id
            ), '[]'::jsonb) ELSE '[]'::jsonb END AS business_types,
            (
                SELECT count(*)
                FROM enterprise_factory_relation r
                JOIN factory_profile fp ON fp.id = r.factory_profile_id
                WHERE r.enterprise_id = e.id
                  AND r.relation_status = 'active'
                  AND fp.profile_status <> 'archived'
            ) AS factory_count,
            CASE WHEN e.searchable_fields ? 'products'
                 THEN (SELECT count(*) FROM product p WHERE p.enterprise_id = e.id)
                 ELSE NULL END AS product_count,
            count(*) OVER() AS total_count
        FROM listed e
        WHERE (CAST(:country_code AS text) IS NULL OR e.country_code = :country_code)
          AND (
            CAST(:business_type AS text) IS NULL
            OR (
                e.searchable_fields ? 'business_types'
                AND EXISTS (
                    SELECT 1 FROM enterprise_business_type bt
                    WHERE bt.enterprise_id = e.id
                      AND bt.business_type = :business_type
                )
            )
          )
          AND (
            CAST(:pattern AS text) IS NULL
            OR e.legal_name ILIKE :pattern ESCAPE '\\'
            OR (
                e.searchable_fields ? 'location'
                AND (
                    COALESCE(e.registered_city, '') ILIKE :pattern ESCAPE '\\'
                    OR COALESCE(e.registered_admin_area_1, '') ILIKE :pattern ESCAPE '\\'
                )
            )
            OR (
                e.searchable_fields ? 'business_types'
                AND EXISTS (
                    SELECT 1 FROM enterprise_business_type bt
                    WHERE bt.enterprise_id = e.id
                      AND bt.business_type ILIKE :pattern ESCAPE '\\'
                )
            )
            OR (
                e.searchable_fields ? 'products'
                AND EXISTS (
                    SELECT 1 FROM product p
                    WHERE p.enterprise_id = e.id
                      AND p.product_name ILIKE :pattern ESCAPE '\\'
                )
            )
          )
        ORDER BY {ENTERPRISE_ORDER[sort]}
        LIMIT :limit OFFSET :offset
    """
    params = {
        "pattern": pattern,
        "country_code": _normalized_country_code(country_code),
        "business_type": business_type,
        "limit": limit,
        "offset": offset,
    }
    return await _fetch_page(session, statement, params)


@router.get("/enterprises/{enterprise_id}")
async def get_directory_enterprise(
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    result = await session.execute(
        text(
            f"""
            WITH listed AS ({LISTED_ENTERPRISES})
            SELECT
                e.id::text AS enterprise_id,
                e.legal_name,
                e.country_code,
                CASE WHEN e.searchable_fields ? 'location'
                     THEN e.registered_city END AS registered_city,
                CASE WHEN e.searchable_fields ? 'location'
                     THEN e.registered_admin_area_1 END AS registered_admin_area_1,
                e.profile_description,
                CASE WHEN e.searchable_fields ? 'business_types' THEN COALESCE((
                    SELECT jsonb_agg(bt.business_type ORDER BY bt.business_type)
                    FROM enterprise_business_type bt
                    WHERE bt.enterprise_id = e.id
                ), '[]'::jsonb) ELSE '[]'::jsonb END AS business_types,
                COALESCE((
                    SELECT jsonb_agg(
                        jsonb_build_object(
                            'factory_id', fp.id::text,
                            'profile_name', fp.profile_name,
                            'relation_type', r.relation_type,
                            'city', (
                                SELECT f.city
                                FROM factory_profile_facility l
                                JOIN facility f ON f.id = l.facility_id
                                WHERE l.factory_profile_id = fp.id
                                  AND l.relation_status = 'active'
                                  AND f.record_status = 'active'
                                ORDER BY f.city
                                LIMIT 1
                            )
                        ) ORDER BY fp.profile_name
                    )
                    FROM enterprise_factory_relation r
                    JOIN factory_profile fp ON fp.id = r.factory_profile_id
                    WHERE r.enterprise_id = e.id
                      AND r.relation_status = 'active'
                      AND fp.profile_status <> 'archived'
                    LIMIT 50
                ), '[]'::jsonb) AS factories,
                CASE WHEN e.searchable_fields ? 'products' THEN COALESCE((
                    SELECT jsonb_agg(
                        jsonb_build_object(
                            'product_id', p.id::text,
                            'product_name', p.product_name
                        ) ORDER BY p.product_name
                    )
                    FROM (
                        SELECT id, product_name
                        FROM product
                        WHERE enterprise_id = e.id
                        ORDER BY product_name
                        LIMIT 50
                    ) p
                ), '[]'::jsonb) ELSE '[]'::jsonb END AS products
            FROM listed e
            WHERE e.id = :enterprise_id
            """
        ),
        {"enterprise_id": enterprise_id},
    )
    row = result.mappings().one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Enterprise not found in directory")
    return dict(row)


@router.get("/factories")
async def list_directory_factories(
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    q: Annotated[str | None, Query(min_length=2, max_length=160)] = None,
    enterprise_id: UUID | None = None,
    country_code: Annotated[str | None, Query(min_length=2, max_length=2)] = None,
    city: Annotated[str | None, Query(min_length=1, max_length=160)] = None,
    production_relation_type: ProductionRelationType | None = None,
    capability: FactoryCapability | None = None,
    sort: SortOrder = "name",
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
) -> dict[str, Any]:
    pattern = _escaped_pattern(q.strip() if q is not None else None)
    statement = f"""
        WITH listed AS ({LISTED_ENTERPRISES})
        SELECT
            fp.id::text AS factory_id,
            fp.profile_name,
            e.id::text AS enterprise_id,
            e.legal_name AS enterprise_name,
            r.relation_type,
            (
                SELECT f.city
                FROM factory_profile_facility l
                JOIN facility f ON f.id = l.facility_id
                WHERE l.factory_profile_id = fp.id
                  AND l.relation_status = 'active'
                  AND f.record_status = 'active'
                ORDER BY f.city
                LIMIT 1
            ) AS city,
            CASE WHEN e.searchable_fields ? 'products' THEN COALESCE((
                SELECT jsonb_agg(DISTINCT pfr.production_relation_type)
                FROM product_factory_relation pfr
                JOIN product p
                  ON p.id = pfr.product_id
                 AND p.enterprise_id = e.id
                WHERE pfr.factory_profile_id = fp.id
                  AND pfr.relation_status = 'active'
                  AND pfr.enterprise_id = e.id
            ), '[]'::jsonb) ELSE '[]'::jsonb END AS production_relation_types,
            COALESCE((
                SELECT jsonb_agg(DISTINCT d.capability_code ORDER BY d.capability_code)
                FROM factory_capability_declaration d
                JOIN enterprise_factory_relation dr
                  ON dr.id = d.enterprise_factory_relation_id
                 AND dr.relation_status = 'active'
                WHERE d.factory_profile_id = fp.id
                  AND d.declaring_enterprise_id = e.id
                  AND d.declaration_status = 'active'
            ), '[]'::jsonb) AS declared_capabilities,
            (
                SELECT count(DISTINCT equipment_category)
                FROM factory_equipment_profile equipment
                WHERE equipment.factory_profile_id = fp.id
                  AND equipment.record_status = 'active'
            ) AS equipment_category_count,
            count(*) OVER() AS total_count
        FROM listed e
        JOIN enterprise_factory_relation r ON r.enterprise_id = e.id
        JOIN factory_profile fp ON fp.id = r.factory_profile_id
        WHERE r.relation_status = 'active'
          AND fp.profile_status <> 'archived'
          AND (CAST(:enterprise_id AS uuid) IS NULL OR e.id = :enterprise_id)
          AND (
            CAST(:country_code AS text) IS NULL
            OR EXISTS (
                SELECT 1
                FROM factory_profile_facility l
                JOIN facility f ON f.id = l.facility_id
                WHERE l.factory_profile_id = fp.id
                  AND l.relation_status = 'active'
                  AND f.record_status = 'active'
                  AND f.country_code = :country_code
            )
          )
          AND (
            CAST(:city_pattern AS text) IS NULL
            OR EXISTS (
                SELECT 1
                FROM factory_profile_facility l
                JOIN facility f ON f.id = l.facility_id
                WHERE l.factory_profile_id = fp.id
                  AND l.relation_status = 'active'
                  AND f.record_status = 'active'
                  AND f.city ILIKE :city_pattern ESCAPE '\\'
            )
          )
          AND (
            CAST(:production_relation_type AS text) IS NULL
            OR (
                e.searchable_fields ? 'products'
                AND EXISTS (
                    SELECT 1
                    FROM product_factory_relation pfr
                    JOIN product p
                      ON p.id = pfr.product_id
                     AND p.enterprise_id = e.id
                    WHERE pfr.factory_profile_id = fp.id
                      AND pfr.relation_status = 'active'
                      AND pfr.enterprise_id = e.id
                      AND pfr.production_relation_type = :production_relation_type
                )
            )
          )
          AND (
            CAST(:capability AS text) IS NULL
            OR EXISTS (
                SELECT 1
                FROM factory_capability_declaration d
                JOIN enterprise_factory_relation dr
                  ON dr.id = d.enterprise_factory_relation_id
                 AND dr.relation_status = 'active'
                WHERE d.factory_profile_id = fp.id
                  AND d.declaring_enterprise_id = e.id
                  AND d.declaration_status = 'active'
                  AND d.capability_code = :capability
            )
          )
          AND (
            CAST(:pattern AS text) IS NULL
            OR fp.profile_name ILIKE :pattern ESCAPE '\\'
            OR EXISTS (
                SELECT 1
                FROM factory_profile_facility l
                JOIN facility f ON f.id = l.facility_id
                WHERE l.factory_profile_id = fp.id
                  AND l.relation_status = 'active'
                  AND f.record_status = 'active'
                  AND (
                    COALESCE(f.city, '') ILIKE :pattern ESCAPE '\\'
                    OR COALESCE(f.admin_area_1, '') ILIKE :pattern ESCAPE '\\'
                  )
            )
          )
        ORDER BY {FACTORY_ORDER[sort]}
        LIMIT :limit OFFSET :offset
    """
    params = {
        "pattern": pattern,
        "city_pattern": _escaped_pattern(city.strip() if city is not None else None),
        "enterprise_id": enterprise_id,
        "country_code": _normalized_country_code(country_code),
        "production_relation_type": production_relation_type,
        "capability": capability,
        "limit": limit,
        "offset": offset,
    }
    return await _fetch_page(session, statement, params)


@router.get("/factories/{factory_id}")
async def get_directory_factory(
    factory_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    factory_result = await session.execute(
        text(
            f"""
            WITH listed AS ({LISTED_ENTERPRISES})
            SELECT
                fp.id::text AS factory_id,
                fp.profile_name,
                fp.profile_description,
                COALESCE((
                    SELECT jsonb_agg(
                        jsonb_build_object(
                            'facility_name', f.facility_name,
                            'facility_kind', f.facility_kind,
                            'country_code', f.country_code,
                            'admin_area_1', f.admin_area_1,
                            'city', f.city,
                            'production_status', f.production_status
                        ) ORDER BY f.city, f.facility_name
                    )
                    FROM factory_profile_facility l
                    JOIN facility f ON f.id = l.facility_id
                    WHERE l.factory_profile_id = fp.id
                      AND l.relation_status = 'active'
                      AND f.record_status = 'active'
                ), '[]'::jsonb) AS facilities,
                COALESCE((
                    SELECT jsonb_agg(
                        jsonb_build_object(
                            'category', equipment_category,
                            'quantity', quantity
                        ) ORDER BY equipment_category
                    )
                    FROM (
                        SELECT equipment_category, sum(quantity) AS quantity
                        FROM factory_equipment_profile
                        WHERE factory_profile_id = fp.id
                          AND record_status = 'active'
                        GROUP BY equipment_category
                    ) equipment
                ), '[]'::jsonb) AS equipment_categories
            FROM factory_profile fp
            WHERE fp.id = :factory_id
              AND fp.profile_status <> 'archived'
              AND EXISTS (
                  SELECT 1
                  FROM listed e
                  JOIN enterprise_factory_relation r ON r.enterprise_id = e.id
                  WHERE r.factory_profile_id = fp.id
                    AND r.relation_status = 'active'
              )
            """
        ),
        {"factory_id": factory_id},
    )
    factory = factory_result.mappings().one_or_none()
    if factory is None:
        raise HTTPException(status_code=404, detail="Factory not found in directory")

    # A factory can be shared by several enterprises. Return one entry per
    # visible enterprise instead of mixing their product relationships, so
    # the response is stable and never leaks another enterprise's relations.
    enterprise_result = await session.execute(
        text(
            f"""
            WITH listed AS ({LISTED_ENTERPRISES})
            SELECT
                e.id::text AS enterprise_id,
                e.legal_name,
                r.relation_type,
                CASE WHEN e.searchable_fields ? 'products' THEN COALESCE((
                    SELECT jsonb_agg(DISTINCT pfr.production_relation_type)
                    FROM product_factory_relation pfr
                    JOIN product p
                      ON p.id = pfr.product_id
                     AND p.enterprise_id = e.id
                    WHERE pfr.factory_profile_id = :factory_id
                      AND pfr.relation_status = 'active'
                      AND pfr.enterprise_id = e.id
                ), '[]'::jsonb) ELSE '[]'::jsonb END AS production_relation_types,
                COALESCE((
                    SELECT jsonb_agg(
                        DISTINCT d.capability_code ORDER BY d.capability_code
                    )
                    FROM factory_capability_declaration d
                    JOIN enterprise_factory_relation dr
                      ON dr.id = d.enterprise_factory_relation_id
                     AND dr.relation_status = 'active'
                    WHERE d.factory_profile_id = :factory_id
                      AND d.declaring_enterprise_id = e.id
                      AND d.declaration_status = 'active'
                ), '[]'::jsonb) AS declared_capabilities
            FROM listed e
            JOIN enterprise_factory_relation r ON r.enterprise_id = e.id
            WHERE r.factory_profile_id = :factory_id
              AND r.relation_status = 'active'
            ORDER BY lower(e.legal_name), e.id
            """
        ),
        {"factory_id": factory_id},
    )
    payload = dict(factory)
    payload["enterprises"] = [
        dict(row) for row in enterprise_result.mappings().all()
    ]
    return payload


@router.get("/products")
async def list_directory_products(
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    q: Annotated[str | None, Query(min_length=2, max_length=160)] = None,
    enterprise_id: UUID | None = None,
    factory_id: UUID | None = None,
    sort: SortOrder = "name",
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
) -> dict[str, Any]:
    pattern = _escaped_pattern(q.strip() if q is not None else None)
    statement = f"""
        WITH listed AS ({LISTED_ENTERPRISES})
        SELECT
            p.id::text AS product_id,
            p.product_name,
            p.brand_name,
            p.description,
            (
                SELECT c.category_name
                FROM product_gnb_category pgc
                JOIN gnb_product_category c ON c.id = pgc.category_id
                WHERE pgc.product_id = p.id
                  AND pgc.is_primary = TRUE
                LIMIT 1
            ) AS primary_platform_category,
            COALESCE((
                SELECT jsonb_agg(
                    jsonb_build_object(
                        'factory_id', fp.id::text,
                        'factory_name', fp.profile_name,
                        'production_relation_type', pfr.production_relation_type
                    ) ORDER BY fp.profile_name
                )
                FROM product_factory_relation pfr
                JOIN factory_profile fp ON fp.id = pfr.factory_profile_id
                WHERE pfr.product_id = p.id
                  AND pfr.relation_status = 'active'
                  AND fp.profile_status <> 'archived'
            ), '[]'::jsonb) AS factories,
            (SELECT count(*) FROM product_model pm WHERE pm.product_id = p.id) AS model_count,
            count(*) OVER() AS total_count
        FROM listed e
        JOIN product p ON p.enterprise_id = e.id
        WHERE e.searchable_fields ? 'products'
          AND (CAST(:enterprise_id AS uuid) IS NULL OR p.enterprise_id = :enterprise_id)
          AND (
            CAST(:factory_id AS uuid) IS NULL
            OR EXISTS (
                SELECT 1 FROM product_factory_relation pfr
                WHERE pfr.product_id = p.id
                  AND pfr.factory_profile_id = :factory_id
                  AND pfr.relation_status = 'active'
            )
          )
          AND (
            CAST(:pattern AS text) IS NULL
            OR p.product_name ILIKE :pattern ESCAPE '\\'
            OR COALESCE(p.brand_name, '') ILIKE :pattern ESCAPE '\\'
            OR COALESCE(p.description, '') ILIKE :pattern ESCAPE '\\'
          )
        ORDER BY {PRODUCT_ORDER[sort]}
        LIMIT :limit OFFSET :offset
    """
    params = {
        "pattern": pattern,
        "enterprise_id": enterprise_id,
        "factory_id": factory_id,
        "limit": limit,
        "offset": offset,
    }
    return await _fetch_page(session, statement, params)


@router.get("/products/{product_id}")
async def get_directory_product(
    product_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    result = await session.execute(
        text(
            f"""
            WITH listed AS ({LISTED_ENTERPRISES})
            SELECT
                p.id::text AS product_id,
                p.product_name,
                p.brand_name,
                p.description,
                jsonb_build_object(
                    'enterprise_id', e.id::text,
                    'legal_name', e.legal_name
                ) AS enterprise,
                (
                    SELECT c.category_name
                    FROM product_gnb_category pgc
                    JOIN gnb_product_category c ON c.id = pgc.category_id
                    WHERE pgc.product_id = p.id
                      AND pgc.is_primary = TRUE
                    LIMIT 1
                ) AS primary_platform_category,
                COALESCE((
                    SELECT jsonb_agg(
                        jsonb_build_object(
                            'factory_id', fp.id::text,
                            'factory_name', fp.profile_name,
                            'production_relation_type', pfr.production_relation_type
                        ) ORDER BY fp.profile_name
                    )
                    FROM product_factory_relation pfr
                    JOIN factory_profile fp ON fp.id = pfr.factory_profile_id
                    WHERE pfr.product_id = p.id
                      AND pfr.relation_status = 'active'
                      AND fp.profile_status <> 'archived'
                ), '[]'::jsonb) AS factories,
                COALESCE((
                    SELECT jsonb_agg(
                        jsonb_build_object(
                            'model_code', pm.model_code,
                            'model_name', pm.model_name
                        ) ORDER BY pm.sort_order, pm.model_name
                    )
                    FROM product_model pm
                    WHERE pm.product_id = p.id
                ), '[]'::jsonb) AS models,
                COALESCE((
                    SELECT jsonb_agg(
                        jsonb_build_object(
                            'model_id', moq.model_id::text,
                            'variant_id', moq.variant_id::text,
                            'minimum_quantity', moq.minimum_quantity,
                            'unit_code', moq.unit_code
                        ) ORDER BY moq.minimum_quantity, moq.id
                    )
                    FROM product_moq moq
                    WHERE moq.product_id = p.id
                ), '[]'::jsonb) AS moqs
            FROM listed e
            JOIN product p ON p.enterprise_id = e.id
            WHERE p.id = :product_id
              AND e.searchable_fields ? 'products'
            """
        ),
        {"product_id": product_id},
    )
    row = result.mappings().one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Product not found in directory")
    return dict(row)
