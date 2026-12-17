from __future__ import annotations

import json
import threading
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from uuid import uuid4

import jwt
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import Settings, get_settings
from app.main import create_app


@contextmanager
def local_jwks_server(public_key, kid: str, algorithm: str = "RS256"):
    if algorithm.startswith("ES"):
        jwk = json.loads(jwt.algorithms.ECAlgorithm.to_jwk(public_key))
    else:
        jwk = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(public_key))
    jwk.update({"kid": kid, "use": "sig", "alg": algorithm})
    payload = json.dumps({"keys": [jwk]}).encode()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path != "/.well-known/jwks.json":
                self.send_response(404)
                self.end_headers()
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

        def log_message(self, _format, *_args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_port}/.well-known/jwks.json"
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=3)


def make_signed_token(
    private_key,
    *,
    kid: str,
    issuer: str,
    audience: str,
    subject: str,
    algorithm: str = "RS256",
    email_verified: bool | None = True,
    include_email: bool = True,
) -> str:
    now = datetime.now(UTC)
    claims = {
        "iss": issuer,
        "aud": audience,
        "sub": subject,
        "iat": now,
        "exp": now + timedelta(minutes=5),
        "name": "Live JWKS CI User",
    }
    if include_email:
        claims["email"] = f"{subject}@example.test"
    if email_verified is not None:
        claims["email_verified"] = email_verified
    return jwt.encode(
        claims,
        private_key,
        algorithm=algorithm,
        headers={"kid": kid},
    )


def test_auth_me_uses_real_ephemeral_jwks_signature_issuer_and_audience() -> None:
    # The private signing key and issuer exist only inside this test process.
    signing_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    attacker_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    kid = f"nomi-ci-{uuid4().hex}"
    issuer = f"http://127.0.0.1/nomi-test-issuer/{uuid4().hex}"
    audience = f"nomi-api-{uuid4().hex}"
    provider_id = f"nomi_jwks_ci_{uuid4().hex}"
    subject = f"jwks-ci-{uuid4().hex}"
    concurrent_subject = f"jwks-concurrent-ci-{uuid4().hex}"

    with local_jwks_server(signing_key.public_key(), kid) as jwks_url:
        settings = Settings(
            _env_file=None,
            database_url=get_settings().database_url,
            oidc_provider_id=provider_id,
            oidc_issuer=issuer,
            oidc_audience=audience,
            oidc_jwks_url=jwks_url,
        )
        app = create_app()
        app.dependency_overrides[get_settings] = lambda: settings

        valid_token = make_signed_token(
            signing_key,
            kid=kid,
            issuer=issuer,
            audience=audience,
            subject=subject,
        )
        bad_signature = make_signed_token(
            attacker_key,
            kid=kid,
            issuer=issuer,
            audience=audience,
            subject=subject,
        )
        wrong_issuer = make_signed_token(
            signing_key,
            kid=kid,
            issuer=f"{issuer}/attacker",
            audience=audience,
            subject=subject,
        )
        wrong_audience = make_signed_token(
            signing_key,
            kid=kid,
            issuer=issuer,
            audience=f"{audience}-wrong",
            subject=subject,
        )
        concurrent_token = make_signed_token(
            signing_key,
            kid=kid,
            issuer=issuer,
            audience=audience,
            subject=concurrent_subject,
        )

        try:
            with TestClient(app) as client:
                missing = client.get("/api/v1/auth/me")
                forged = client.get(
                    "/api/v1/auth/me",
                    headers={"Authorization": f"Bearer {bad_signature}"},
                )
                issuer_mismatch = client.get(
                    "/api/v1/auth/me",
                    headers={"Authorization": f"Bearer {wrong_issuer}"},
                )
                audience_mismatch = client.get(
                    "/api/v1/auth/me",
                    headers={"Authorization": f"Bearer {wrong_audience}"},
                )
                accepted = client.get(
                    "/api/v1/auth/me",
                    headers={"Authorization": f"Bearer {valid_token}"},
                )
                repeated = client.get(
                    "/api/v1/auth/me",
                    headers={"Authorization": f"Bearer {valid_token}"},
                )

                barrier = threading.Barrier(8)

                def request_same_identity(_index: int):
                    barrier.wait(timeout=5)
                    return client.get(
                        "/api/v1/auth/me",
                        headers={"Authorization": f"Bearer {concurrent_token}"},
                    )

                with ThreadPoolExecutor(max_workers=8) as executor:
                    concurrent_responses = list(executor.map(request_same_identity, range(8)))

            assert missing.status_code == 401
            assert forged.status_code == 401
            assert issuer_mismatch.status_code == 401
            assert audience_mismatch.status_code == 401
            assert accepted.status_code == 200, accepted.text
            assert repeated.status_code == 200, repeated.text
            assert accepted.json()["id"] == repeated.json()["id"]
            assert accepted.json()["email"] == f"{subject}@example.test"
            assert accepted.json()["account_status"] == "active"
            assert all(response.status_code == 200 for response in concurrent_responses), [
                response.text for response in concurrent_responses if response.status_code != 200
            ]
            concurrent_account_ids = {response.json()["id"] for response in concurrent_responses}
            assert len(concurrent_account_ids) == 1
        finally:
            app.dependency_overrides.clear()
            engine = create_engine(settings.database_url.replace("+asyncpg", "+psycopg"))
            try:
                with engine.begin() as connection:
                    connection.execute(
                        text(
                            "DELETE FROM user_account "
                            "WHERE identity_provider = :provider_id "
                            "AND subject_id IN (:subject, :concurrent_subject)"
                        ),
                        {
                            "provider_id": provider_id,
                            "subject": subject,
                            "concurrent_subject": concurrent_subject,
                        },
                    )
            finally:
                engine.dispose()


def test_username_only_access_tokens_can_create_enterprises() -> None:
    # Real signed JWKS tokens with false/missing email claims and the default
    # Logto claim set must still authenticate and create enterprises. Email is
    # optional profile data, not an account or ownership requirement.
    signing_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    kid = f"nomi-claims-ci-{uuid4().hex}"
    issuer = f"http://127.0.0.1/claims-test-issuer/{uuid4().hex}"
    audience = f"nomi-api-claims-{uuid4().hex}"
    provider_id = f"nomi_claims_ci_{uuid4().hex}"
    suffix = uuid4().hex
    subjects = {
        "false": f"claims-false-{suffix}",
        "missing-claim": f"claims-missing-{suffix}",
        "default-token": f"claims-default-{suffix}",
    }

    with local_jwks_server(signing_key.public_key(), kid) as jwks_url:
        settings = Settings(
            _env_file=None,
            database_url=get_settings().database_url,
            oidc_provider_id=provider_id,
            oidc_issuer=issuer,
            oidc_audience=audience,
            oidc_jwks_url=jwks_url,
        )
        app = create_app()
        app.dependency_overrides[get_settings] = lambda: settings
        token_cases = {
            "false": (subjects["false"], {"email_verified": False, "include_email": True}),
            "missing-claim": (
                subjects["missing-claim"],
                {"email_verified": None, "include_email": True},
            ),
            "default-token": (
                subjects["default-token"],
                {"email_verified": None, "include_email": False},
            ),
        }
        tokens = {
            label: make_signed_token(
                signing_key,
                kid=kid,
                issuer=issuer,
                audience=audience,
                subject=subject,
                **options,
            )
            for label, (subject, options) in token_cases.items()
        }
        enterprise_names: list[str] = []
        account_ids: list[str] = []
        try:
            with TestClient(app) as client:
                for index, (label, token) in enumerate(tokens.items()):
                    headers = {"Authorization": f"Bearer {token}"}
                    me = client.get("/api/v1/auth/me", headers=headers)
                    assert me.status_code == 200, me.text
                    body = me.json()
                    account_ids.append(body["id"])
                    assert body["email"] is None, (label, body)
                    assert body["email_verified"] is False, (label, body)

                    name = f"JWKS 未验证企业 {suffix} {index}"
                    enterprise_names.append(name)
                    created = client.post(
                        "/api/v1/workbench/enterprises",
                        headers={**headers, "Idempotency-Key": f"jwks-{suffix}-{index}"},
                        json={
                            "legal_name": name,
                            "country_code": "CN",
                            "registration_authority": "CN-SAMR",
                            "registration_number": f"9133JWK{suffix.upper()}{index}",
                        },
                    )
                    assert created.status_code == 201, (label, created.text)
                    assert created.json()["legal_name"] == name, (label, created.json())

            engine = create_engine(settings.database_url.replace("+asyncpg", "+psycopg"))
            try:
                with engine.connect() as connection:
                    assert (
                        connection.execute(
                            text("SELECT count(*) FROM enterprise WHERE legal_name = ANY(:names)"),
                            {"names": enterprise_names},
                        ).scalar_one()
                        == len(enterprise_names)
                    )
                    for table, column in (
                        ("enterprise_registration", "created_by_account_id"),
                        ("enterprise_membership", "user_account_id"),
                        ("enterprise_membership_event", "target_account_id"),
                        ("platform_audit_event", "actor_account_id"),
                    ):
                        assert (
                            connection.execute(
                                text(
                                    f"SELECT count(*) FROM {table} "
                                    f"WHERE {column} = ANY(CAST(:ids AS uuid[]))"
                                ),
                                {"ids": account_ids},
                            ).scalar_one()
                            == len(account_ids)
                        ), table
            finally:
                engine.dispose()
        finally:
            app.dependency_overrides.clear()
            engine = create_engine(settings.database_url.replace("+asyncpg", "+psycopg"))
            try:
                with engine.begin() as connection:
                    connection.execute(
                        text(
                            """
                            DELETE FROM platform_audit_event
                            WHERE actor_account_id IN (
                                SELECT id FROM user_account
                                WHERE identity_provider = :provider_id
                                  AND subject_id = ANY(:subjects)
                            )
                            OR resource_id IN (
                                SELECT id FROM enterprise WHERE legal_name = ANY(:names)
                            )
                            OR metadata->>'enterprise_id' IN (
                                SELECT id::text FROM enterprise WHERE legal_name = ANY(:names)
                            )
                            """
                        ),
                        {
                            "provider_id": provider_id,
                            "subjects": list(subjects.values()),
                            "names": enterprise_names,
                        },
                    )
                    leaked_enterprises = [
                        row[0]
                        for row in connection.execute(
                            text("SELECT id::text FROM enterprise WHERE legal_name = ANY(:names)"),
                            {"names": enterprise_names},
                        )
                    ]
                    for enterprise_id in leaked_enterprises:
                        for table in (
                            "enterprise_registration",
                            "enterprise_membership_event",
                            "enterprise_membership",
                        ):
                            connection.execute(
                                text(
                                    f"DELETE FROM {table} "
                                    "WHERE enterprise_id = CAST(:id AS uuid)"
                                ),
                                {"id": enterprise_id},
                            )
                        connection.execute(
                            text("DELETE FROM enterprise WHERE id = CAST(:id AS uuid)"),
                            {"id": enterprise_id},
                        )
                    connection.execute(
                        text(
                            "DELETE FROM user_account "
                            "WHERE identity_provider = :provider_id "
                            "AND subject_id = ANY(:subjects)"
                        ),
                        {"provider_id": provider_id, "subjects": list(subjects.values())},
                    )
            finally:
                engine.dispose()


def test_auth_me_accepts_es384_access_token_from_jwks() -> None:
    # Logto signs API access tokens with ES384 on the tenant JWKS endpoint.
    signing_key = ec.generate_private_key(ec.SECP384R1())
    attacker_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    kid = f"nomi-logto-ci-{uuid4().hex}"
    issuer = f"http://127.0.0.1/logto-test-issuer/{uuid4().hex}/oidc"
    audience = f"http://127.0.0.1/nomi-api-ci-{uuid4().hex}"
    provider_id = f"logto_ci_{uuid4().hex}"
    subject = f"logto-ci-{uuid4().hex}"

    with local_jwks_server(signing_key.public_key(), kid, algorithm="ES384") as jwks_url:
        settings = Settings(
            _env_file=None,
            database_url=get_settings().database_url,
            oidc_provider_id=provider_id,
            oidc_issuer=issuer,
            oidc_audience=audience,
            oidc_jwks_url=jwks_url,
        )
        app = create_app()
        app.dependency_overrides[get_settings] = lambda: settings

        access_token = make_signed_token(
            signing_key,
            kid=kid,
            issuer=issuer,
            audience=audience,
            subject=subject,
            algorithm="ES384",
        )
        id_token_audience = make_signed_token(
            signing_key,
            kid=kid,
            issuer=issuer,
            audience=f"nomi-web-{uuid4().hex}",
            subject=subject,
            algorithm="ES384",
        )
        forged = make_signed_token(
            attacker_key,
            kid=kid,
            issuer=issuer,
            audience=audience,
            subject=subject,
        )

        try:
            with TestClient(app) as client:
                accepted = client.get(
                    "/api/v1/auth/me",
                    headers={"Authorization": f"Bearer {access_token}"},
                )
                id_token_rejected = client.get(
                    "/api/v1/auth/me",
                    headers={"Authorization": f"Bearer {id_token_audience}"},
                )
                forged_rejected = client.get(
                    "/api/v1/auth/me",
                    headers={"Authorization": f"Bearer {forged}"},
                )

            assert accepted.status_code == 200, accepted.text
            assert accepted.json()["email"] == f"{subject}@example.test"
            assert id_token_rejected.status_code == 401
            assert forged_rejected.status_code == 401
        finally:
            app.dependency_overrides.clear()
            engine = create_engine(settings.database_url.replace("+asyncpg", "+psycopg"))
            try:
                with engine.begin() as connection:
                    connection.execute(
                        text(
                            "DELETE FROM user_account "
                            "WHERE identity_provider = :provider_id AND subject_id = :subject"
                        ),
                        {"provider_id": provider_id, "subject": subject},
                    )
            finally:
                engine.dispose()
