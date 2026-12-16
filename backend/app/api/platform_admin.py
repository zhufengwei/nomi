"""Platform operations console API.

All routes are authorized against current database-backed platform grants.
Enterprise memberships and OIDC claims are never consulted for platform access.
Every mutation writes an immutable platform_audit_event row. There is no audit
delete endpoint by design.
"""

import json
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_account
from app.core.config import get_settings
from app.core.platform_permissions import require_platform_permission
from app.db.session import get_db_session

router = APIRouter(prefix="/platform/admin", tags=["platform-admin-console"])

EnterpriseRecordStatus = Literal["active", "archived"]
AccountStatus = Literal["active", "disabled"]
ReviewStatus = Literal[
    "draft",
    "submitted",
    "under_review",
    "supplement_required",
    "approved",
    "rejected",
    "withdrawn",
    "closed",
]


class EnterpriseStatusChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    record_status: EnterpriseRecordStatus
    reason: str = Field(min_length=3, max_length=2000)


class AccountStatusChange(BaseModel):
    model_config = ConfigDict(extra="forbid")

    account_status: AccountStatus
    reason: str = Field(min_length=3, max_length=2000)


class OperatorRoleRevocation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=3, max_length=2000)


class EnterpriseRegistrationDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "reject"]
    reason: str = Field(min_length=3, max_length=2000)


class OwnershipClaimDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "reject"]
    reason: str = Field(min_length=3, max_length=2000)


def _page(limit: int, offset: int) -> dict[str, int]:
    return {"limit": limit, "offset": offset}


async def _count(
    session: AsyncSession,
    from_where: str,
    params: dict[str, Any],
) -> int:
    result = await session.execute(text(f"SELECT count(*) AS total {from_where}"), params)
    return int(result.scalar_one())


async def _audit(
    session: AsyncSession,
    *,
    actor_id: str,
    action: str,
    resource_type: str,
    resource_id: UUID | None,
    request_id: str | None,
    metadata: dict[str, Any] | None = None,
    outcome: str = "success",
) -> None:
    await session.execute(
        text(
            """
            INSERT INTO platform_audit_event
                (actor_account_id, actor_type, action, resource_type, resource_id,
                 outcome, request_id, metadata)
            VALUES
                (CAST(:actor_id AS uuid), 'platform_operator', :action,
                 :resource_type, :resource_id, :outcome, :request_id,
                 CAST(:metadata AS jsonb))
            """
        ),
        {
            "actor_id": actor_id,
            "action": action,
            "resource_type": resource_type,
            "resource_id": resource_id,
            "outcome": outcome,
            "request_id": request_id,
            "metadata": json.dumps(metadata or {}, ensure_ascii=False),
        },
    )


def require_platform_admin_permission(permission_code: str):
    """Require a platform grant and audit denied access attempts."""

    base_dependency = require_platform_permission(permission_code)

    async def dependency(
        session: Annotated[AsyncSession, Depends(get_db_session)],
        account: Annotated[dict[str, Any], Depends(get_current_account)],
        request: Request,
    ) -> dict[str, Any]:
        try:
            return await base_dependency(session=session, account=account)
        except HTTPException as exc:
            if exc.status_code == 403:
                await _audit(
                    session,
                    actor_id=account["id"],
                    action="platform_admin.access.denied",
                    resource_type="platform_permission",
                    resource_id=None,
                    request_id=request.headers.get("x-request-id"),
                    metadata={
                        "permission_code": permission_code,
                        "method": request.method,
                        "path": request.url.path,
                    },
                    outcome="denied",
                )
                await session.commit()
            raise

    return dependency


@router.get("/me")
async def get_platform_identity(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    account: Annotated[dict[str, Any], Depends(get_current_account)],
) -> dict[str, Any]:
    """Return the caller's current platform grants.

    This route intentionally does not require a platform grant: the console uses
    it to distinguish "signed in but not a platform operator" from "not signed
    in". It exposes only the caller's own grants.
    """

    result = await session.execute(
        text(
            """
            SELECT DISTINCT r.role_code, p.permission_code
            FROM user_platform_role upr
            JOIN platform_role r ON r.id = upr.role_id
            LEFT JOIN platform_role_permission rp ON rp.role_id = r.id
            LEFT JOIN platform_permission p ON p.id = rp.permission_id
            WHERE upr.user_account_id = CAST(:account_id AS uuid)
              AND upr.assignment_status = 'active'
              AND (upr.expires_at IS NULL OR upr.expires_at > now())
              AND upr.scope_type = 'global'
              AND r.role_status = 'active'
            ORDER BY r.role_code, p.permission_code
            """
        ),
        {"account_id": account["id"]},
    )
    roles: set[str] = set()
    permissions: set[str] = set()
    for row in result.mappings().all():
        roles.add(row["role_code"])
        if row["permission_code"]:
            permissions.add(row["permission_code"])

    return {
        "account": account,
        "roles": sorted(roles),
        "permissions": sorted(permissions),
        "is_platform_operator": any(code.startswith("platform_admin.") for code in permissions),
    }


@router.get("/overview")
async def get_platform_overview(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    _: Annotated[dict[str, Any], Depends(require_platform_admin_permission("platform_admin.read"))],
) -> dict[str, Any]:
    result = await session.execute(
        text(
            """
            SELECT
                (SELECT count(*) FROM enterprise) AS enterprise_total,
                (SELECT count(*) FROM enterprise WHERE record_status = 'active')
                    AS enterprise_active,
                (SELECT count(*) FROM enterprise WHERE record_status = 'archived')
                    AS enterprise_archived,
                (SELECT count(*) FROM enterprise_registration
                 WHERE review_status = 'pending_review')
                    AS pending_enterprise_registrations,
                (SELECT count(*) FROM user_account) AS user_total,
                (SELECT count(*) FROM user_account WHERE account_status = 'active')
                    AS user_active,
                (SELECT count(*) FROM user_account
                 WHERE account_status IN ('locked', 'disabled', 'closed')) AS user_restricted,
                (SELECT count(*) FROM supplier_application
                 WHERE status IN ('submitted', 'under_review')) AS pending_review,
                (SELECT count(*) FROM supplier_application
                 WHERE status = 'supplement_required') AS awaiting_supplement,
                (SELECT count(*) FROM supplier_application
                 WHERE status = 'approved'
                   AND decided_at >= now() - interval '30 days') AS approved_last_30d,
                (SELECT count(*) FROM supplier_application
                 WHERE status = 'rejected'
                   AND decided_at >= now() - interval '30 days') AS rejected_last_30d,
                (SELECT count(*) FROM platform_audit_event
                 WHERE occurred_at >= now() - interval '24 hours') AS audit_events_last_24h,
                (SELECT count(*) FROM user_platform_role
                 WHERE assignment_status = 'active'
                   AND (expires_at IS NULL OR expires_at > now()))
                    AS active_platform_assignments
            """
        )
    )
    counts = dict(result.mappings().one())

    recent = await session.execute(
        text(
            """
            SELECT id::text AS id, actor_type, action, resource_type,
                   resource_id::text AS resource_id, outcome, occurred_at
            FROM platform_audit_event
            ORDER BY occurred_at DESC, id
            LIMIT 8
            """
        )
    )
    pending = await session.execute(
        text(
            """
            SELECT sa.id::text AS id, sa.application_kind, sa.status,
                   sa.submitted_at, e.legal_name AS enterprise_name
            FROM supplier_application sa
            LEFT JOIN enterprise e ON e.id = sa.enterprise_id
            WHERE sa.status IN ('submitted', 'under_review', 'supplement_required')
            ORDER BY sa.submitted_at ASC NULLS LAST, sa.id
            LIMIT 8
            """
        )
    )
    return {
        "counts": {key: int(value) for key, value in counts.items()},
        "recent_audit_events": [dict(row) for row in recent.mappings().all()],
        "pending_applications": [dict(row) for row in pending.mappings().all()],
    }


@router.get("/enterprises")
async def list_enterprises(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    _: Annotated[dict[str, Any], Depends(require_platform_admin_permission("platform_admin.read"))],
    q: str | None = Query(default=None, max_length=200),
    record_status: EnterpriseRecordStatus | None = None,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    where = """
        FROM enterprise e
        WHERE (CAST(:record_status AS text) IS NULL
               OR e.record_status = CAST(:record_status AS text))
          AND (CAST(:q AS text) IS NULL
               OR e.legal_name ILIKE CAST(:pattern AS text))
    """
    params: dict[str, Any] = {
        "record_status": record_status,
        "q": q,
        "pattern": f"%{q}%" if q else None,
    }
    total = await _count(session, where, params)
    result = await session.execute(
        text(
            """
            SELECT e.id::text AS id, e.legal_name, e.country_code, e.registration_status,
                   e.record_status, e.created_at, e.updated_at, e.archived_at,
                   er.id::text AS registration_id,
                   er.review_status AS registration_review_status,
                   (SELECT count(*) FROM enterprise_membership em
                    WHERE em.enterprise_id = e.id
                      AND em.membership_status = 'active') AS membership_count,
                   (SELECT count(*) FROM enterprise_factory_relation efr
                    WHERE efr.enterprise_id = e.id
                      AND efr.relation_status = 'active') AS factory_count,
                   (SELECT count(*) FROM product p
                    WHERE p.enterprise_id = e.id) AS product_count,
                   (SELECT sa.admission_status FROM supplier_admission sa
                    WHERE sa.enterprise_id = e.id
                    ORDER BY sa.approved_at DESC LIMIT 1) AS admission_status
            FROM enterprise e
            LEFT JOIN enterprise_registration er ON er.enterprise_id = e.id
            WHERE (CAST(:record_status AS text) IS NULL
               OR e.record_status = CAST(:record_status AS text))
          AND (CAST(:q AS text) IS NULL
               OR e.legal_name ILIKE CAST(:pattern AS text))
            ORDER BY e.created_at DESC, e.id
            LIMIT :limit OFFSET :offset
            """
        ),
        {**params, "limit": limit, "offset": offset},
    )
    return {
        "items": [dict(row) for row in result.mappings().all()],
        "total": total,
        **_page(limit, offset),
    }


@router.get("/enterprises/{enterprise_id}")
async def get_enterprise(
    enterprise_id: UUID,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    _: Annotated[dict[str, Any], Depends(require_platform_admin_permission("platform_admin.read"))],
) -> dict[str, Any]:
    result = await session.execute(
        text(
            """
            SELECT id::text AS id, legal_name, country_code, registration_authority,
                   registration_number, legal_form, established_on, registration_status,
                   profile_description, record_status, created_at, updated_at, archived_at
            FROM enterprise
            WHERE id = :enterprise_id
            """
        ),
        {"enterprise_id": enterprise_id},
    )
    enterprise = result.mappings().one_or_none()
    if enterprise is None:
        raise HTTPException(status_code=404, detail="Enterprise not found")

    memberships = await session.execute(
        text(
            """
            SELECT em.id::text AS id, em.membership_role, em.membership_status,
                   em.joined_at, em.created_at, ua.id::text AS user_account_id,
                   ua.email, ua.display_name, ua.account_status
            FROM enterprise_membership em
            JOIN user_account ua ON ua.id = em.user_account_id
            WHERE em.enterprise_id = :enterprise_id
            ORDER BY em.created_at, em.id
            """
        ),
        {"enterprise_id": enterprise_id},
    )
    applications = await session.execute(
        text(
            """
            SELECT sa.id::text AS id, sa.application_kind, sa.status,
                   sa.current_revision_no, sa.submitted_at, sa.decided_at,
                   sa.created_at, sa.updated_at,
                   (SELECT ev.action FROM supplier_application_review_event ev
                    WHERE ev.application_id = sa.id
                    ORDER BY ev.created_at DESC, ev.id DESC LIMIT 1) AS latest_review_action
            FROM supplier_application sa
            WHERE sa.enterprise_id = :enterprise_id
            ORDER BY sa.created_at DESC, sa.id
            """
        ),
        {"enterprise_id": enterprise_id},
    )
    admissions = await session.execute(
        text(
            """
            SELECT sa.id::text AS id, sa.admission_status, sa.valid_from, sa.valid_until,
                   sa.approved_at, sa.application_id::text AS application_id,
                   sa.factory_profile_id::text AS factory_profile_id
            FROM supplier_admission sa
            WHERE sa.enterprise_id = :enterprise_id
            ORDER BY sa.approved_at DESC, sa.id
            """
        ),
        {"enterprise_id": enterprise_id},
    )
    factories = await session.execute(
        text(
            """
            SELECT fp.id::text AS id, fp.profile_name, fp.profile_status,
                   efr.relation_type, efr.relation_status
            FROM enterprise_factory_relation efr
            JOIN factory_profile fp ON fp.id = efr.factory_profile_id
            WHERE efr.enterprise_id = :enterprise_id
            ORDER BY fp.profile_name, fp.id
            """
        ),
        {"enterprise_id": enterprise_id},
    )
    registration_result = await session.execute(
        text(
            """
            SELECT er.id::text AS id, er.review_status, er.submitted_at,
                   er.reviewed_at, er.review_reason,
                   er.created_by_account_id::text AS created_by_account_id,
                   er.reviewed_by_account_id::text AS reviewed_by_account_id
            FROM enterprise_registration er
            WHERE er.enterprise_id = :enterprise_id
            """
        ),
        {"enterprise_id": enterprise_id},
    )
    registration = registration_result.mappings().one_or_none()

    audit = await session.execute(
        text(
            """
            SELECT id::text AS id, action, actor_type, outcome, occurred_at,
                   resource_type, resource_id::text AS resource_id, metadata
            FROM platform_audit_event
            WHERE (resource_type = 'enterprise' AND resource_id = :enterprise_id)
               OR (metadata->>'enterprise_id' = :enterprise_id_text)
            ORDER BY occurred_at DESC, id
            LIMIT 20
            """
        ),
        {"enterprise_id": enterprise_id, "enterprise_id_text": str(enterprise_id)},
    )
    return {
        **dict(enterprise),
        "registration": dict(registration) if registration is not None else None,
        "registration_review_status": (
            registration["review_status"] if registration is not None else None
        ),
        "memberships": [dict(row) for row in memberships.mappings().all()],
        "applications": [dict(row) for row in applications.mappings().all()],
        "admissions": [dict(row) for row in admissions.mappings().all()],
        "factories": [dict(row) for row in factories.mappings().all()],
        "recent_audit_events": [dict(row) for row in audit.mappings().all()],
    }


@router.post("/enterprises/{enterprise_id}/status")
async def change_enterprise_status(
    enterprise_id: UUID,
    body: EnterpriseStatusChange,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    actor: Annotated[dict[str, Any], Depends(require_platform_admin_permission("platform_admin.manage"))],
) -> dict[str, Any]:
    async with session.begin():
        current = await session.execute(
            text(
                """
                SELECT record_status
                FROM enterprise
                WHERE id = :enterprise_id
                FOR UPDATE
                """
            ),
            {"enterprise_id": enterprise_id},
        )
        previous = current.scalar_one_or_none()
        if previous is None:
            raise HTTPException(status_code=404, detail="Enterprise not found")
        if previous == body.record_status:
            raise HTTPException(status_code=409, detail="Enterprise already has this status")

        await session.execute(
            text(
                """
                UPDATE enterprise
                SET record_status = CAST(:record_status AS text),
                    archived_at = CASE
                        WHEN CAST(:record_status AS text) = 'archived' THEN now()
                        ELSE NULL
                    END,
                    updated_at = now()
                WHERE id = :enterprise_id
                """
            ),
            {"record_status": body.record_status, "enterprise_id": enterprise_id},
        )
        await _audit(
            session,
            actor_id=actor["id"],
            action="enterprise.record_status.changed",
            resource_type="enterprise",
            resource_id=enterprise_id,
            request_id=request.headers.get("x-request-id"),
            metadata={
                "enterprise_id": str(enterprise_id),
                "from_status": previous,
                "to_status": body.record_status,
                "reason": body.reason,
            },
        )
    return {"enterprise_id": str(enterprise_id), "record_status": body.record_status}


@router.get("/users")
async def list_users(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    _: Annotated[dict[str, Any], Depends(require_platform_admin_permission("platform_admin.read"))],
    q: str | None = Query(default=None, max_length=200),
    account_status: str | None = Query(default=None, max_length=20),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    if account_status not in (None, "pending", "active", "locked", "disabled", "closed"):
        raise HTTPException(status_code=422, detail="Unsupported account status filter")
    where = """
        FROM user_account ua
        WHERE (CAST(:account_status AS text) IS NULL
               OR ua.account_status = CAST(:account_status AS text))
          AND (CAST(:q AS text) IS NULL
               OR ua.email ILIKE CAST(:pattern AS text)
               OR ua.display_name ILIKE CAST(:pattern AS text))
    """
    params: dict[str, Any] = {
        "account_status": account_status,
        "q": q,
        "pattern": f"%{q}%" if q else None,
    }
    total = await _count(session, where, params)
    result = await session.execute(
        text(
            """
            SELECT ua.id::text AS id, ua.email, ua.display_name, ua.account_status,
                   ua.identity_provider, ua.created_at, ua.updated_at,
                   (SELECT count(*) FROM enterprise_membership em
                    WHERE em.user_account_id = ua.id
                      AND em.membership_status = 'active') AS membership_count,
                   (SELECT string_agg(x.label, '；')
                    FROM (SELECT e.legal_name || ' / ' || em.membership_role AS label
                          FROM enterprise_membership em
                          JOIN enterprise e ON e.id = em.enterprise_id
                          WHERE em.user_account_id = ua.id
                            AND em.membership_status = 'active'
                          ORDER BY e.legal_name
                          LIMIT 3) x) AS enterprise_memberships,
                   (SELECT string_agg(r.role_code, ', ' ORDER BY r.role_code)
                    FROM user_platform_role upr
                    JOIN platform_role r ON r.id = upr.role_id
                    WHERE upr.user_account_id = ua.id
                      AND upr.assignment_status = 'active'
                      AND (upr.expires_at IS NULL OR upr.expires_at > now())) AS platform_roles
            FROM user_account ua
            WHERE (CAST(:account_status AS text) IS NULL
               OR ua.account_status = CAST(:account_status AS text))
          AND (CAST(:q AS text) IS NULL
               OR ua.email ILIKE CAST(:pattern AS text)
               OR ua.display_name ILIKE CAST(:pattern AS text))
            ORDER BY ua.created_at DESC, ua.id
            LIMIT :limit OFFSET :offset
            """
        ),
        {**params, "limit": limit, "offset": offset},
    )
    return {
        "items": [dict(row) for row in result.mappings().all()],
        "total": total,
        **_page(limit, offset),
    }


@router.get("/users/{user_id}")
async def get_user(
    user_id: UUID,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    _: Annotated[dict[str, Any], Depends(require_platform_admin_permission("platform_admin.read"))],
) -> dict[str, Any]:
    result = await session.execute(
        text(
            """
            SELECT id::text AS id, email, display_name, account_status,
                   identity_provider, created_at, updated_at
            FROM user_account
            WHERE id = :user_id
            """
        ),
        {"user_id": user_id},
    )
    account = result.mappings().one_or_none()
    if account is None:
        raise HTTPException(status_code=404, detail="User account not found")

    memberships = await session.execute(
        text(
            """
            SELECT em.id::text AS id, em.membership_role, em.membership_status,
                   em.joined_at, em.created_at,
                   e.id::text AS enterprise_id, e.legal_name
            FROM enterprise_membership em
            JOIN enterprise e ON e.id = em.enterprise_id
            WHERE em.user_account_id = :user_id
            ORDER BY em.created_at, em.id
            """
        ),
        {"user_id": user_id},
    )
    platform_roles = await session.execute(
        text(
            """
            SELECT upr.id::text AS id, r.role_code, upr.scope_type,
                   upr.assignment_status, upr.assigned_at, upr.expires_at,
                   upr.revoked_at, upr.revoke_reason
            FROM user_platform_role upr
            JOIN platform_role r ON r.id = upr.role_id
            WHERE upr.user_account_id = :user_id
            ORDER BY upr.assigned_at DESC, upr.id
            """
        ),
        {"user_id": user_id},
    )
    audit = await session.execute(
        text(
            """
            SELECT id::text AS id, action, actor_type, outcome, occurred_at,
                   resource_type, resource_id::text AS resource_id, metadata
            FROM platform_audit_event
            WHERE actor_account_id = :user_id
               OR (resource_type = 'user_account' AND resource_id = :user_id)
               OR (metadata->>'user_account_id' = :user_id_text)
            ORDER BY occurred_at DESC, id
            LIMIT 20
            """
        ),
        {"user_id": user_id, "user_id_text": str(user_id)},
    )
    return {
        **dict(account),
        "enterprise_memberships": [dict(row) for row in memberships.mappings().all()],
        "platform_roles": [dict(row) for row in platform_roles.mappings().all()],
        "recent_audit_events": [dict(row) for row in audit.mappings().all()],
    }


@router.post("/users/{user_id}/status")
async def change_user_status(
    user_id: UUID,
    body: AccountStatusChange,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    actor: Annotated[dict[str, Any], Depends(require_platform_admin_permission("platform_admin.manage"))],
) -> dict[str, Any]:
    if str(user_id) == actor["id"]:
        raise HTTPException(status_code=409, detail="Operators cannot change their own account status")

    async with session.begin():
        current = await session.execute(
            text(
                """
                SELECT account_status
                FROM user_account
                WHERE id = :user_id
                FOR UPDATE
                """
            ),
            {"user_id": user_id},
        )
        previous = current.scalar_one_or_none()
        if previous is None:
            raise HTTPException(status_code=404, detail="User account not found")
        if previous not in ("active", "disabled"):
            raise HTTPException(
                status_code=409,
                detail="Only active and disabled accounts can be toggled from this console",
            )
        if previous == body.account_status:
            raise HTTPException(status_code=409, detail="Account already has this status")

        if body.account_status == "disabled":
            active_roles = await session.execute(
                text(
                    """
                    SELECT 1
                    FROM user_platform_role
                    WHERE user_account_id = :user_id
                      AND assignment_status = 'active'
                      AND (expires_at IS NULL OR expires_at > now())
                    LIMIT 1
                    """
                ),
                {"user_id": user_id},
            )
            if active_roles.scalar_one_or_none() is not None:
                raise HTTPException(
                    status_code=409,
                    detail="Revoke active platform role assignments before disabling this account",
                )

        await session.execute(
            text(
                """
                UPDATE user_account
                SET account_status = :account_status, updated_at = now()
                WHERE id = :user_id
                """
            ),
            {"account_status": body.account_status, "user_id": user_id},
        )
        await _audit(
            session,
            actor_id=actor["id"],
            action="user_account.status.changed",
            resource_type="user_account",
            resource_id=user_id,
            request_id=request.headers.get("x-request-id"),
            metadata={
                "user_account_id": str(user_id),
                "from_status": previous,
                "to_status": body.account_status,
                "reason": body.reason,
            },
        )
    return {"user_account_id": str(user_id), "account_status": body.account_status}


@router.post("/users/{user_id}/platform-roles/{assignment_id}/revoke")
async def revoke_operator_platform_role(
    user_id: UUID,
    assignment_id: UUID,
    body: OperatorRoleRevocation,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    actor: Annotated[
        dict[str, Any],
        Depends(require_platform_admin_permission("platform_access.offboard")),
    ],
) -> dict[str, Any]:
    """Narrow, audited operator offboarding: revoke another account's platform role.

    This endpoint intentionally does NOT grant ``platform_access.manage`` to
    ``platform_admin``. Safeguards:
    - an operator cannot revoke their own assignment (409);
    - the last active ``platform_admin`` assignment held by an active account
      cannot be revoked (409);
    - the out-of-band bootstrap ``platform_access_manager`` role is protected
      (403) and can only be changed out of band;
    - revocations are serialized with an advisory lock and audited.
    """
    reason = body.reason.strip()
    if str(user_id) == actor["id"]:
        raise HTTPException(
            status_code=409,
            detail="Operators cannot revoke their own platform role assignments",
        )

    async with session.begin():
        await session.execute(
            text(
                "SELECT pg_advisory_xact_lock(hashtextextended('nomi.platform_admin.last_operator', 0))"
            )
        )
        current = await session.execute(
            text(
                """
                SELECT upr.id, upr.user_account_id::text AS user_account_id,
                       r.role_code, upr.assignment_status, upr.expires_at
                FROM user_platform_role upr
                JOIN platform_role r ON r.id = upr.role_id
                WHERE upr.id = :assignment_id
                  AND upr.user_account_id = :user_id
                FOR UPDATE OF upr
                """
            ),
            {"assignment_id": assignment_id, "user_id": user_id},
        )
        assignment = current.mappings().one_or_none()
        if assignment is None:
            raise HTTPException(
                status_code=404,
                detail="Platform role assignment not found for this user",
            )
        if assignment["assignment_status"] != "active":
            raise HTTPException(status_code=409, detail="Platform role assignment is not active")
        if assignment["role_code"] == "platform_access_manager":
            raise HTTPException(
                status_code=403,
                detail="The bootstrap platform access manager can only be changed out of band",
            )
        if assignment["role_code"] == "platform_admin":
            remaining = await session.execute(
                text(
                    """
                    SELECT count(*)
                    FROM user_platform_role upr
                    JOIN platform_role r ON r.id = upr.role_id
                    JOIN user_account ua ON ua.id = upr.user_account_id
                    WHERE r.role_code = 'platform_admin'
                      AND upr.assignment_status = 'active'
                      AND (upr.expires_at IS NULL OR upr.expires_at > now())
                      AND ua.account_status = 'active'
                      AND upr.id <> :assignment_id
                    """
                ),
                {"assignment_id": assignment_id},
            )
            if int(remaining.scalar_one()) == 0:
                raise HTTPException(
                    status_code=409,
                    detail="The last active platform_admin assignment cannot be revoked",
                )

        await session.execute(
            text(
                """
                UPDATE user_platform_role
                SET assignment_status = 'revoked',
                    revoked_by_account_id = CAST(:actor_id AS uuid),
                    revoked_at = now(),
                    revoke_reason = :reason
                WHERE id = :assignment_id
                """
            ),
            {
                "actor_id": actor["id"],
                "reason": reason,
                "assignment_id": assignment_id,
            },
        )
        await _audit(
            session,
            actor_id=actor["id"],
            action="platform_access.offboard_role_revoked",
            resource_type="user_platform_role",
            resource_id=assignment_id,
            request_id=request.headers.get("x-request-id"),
            metadata={
                "target_user_account_id": str(user_id),
                "role_code": assignment["role_code"],
                "assigned_by_account_id": actor["id"],
                "previous_status": "active",
                "new_status": "revoked",
                "reason": reason,
                "offboarding": True,
            },
        )
    return {
        "assignment_id": str(assignment_id),
        "user_account_id": str(user_id),
        "role_code": assignment["role_code"],
        "status": "revoked",
    }


@router.get("/enterprise-registrations")
async def list_enterprise_registrations(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    _: Annotated[dict[str, Any], Depends(require_platform_admin_permission("platform_admin.read"))],
    review_status: Literal["pending_review", "approved", "rejected"] | None = None,
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    where = """
        FROM enterprise_registration er
        JOIN enterprise e ON e.id = er.enterprise_id
        WHERE (CAST(:review_status AS text) IS NULL
               OR er.review_status = CAST(:review_status AS text))
          AND (CAST(:q AS text) IS NULL
               OR e.legal_name ILIKE CAST(:pattern AS text))
    """
    params: dict[str, Any] = {
        "review_status": review_status,
        "q": q,
        "pattern": f"%{q}%" if q else None,
    }
    total = await _count(session, where, params)
    result = await session.execute(
        text(
            """
            SELECT er.id::text AS id, er.enterprise_id::text AS enterprise_id,
                   e.legal_name, e.country_code, e.registration_authority,
                   e.registration_number, e.legal_form, e.record_status,
                   er.review_status, er.submitted_at, er.reviewed_at,
                   er.review_reason,
                   er.created_by_account_id::text AS created_by_account_id,
                   ua.email AS created_by_email, ua.display_name AS created_by_name,
                   rb.email AS reviewed_by_email,
                   (SELECT count(*) FROM enterprise_membership em
                    WHERE em.enterprise_id = e.id
                      AND em.membership_status = 'active') AS membership_count
            FROM enterprise_registration er
            JOIN enterprise e ON e.id = er.enterprise_id
            JOIN user_account ua ON ua.id = er.created_by_account_id
            LEFT JOIN user_account rb ON rb.id = er.reviewed_by_account_id
            WHERE (CAST(:review_status AS text) IS NULL
               OR er.review_status = CAST(:review_status AS text))
              AND (CAST(:q AS text) IS NULL
               OR e.legal_name ILIKE CAST(:pattern AS text))
            ORDER BY CASE WHEN er.review_status = 'pending_review' THEN 0 ELSE 1 END,
                     er.submitted_at ASC, er.id
            LIMIT :limit OFFSET :offset
            """
        ),
        {**params, "limit": limit, "offset": offset},
    )
    return {
        "items": [dict(row) for row in result.mappings().all()],
        "total": total,
        **_page(limit, offset),
    }


@router.post("/enterprise-registrations/{registration_id}/decision")
async def decide_enterprise_registration(
    registration_id: UUID,
    body: EnterpriseRegistrationDecision,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    actor: Annotated[
        dict[str, Any],
        Depends(require_platform_admin_permission("platform_admin.manage")),
    ],
) -> dict[str, Any]:
    reason = body.reason.strip()
    next_status = "approved" if body.decision == "approve" else "rejected"
    async with session.begin():
        current = await session.execute(
            text(
                """
                SELECT er.id, er.enterprise_id, er.review_status, e.legal_name
                FROM enterprise_registration er
                JOIN enterprise e ON e.id = er.enterprise_id
                WHERE er.id = :registration_id
                FOR UPDATE OF er
                """
            ),
            {"registration_id": registration_id},
        )
        registration = current.mappings().one_or_none()
        if registration is None:
            raise HTTPException(status_code=404, detail="Enterprise registration not found")
        if registration["review_status"] != "pending_review":
            raise HTTPException(
                status_code=409,
                detail="Enterprise registration has already been reviewed",
            )
        updated = await session.execute(
            text(
                """
                UPDATE enterprise_registration
                SET review_status = :review_status,
                    reviewed_at = now(),
                    reviewed_by_account_id = CAST(:actor_id AS uuid),
                    review_reason = :reason,
                    updated_at = now()
                WHERE id = :registration_id
                RETURNING reviewed_at
                """
            ),
            {
                "review_status": next_status,
                "actor_id": actor["id"],
                "reason": reason,
                "registration_id": registration_id,
            },
        )
        reviewed_at = updated.scalar_one()
        await _audit(
            session,
            actor_id=actor["id"],
            action=f"enterprise.registration.{next_status}",
            resource_type="enterprise_registration",
            resource_id=registration_id,
            request_id=request.headers.get("x-request-id"),
            metadata={
                "enterprise_id": str(registration["enterprise_id"]),
                "legal_name": registration["legal_name"],
                "registration_review_status": next_status,
                "reason": reason,
                "note": "Registration review does not constitute NOMI certification or guarantee",
            },
        )
    return {
        "registration_id": str(registration_id),
        "enterprise_id": str(registration["enterprise_id"]),
        "review_status": next_status,
        "reviewed_at": reviewed_at,
    }


@router.get("/enterprise-claims")
async def list_enterprise_claims(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    _: Annotated[dict[str, Any], Depends(require_platform_admin_permission("platform_admin.read"))],
    status: str | None = Query(default=None, max_length=24),
    q: str | None = Query(default=None, max_length=200),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    if status not in (None, "submitted", "under_review", "approved", "rejected", "withdrawn"):
        raise HTTPException(status_code=422, detail="Unsupported claim status filter")
    where = """
        FROM enterprise_ownership_claim c
        JOIN enterprise e ON e.id = c.enterprise_id
        JOIN user_account ua ON ua.id = c.claimant_account_id
        WHERE (CAST(:status AS text) IS NULL
               OR c.status = CAST(:status AS text))
          AND (CAST(:q AS text) IS NULL
               OR e.legal_name ILIKE CAST(:pattern AS text)
               OR ua.email ILIKE CAST(:pattern AS text))
    """
    params: dict[str, Any] = {
        "status": status,
        "q": q,
        "pattern": f"%{q}%" if q else None,
    }
    total = await _count(session, where, params)
    result = await session.execute(
        text(
            """
            SELECT c.id::text AS id, c.enterprise_id::text AS enterprise_id,
                   e.legal_name AS enterprise_name, e.record_status AS enterprise_record_status,
                   c.claimant_account_id::text AS claimant_account_id,
                   ua.email AS claimant_email, ua.display_name AS claimant_name,
                   ua.account_status AS claimant_account_status,
                   c.requested_role, c.justification, c.status,
                   c.created_at, c.decided_at, c.decision_reason,
                   db.email AS decided_by_email
            FROM enterprise_ownership_claim c
            JOIN enterprise e ON e.id = c.enterprise_id
            JOIN user_account ua ON ua.id = c.claimant_account_id
            LEFT JOIN user_account db ON db.id = c.decided_by_account_id
            WHERE (CAST(:status AS text) IS NULL
               OR c.status = CAST(:status AS text))
              AND (CAST(:q AS text) IS NULL
               OR e.legal_name ILIKE CAST(:pattern AS text)
               OR ua.email ILIKE CAST(:pattern AS text))
            ORDER BY CASE WHEN c.status IN ('submitted', 'under_review') THEN 0 ELSE 1 END,
                     c.created_at ASC, c.id
            LIMIT :limit OFFSET :offset
            """
        ),
        {**params, "limit": limit, "offset": offset},
    )
    return {
        "items": [dict(row) for row in result.mappings().all()],
        "total": total,
        **_page(limit, offset),
    }


@router.post("/enterprise-claims/{claim_id}/decision")
async def decide_enterprise_claim(
    claim_id: UUID,
    body: OwnershipClaimDecision,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    actor: Annotated[
        dict[str, Any],
        Depends(require_platform_admin_permission("platform_admin.manage")),
    ],
) -> dict[str, Any]:
    reason = body.reason.strip()
    request_id = request.headers.get("x-request-id")
    async with session.begin():
        current = await session.execute(
            text(
                """
                SELECT c.id, c.claimant_account_id, c.enterprise_id, c.requested_role,
                       c.status, e.legal_name, e.record_status
                FROM enterprise_ownership_claim c
                JOIN enterprise e ON e.id = c.enterprise_id
                WHERE c.id = :claim_id
                FOR UPDATE OF c
                """
            ),
            {"claim_id": claim_id},
        )
        claim = current.mappings().one_or_none()
        if claim is None:
            raise HTTPException(status_code=404, detail="Enterprise claim not found")
        if claim["status"] not in ("submitted", "under_review"):
            raise HTTPException(status_code=409, detail="Enterprise claim has already been decided")

        if body.decision == "reject":
            await session.execute(
                text(
                    """
                    UPDATE enterprise_ownership_claim
                    SET status = 'rejected',
                        decided_at = now(),
                        decided_by_account_id = CAST(:actor_id AS uuid),
                        decision_reason = :reason
                    WHERE id = :claim_id
                    RETURNING decided_at
                    """
                ),
                {"actor_id": actor["id"], "reason": reason, "claim_id": claim_id},
            )
            await _audit(
                session,
                actor_id=actor["id"],
                action="enterprise.claim.rejected",
                resource_type="enterprise_ownership_claim",
                resource_id=claim_id,
                request_id=request_id,
                metadata={
                    "enterprise_id": str(claim["enterprise_id"]),
                    "claimant_account_id": str(claim["claimant_account_id"]),
                    "requested_role": claim["requested_role"],
                    "reason": reason,
                },
            )
            return {
                "claim_id": str(claim_id),
                "enterprise_id": str(claim["enterprise_id"]),
                "requested_role": claim["requested_role"],
                "status": "rejected",
            }

        if claim["record_status"] != "active":
            raise HTTPException(
                status_code=409,
                detail="Archived enterprise cannot receive new members or owners",
            )
        enterprise_lock = await session.execute(
            text("SELECT id FROM enterprise WHERE id = :enterprise_id FOR UPDATE"),
            {"enterprise_id": claim["enterprise_id"]},
        )
        if enterprise_lock.scalar_one_or_none() is None:
            raise HTTPException(status_code=404, detail="Enterprise not found")
        claimant = await session.execute(
            text(
                """
                SELECT account_status FROM user_account
                WHERE id = :claimant_id
                FOR UPDATE
                """
            ),
            {"claimant_id": claim["claimant_account_id"]},
        )
        claimant_status = claimant.scalar_one_or_none()
        if claimant_status != "active":
            raise HTTPException(status_code=409, detail="Claimant account is not active")
        existing = await session.execute(
            text(
                """
                SELECT 1 FROM enterprise_membership
                WHERE enterprise_id = :enterprise_id
                  AND user_account_id = :claimant_id
                  AND membership_status = 'active'
                LIMIT 1
                """
            ),
            {
                "enterprise_id": claim["enterprise_id"],
                "claimant_id": claim["claimant_account_id"],
            },
        )
        if existing.scalar_one_or_none() is not None:
            raise HTTPException(
                status_code=409,
                detail="Claimant is already an active member of this enterprise",
            )

        membership = await session.execute(
            text(
                """
                INSERT INTO enterprise_membership
                    (user_account_id, enterprise_id, membership_role,
                     membership_status, invited_by, joined_at)
                VALUES
                    (:claimant_id, :enterprise_id, :requested_role,
                     'active', CAST(:actor_id AS uuid), now())
                RETURNING id::text AS membership_id
                """
            ),
            {
                "claimant_id": claim["claimant_account_id"],
                "enterprise_id": claim["enterprise_id"],
                "requested_role": claim["requested_role"],
                "actor_id": actor["id"],
            },
        )
        membership_id = membership.scalar_one()
        await session.execute(
            text(
                """
                INSERT INTO enterprise_membership_event
                    (enterprise_id, membership_id, target_account_id,
                     actor_account_id, action, old_role, new_role,
                     old_status, new_status, reason, request_id)
                VALUES
                    (:enterprise_id, CAST(:membership_id AS uuid),
                     :claimant_id, CAST(:actor_id AS uuid),
                     'created', NULL, :requested_role, NULL, 'active',
                     :reason, :request_id)
                """
            ),
            {
                "enterprise_id": claim["enterprise_id"],
                "membership_id": membership_id,
                "claimant_id": claim["claimant_account_id"],
                "actor_id": actor["id"],
                "requested_role": claim["requested_role"],
                "reason": f"claim_approved:{claim_id}",
                "request_id": request_id,
            },
        )
        await session.execute(
            text(
                """
                UPDATE enterprise_ownership_claim
                SET status = 'approved',
                    decided_at = now(),
                    decided_by_account_id = CAST(:actor_id AS uuid),
                    decision_reason = :reason
                WHERE id = :claim_id
                RETURNING decided_at
                """
            ),
            {"actor_id": actor["id"], "reason": reason, "claim_id": claim_id},
        )
        await _audit(
            session,
            actor_id=actor["id"],
            action="enterprise.claim.approved",
            resource_type="enterprise_ownership_claim",
            resource_id=claim_id,
            request_id=request_id,
            metadata={
                "enterprise_id": str(claim["enterprise_id"]),
                "enterprise_name": claim["legal_name"],
                "claimant_account_id": str(claim["claimant_account_id"]),
                "requested_role": claim["requested_role"],
                "membership_id": membership_id,
                "reason": reason,
                "ownership_change": claim["requested_role"] == "owner",
            },
        )
        if claim["requested_role"] == "owner":
            await _audit(
                session,
                actor_id=actor["id"],
                action="enterprise.ownership.changed",
                resource_type="enterprise",
                resource_id=claim["enterprise_id"],
                request_id=request_id,
                metadata={
                    "enterprise_id": str(claim["enterprise_id"]),
                    "change": "owner_added",
                    "new_owner_account_id": str(claim["claimant_account_id"]),
                    "claim_id": str(claim_id),
                    "reason": reason,
                },
            )
    return {
        "claim_id": str(claim_id),
        "enterprise_id": str(claim["enterprise_id"]),
        "requested_role": claim["requested_role"],
        "status": "approved",
    }


@router.get("/reviews")
async def list_reviews(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    _: Annotated[dict[str, Any], Depends(require_platform_admin_permission("platform_admin.read"))],
    status: ReviewStatus | None = None,
    pending: bool = Query(default=False),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    where = """
        FROM supplier_application sa
        WHERE (CAST(:status AS text) IS NULL
               OR sa.status = CAST(:status AS text))
          AND (NOT :pending
               OR sa.status IN ('submitted', 'under_review', 'supplement_required'))
    """
    params: dict[str, Any] = {"status": status, "pending": pending}
    total = await _count(session, where, params)
    result = await session.execute(
        text(
            """
            SELECT sa.id::text AS id, sa.application_kind, sa.status,
                   sa.current_revision_no, sa.submitted_at, sa.decided_at,
                   sa.created_at, sa.updated_at,
                   sa.enterprise_id::text AS enterprise_id,
                   sa.target_factory_profile_id::text AS target_factory_profile_id,
                   e.legal_name AS enterprise_name,
                   ua.email AS applicant_email,
                   ua.display_name AS applicant_name,
                   (SELECT count(*) FROM supplier_application_review_event ev
                    WHERE ev.application_id = sa.id) AS review_event_count,
                   (SELECT ev.action || COALESCE('：' || ev.comment, '')
                    FROM supplier_application_review_event ev
                    WHERE ev.application_id = sa.id
                    ORDER BY ev.created_at DESC, ev.id DESC LIMIT 1) AS latest_review
            FROM supplier_application sa
            LEFT JOIN enterprise e ON e.id = sa.enterprise_id
            LEFT JOIN user_account ua ON ua.id = sa.applicant_account_id
            WHERE (CAST(:status AS text) IS NULL
               OR sa.status = CAST(:status AS text))
          AND (NOT :pending
                   OR sa.status IN ('submitted', 'under_review', 'supplement_required'))
            ORDER BY sa.submitted_at ASC NULLS LAST, sa.created_at ASC, sa.id
            LIMIT :limit OFFSET :offset
            """
        ),
        {**params, "limit": limit, "offset": offset},
    )
    return {
        "items": [dict(row) for row in result.mappings().all()],
        "total": total,
        **_page(limit, offset),
    }


@router.get("/factories")
async def list_factories(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    _: Annotated[dict[str, Any], Depends(require_platform_admin_permission("platform_admin.read"))],
    q: str | None = Query(default=None, max_length=200),
    profile_status: str | None = Query(default=None, max_length=24),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    if profile_status not in (None, "active", "inactive", "under_review", "disputed", "archived"):
        raise HTTPException(status_code=422, detail="Unsupported factory status filter")
    where = """
        FROM factory_profile fp
        WHERE (CAST(:profile_status AS text) IS NULL
               OR fp.profile_status = CAST(:profile_status AS text))
          AND (CAST(:q AS text) IS NULL
               OR fp.profile_name ILIKE CAST(:pattern AS text))
    """
    params: dict[str, Any] = {
        "profile_status": profile_status,
        "q": q,
        "pattern": f"%{q}%" if q else None,
    }
    total = await _count(session, where, params)
    result = await session.execute(
        text(
            """
            SELECT fp.id::text AS id, fp.profile_name, fp.profile_status,
                   fp.created_at, fp.updated_at,
                   (SELECT string_agg(DISTINCT e.legal_name, '；')
                    FROM enterprise_factory_relation efr
                    JOIN enterprise e ON e.id = efr.enterprise_id
                    WHERE efr.factory_profile_id = fp.id
                      AND efr.relation_status = 'active') AS enterprises,
                   (SELECT count(*) FROM factory_profile_facility fpf
                    WHERE fpf.factory_profile_id = fp.id
                      AND fpf.relation_status = 'active') AS facility_count,
                   (SELECT count(*) FROM factory_equipment_profile fep
                    WHERE fep.factory_profile_id = fp.id) AS equipment_count,
                   (SELECT count(*) FROM factory_capacity_record fcr
                    WHERE fcr.factory_profile_id = fp.id) AS capacity_record_count
            FROM factory_profile fp
            WHERE (CAST(:profile_status AS text) IS NULL
               OR fp.profile_status = CAST(:profile_status AS text))
          AND (CAST(:q AS text) IS NULL
               OR fp.profile_name ILIKE CAST(:pattern AS text))
            ORDER BY fp.created_at DESC, fp.id
            LIMIT :limit OFFSET :offset
            """
        ),
        {**params, "limit": limit, "offset": offset},
    )
    return {
        "items": [dict(row) for row in result.mappings().all()],
        "total": total,
        **_page(limit, offset),
    }


@router.get("/products")
async def list_products(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    _: Annotated[dict[str, Any], Depends(require_platform_admin_permission("platform_admin.read"))],
    q: str | None = Query(default=None, max_length=200),
    enterprise_id: UUID | None = None,
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    where = """
        FROM product p
        LEFT JOIN enterprise e ON e.id = p.enterprise_id
        WHERE (CAST(:enterprise_id AS uuid) IS NULL
               OR p.enterprise_id = CAST(:enterprise_id AS uuid))
          AND (CAST(:q AS text) IS NULL
               OR p.product_name ILIKE CAST(:pattern AS text))
    """
    params: dict[str, Any] = {
        "enterprise_id": enterprise_id,
        "q": q,
        "pattern": f"%{q}%" if q else None,
    }
    total = await _count(session, where, params)
    result = await session.execute(
        text(
            """
            SELECT p.id::text AS id, p.product_name, p.created_at, p.updated_at,
                   p.enterprise_id::text AS enterprise_id, e.legal_name AS enterprise_name,
                   (SELECT count(*) FROM product_model pm
                    WHERE pm.product_id = p.id) AS model_count,
                   (SELECT count(*) FROM product_image pi
                    WHERE pi.product_id = p.id) AS image_count,
                   (SELECT gc.category_name
                    FROM product_gnb_category pgc
                    JOIN gnb_product_category gc ON gc.id = pgc.category_id
                    WHERE pgc.product_id = p.id AND pgc.is_primary LIMIT 1)
                        AS primary_category
            FROM product p
            LEFT JOIN enterprise e ON e.id = p.enterprise_id
            WHERE (CAST(:enterprise_id AS uuid) IS NULL
               OR p.enterprise_id = CAST(:enterprise_id AS uuid))
          AND (CAST(:q AS text) IS NULL
               OR p.product_name ILIKE CAST(:pattern AS text))
            ORDER BY p.created_at DESC, p.id
            LIMIT :limit OFFSET :offset
            """
        ),
        {**params, "limit": limit, "offset": offset},
    )
    return {
        "items": [dict(row) for row in result.mappings().all()],
        "total": total,
        **_page(limit, offset),
    }


@router.get("/files")
async def list_files(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    _: Annotated[dict[str, Any], Depends(require_platform_admin_permission("platform_admin.read"))],
    q: str | None = Query(default=None, max_length=200),
    scan_status: str | None = Query(default=None, max_length=20),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    if scan_status not in (None, "unknown", "pending", "clean", "infected", "error"):
        raise HTTPException(status_code=422, detail="Unsupported scan status filter")
    where = """
        FROM supplier_application_attachment a
        JOIN supplier_application sa ON sa.id = a.application_id
        WHERE a.deleted_at IS NULL
          AND (CAST(:scan_status AS text) IS NULL
               OR a.scan_status = CAST(:scan_status AS text))
          AND (CAST(:q AS text) IS NULL
               OR a.file_name ILIKE CAST(:pattern AS text))
    """
    params: dict[str, Any] = {
        "scan_status": scan_status,
        "q": q,
        "pattern": f"%{q}%" if q else None,
    }
    total = await _count(session, where, params)
    result = await session.execute(
        text(
            """
            SELECT a.id::text AS id, a.application_id::text AS application_id,
                   sa.enterprise_id::text AS enterprise_id, e.legal_name AS enterprise_name,
                   a.step_code, a.file_name, a.detected_mime_type, a.file_size_bytes,
                   a.sha256, a.attachment_status, a.scan_status, a.created_at,
                   (SELECT sj.status FROM supplier_attachment_scan_job sj
                    WHERE sj.attachment_id = a.id
                    ORDER BY sj.created_at DESC, sj.id DESC LIMIT 1)
                        AS latest_scan_job_status,
                   (SELECT sj.verdict FROM supplier_attachment_scan_job sj
                    WHERE sj.attachment_id = a.id
                    ORDER BY sj.created_at DESC, sj.id DESC LIMIT 1)
                        AS latest_scan_verdict
            FROM supplier_application_attachment a
            JOIN supplier_application sa ON sa.id = a.application_id
            LEFT JOIN enterprise e ON e.id = sa.enterprise_id
            WHERE a.deleted_at IS NULL
              AND (CAST(:scan_status AS text) IS NULL
               OR a.scan_status = CAST(:scan_status AS text))
          AND (CAST(:q AS text) IS NULL
               OR a.file_name ILIKE CAST(:pattern AS text))
            ORDER BY a.created_at DESC, a.id
            LIMIT :limit OFFSET :offset
            """
        ),
        {**params, "limit": limit, "offset": offset},
    )
    return {
        "items": [dict(row) for row in result.mappings().all()],
        "total": total,
        **_page(limit, offset),
        "download_contract": "use /platform/supplier-applications/{application_id}"
        "/attachments/{attachment_id}/download; clean scan required",
    }


@router.get("/audit-events")
async def list_audit_events(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    _: Annotated[dict[str, Any], Depends(require_platform_admin_permission("platform_audit.read"))],
    action: str | None = Query(default=None, max_length=100),
    resource_type: str | None = Query(default=None, max_length=80),
    outcome: str | None = Query(default=None, max_length=16),
    actor_account_id: UUID | None = None,
    occurred_from: datetime | None = None,
    occurred_to: datetime | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    if outcome not in (None, "success", "denied", "failure"):
        raise HTTPException(status_code=422, detail="Unsupported audit outcome filter")
    if occurred_from is not None and occurred_from.tzinfo is None:
        raise HTTPException(status_code=422, detail="occurred_from must include a timezone")
    if occurred_to is not None and occurred_to.tzinfo is None:
        raise HTTPException(status_code=422, detail="occurred_to must include a timezone")

    where = """
        FROM platform_audit_event ae
        WHERE (CAST(:action AS text) IS NULL
               OR ae.action ILIKE CAST(:action_pattern AS text))
          AND (CAST(:resource_type AS text) IS NULL
               OR ae.resource_type = CAST(:resource_type AS text))
          AND (CAST(:outcome AS text) IS NULL
               OR ae.outcome = CAST(:outcome AS text))
          AND (CAST(:actor_account_id AS uuid) IS NULL
               OR ae.actor_account_id = CAST(:actor_account_id AS uuid))
          AND (CAST(:occurred_from AS timestamptz) IS NULL
               OR ae.occurred_at >= CAST(:occurred_from AS timestamptz))
          AND (CAST(:occurred_to AS timestamptz) IS NULL
               OR ae.occurred_at <= CAST(:occurred_to AS timestamptz))
    """
    params: dict[str, Any] = {
        "action": action,
        "action_pattern": f"%{action}%" if action else None,
        "resource_type": resource_type,
        "outcome": outcome,
        "actor_account_id": actor_account_id,
        "occurred_from": occurred_from,
        "occurred_to": occurred_to,
    }
    total = await _count(session, where, params)
    result = await session.execute(
        text(
            """
            SELECT ae.id::text AS id, ae.actor_account_id::text AS actor_account_id,
                   ae.actor_type, ae.action, ae.resource_type,
                   ae.resource_id::text AS resource_id, ae.outcome,
                   ae.request_id, ae.metadata, ae.occurred_at,
                   ua.email AS actor_email, ua.display_name AS actor_display_name
            FROM platform_audit_event ae
            LEFT JOIN user_account ua ON ua.id = ae.actor_account_id
            WHERE (CAST(:action AS text) IS NULL
               OR ae.action ILIKE CAST(:action_pattern AS text))
          AND (CAST(:resource_type AS text) IS NULL
               OR ae.resource_type = CAST(:resource_type AS text))
          AND (CAST(:outcome AS text) IS NULL
               OR ae.outcome = CAST(:outcome AS text))
          AND (CAST(:actor_account_id AS uuid) IS NULL
               OR ae.actor_account_id = CAST(:actor_account_id AS uuid))
          AND (CAST(:occurred_from AS timestamptz) IS NULL
               OR ae.occurred_at >= CAST(:occurred_from AS timestamptz))
          AND (CAST(:occurred_to AS timestamptz) IS NULL
               OR ae.occurred_at <= CAST(:occurred_to AS timestamptz))
            ORDER BY ae.occurred_at DESC, ae.id DESC
            LIMIT :limit OFFSET :offset
            """
        ),
        {**params, "limit": limit, "offset": offset},
    )
    return {
        "items": [dict(row) for row in result.mappings().all()],
        "total": total,
        **_page(limit, offset),
        "read_only": True,
    }


@router.get("/system-config")
async def get_system_config(
    _: Annotated[dict[str, Any], Depends(require_platform_admin_permission("platform_admin.read"))],
) -> dict[str, Any]:
    settings = get_settings()
    return {
        "read_only": True,
        "app_env": settings.app_env,
        "api_v1_prefix": settings.api_v1_prefix,
        "identity": {
            "provider_id": settings.oidc_provider_id,
            "issuer_configured": bool(settings.oidc_issuer),
            "audience_configured": bool(settings.oidc_audience),
            "jwks_configured": bool(settings.oidc_jwks_url),
            "configured": bool(
                settings.oidc_issuer and settings.oidc_audience and settings.oidc_jwks_url
            ),
        },
        "cors": {"origin_count": len(settings.cors_origins)},
        "private_storage": {
            "configured": bool(settings.private_storage_root),
            "adapter": "local-private",
        },
        "supplier_attachments": {
            "max_bytes": settings.supplier_attachment_max_bytes,
            "upload_intent_ttl_seconds": settings.supplier_upload_intent_ttl_seconds,
        },
        "malware_scanner": {
            "provider_configured": bool(settings.supplier_scanner_provider_id),
            "webhook_secret_configured": bool(settings.supplier_scanner_webhook_secret),
        },
        "generated_at": datetime.now(UTC).isoformat(),
    }
