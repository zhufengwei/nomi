from dataclasses import dataclass
from functools import lru_cache
from typing import Any

import jwt
from fastapi import HTTPException, status
from jwt import PyJWKClient, PyJWTError

from app.core.config import Settings


@dataclass(frozen=True)
class VerifiedIdentity:
    issuer: str
    subject: str
    email: str | None
    email_verified: bool
    display_name: str | None


def decode_identity_token(
    token: str,
    settings: Settings,
    signing_key: Any,
) -> VerifiedIdentity:
    if not settings.oidc_issuer or not settings.oidc_audience:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Identity provider is not configured",
        )

    try:
        claims = jwt.decode(
            token,
            signing_key,
            algorithms=["RS256"],
            audience=settings.oidc_audience,
            issuer=settings.oidc_issuer,
            options={"require": ["exp", "iat", "sub", "iss", "aud"]},
        )
    except PyJWTError as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid identity token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject or len(subject) > 255:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid identity subject",
            headers={"WWW-Authenticate": "Bearer"},
        )

    email = claims.get("email")
    if not isinstance(email, str) or not email.strip():
        email = None

    display_name = claims.get("name")
    if not isinstance(display_name, str) or not display_name.strip():
        display_name = None

    return VerifiedIdentity(
        issuer=settings.oidc_issuer,
        subject=subject,
        email=email,
        email_verified=claims.get("email_verified") is True,
        display_name=display_name,
    )


@lru_cache(maxsize=4)
def get_jwks_client(jwks_url: str) -> PyJWKClient:
    return PyJWKClient(jwks_url, cache_keys=True)


def verify_identity_token(token: str, settings: Settings) -> VerifiedIdentity:
    if not settings.oidc_issuer or not settings.oidc_audience or not settings.oidc_jwks_url:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Identity provider is not configured",
        )

    try:
        signing_key = get_jwks_client(settings.oidc_jwks_url).get_signing_key_from_jwt(token).key
    except (PyJWTError, ValueError, OSError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unable to verify identity token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    return decode_identity_token(token, settings, signing_key)
