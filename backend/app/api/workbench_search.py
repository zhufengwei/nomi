"""Authorized cross-module search for the NOMI workbench.

The public enterprise directory search lives in ``workbench.py`` and is
deliberately disclosure-driven.  This module is the *internal* search: every
row belongs to the selected enterprise and is filtered server-side by active
membership and the object's own visibility/archival contract.  It never
returns another tenant's products, factories, facilities, files or partners,
and it never reads message bodies.
"""

from __future__ import annotations

from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from pydantic import StringConstraints
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.workbench import _membership_role
from app.api.workbench_files import DIRECT_FILE_OWNER_SQL, SHARED_FILE_READER_SQL
from app.core.auth import get_current_account
from app.db.session import get_db_session

router = APIRouter(prefix="/workbench", tags=["workbench-search"])

SearchEntityType = Literal["all", "product", "factory", "facility", "file", "partner"]

# Upper bound for offset pagination.  Each entity query fetches at most
# MAX_SEARCH_OFFSET + limit rows (1050 by default), so an unbounded offset
# cannot amplify per-entity work or database row materialisation.
MAX_SEARCH_OFFSET = 1000

_RESULT_COLUMNS = """
    entity_type, entity_id, name, enterprise_id, enterprise_name,
    location, summary, status, created_at, parent_id, parent_name
"""


def _row_to_result(row: Any) -> dict[str, Any]:
    return {
        "entity_type": row["entity_type"],
        "entity_id": row["entity_id"],
        "name": row["name"] or "",
        "enterprise_id": row["enterprise_id"],
        "enterprise_name": row["enterprise_name"],
        "location": row["location"],
        "summary": row["summary"],
        "status": row["status"],
        "created_at": row["created_at"].isoformat() if row["created_at"] else None,
        "parent_id": row["parent_id"],
        "parent_name": row["parent_name"],
    }


async def _search_products(
    session: AsyncSession, enterprise_id: UUID, like: str, row_limit: int
) -> tuple[int, list[dict[str, Any]]]:
    params = {"enterprise_id": enterprise_id, "like": like, "row_limit": row_limit}
    total = (
        await session.execute(
            text(
                """
                SELECT count(*)
                FROM product p
                WHERE p.enterprise_id = :enterprise_id
                  AND p.product_name ILIKE CAST(:like AS text)
                """
            ),
            params,
        )
    ).scalar_one()
    rows = (
        await session.execute(
            text(
                """
                SELECT 'product' AS entity_type, p.id::text AS entity_id,
                       p.product_name AS name,
                       p.enterprise_id::text AS enterprise_id,
                       e.legal_name AS enterprise_name,
                       NULL::text AS location, NULL::text AS summary,
                       NULL::text AS status, p.created_at,
                       NULL::text AS parent_id, NULL::text AS parent_name
                FROM product p
                JOIN enterprise e ON e.id = p.enterprise_id
                WHERE p.enterprise_id = :enterprise_id
                  AND p.product_name ILIKE CAST(:like AS text)
                ORDER BY lower(p.product_name), p.created_at DESC, p.id
                LIMIT :row_limit
                """
            ),
            params,
        )
    ).mappings().all()
    return int(total), [_row_to_result(row) for row in rows]


async def _search_factories(
    session: AsyncSession, enterprise_id: UUID, like: str, row_limit: int
) -> tuple[int, list[dict[str, Any]]]:
    params = {"enterprise_id": enterprise_id, "like": like, "row_limit": row_limit}
    base = """
        FROM enterprise_factory_relation efr
        JOIN factory_profile fp ON fp.id = efr.factory_profile_id
        JOIN enterprise e ON e.id = efr.enterprise_id
        WHERE efr.enterprise_id = :enterprise_id
          AND efr.relation_status = 'active'
          AND fp.profile_status <> 'archived'
          AND (
              fp.profile_name ILIKE CAST(:like AS text)
              OR COALESCE(fp.profile_description, '') ILIKE CAST(:like AS text)
          )
    """
    total = (await session.execute(text(f"SELECT count(*) {base}"), params)).scalar_one()
    rows = (
        await session.execute(
            text(
                f"""
                SELECT 'factory' AS entity_type, fp.id::text AS entity_id,
                       fp.profile_name AS name,
                       efr.enterprise_id::text AS enterprise_id,
                       e.legal_name AS enterprise_name,
                       (
                           SELECT concat_ws(', ', f.city, f.country_code)
                           FROM factory_profile_facility fpf
                           JOIN facility f ON f.id = fpf.facility_id
                           WHERE fpf.factory_profile_id = fp.id
                             AND fpf.relation_status = 'active'
                             AND f.record_status = 'active'
                           ORDER BY f.city, f.id
                           LIMIT 1
                       ) AS location,
                       fp.profile_description AS summary,
                       fp.profile_status AS status,
                       fp.created_at,
                       NULL::text AS parent_id, NULL::text AS parent_name
                {base}
                ORDER BY lower(fp.profile_name), fp.created_at DESC, fp.id
                LIMIT :row_limit
                """
            ),
            params,
        )
    ).mappings().all()
    return int(total), [_row_to_result(row) for row in rows]


async def _search_facilities(
    session: AsyncSession, enterprise_id: UUID, like: str, row_limit: int
) -> tuple[int, list[dict[str, Any]]]:
    params = {"enterprise_id": enterprise_id, "like": like, "row_limit": row_limit}
    base = """
        FROM facility f
        JOIN enterprise_facility_relation efac
          ON efac.facility_id = f.id
         AND efac.enterprise_id = :enterprise_id
         AND efac.relation_status = 'active'
        JOIN LATERAL (
            SELECT efr.factory_profile_id, fp.profile_name
            FROM factory_profile_facility fpf
            JOIN enterprise_factory_relation efr
              ON efr.factory_profile_id = fpf.factory_profile_id
             AND efr.enterprise_id = :enterprise_id
             AND efr.relation_status = 'active'
            JOIN factory_profile fp
              ON fp.id = efr.factory_profile_id
             AND fp.profile_status <> 'archived'
            WHERE fpf.facility_id = f.id
              AND fpf.relation_status = 'active'
            ORDER BY fp.profile_name, efr.factory_profile_id
            LIMIT 1
        ) link ON TRUE
        JOIN enterprise e ON e.id = :enterprise_id
        WHERE f.record_status = 'active'
          AND (
              COALESCE(f.facility_name, '') ILIKE CAST(:like AS text)
              OR f.city ILIKE CAST(:like AS text)
              OR COALESCE(f.admin_area_1, '') ILIKE CAST(:like AS text)
              OR f.address_line ILIKE CAST(:like AS text)
          )
    """
    total = (await session.execute(text(f"SELECT count(*) {base}"), params)).scalar_one()
    rows = (
        await session.execute(
            text(
                f"""
                SELECT 'facility' AS entity_type, f.id::text AS entity_id,
                       COALESCE(f.facility_name, f.city) AS name,
                       CAST(:enterprise_id AS text) AS enterprise_id,
                       e.legal_name AS enterprise_name,
                       concat_ws(', ', f.city, f.admin_area_1, f.country_code) AS location,
                       NULL::text AS summary,
                       f.production_status AS status,
                       f.created_at,
                       link.factory_profile_id::text AS parent_id,
                       link.profile_name AS parent_name
                {base}
                ORDER BY lower(COALESCE(f.facility_name, f.city)), f.created_at DESC, f.id
                LIMIT :row_limit
                """
            ),
            params,
        )
    ).mappings().all()
    return int(total), [_row_to_result(row) for row in rows]


async def _search_files(
    session: AsyncSession, enterprise_id: UUID, like: str, row_limit: int, is_manager: bool
) -> tuple[int, list[dict[str, Any]]]:
    params = {
        "enterprise_id": enterprise_id,
        "like": like,
        "row_limit": row_limit,
        "is_manager": is_manager,
    }
    scope = f"""
        FROM file_asset fa
        LEFT JOIN LATERAL (
            SELECT a.attachment_status, a.scan_status
            FROM supplier_application_attachment a
            WHERE a.file_asset_id = fa.id
              AND a.deleted_at IS NULL
            ORDER BY a.created_at DESC, a.id
            LIMIT 1
        ) latest ON TRUE
        JOIN enterprise e ON e.id = :enterprise_id
        WHERE fa.ownership_scope = 'enterprise_owned'
          AND fa.archived_at IS NULL
          AND (CAST(:is_manager AS boolean) OR fa.visibility <> 'restricted')
          AND (
              ({DIRECT_FILE_OWNER_SQL})
              OR ({SHARED_FILE_READER_SQL})
          )
          AND COALESCE(fa.original_name, '') ILIKE CAST(:like AS text)
    """
    total = (await session.execute(text(f"SELECT count(*) {scope}"), params)).scalar_one()
    rows = (
        await session.execute(
            text(
                f"""
                SELECT 'file' AS entity_type, fa.id::text AS entity_id,
                       COALESCE(fa.original_name, '未命名文件') AS name,
                       CAST(:enterprise_id AS text) AS enterprise_id,
                       e.legal_name AS enterprise_name,
                       NULL::text AS location,
                       fa.mime_type AS summary,
                       CASE
                           WHEN latest.attachment_status IN ('quarantined', 'rejected')
                           THEN latest.attachment_status
                           ELSE latest.scan_status
                       END AS status,
                       fa.created_at,
                       NULL::text AS parent_id, NULL::text AS parent_name
                {scope}
                ORDER BY lower(COALESCE(fa.original_name, '')), fa.created_at DESC, fa.id
                LIMIT :row_limit
                """
            ),
            params,
        )
    ).mappings().all()
    return int(total), [_row_to_result(row) for row in rows]


async def _search_partners(
    session: AsyncSession, enterprise_id: UUID, like: str, row_limit: int
) -> tuple[int, list[dict[str, Any]]]:
    params = {"enterprise_id": enterprise_id, "like": like, "row_limit": row_limit}
    cte = """
        targets AS (
            SELECT b.target_enterprise_id AS enterprise_id,
                   b.note,
                   b.created_at
            FROM enterprise_partner_bookmark b
            WHERE b.owner_enterprise_id = :enterprise_id
            UNION ALL
            SELECT CASE
                       WHEN r.initiator_enterprise_id = :enterprise_id
                       THEN r.recipient_enterprise_id
                       ELSE r.initiator_enterprise_id
                   END AS enterprise_id,
                   NULL::text AS note,
                   r.accepted_at AS created_at
            FROM enterprise_cooperation_relationship r
            WHERE (r.initiator_enterprise_id = :enterprise_id
                   OR r.recipient_enterprise_id = :enterprise_id)
              AND r.relationship_status = 'active'
        ),
        dedup AS (
            SELECT DISTINCT ON (targets.enterprise_id)
                   targets.enterprise_id, targets.note, targets.created_at
            FROM targets
            ORDER BY targets.enterprise_id, targets.created_at DESC NULLS LAST
        )
    """
    body = """
        FROM dedup d
        JOIN enterprise e ON e.id = d.enterprise_id
        JOIN enterprise owner ON owner.id = :enterprise_id
        LEFT JOIN enterprise_directory_profile dp ON dp.enterprise_id = e.id
        WHERE e.record_status = 'active'
          AND dp.visibility_scope = 'platform'
          AND dp.searchable_fields ? 'name'
          AND (
              e.legal_name ILIKE CAST(:like AS text)
              OR COALESCE(d.note, '') ILIKE CAST(:like AS text)
          )
    """
    total = (
        await session.execute(text(f"WITH {cte} SELECT count(*) {body}"), params)
    ).scalar_one()
    rows = (
        await session.execute(
            text(
                f"""
                WITH {cte}
                SELECT 'partner' AS entity_type, e.id::text AS entity_id,
                       e.legal_name AS name,
                       CAST(:enterprise_id AS text) AS enterprise_id,
                       owner.legal_name AS enterprise_name,
                       concat_ws(', ', e.registered_city, e.country_code) AS location,
                       d.note AS summary,
                       'active'::text AS status,
                       d.created_at,
                       NULL::text AS parent_id, NULL::text AS parent_name
                {body}
                ORDER BY lower(e.legal_name), d.created_at DESC NULLS LAST, e.id
                LIMIT :row_limit
                """
            ),
            params,
        )
    ).mappings().all()
    return int(total), [_row_to_result(row) for row in rows]


@router.get("/global-search")
async def global_search(
    enterprise_id: UUID,
    q: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=2, max_length=160),
        Query(),
    ],
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    entity_type: SearchEntityType = "all",
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    offset: Annotated[int, Query(ge=0, le=MAX_SEARCH_OFFSET)] = 0,
) -> dict[str, Any]:
    """Search the selected enterprise's authorized objects only.

    ``q`` is whitespace-trimmed by validation *before* the 2-160 length check
    (an all-whitespace or single-character-trimmed query is rejected with 422
    instead of matching every row).  ``offset`` is capped at
    ``MAX_SEARCH_OFFSET`` so per-entity ``LIMIT offset + limit`` stays bounded.
    """
    role = await _membership_role(session, account["id"], enterprise_id)
    is_manager = role in {"owner", "admin"}
    like = f"%{q}%"
    row_limit = offset + limit

    searchers = {
        "product": lambda: _search_products(session, enterprise_id, like, row_limit),
        "factory": lambda: _search_factories(session, enterprise_id, like, row_limit),
        "facility": lambda: _search_facilities(session, enterprise_id, like, row_limit),
        "file": lambda: _search_files(session, enterprise_id, like, row_limit, is_manager),
        "partner": lambda: _search_partners(session, enterprise_id, like, row_limit),
    }
    selected = list(searchers) if entity_type == "all" else [entity_type]

    total = 0
    items: list[dict[str, Any]] = []
    for name in selected:
        count, rows = await searchers[name]()
        total += count
        items.extend(rows)

    items.sort(
        key=lambda item: (
            item["name"].casefold(),
            item["entity_type"],
            item["entity_id"],
        )
    )
    return {
        "items": items[offset : offset + limit],
        "total": total,
        "limit": limit,
        "offset": offset,
        "entity_type": entity_type,
        "scope": "current_enterprise",
    }
