"""Central enterprise-membership authorization helpers.

Every workbench and supplier route that authorizes access through enterprise
membership must use these helpers so that an archived enterprise
(``enterprise.record_status = 'archived'``) is consistently treated as
inaccessible, even when the caller still holds an active membership row and
knows the enterprise UUID.

Archiving never deletes or revokes membership rows; it only suspends access
through this authorization boundary.
"""

from uuid import UUID

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession


async def find_active_enterprise_membership_role(
    session: AsyncSession,
    account_id: str,
    enterprise_id: UUID,
) -> str | None:
    """Return the caller's active membership role on an active enterprise.

    Returns ``None`` when the account has no active membership, or when the
    enterprise is archived (or otherwise not active). Callers keep their own
    HTTP error messages and status codes.
    """
    result = await session.execute(
        text(
            """
            SELECT em.membership_role
            FROM enterprise_membership em
            JOIN enterprise e ON e.id = em.enterprise_id
            WHERE em.user_account_id = CAST(:account_id AS uuid)
              AND em.enterprise_id = :enterprise_id
              AND em.membership_status = 'active'
              AND e.record_status = 'active'
            """
        ),
        {"account_id": account_id, "enterprise_id": enterprise_id},
    )
    return result.scalar_one_or_none()


async def find_active_enterprise_membership_identity(
    session: AsyncSession,
    account_id: str,
    enterprise_id: UUID,
) -> dict[str, str] | None:
    """Return ``membership_id`` and ``membership_role`` for an active enterprise."""
    result = await session.execute(
        text(
            """
            SELECT em.id::text AS membership_id, em.membership_role
            FROM enterprise_membership em
            JOIN enterprise e ON e.id = em.enterprise_id
            WHERE em.user_account_id = CAST(:account_id AS uuid)
              AND em.enterprise_id = :enterprise_id
              AND em.membership_status = 'active'
              AND e.record_status = 'active'
            """
        ),
        {"account_id": account_id, "enterprise_id": enterprise_id},
    )
    row = result.mappings().one_or_none()
    return dict(row) if row is not None else None


async def get_enterprise_review_status(
    session: AsyncSession,
    enterprise_id: UUID,
) -> str | None:
    """Return the self-service registration review status, or ``None``.

    ``None`` means the enterprise predates self-service onboarding (seeded or
    provisioned out of band); such enterprises are not gated by registration
    review. ``pending_review`` enterprises may use internal workbench features
    but not external-facing platform disclosure.
    """
    result = await session.execute(
        text(
            """
            SELECT review_status
            FROM enterprise_registration
            WHERE enterprise_id = :enterprise_id
            """
        ),
        {"enterprise_id": enterprise_id},
    )
    return result.scalar_one_or_none()
