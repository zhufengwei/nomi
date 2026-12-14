import json
import re
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_account
from app.core.enterprise_access import find_active_enterprise_membership_role
from app.db.session import get_db_session

router = APIRouter(prefix="/workbench", tags=["enterprise-members"])


class MemberInvitationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    email: str = Field(min_length=5, max_length=320)
    membership_role: Literal["admin", "editor", "viewer"] = "editor"

    @field_validator("email")
    @classmethod
    def normalize_email(cls, value: str) -> str:
        normalized = value.strip().lower()
        if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", normalized):
            raise ValueError("A valid email address is required")
        return normalized


class MemberUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    membership_role: Literal["owner", "admin", "editor", "viewer"] | None = None
    membership_status: Literal["active", "suspended", "revoked"] | None = None

    @model_validator(mode="after")
    def require_change(self):
        if self.membership_role is None and self.membership_status is None:
            raise ValueError("At least one membership field must be provided")
        return self


async def _record_membership_event(
    session: AsyncSession,
    *,
    enterprise_id: UUID,
    membership_id: str,
    target_account_id: str,
    actor_account_id: str,
    action: str,
    old_role: str | None = None,
    new_role: str | None = None,
    old_status: str | None = None,
    new_status: str | None = None,
) -> None:
    await session.execute(
        text(
            """
            INSERT INTO enterprise_membership_event
                (enterprise_id, membership_id, target_account_id, actor_account_id,
                 action, old_role, new_role, old_status, new_status)
            VALUES
                (:enterprise_id, CAST(:membership_id AS uuid),
                 CAST(:target_account_id AS uuid), CAST(:actor_account_id AS uuid),
                 :action, :old_role, :new_role, :old_status, :new_status)
            """
        ),
        {
            "enterprise_id": enterprise_id,
            "membership_id": membership_id,
            "target_account_id": target_account_id,
            "actor_account_id": actor_account_id,
            "action": action,
            "old_role": old_role,
            "new_role": new_role,
            "old_status": old_status,
            "new_status": new_status,
        },
    )


async def _membership_role(
    session: AsyncSession,
    account_id: str,
    enterprise_id: UUID,
) -> str:
    role = await find_active_enterprise_membership_role(session, account_id, enterprise_id)
    if role is None:
        raise HTTPException(status_code=403, detail="Active enterprise membership required")
    return role


async def _require_manager(
    session: AsyncSession,
    account_id: str,
    enterprise_id: UUID,
) -> str:
    role = await _membership_role(session, account_id, enterprise_id)
    if role not in {"owner", "admin"}:
        raise HTTPException(status_code=403, detail="Enterprise owner or admin required")
    return role


@router.get("/members")
async def list_enterprise_members(
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _membership_role(session, account["id"], enterprise_id)
    result = await session.execute(
        text(
            """
            SELECT m.id::text AS membership_id, m.user_account_id::text AS user_account_id,
                   u.email, u.display_name, m.membership_role, m.membership_status,
                   m.invited_by::text AS invited_by_account_id,
                   inviter.display_name AS invited_by_name,
                   m.joined_at, m.ended_at, m.created_at
            FROM enterprise_membership m
            JOIN user_account u ON u.id = m.user_account_id
            LEFT JOIN user_account inviter ON inviter.id = m.invited_by
            WHERE m.enterprise_id = :enterprise_id
            ORDER BY
                CASE m.membership_status
                    WHEN 'active' THEN 0
                    WHEN 'invited' THEN 1
                    WHEN 'suspended' THEN 2
                    ELSE 3
                END,
                m.membership_role,
                u.display_name NULLS LAST,
                u.email
            """
        ),
        {"enterprise_id": enterprise_id},
    )
    return {"items": [dict(row) for row in result.mappings().all()]}


@router.post("/members/invitations", status_code=status.HTTP_201_CREATED)
async def invite_enterprise_member(
    payload: MemberInvitationCreate,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    manager_role = await _require_manager(session, account["id"], payload.enterprise_id)
    if manager_role == "admin" and payload.membership_role == "admin":
        raise HTTPException(
            status_code=403,
            detail="Only an owner may invite an admin member",
        )
    target = await session.execute(
        text(
            """
            SELECT id::text AS user_account_id, email, display_name, account_status
            FROM user_account
            WHERE lower(email) = :email
            """
        ),
        {"email": payload.email},
    )
    invitee = target.mappings().one_or_none()
    if invitee is None or invitee["account_status"] != "active":
        raise HTTPException(
            status_code=404,
            detail="Invitee must first create an active NOMI account with this verified email",
        )
    if invitee["user_account_id"] == account["id"]:
        raise HTTPException(status_code=422, detail="You cannot invite your own account")
    active = await session.execute(
        text(
            """
            SELECT 1 FROM enterprise_membership
            WHERE enterprise_id = :enterprise_id
              AND user_account_id = CAST(:user_account_id AS uuid)
              AND membership_status = 'active'
            LIMIT 1
            """
        ),
        {"enterprise_id": payload.enterprise_id, "user_account_id": invitee["user_account_id"]},
    )
    if active.scalar_one_or_none() is not None:
        raise HTTPException(status_code=409, detail="This account is already an active member")
    pending = await session.execute(
        text(
            """
            SELECT 1 FROM enterprise_membership
            WHERE enterprise_id = :enterprise_id
              AND user_account_id = CAST(:user_account_id AS uuid)
              AND membership_status = 'invited'
            LIMIT 1
            """
        ),
        {"enterprise_id": payload.enterprise_id, "user_account_id": invitee["user_account_id"]},
    )
    if pending.scalar_one_or_none() is not None:
        raise HTTPException(status_code=409, detail="A pending invitation already exists")
    await session.commit()
    async with session.begin():
        manager_role = await _require_manager(session, account["id"], payload.enterprise_id)
        enterprise_lock = await session.execute(
            text("SELECT id FROM enterprise WHERE id = :enterprise_id FOR UPDATE"),
            {"enterprise_id": payload.enterprise_id},
        )
        if enterprise_lock.scalar_one_or_none() is None:
            raise HTTPException(status_code=404, detail="Enterprise not found")
        # Re-check after acquiring the enterprise lock so a concurrent demotion
        # cannot leave a stale owner/admin authorization in this transaction.
        manager_role = await _require_manager(session, account["id"], payload.enterprise_id)
        if manager_role == "admin" and payload.membership_role == "admin":
            raise HTTPException(status_code=403, detail="Only an owner may invite an admin member")
        await session.execute(
            text("SELECT id FROM user_account WHERE id = CAST(:id AS uuid) FOR UPDATE"),
            {"id": invitee["user_account_id"]},
        )
        active = await session.execute(
            text(
                """
                SELECT 1 FROM enterprise_membership
                WHERE enterprise_id = :enterprise_id
                  AND user_account_id = CAST(:user_account_id AS uuid)
                  AND membership_status = 'active'
                LIMIT 1
                """
            ),
            {"enterprise_id": payload.enterprise_id, "user_account_id": invitee["user_account_id"]},
        )
        if active.scalar_one_or_none() is not None:
            raise HTTPException(status_code=409, detail="This account is already an active member")
        pending = await session.execute(
            text(
                """
                SELECT 1 FROM enterprise_membership
                WHERE enterprise_id = :enterprise_id
                  AND user_account_id = CAST(:user_account_id AS uuid)
                  AND membership_status = 'invited'
                LIMIT 1
                """
            ),
            {"enterprise_id": payload.enterprise_id, "user_account_id": invitee["user_account_id"]},
        )
        if pending.scalar_one_or_none() is not None:
            raise HTTPException(status_code=409, detail="A pending invitation already exists")
        result = await session.execute(
            text(
                """
                INSERT INTO enterprise_membership
                    (user_account_id, enterprise_id, membership_role, membership_status, invited_by)
                VALUES
                    (CAST(:user_account_id AS uuid), :enterprise_id, :membership_role,
                     'invited', CAST(:invited_by AS uuid))
                RETURNING id::text AS membership_id, user_account_id::text AS user_account_id,
                          membership_role, membership_status, created_at
                """
            ),
            {
                "user_account_id": invitee["user_account_id"],
                "enterprise_id": payload.enterprise_id,
                "membership_role": payload.membership_role,
                "invited_by": account["id"],
            },
        )
        invitation = dict(result.mappings().one())
        await _record_membership_event(
            session,
            enterprise_id=payload.enterprise_id,
            membership_id=invitation["membership_id"],
            target_account_id=invitation["user_account_id"],
            actor_account_id=account["id"],
            action="invited",
            new_role=invitation["membership_role"],
            new_status=invitation["membership_status"],
        )
        return {**invitation, "email": invitee["email"]}


@router.post("/members/invitations/{membership_id}/revoke")
async def revoke_enterprise_member_invitation(
    membership_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_manager(session, account["id"], enterprise_id)
    await session.commit()
    async with session.begin():
        manager_role = await _require_manager(session, account["id"], enterprise_id)
        enterprise_lock = await session.execute(
            text("SELECT id FROM enterprise WHERE id = :enterprise_id FOR UPDATE"),
            {"enterprise_id": enterprise_id},
        )
        if enterprise_lock.scalar_one_or_none() is None:
            raise HTTPException(status_code=404, detail="Enterprise not found")
        manager_role = await _require_manager(session, account["id"], enterprise_id)
        invitation_result = await session.execute(
            text(
                """
                SELECT id, user_account_id, membership_role, membership_status
                FROM enterprise_membership
                WHERE id = :membership_id AND enterprise_id = :enterprise_id
                FOR UPDATE
                """
            ),
            {"membership_id": membership_id, "enterprise_id": enterprise_id},
        )
        invitation = invitation_result.mappings().one_or_none()
        if invitation is None or invitation["membership_status"] != "invited":
            raise HTTPException(status_code=404, detail="Pending invitation not found")
        if manager_role == "admin" and invitation["membership_role"] in {"owner", "admin"}:
            raise HTTPException(status_code=403, detail="Only an owner may revoke admin invitations")
        result = await session.execute(
            text(
                """
                UPDATE enterprise_membership
                SET membership_status = 'revoked', ended_at = now(), revoked_at = now()
                WHERE id = :membership_id AND membership_status = 'invited'
                RETURNING id::text AS membership_id, membership_status, ended_at
                """
            ),
            {"membership_id": membership_id},
        )
        revoked = dict(result.mappings().one())
        await _record_membership_event(
            session,
            enterprise_id=enterprise_id,
            membership_id=revoked["membership_id"],
            target_account_id=str(invitation["user_account_id"]),
            actor_account_id=account["id"],
            action="revoked",
            old_role=invitation["membership_role"],
            new_role=invitation["membership_role"],
            old_status="invited",
            new_status="revoked",
        )
        return revoked


@router.get("/member-invitations")
async def list_my_member_invitations(
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    result = await session.execute(
        text(
            """
            SELECT m.id::text AS membership_id, m.enterprise_id::text AS enterprise_id,
                   e.legal_name AS enterprise_name, m.membership_role,
                   inviter.display_name AS invited_by_name, m.created_at
            FROM enterprise_membership m
            JOIN enterprise e ON e.id = m.enterprise_id
            LEFT JOIN user_account inviter ON inviter.id = m.invited_by
            WHERE m.user_account_id = CAST(:account_id AS uuid)
              AND m.membership_status = 'invited'
              AND e.record_status = 'active'
            ORDER BY m.created_at DESC
            """
        ),
        {"account_id": account["id"]},
    )
    return {"items": [dict(row) for row in result.mappings().all()]}


@router.post("/member-invitations/{membership_id}/accept")
async def accept_member_invitation(
    membership_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await session.commit()
    async with session.begin():
        result = await session.execute(
            text(
                """
                UPDATE enterprise_membership em
                SET membership_status = 'active', joined_at = now(), ended_at = NULL
                FROM enterprise e
                WHERE em.id = :membership_id
                  AND e.id = em.enterprise_id
                  AND em.user_account_id = CAST(:account_id AS uuid)
                  AND em.membership_status = 'invited'
                  AND e.record_status = 'active'
                RETURNING em.id::text AS membership_id,
                          em.enterprise_id::text AS enterprise_id,
                          em.membership_role, em.membership_status, em.joined_at
                """
            ),
            {"membership_id": membership_id, "account_id": account["id"]},
        )
        row = result.mappings().one_or_none()
        if row is None:
            raise HTTPException(status_code=404, detail="Pending invitation not found")
        accepted = dict(row)
        await _record_membership_event(
            session,
            enterprise_id=UUID(accepted["enterprise_id"]),
            membership_id=accepted["membership_id"],
            target_account_id=account["id"],
            actor_account_id=account["id"],
            action="accepted",
            old_role=accepted["membership_role"],
            new_role=accepted["membership_role"],
            old_status="invited",
            new_status="active",
        )
        return accepted


@router.post("/member-invitations/{membership_id}/decline")
async def decline_member_invitation(
    membership_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await session.commit()
    async with session.begin():
        result = await session.execute(
            text(
                """
                UPDATE enterprise_membership
                SET membership_status = 'revoked', ended_at = now(), revoked_at = now()
                WHERE id = :membership_id
                  AND user_account_id = CAST(:account_id AS uuid)
                  AND membership_status = 'invited'
                RETURNING id::text AS membership_id, enterprise_id::text AS enterprise_id,
                          user_account_id::text AS user_account_id, membership_role,
                          membership_status, ended_at
                """
            ),
            {"membership_id": membership_id, "account_id": account["id"]},
        )
        row = result.mappings().one_or_none()
        if row is None:
            raise HTTPException(status_code=404, detail="Pending invitation not found")
        declined = dict(row)
        await _record_membership_event(
            session,
            enterprise_id=UUID(declined["enterprise_id"]),
            membership_id=declined["membership_id"],
            target_account_id=declined["user_account_id"],
            actor_account_id=account["id"],
            action="declined",
            old_role=declined["membership_role"],
            new_role=declined["membership_role"],
            old_status="invited",
            new_status="revoked",
        )
        return declined


@router.patch("/members/{membership_id}")
async def update_enterprise_member(
    membership_id: UUID,
    enterprise_id: UUID,
    payload: MemberUpdate,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    actor_role = await _require_manager(session, account["id"], enterprise_id)
    await session.commit()
    async with session.begin():
        actor_role = await _require_manager(session, account["id"], enterprise_id)
        # Serialize membership changes for this enterprise. Without this lock,
        # two owners could concurrently demote themselves after each sees the other
        # as the remaining active owner, leaving the enterprise without an owner.
        enterprise_lock = await session.execute(
            text("SELECT id FROM enterprise WHERE id = :enterprise_id FOR UPDATE"),
            {"enterprise_id": enterprise_id},
        )
        if enterprise_lock.scalar_one_or_none() is None:
            raise HTTPException(status_code=404, detail="Enterprise not found")
        actor_role = await _require_manager(session, account["id"], enterprise_id)
        result = await session.execute(
            text(
                """
                SELECT id, user_account_id, membership_role, membership_status
                FROM enterprise_membership
                WHERE id = :membership_id AND enterprise_id = :enterprise_id
                FOR UPDATE
                """
            ),
            {"membership_id": membership_id, "enterprise_id": enterprise_id},
        )
        member = result.mappings().one_or_none()
        if member is None:
            raise HTTPException(status_code=404, detail="Enterprise member not found")
        is_self = str(member["user_account_id"]) == account["id"]
        if is_self and actor_role != "owner":
            raise HTTPException(status_code=409, detail="Admins cannot change their own membership")
        desired_role = payload.membership_role or member["membership_role"]
        desired_status = payload.membership_status or member["membership_status"]
        if actor_role == "admin" and (
            member["membership_role"] in {"owner", "admin"}
            or desired_role in {"owner", "admin"}
        ):
            raise HTTPException(status_code=403, detail="Only an owner may manage owner/admin members")
        if desired_role == "owner" and actor_role != "owner":
            raise HTTPException(status_code=403, detail="Only an owner may assign the owner role")
        if member["membership_status"] == "invited":
            raise HTTPException(status_code=409, detail="Pending invitations must be accepted or declined")
        if member["membership_status"] == "revoked" and desired_status == "active":
            raise HTTPException(status_code=409, detail="Revoked members must be invited again")
        if member["membership_role"] == "owner" and (
            desired_role != "owner" or desired_status != "active"
        ):
            owners = await session.execute(
                text(
                    """
                    SELECT count(*) FROM enterprise_membership
                    WHERE enterprise_id = :enterprise_id
                      AND membership_role = 'owner'
                      AND membership_status = 'active'
                      AND id <> :membership_id
                    """
                ),
                {"enterprise_id": enterprise_id, "membership_id": membership_id},
            )
            if owners.scalar_one() == 0:
                raise HTTPException(status_code=409, detail="The last active owner cannot be removed or demoted")
        result = await session.execute(
            text(
                """
                UPDATE enterprise_membership
                SET membership_role = :membership_role,
                    membership_status = :membership_status,
                    joined_at = CASE
                        WHEN CAST(:membership_status AS varchar) = 'active' THEN COALESCE(joined_at, now())
                        ELSE joined_at
                    END,
                    ended_at = CASE
                        WHEN CAST(:membership_status AS varchar) = 'active' THEN NULL
                        WHEN CAST(:membership_status AS varchar) = 'revoked' THEN COALESCE(ended_at, now())
                        ELSE ended_at
                    END,
                    suspended_at = CASE
                        WHEN CAST(:membership_status AS varchar) = 'suspended'
                        THEN COALESCE(suspended_at, now())
                        WHEN CAST(:membership_status AS varchar) = 'active' THEN NULL
                        ELSE suspended_at
                    END,
                    revoked_at = CASE
                        WHEN CAST(:membership_status AS varchar) = 'revoked'
                        THEN COALESCE(revoked_at, now())
                        ELSE revoked_at
                    END
                WHERE id = :membership_id
                RETURNING id::text AS membership_id, user_account_id::text AS user_account_id,
                          membership_role, membership_status, joined_at, ended_at
                """
            ),
            {
                "membership_id": membership_id,
                "membership_role": desired_role,
                "membership_status": desired_status,
            },
        )
        updated = dict(result.mappings().one())
        if desired_role != member["membership_role"]:
            await _record_membership_event(
                session,
                enterprise_id=enterprise_id,
                membership_id=updated["membership_id"],
                target_account_id=updated["user_account_id"],
                actor_account_id=account["id"],
                action="role_changed",
                old_role=member["membership_role"],
                new_role=desired_role,
                old_status=member["membership_status"],
                new_status=desired_status,
            )
        if desired_status != member["membership_status"]:
            await _record_membership_event(
                session,
                enterprise_id=enterprise_id,
                membership_id=updated["membership_id"],
                target_account_id=updated["user_account_id"],
                actor_account_id=account["id"],
                action="status_changed",
                old_role=member["membership_role"],
                new_role=desired_role,
                old_status=member["membership_status"],
                new_status=desired_status,
            )
        if (
            member["membership_role"] == "owner"
            or desired_role == "owner"
        ) and (
            desired_role != member["membership_role"]
            or desired_status != member["membership_status"]
        ):
            await session.execute(
                text(
                    """
                    INSERT INTO platform_audit_event
                        (actor_account_id, actor_type, action, resource_type,
                         resource_id, outcome, metadata)
                    VALUES
                        (CAST(:actor_id AS uuid), 'enterprise_user',
                         'enterprise.ownership.changed', 'enterprise',
                         :enterprise_id, 'success', CAST(:metadata AS jsonb))
                    """
                ),
                {
                    "actor_id": account["id"],
                    "enterprise_id": enterprise_id,
                    "metadata": json.dumps(
                        {
                            "enterprise_id": str(enterprise_id),
                            "change": "ownership_role_or_status_changed",
                            "target_account_id": updated["user_account_id"],
                            "old_role": member["membership_role"],
                            "new_role": desired_role,
                            "old_status": member["membership_status"],
                            "new_status": desired_status,
                            "reason": "workbench_member_update",
                        }
                    ),
                },
            )
        return updated
