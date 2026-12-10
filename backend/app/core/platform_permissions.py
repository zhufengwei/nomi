"""Database-backed authorization for internal platform operations.

OIDC identity establishes the account only. Current platform grants establish
authorization; token claims and enterprise memberships are never consulted.
"""
from collections.abc import Callable
from typing import Annotated, Any

from fastapi import Depends, HTTPException, status
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_account
from app.db.session import get_db_session


def require_platform_permission(permission_code: str) -> Callable[..., Any]:
    """Return a dependency that requires a currently active global permission grant."""

    async def permission_dependency(
        session: Annotated[AsyncSession, Depends(get_db_session)],
        account: Annotated[dict[str, Any], Depends(get_current_account)],
    ) -> dict[str, Any]:
        result = await session.execute(
            text(
                """
                SELECT 1
                FROM user_platform_role upr
                JOIN platform_role r ON r.id = upr.role_id
                JOIN platform_role_permission rp ON rp.role_id = r.id
                JOIN platform_permission p ON p.id = rp.permission_id
                WHERE upr.user_account_id = CAST(:account_id AS uuid)
                  AND upr.assignment_status = 'active'
                  AND (upr.expires_at IS NULL OR upr.expires_at > now())
                  AND upr.scope_type = 'global'
                  AND r.role_status = 'active'
                  AND p.permission_code = :permission_code
                LIMIT 1
                """
            ),
            {"account_id": account["id"], "permission_code": permission_code},
        )
        await session.commit()
        if result.scalar_one_or_none() is None:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="Required platform permission is not assigned",
            )
        return account

    return permission_dependency
