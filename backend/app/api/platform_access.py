import json
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.platform_permissions import require_platform_permission
from app.db.session import get_db_session

router = APIRouter(prefix="/platform/access", tags=["platform-access"])

GrantableRole = Literal["supplier_reviewer", "supplier_decider", "evidence_verifier"]


class PlatformRoleGrant(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_account_id: UUID
    role_code: GrantableRole
    expires_at: datetime | None = None


class PlatformRoleRevocation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=3, max_length=2000)


@router.get("/assignments")
async def list_platform_role_assignments(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    _: Annotated[dict[str, Any], Depends(require_platform_permission("platform_access.manage"))],
    user_account_id: UUID | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    result = await session.execute(
        text(
            """
            SELECT upr.id::text AS id, upr.user_account_id::text AS user_account_id,
                   r.role_code, upr.scope_type, upr.assignment_status,
                   upr.assigned_at, upr.expires_at, upr.revoked_at,
                   upr.revoke_reason, upr.assigned_by_account_id::text AS assigned_by_account_id
            FROM user_platform_role upr
            JOIN platform_role r ON r.id=upr.role_id
            WHERE (:user_account_id IS NULL OR upr.user_account_id=:user_account_id)
            ORDER BY upr.assigned_at DESC, upr.id
            LIMIT :limit OFFSET :offset
            """
        ),
        {
            "user_account_id": user_account_id,
            "limit": limit,
            "offset": offset,
        },
    )
    return {"items": [dict(row) for row in result.mappings().all()], "limit": limit, "offset": offset}


@router.post("/assignments", status_code=201)
async def grant_platform_role(
    body: PlatformRoleGrant,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    actor: Annotated[dict[str, Any], Depends(require_platform_permission("platform_access.manage"))],
) -> dict[str, Any]:
    if body.expires_at is not None:
        if body.expires_at.tzinfo is None or body.expires_at.utcoffset() is None:
            raise HTTPException(status_code=422, detail="expires_at must include a timezone")
        if body.expires_at <= datetime.now(UTC):
            raise HTTPException(status_code=422, detail="expires_at must be in the future")

    try:
        async with session.begin():
            target = await session.execute(
                text(
                    """
                    SELECT id FROM user_account
                    WHERE id=:user_account_id AND account_status='active'
                    """
                ),
                {"user_account_id": body.user_account_id},
            )
            if target.scalar_one_or_none() is None:
                raise HTTPException(status_code=404, detail="Active target account not found")

            role = await session.execute(
                text(
                    """
                    SELECT id FROM platform_role
                    WHERE role_code=:role_code AND role_status='active'
                    """
                ),
                {"role_code": body.role_code},
            )
            role_id = role.scalar_one_or_none()
            if role_id is None:
                raise HTTPException(status_code=422, detail="Platform role is not available")

            await session.execute(
                text(
                    """
                    UPDATE user_platform_role
                    SET assignment_status='expired'
                    WHERE user_account_id=:user_account_id
                      AND role_id=:role_id
                      AND assignment_status='active'
                      AND expires_at IS NOT NULL
                      AND expires_at<=now()
                    """
                ),
                {"user_account_id": body.user_account_id, "role_id": role_id},
            )

            existing = await session.execute(
                text(
                    """
                    SELECT 1 FROM user_platform_role
                    WHERE user_account_id=:user_account_id
                      AND role_id=:role_id
                      AND scope_type='global'
                      AND assignment_status='active'
                      AND (expires_at IS NULL OR expires_at>now())
                    """
                ),
                {"user_account_id": body.user_account_id, "role_id": role_id},
            )
            if existing.scalar_one_or_none() is not None:
                raise HTTPException(status_code=409, detail="An active assignment already exists")

            result = await session.execute(
                text(
                    """
                    INSERT INTO user_platform_role
                        (user_account_id,role_id,scope_type,assignment_status,
                         assigned_by_account_id,expires_at)
                    VALUES
                        (:user_account_id,:role_id,'global','active',:actor_id,:expires_at)
                    RETURNING id::text AS id, assigned_at, expires_at
                    """
                ),
                {
                    "user_account_id": body.user_account_id,
                    "role_id": role_id,
                    "actor_id": actor["id"],
                    "expires_at": body.expires_at,
                },
            )
            assignment = dict(result.mappings().one())
            await session.execute(
                text(
                    """
                    INSERT INTO platform_audit_event
                        (actor_account_id,actor_type,action,resource_type,resource_id,
                         outcome,request_id,metadata)
                    VALUES
                        (CAST(:actor_id AS uuid),'platform_operator','platform_access.grant',
                         'user_platform_role',CAST(:resource_id AS uuid),'success',:request_id,
                         CAST(:metadata AS jsonb))
                    """
                ),
                {
                    "actor_id": actor["id"],
                    "resource_id": assignment["id"],
                    "request_id": request.headers.get("x-request-id"),
                    "metadata": json.dumps(
                        {
                            "target_user_account_id": str(body.user_account_id),
                            "role_code": body.role_code,
                        }
                    ),
                },
            )
    except IntegrityError as exc:
        raise HTTPException(status_code=409, detail="Conflicting active platform role assignment") from exc

    return {"user_account_id": str(body.user_account_id), "role_code": body.role_code, **assignment}


@router.post("/assignments/{assignment_id}/revoke")
async def revoke_platform_role(
    assignment_id: UUID,
    body: PlatformRoleRevocation,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    actor: Annotated[dict[str, Any], Depends(require_platform_permission("platform_access.manage"))],
) -> dict[str, Any]:
    async with session.begin():
        current = await session.execute(
            text(
                """
                SELECT upr.id, upr.user_account_id, r.role_code
                FROM user_platform_role upr
                JOIN platform_role r ON r.id=upr.role_id
                WHERE upr.id=:assignment_id
                  AND upr.assignment_status='active'
                FOR UPDATE OF upr
                """
            ),
            {"assignment_id": assignment_id},
        )
        assignment = current.mappings().one_or_none()
        if assignment is None:
            raise HTTPException(status_code=404, detail="Active platform role assignment not found")
        if assignment["role_code"] == "platform_access_manager":
            raise HTTPException(
                status_code=403,
                detail="The bootstrap platform access manager can only be changed out of band",
            )

        await session.execute(
            text(
                """
                UPDATE user_platform_role
                SET assignment_status='revoked',
                    revoked_by_account_id=:actor_id,
                    revoked_at=now(),
                    revoke_reason=:reason
                WHERE id=:assignment_id
                """
            ),
            {
                "actor_id": actor["id"],
                "reason": body.reason.strip(),
                "assignment_id": assignment_id,
            },
        )
        await session.execute(
            text(
                """
                INSERT INTO platform_audit_event
                    (actor_account_id,actor_type,action,resource_type,resource_id,
                     outcome,request_id,metadata)
                VALUES
                    (CAST(:actor_id AS uuid),'platform_operator','platform_access.revoke',
                     'user_platform_role',:resource_id,'success',:request_id,
                     CAST(:metadata AS jsonb))
                """
            ),
            {
                "actor_id": actor["id"],
                "resource_id": assignment_id,
                "request_id": request.headers.get("x-request-id"),
                "metadata": json.dumps(
                    {
                        "target_user_account_id": str(assignment["user_account_id"]),
                        "role_code": assignment["role_code"],
                        "reason": body.reason.strip(),
                    }
                ),
            },
        )

    return {"assignment_id": str(assignment_id), "status": "revoked"}
