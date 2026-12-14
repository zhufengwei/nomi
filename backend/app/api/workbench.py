import json
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_account
from app.core.enterprise_access import (
    find_active_enterprise_membership_role,
    get_enterprise_review_status,
)
from app.db.session import get_db_session

router = APIRouter(prefix="/workbench", tags=["factory-workbench"])

DirectoryVisibility = Literal["private", "platform"]
SearchEntityType = Literal["all", "enterprise", "factory", "product"]
SearchableField = Literal["name", "business_types", "location", "products"]


class DirectoryProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    visibility_scope: DirectoryVisibility
    searchable_fields: list[SearchableField] = Field(default_factory=lambda: ["name"])

    @field_validator("searchable_fields")
    @classmethod
    def require_name_for_platform_listing(
        cls, value: list[SearchableField], info: Any
    ) -> list[SearchableField]:
        if info.data.get("visibility_scope") == "platform" and "name" not in value:
            raise ValueError("Platform directory listings must include the enterprise name")
        return list(dict.fromkeys(value))


class PartnerBookmarkCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    target_enterprise_id: UUID
    note: str | None = Field(default=None, max_length=500)


class PartnerRelationshipEnd(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    reason: str | None = Field(default=None, max_length=500)


async def _membership_role(
    session: AsyncSession,
    account_id: str,
    enterprise_id: UUID,
) -> str:
    role = await find_active_enterprise_membership_role(session, account_id, enterprise_id)
    if role is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Active enterprise membership required",
        )
    return role


async def _require_write_membership(
    session: AsyncSession,
    account_id: str,
    enterprise_id: UUID,
) -> str:
    role = await _membership_role(session, account_id, enterprise_id)
    if role not in {"owner", "admin", "editor"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Enterprise editor membership required",
        )
    return role



@router.get("/summary")
async def get_workbench_summary(
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _membership_role(session, account["id"], enterprise_id)
    result = await session.execute(
        text(
            """
            SELECT
                (SELECT count(*) FROM product p
                 WHERE p.enterprise_id = :enterprise_id) AS product_count,
                (SELECT count(*) FROM enterprise_factory_relation efr
                 JOIN factory_profile fp ON fp.id = efr.factory_profile_id
                 WHERE efr.enterprise_id = :enterprise_id
                   AND efr.relation_status = 'active'
                   AND fp.profile_status <> 'archived') AS factory_count,
                (SELECT count(*) FROM enterprise_partner_bookmark b
                 WHERE b.owner_enterprise_id = :enterprise_id) AS partner_count,
                (SELECT count(*) FROM platform_conversation c
                 WHERE c.recipient_enterprise_id = :enterprise_id
                   AND c.status = 'open') AS incoming_request_count,
                (SELECT count(*) FROM platform_conversation c
                 WHERE c.initiator_enterprise_id = :enterprise_id
                   AND c.status = 'open') AS sent_request_count,
                (SELECT count(DISTINCT c.id)
                 FROM platform_conversation c
                 JOIN platform_message m ON m.conversation_id = c.id
                 LEFT JOIN platform_conversation_read_state rs
                   ON rs.conversation_id = c.id
                  AND rs.account_id = CAST(:account_id AS uuid)
                 WHERE (c.initiator_enterprise_id = :enterprise_id
                        OR c.recipient_enterprise_id = :enterprise_id)
                   AND (m.sender_kind = 'system'
                        OR m.sender_enterprise_id <> :enterprise_id)
                   AND m.created_at > COALESCE(rs.last_read_at, '-infinity'::timestamptz)
                ) AS unread_conversation_count
            """
        ),
        {"enterprise_id": enterprise_id, "account_id": account["id"]},
    )
    row = result.mappings().one()
    return {
        "product_count": int(row["product_count"]),
        "factory_count": int(row["factory_count"]),
        "partner_count": int(row["partner_count"]),
        "incoming_request_count": int(row["incoming_request_count"]),
        "sent_request_count": int(row["sent_request_count"]),
        "unread_conversation_count": int(row["unread_conversation_count"]),
    }


@router.get("/organizations")
async def list_active_organizations(
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    result = await session.execute(
        text(
            """
            SELECT
                e.id::text AS enterprise_id,
                e.legal_name,
                em.membership_role,
                er.review_status,
                COALESCE((
                    SELECT string_agg(bt.business_type, ', ' ORDER BY bt.business_type)
                    FROM enterprise_business_type bt
                    WHERE bt.enterprise_id = e.id
                ), '') AS business_types,
                (
                    SELECT count(*)
                    FROM enterprise_factory_relation efr
                    WHERE efr.enterprise_id = e.id
                      AND efr.relation_status = 'active'
                ) AS factory_count
            FROM enterprise_membership em
            JOIN enterprise e ON e.id = em.enterprise_id
            LEFT JOIN enterprise_registration er ON er.enterprise_id = e.id
            WHERE em.user_account_id = CAST(:account_id AS uuid)
              AND em.membership_status = 'active'
              AND e.record_status = 'active'
            ORDER BY e.legal_name
            """
        ),
        {"account_id": account["id"]},
    )
    return {"items": [dict(row) for row in result.mappings().all()]}


@router.get("/directory-profile")
async def get_directory_profile(
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _membership_role(session, account["id"], enterprise_id)
    result = await session.execute(
        text(
            """
            SELECT visibility_scope, searchable_fields, updated_at
            FROM enterprise_directory_profile
            WHERE enterprise_id = :enterprise_id
            """
        ),
        {"enterprise_id": enterprise_id},
    )
    row = result.mappings().one_or_none()
    if row is None:
        return {
            "enterprise_id": str(enterprise_id),
            "visibility_scope": "private",
            "searchable_fields": ["name"],
            "updated_at": None,
        }
    return {
        "enterprise_id": str(enterprise_id),
        "visibility_scope": row["visibility_scope"],
        "searchable_fields": row["searchable_fields"],
        "updated_at": row["updated_at"],
    }


@router.put("/directory-profile")
async def update_directory_profile(
    payload: DirectoryProfileUpdate,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_write_membership(session, account["id"], payload.enterprise_id)
    review_status = await get_enterprise_review_status(session, payload.enterprise_id)
    if payload.visibility_scope == "platform" and review_status in (
        "pending_review",
        "rejected",
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Enterprise registration has not passed platform review; "
                "platform directory listing is limited to reviewed enterprises"
            ),
        )
    await session.commit()
    async with session.begin():
        result = await session.execute(
            text(
                """
                INSERT INTO enterprise_directory_profile
                (enterprise_id, visibility_scope, searchable_fields, updated_by_account_id)
            VALUES
                (:enterprise_id, :visibility_scope, CAST(:searchable_fields AS jsonb),
                 CAST(:account_id AS uuid))
            ON CONFLICT (enterprise_id) DO UPDATE
            SET visibility_scope = EXCLUDED.visibility_scope,
                searchable_fields = EXCLUDED.searchable_fields,
                updated_by_account_id = EXCLUDED.updated_by_account_id,
                updated_at = now()
            RETURNING visibility_scope, searchable_fields, updated_at
                """
            ),
            {
                "enterprise_id": payload.enterprise_id,
                "visibility_scope": payload.visibility_scope,
                "searchable_fields": json.dumps(payload.searchable_fields),
                "account_id": account["id"],
            },
        )
        row = result.mappings().one()
    return {
        "enterprise_id": str(payload.enterprise_id),
        "visibility_scope": row["visibility_scope"],
        "searchable_fields": row["searchable_fields"],
        "updated_at": row["updated_at"],
    }


@router.get("/search")
async def search_enterprises(
    enterprise_id: UUID,
    q: Annotated[str, Query(min_length=2, max_length=160)],
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    entity_type: SearchEntityType = "all",
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
) -> dict[str, Any]:
    await _membership_role(session, account["id"], enterprise_id)
    normalized_query = q.strip()
    if len(normalized_query) < 2:
        raise HTTPException(status_code=422, detail="Search query must contain at least two non-space characters")
    pattern = f"%{normalized_query}%"
    result = await session.execute(
        text(
            """
            WITH visible_enterprises AS (
                SELECT
                    e.id,
                    e.legal_name,
                    e.registered_city,
                    e.registered_admin_area_1,
                    (e.id = :enterprise_id) AS is_own,
                    COALESCE(d.searchable_fields, '[]'::jsonb) AS searchable_fields
                FROM enterprise e
                LEFT JOIN enterprise_directory_profile d ON d.enterprise_id = e.id
                WHERE e.record_status = 'active'
                  AND (
                    e.id = :enterprise_id
                    OR (
                      d.visibility_scope = 'platform'
                      AND d.searchable_fields
                          ?| ARRAY['name', 'location', 'business_types', 'products']::text[]
                    )
                  )
            ),
            enterprise_matches AS (
                SELECT
                    'enterprise'::text AS entity_type,
                    e.id::text AS entity_id,
                    CASE WHEN e.is_own OR e.searchable_fields ? 'name'
                         THEN e.legal_name ELSE NULL END AS name,
                    e.id::text AS enterprise_id,
                    CASE WHEN e.is_own OR e.searchable_fields ? 'name'
                         THEN e.legal_name ELSE NULL END AS enterprise_name,
                    CASE WHEN e.is_own OR e.searchable_fields ? 'location'
                         THEN COALESCE(e.registered_city, e.registered_admin_area_1)
                         ELSE NULL END AS location,
                    CASE WHEN e.is_own OR e.searchable_fields ? 'business_types' THEN COALESCE((
                        SELECT string_agg(bt.business_type, ', ' ORDER BY bt.business_type)
                        FROM enterprise_business_type bt
                        WHERE bt.enterprise_id = e.id
                    ), '') ELSE '' END AS summary
                FROM visible_enterprises e
                WHERE (:entity_type = 'all' OR :entity_type = 'enterprise')
                  AND (
                    (
                      e.is_own AND (
                        e.legal_name ILIKE :pattern
                        OR COALESCE(e.registered_city, '') ILIKE :pattern
                        OR COALESCE(e.registered_admin_area_1, '') ILIKE :pattern
                        OR EXISTS (
                          SELECT 1 FROM enterprise_business_type bt
                          WHERE bt.enterprise_id = e.id AND bt.business_type ILIKE :pattern
                        )
                      )
                    )
                    OR
                    (
                      NOT e.is_own AND (
                        (e.searchable_fields ? 'name' AND e.legal_name ILIKE :pattern)
                        OR (
                          e.searchable_fields ? 'location'
                          AND (
                            COALESCE(e.registered_city, '') ILIKE :pattern
                            OR COALESCE(e.registered_admin_area_1, '') ILIKE :pattern
                          )
                        )
                        OR (
                          e.searchable_fields ? 'business_types'
                          AND EXISTS (
                            SELECT 1 FROM enterprise_business_type bt
                            WHERE bt.enterprise_id = e.id AND bt.business_type ILIKE :pattern
                          )
                        )
                      )
                    )
                  )
            ),
            factory_matches AS (
                SELECT DISTINCT
                    'factory'::text AS entity_type,
                    fp.id::text AS entity_id,
                    CASE WHEN e.is_own OR e.searchable_fields ? 'name'
                         THEN fp.profile_name ELSE NULL END AS name,
                    e.id::text AS enterprise_id,
                    CASE WHEN e.is_own OR e.searchable_fields ? 'name'
                         THEN e.legal_name ELSE NULL END AS enterprise_name,
                    CASE WHEN e.is_own OR e.searchable_fields ? 'location'
                         THEN COALESCE(loc.city, e.registered_city)
                         ELSE NULL END AS location,
                    'factory'::text AS summary
                FROM visible_enterprises e
                JOIN enterprise_factory_relation efr
                  ON efr.enterprise_id = e.id AND efr.relation_status = 'active'
                JOIN factory_profile fp
                  ON fp.id = efr.factory_profile_id AND fp.profile_status = 'active'
                LEFT JOIN LATERAL (
                    SELECT string_agg(DISTINCT f.city, ', ') AS city
                    FROM factory_profile_facility fpf
                    JOIN facility f ON f.id = fpf.facility_id
                    WHERE fpf.factory_profile_id = fp.id
                      AND fpf.relation_status = 'active'
                      AND f.record_status = 'active'
                ) loc ON TRUE
                WHERE (:entity_type = 'all' OR :entity_type = 'factory')
                  AND (
                    (
                      e.is_own AND (
                        fp.profile_name ILIKE :pattern
                        OR COALESCE(loc.city, '') ILIKE :pattern
                        OR COALESCE(e.registered_city, '') ILIKE :pattern
                      )
                    )
                    OR
                    (
                      NOT e.is_own AND (
                        (e.searchable_fields ? 'name' AND fp.profile_name ILIKE :pattern)
                        OR (
                          e.searchable_fields ? 'location'
                          AND (
                            COALESCE(loc.city, '') ILIKE :pattern
                            OR COALESCE(e.registered_city, '') ILIKE :pattern
                          )
                        )
                      )
                    )
                  )
            ),
            product_matches AS (
                SELECT
                    'product'::text AS entity_type,
                    p.id::text AS entity_id,
                    CASE WHEN e.is_own OR e.searchable_fields ? 'products'
                         THEN p.product_name ELSE NULL END AS name,
                    e.id::text AS enterprise_id,
                    CASE WHEN e.is_own OR e.searchable_fields ? 'name'
                         THEN e.legal_name ELSE NULL END AS enterprise_name,
                    CASE WHEN e.is_own OR e.searchable_fields ? 'location'
                         THEN e.registered_city ELSE NULL END AS location,
                    'product'::text AS summary
                FROM visible_enterprises e
                JOIN product p ON p.enterprise_id = e.id
                WHERE (:entity_type = 'all' OR :entity_type = 'product')
                  AND (
                    (
                      e.is_own AND p.product_name ILIKE :pattern
                    )
                    OR
                    (
                      NOT e.is_own
                      AND e.searchable_fields ? 'products'
                      AND p.product_name ILIKE :pattern
                    )
                  )
            ),
            matches AS (
                SELECT * FROM enterprise_matches
                UNION ALL
                SELECT * FROM factory_matches
                UNION ALL
                SELECT * FROM product_matches
            )
            SELECT
                entity_type, entity_id, name, enterprise_id, enterprise_name,
                location, summary, count(*) OVER() AS total_count
            FROM matches
            ORDER BY entity_type, name
            LIMIT :limit OFFSET :offset
            """
        ),
        {
            "enterprise_id": enterprise_id,
            "entity_type": entity_type,
            "pattern": pattern,
            "limit": limit,
            "offset": offset,
        },
    )
    rows = result.mappings().all()
    return {
        "items": [
            {
                "entity_type": row["entity_type"],
                "entity_id": row["entity_id"],
                "name": row["name"],
                "enterprise_id": row["enterprise_id"],
                "enterprise_name": row["enterprise_name"],
                "location": row["location"],
                "summary": row["summary"],
            }
            for row in rows
        ],
        "total": int(rows[0]["total_count"]) if rows else 0,
        "limit": limit,
        "offset": offset,
    }


@router.get("/partners")
async def list_partner_bookmarks(
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    q: Annotated[str | None, Query(max_length=160)] = None,
    include_ended: bool = False,
) -> dict[str, Any]:
    await _membership_role(session, account["id"], enterprise_id)
    like = f"%{q.strip()}%" if q and q.strip() else None
    result = await session.execute(
        text(
            """
            SELECT
                b.target_enterprise_id::text AS enterprise_id,
                CASE
                    WHEN d.visibility_scope = 'platform' AND d.searchable_fields ? 'name'
                    THEN e.legal_name
                    ELSE NULL
                END AS legal_name,
                CASE
                    WHEN d.visibility_scope = 'platform' AND d.searchable_fields ? 'location'
                    THEN e.country_code
                    ELSE NULL
                END AS country_code,
                CASE
                    WHEN d.visibility_scope = 'platform' AND d.searchable_fields ? 'location'
                    THEN e.registered_city
                    ELSE NULL
                END AS registered_city,
                b.note,
                b.created_at
            FROM enterprise_partner_bookmark b
            JOIN enterprise e ON e.id = b.target_enterprise_id
            LEFT JOIN enterprise_directory_profile d ON d.enterprise_id = e.id
            WHERE b.owner_enterprise_id = :enterprise_id
              AND (
                CAST(:like AS text) IS NULL
                OR (
                    d.visibility_scope = 'platform'
                    AND d.searchable_fields ? 'name'
                    AND e.legal_name ILIKE CAST(:like AS text)
                )
                OR COALESCE(b.note, '') ILIKE CAST(:like AS text)
              )
            ORDER BY b.created_at DESC
            """
        ),
        {"enterprise_id": enterprise_id, "like": like},
    )
    relationships = await session.execute(
        text(
            """
            SELECT
                r.id::text AS relationship_id,
                other.id::text AS enterprise_id,
                other.legal_name,
                other.country_code,
                other.registered_city,
                r.relationship_type,
                r.relationship_status,
                r.accepted_at,
                r.ended_at,
                r.end_reason,
                CASE WHEN r.initiator_enterprise_id = :enterprise_id
                     THEN 'initiated' ELSE 'received' END AS direction
            FROM enterprise_cooperation_relationship r
            JOIN enterprise other
              ON other.id = CASE
                  WHEN r.initiator_enterprise_id = :enterprise_id
                  THEN r.recipient_enterprise_id
                  ELSE r.initiator_enterprise_id
              END
            WHERE (r.initiator_enterprise_id = :enterprise_id
                   OR r.recipient_enterprise_id = :enterprise_id)
              AND (CAST(:include_ended AS boolean) OR r.relationship_status = 'active')
              AND (
                CAST(:like AS text) IS NULL
                OR other.legal_name ILIKE CAST(:like AS text)
              )
            ORDER BY (r.relationship_status = 'active') DESC, r.accepted_at DESC
            """
        ),
        {
            "enterprise_id": enterprise_id,
            "include_ended": include_ended,
            "like": like,
        },
    )
    return {
        "items": [dict(row) for row in result.mappings().all()],
        "relationships": [dict(row) for row in relationships.mappings().all()],
    }


@router.post("/partners/relationships/{relationship_id}/end")
async def end_partner_relationship(
    relationship_id: UUID,
    payload: PartnerRelationshipEnd,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_write_membership(session, account["id"], payload.enterprise_id)
    await session.commit()
    async with session.begin():
        result = await session.execute(
            text(
                """
                UPDATE enterprise_cooperation_relationship
                SET relationship_status = 'ended',
                    ended_by_account_id = CAST(:account_id AS uuid),
                    ended_at = now(),
                    end_reason = :reason,
                    updated_at = now()
                WHERE id = :relationship_id
                  AND relationship_status = 'active'
                  AND (initiator_enterprise_id = :enterprise_id
                       OR recipient_enterprise_id = :enterprise_id)
                RETURNING id::text AS relationship_id, relationship_status, ended_at
                """
            ),
            {
                "relationship_id": relationship_id,
                "enterprise_id": payload.enterprise_id,
                "account_id": account["id"],
                "reason": payload.reason.strip() if payload.reason else None,
            },
        )
        ended = result.mappings().one_or_none()
    if ended is None:
        raise HTTPException(status_code=404, detail="Active cooperation relationship not found")
    return dict(ended)


@router.get("/partners/{target_enterprise_id}")
async def get_partner_detail(
    target_enterprise_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _membership_role(session, account["id"], enterprise_id)
    target_result = await session.execute(
        text(
            """
            SELECT e.id::text AS enterprise_id, e.legal_name, e.country_code,
                   e.registered_city, e.registered_admin_area_1,
                   d.visibility_scope, COALESCE(d.searchable_fields, '[]'::jsonb) AS searchable_fields
            FROM enterprise e
            LEFT JOIN enterprise_directory_profile d ON d.enterprise_id = e.id
            WHERE e.id = :target_enterprise_id AND e.record_status = 'active'
            """
        ),
        {"target_enterprise_id": target_enterprise_id},
    )
    target = target_result.mappings().one_or_none()
    if target is None or target_enterprise_id == enterprise_id:
        raise HTTPException(status_code=404, detail="Partner enterprise not found")

    bookmark_result = await session.execute(
        text(
            """
            SELECT note FROM enterprise_partner_bookmark
            WHERE owner_enterprise_id = :enterprise_id
              AND target_enterprise_id = :target_enterprise_id
            """
        ),
        {"enterprise_id": enterprise_id, "target_enterprise_id": target_enterprise_id},
    )
    bookmark = bookmark_result.mappings().one_or_none()

    relationship_result = await session.execute(
        text(
            """
            SELECT id::text AS relationship_id, relationship_type, accepted_at,
                   CASE WHEN initiator_enterprise_id = :enterprise_id
                        THEN 'initiated' ELSE 'received' END AS direction
            FROM enterprise_cooperation_relationship
            WHERE relationship_status = 'active'
              AND (
                  (initiator_enterprise_id = :enterprise_id
                   AND recipient_enterprise_id = :target_enterprise_id)
                  OR
                  (recipient_enterprise_id = :enterprise_id
                   AND initiator_enterprise_id = :target_enterprise_id)
              )
            ORDER BY accepted_at DESC
            LIMIT 1
            """
        ),
        {"enterprise_id": enterprise_id, "target_enterprise_id": target_enterprise_id},
    )
    relationship = relationship_result.mappings().one_or_none()

    fields = set(target["searchable_fields"] or [])
    is_public = target["visibility_scope"] == "platform"
    if not is_public and bookmark is None and relationship is None:
        raise HTTPException(status_code=404, detail="Partner enterprise not available")

    name_visible = is_public and "name" in fields
    location_visible = is_public and "location" in fields
    business_types_visible = is_public and "business_types" in fields
    products_visible = is_public and "products" in fields

    business_types: list[str] = []
    if business_types_visible:
        business_result = await session.execute(
            text(
                """
                SELECT business_type
                FROM enterprise_business_type
                WHERE enterprise_id = :target_enterprise_id
                ORDER BY business_type
                """
            ),
            {"target_enterprise_id": target_enterprise_id},
        )
        business_types = list(business_result.scalars().all())

    products: list[dict[str, str]] = []
    if products_visible:
        product_result = await session.execute(
            text(
                """
                SELECT id::text AS product_id, product_name
                FROM product
                WHERE enterprise_id = :target_enterprise_id
                ORDER BY product_name
                LIMIT 100
                """
            ),
            {"target_enterprise_id": target_enterprise_id},
        )
        products = [dict(row) for row in product_result.mappings().all()]

    factories: list[dict[str, Any]] = []
    if name_visible or location_visible:
        factory_result = await session.execute(
            text(
                """
                SELECT fp.id::text AS factory_id,
                       CASE WHEN :name_visible THEN fp.profile_name ELSE NULL END AS factory_name,
                       CASE WHEN :location_visible THEN COALESCE(loc.city, e.registered_city) ELSE NULL END AS location
                FROM enterprise_factory_relation efr
                JOIN factory_profile fp ON fp.id = efr.factory_profile_id
                JOIN enterprise e ON e.id = efr.enterprise_id
                LEFT JOIN LATERAL (
                    SELECT string_agg(DISTINCT f.city, ', ' ORDER BY f.city) AS city
                    FROM factory_profile_facility fpf
                    JOIN facility f ON f.id = fpf.facility_id
                    WHERE fpf.factory_profile_id = fp.id
                      AND fpf.relation_status = 'active'
                      AND f.record_status = 'active'
                ) loc ON TRUE
                WHERE efr.enterprise_id = :target_enterprise_id
                  AND efr.relation_status = 'active'
                  AND fp.profile_status = 'active'
                ORDER BY fp.profile_name
                LIMIT 100
                """
            ),
            {
                "target_enterprise_id": target_enterprise_id,
                "name_visible": name_visible,
                "location_visible": location_visible,
            },
        )
        factories = [dict(row) for row in factory_result.mappings().all()]

    return {
        "enterprise_id": str(target_enterprise_id),
        "legal_name": target["legal_name"] if name_visible else None,
        "country_code": target["country_code"] if location_visible else None,
        "registered_city": target["registered_city"] if location_visible else None,
        "registered_admin_area_1": target["registered_admin_area_1"] if location_visible else None,
        "business_types": business_types,
        "products": products,
        "factories": factories,
        "is_bookmarked": bookmark is not None,
        "note": bookmark["note"] if bookmark is not None else None,
        "relationship": dict(relationship) if relationship is not None else None,
        "public_profile_available": name_visible,
    }


@router.post("/partners", status_code=status.HTTP_201_CREATED)
async def create_partner_bookmark(
    payload: PartnerBookmarkCreate,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_write_membership(session, account["id"], payload.enterprise_id)
    if payload.enterprise_id == payload.target_enterprise_id:
        raise HTTPException(status_code=422, detail="An enterprise cannot bookmark itself")

    visible = await session.execute(
        text(
            """
            SELECT 1
            FROM enterprise_directory_profile
            WHERE enterprise_id = :target_enterprise_id
              AND visibility_scope = 'platform'
            """
        ),
        {"target_enterprise_id": payload.target_enterprise_id},
    )
    if visible.scalar_one_or_none() is None:
        existing_bookmark = await session.execute(
            text(
                """
                SELECT 1
                FROM enterprise_partner_bookmark
                WHERE owner_enterprise_id = :owner_enterprise_id
                  AND target_enterprise_id = :target_enterprise_id
                """
            ),
            {
                "owner_enterprise_id": payload.enterprise_id,
                "target_enterprise_id": payload.target_enterprise_id,
            },
        )
        if existing_bookmark.scalar_one_or_none() is None:
            raise HTTPException(status_code=404, detail="Platform-visible enterprise not found")

    await session.commit()
    async with session.begin():
        result = await session.execute(
            text(
                """
                INSERT INTO enterprise_partner_bookmark
                (owner_enterprise_id, target_enterprise_id, created_by_account_id, note)
            VALUES
                (:owner_enterprise_id, :target_enterprise_id, CAST(:account_id AS uuid), :note)
            ON CONFLICT (owner_enterprise_id, target_enterprise_id) DO UPDATE
            SET note = EXCLUDED.note
            RETURNING owner_enterprise_id::text AS owner_enterprise_id,
                      target_enterprise_id::text AS target_enterprise_id,
                      note, created_at
                """
            ),
            {
                "owner_enterprise_id": payload.enterprise_id,
                "target_enterprise_id": payload.target_enterprise_id,
                "account_id": account["id"],
                "note": payload.note,
            },
        )
        response = dict(result.mappings().one())
    return response


@router.delete("/partners/{target_enterprise_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_partner_bookmark(
    target_enterprise_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> None:
    await _require_write_membership(session, account["id"], enterprise_id)
    await session.commit()
    async with session.begin():
        result = await session.execute(
            text(
                """
                DELETE FROM enterprise_partner_bookmark
            WHERE owner_enterprise_id = :enterprise_id
              AND target_enterprise_id = :target_enterprise_id
                """
            ),
            {"enterprise_id": enterprise_id, "target_enterprise_id": target_enterprise_id},
        )
        deleted = result.rowcount
    if deleted == 0:
        raise HTTPException(status_code=404, detail="Partner bookmark not found")
