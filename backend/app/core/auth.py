from typing import Annotated, Any

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.identity import VerifiedIdentity, verify_identity_token
from app.db.session import get_db_session

bearer_scheme = HTTPBearer(auto_error=False)

async def get_verified_identity(
    credentials: Annotated[
        HTTPAuthorizationCredentials | None,
        Depends(bearer_scheme),
    ],
    settings: Annotated[Settings, Depends(get_settings)],
) -> VerifiedIdentity:
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Bearer identity token required",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return verify_identity_token(credentials.credentials, settings)


async def get_current_account(
    identity: Annotated[VerifiedIdentity, Depends(get_verified_identity)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> dict[str, Any]:
    provider_id = settings.oidc_provider_id

    try:
        async with session.begin():
            # Requests for the same external identity can arrive concurrently
            # (for example, the session bootstrap and initial workbench probes).
            # Serialize first-account creation for the same external identity.
            # Email is optional profile data and is never used as the login key.
            await session.execute(
                text(
                    "SELECT pg_advisory_xact_lock(hashtextextended(:identity_key, 0))"
                ),
                {"identity_key": f"{provider_id}:{identity.subject}"},
            )
            await session.execute(
                text(
                    """
                    INSERT INTO user_account
                        (identity_provider, subject_id, email, display_name)
                    VALUES
                        (:provider_id, :subject_id, :email, :display_name)
                    ON CONFLICT (identity_provider, subject_id) DO NOTHING
                    """
                ),
                {
                    "provider_id": provider_id,
                    "subject_id": identity.subject,
                    "email": identity.email if identity.email_verified else None,
                    "display_name": identity.display_name,
                },
            )
            result = await session.execute(
                text(
                    """
                    SELECT id::text AS id, email, display_name, account_status
                    FROM user_account
                    WHERE identity_provider = :provider_id
                      AND subject_id = :subject_id
                    """
                ),
                {"provider_id": provider_id, "subject_id": identity.subject},
            )
            account = result.mappings().one_or_none()
    except IntegrityError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Identity conflicts with an existing account; manual account linking is required",
        ) from exc

    if account is None:
        raise HTTPException(status_code=500, detail="Unable to resolve internal account")
    if account["account_status"] != "active":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Nomi account is not active",
        )

    return {
        "id": account["id"],
        "email": account["email"],
        "display_name": account["display_name"],
        "account_status": account["account_status"],
    }


def has_verified_email(identity: VerifiedIdentity) -> bool:
    """Compatibility metadata only; email verification is not an access gate."""

    return identity.email_verified is True and bool(identity.email)
