from typing import Annotated

from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_account, get_verified_identity, has_verified_email
from app.core.identity import VerifiedIdentity
from app.db.session import get_db_session

router = APIRouter()


@router.get("/health", tags=["health"])
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/health/db", tags=["health"])
async def database_health(
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, str]:
    await session.execute(text("SELECT 1"))
    return {"status": "ok", "database": "connected"}


@router.get("/auth/me", tags=["identity"])
async def current_account(
    account: Annotated[dict[str, str | None], Depends(get_current_account)],
    identity: Annotated[VerifiedIdentity, Depends(get_verified_identity)],
) -> dict[str, object]:
    # `email_verified` reflects the freshly verified signed access token, not
    # browser-reported state. Login stays allowed when false; boundaries such
    # as enterprise creation enforce it server-side.
    return {**account, "email_verified": has_verified_email(identity)}
