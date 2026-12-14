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
    """
    Verify a Logto access token presented as a bearer credential.

    Logto signs API access tokens with the tenant signing key and sets ``aud``
    to the API resource indicator, while ID tokens carry the application client
    ID as ``aud``. Because both are JWTs signed by the same key, the audience
    check is what keeps an ID token from being replayed as an API credential;
    ``OIDC_AUDIENCE`` must therefore be the resource indicator, never the
    client ID.

    The algorithm allowlist accepts Logto's ES384 signing and keeps RS256 for
    the previous OIDC provider, so rolling back is a configuration change.
    """
    if not settings.oidc_issuer or not settings.oidc_audience:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Identity provider is not configured",
        )

    try:
        claims = jwt.decode(
            token,
            signing_key,
            algorithms=settings.oidc_signing_algorithms,
            audience=settings.oidc_audience,
            issuer=settings.oidc_issuer,
            options={"require": ["exp", "iat", "sub", "iss", "aud"]},
        )
    except (PyJWTError, TypeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid access token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    subject = claims.get("sub")
    if not isinstance(subject, str) or not subject or len(subject) > 255:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid access token subject",
            headers={"WWW-Authenticate": "Bearer"},
        )

    email = claims.get("email")
    if isinstance(email, str):
        email = email.strip() or None
    else:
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
    except (PyJWTError, ValueError, OSError, TypeError) as exc:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Unable to verify access token",
            headers={"WWW-Authenticate": "Bearer"},
        ) from exc

    return decode_identity_token(token, settings, signing_key)
