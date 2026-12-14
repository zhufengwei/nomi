from datetime import UTC, datetime, timedelta
from uuid import uuid4

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import Settings, get_settings
from app.core.identity import VerifiedIdentity, decode_identity_token
from app.main import create_app

PRIVATE_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
PUBLIC_KEY = PRIVATE_KEY.public_key()
ES384_PRIVATE_KEY = ec.generate_private_key(ec.SECP384R1())
ES384_PUBLIC_KEY = ES384_PRIVATE_KEY.public_key()


def make_settings() -> Settings:
    return Settings(
        _env_file=None,
        oidc_issuer="https://identity.example.test/",
        oidc_audience="nomi-api",
        oidc_jwks_url="https://identity.example.test/.well-known/jwks.json",
    )


def make_token(
    *,
    issuer: str = "https://identity.example.test/",
    audience: str = "nomi-api",
    expires_delta: timedelta = timedelta(minutes=5),
) -> str:
    now = datetime.now(UTC)
    claims = {
        "iss": issuer,
        "aud": audience,
        "sub": "subject-123",
        "iat": now,
        "exp": now + expires_delta,
        "email": "verified@example.test",
        "email_verified": True,
        "name": "Nomi Test User",
    }
    return jwt.encode(claims, PRIVATE_KEY, algorithm="RS256")


def make_es384_token(
    *,
    issuer: str = "https://logto.example.test/oidc",
    audience: str = "https://api.example.test",
    expires_delta: timedelta = timedelta(minutes=5),
    email_verified: bool = True,
) -> str:
    now = datetime.now(UTC)
    claims = {
        "iss": issuer,
        "aud": audience,
        "sub": "logto-user-123",
        "iat": now,
        "exp": now + expires_delta,
        "client_id": "nomi-web",
        "scope": "openid profile email",
        "email": "logto@example.test",
        "email_verified": email_verified,
        "name": "Logto Test User",
    }
    return jwt.encode(claims, ES384_PRIVATE_KEY, algorithm="ES384")


def test_decode_logto_es384_access_token() -> None:
    settings = Settings(
        _env_file=None,
        oidc_issuer="https://logto.example.test/oidc",
        oidc_audience="https://api.example.test",
        oidc_jwks_url="https://logto.example.test/oidc/jwks",
    )

    identity = decode_identity_token(make_es384_token(), settings, ES384_PUBLIC_KEY)

    assert identity.subject == "logto-user-123"
    assert identity.email == "logto@example.test"
    assert identity.email_verified is True


def test_unverified_email_is_not_trusted() -> None:
    settings = Settings(
        _env_file=None,
        oidc_issuer="https://logto.example.test/oidc",
        oidc_audience="https://api.example.test",
    )

    identity = decode_identity_token(
        make_es384_token(email_verified=False),
        settings,
        ES384_PUBLIC_KEY,
    )

    assert identity.email_verified is False


def test_rejects_id_token_used_as_access_token() -> None:
    # An ID token has the client ID as its audience; the API resource audience
    # check must reject it even though the signature and issuer are valid.
    settings = Settings(
        _env_file=None,
        oidc_issuer="https://logto.example.test/oidc",
        oidc_audience="https://api.example.test",
    )

    with pytest.raises(HTTPException) as exc_info:
        decode_identity_token(
            make_es384_token(audience="nomi-web"),
            settings,
            ES384_PUBLIC_KEY,
        )

    assert exc_info.value.status_code == 401


def test_decode_verified_identity_token() -> None:
    identity = decode_identity_token(make_token(), make_settings(), PUBLIC_KEY)

    assert identity.issuer == "https://identity.example.test/"
    assert identity.subject == "subject-123"
    assert identity.email == "verified@example.test"
    assert identity.email_verified is True
    assert identity.display_name == "Nomi Test User"


@pytest.mark.parametrize(
    ("token", "settings"),
    [
        (make_token(audience="another-api"), make_settings()),
        (make_token(issuer="https://attacker.example.test/"), make_settings()),
        (make_token(expires_delta=timedelta(seconds=-10)), make_settings()),
    ],
)
def test_rejects_wrong_audience_issuer_or_expired_token(
    token: str,
    settings: Settings,
) -> None:
    with pytest.raises(HTTPException) as exc_info:
        decode_identity_token(token, settings, PUBLIC_KEY)

    assert exc_info.value.status_code == 401


def test_rejects_unconfigured_identity_provider() -> None:
    settings = Settings(_env_file=None)

    with pytest.raises(HTTPException) as exc_info:
        decode_identity_token(make_token(), settings, PUBLIC_KEY)

    assert exc_info.value.status_code == 503


def test_account_endpoint_rejects_missing_bearer_token() -> None:
    with TestClient(create_app()) as client:
        response = client.get("/api/v1/auth/me")

    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"


def test_verified_identity_resolves_to_one_internal_account(monkeypatch) -> None:
    subject = f"ci-{uuid4()}"
    provider_id = get_settings().oidc_provider_id
    email = f"{subject}@example.test"
    monkeypatch.setattr(
        "app.core.auth.verify_identity_token",
        lambda token, settings: VerifiedIdentity(
            issuer="https://identity.example.test/",
            subject=subject,
            email=email,
            email_verified=True,
            display_name="CI Identity",
        ),
    )

    try:
        with TestClient(create_app()) as client:
            first = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer test-token"})
            second = client.get("/api/v1/auth/me", headers={"Authorization": "Bearer test-token"})

        assert first.status_code == 200
        assert second.status_code == 200
        assert first.json()["id"] == second.json()["id"]
        assert first.json()["email"] == email
        assert first.json()["account_status"] == "active"
    finally:
        engine = create_engine(get_settings().database_url.replace("+asyncpg", "+psycopg"))
        with engine.begin() as connection:
            connection.execute(
                text(
                    "DELETE FROM user_account "
                    "WHERE identity_provider = :provider_id AND subject_id = :subject"
                ),
                {"provider_id": provider_id, "subject": subject},
            )
        engine.dispose()
