"""PG16 integration tests for the enterprise upload lifecycle (Issue #7).

Covers the shared upload-session intent, canonical scan state, version-only scan
jobs, product media, file center, legacy supplier attachment regression, and
fail-closed behaviour when no scanner provider is configured.
"""

import hashlib
import hmac
import json
import time
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Engine

from app.core.config import get_settings
from app.core.identity import VerifiedIdentity
from app.main import create_app
from app.storage.local import LocalPrivateStorage

PROVIDER_ID = "nomi_lifecycle_test_scanner"
WEBHOOK_SECRET = "nomi-lifecycle-test-webhook-secret-32bytes!"
CALLBACK_PATH = f"/api/v1/internal/scanner/{PROVIDER_ID}/callback"

PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
    b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
    b"\x00\x00\x00\rIDATx\x9cc\xfc\xcf\xc0\xf0\x1f\x00\x05\x00\x01\xff"
    b"\x89\x99=\x1d"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)
PDF_BYTES = b"%PDF-1.7\nNomi lifecycle test document\n"


class LifecycleEnv:
    def __init__(self, engine: Engine, client: TestClient, settings: Any) -> None:
        self.engine = engine
        self.client = client
        self.settings = settings
        self.storage = LocalPrivateStorage(settings.private_storage_root)
        self.account_ids: list[UUID] = []
        self.enterprise_ids: list[UUID] = []
        self._accounts: dict[str, dict[str, Any]] = {}

    def account(self, token: str) -> dict[str, Any]:
        if token not in self._accounts:
            response = self.client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {token}"},
            )
            assert response.status_code == 200, response.text
            account = response.json()
            self.account_ids.append(UUID(account["id"]))
            self._accounts[token] = {
                "id": account["id"],
                "headers": {"Authorization": f"Bearer {token}"},
            }
        return self._accounts[token]

    def create_enterprise(
        self,
        name: str,
        memberships: dict[str, str] | None = None,
    ) -> UUID:
        with self.engine.begin() as connection:
            enterprise_id = connection.execute(
                text(
                    """
                    INSERT INTO enterprise (legal_name, country_code)
                    VALUES (:name, 'CN')
                    RETURNING id
                    """
                ),
                {"name": name},
            ).scalar_one()
            for token, role in (memberships or {}).items():
                account = self.account(token)
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_membership
                            (user_account_id, enterprise_id, membership_role,
                             membership_status, joined_at)
                        VALUES
                            (CAST(:account_id AS uuid), :enterprise_id, :role,
                             'active', now())
                        """
                    ),
                    {
                        "account_id": account["id"],
                        "enterprise_id": enterprise_id,
                        "role": role,
                    },
                )
        self.enterprise_ids.append(enterprise_id)
        return enterprise_id

    def create_product(self, enterprise_id: UUID, name: str = "Lifecycle Product") -> UUID:
        with self.engine.begin() as connection:
            product_id = connection.execute(
                text(
                    """
                    INSERT INTO product (enterprise_id, product_name)
                    VALUES (:enterprise_id, :name)
                    RETURNING id
                    """
                ),
                {"enterprise_id": enterprise_id, "name": name},
            ).scalar_one()
        return product_id

    def create_model_and_variant(self, product_id: UUID) -> tuple[UUID, UUID]:
        with self.engine.begin() as connection:
            model_id = connection.execute(
                text(
                    """
                    INSERT INTO product_model (product_id, model_name)
                    VALUES (:product_id, 'Lifecycle Model')
                    RETURNING id
                    """
                ),
                {"product_id": product_id},
            ).scalar_one()
            variant_id = connection.execute(
                text(
                    """
                    INSERT INTO product_variant (model_id, product_id, variant_name)
                    VALUES (:model_id, :product_id, 'Lifecycle Variant')
                    RETURNING id
                    """
                ),
                {"model_id": model_id, "product_id": product_id},
            ).scalar_one()
        return model_id, variant_id

    def create_application(
        self,
        *,
        applicant_account_id: str,
        status: str,
        enterprise_id: UUID | None = None,
    ) -> UUID:
        with self.engine.begin() as connection:
            application_id = connection.execute(
                text(
                    """
                    INSERT INTO supplier_application
                        (applicant_account_id, application_kind, enterprise_id, status)
                    VALUES
                        (CAST(:applicant AS uuid), 'new_supplier', :enterprise_id, :status)
                    RETURNING id
                    """
                ),
                {
                    "applicant": applicant_account_id,
                    "enterprise_id": enterprise_id,
                    "status": status,
                },
            ).scalar_one()
        return application_id

    def claim_job_for_version(self, version_id: UUID) -> dict[str, Any]:
        with self.engine.begin() as connection:
            rows = connection.execute(
                text(
                    """
                    SELECT id, attachment_id, file_asset_version_id, object_sha256,
                           provider_id, attempt_number, idempotency_key,
                           dispatch_attempts, lease_expires_at
                    FROM nomi_claim_scan_jobs(CAST(:provider_id AS text), 100, 90, 5)
                    """
                ),
                {"provider_id": PROVIDER_ID},
            ).mappings().all()
        job = next((dict(row) for row in rows if str(row["file_asset_version_id"]) == str(version_id)), None)
        assert job is not None, f"No claimable scan job for version {version_id}"
        return job

    def deliver_verdict(
        self,
        job: dict[str, Any],
        *,
        verdict: str,
        event_id: str | None = None,
        failure_code: str | None = None,
        extra: dict[str, Any] | None = None,
    ):
        payload: dict[str, Any] = {
            "event_id": event_id or f"evt-{uuid4().hex}",
            "job_id": str(job["id"]),
            "file_asset_version_id": str(job["file_asset_version_id"]),
            "object_sha256": job["object_sha256"],
            "verdict": verdict,
        }
        if job["attachment_id"] is not None:
            payload["attachment_id"] = str(job["attachment_id"])
        if failure_code is not None:
            payload["failure_code"] = failure_code
        if extra:
            payload.update(extra)
        body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
        issued_at = int(time.time())
        message = str(issued_at).encode("ascii") + b"." + body
        signature = "sha256=" + hmac.new(
            WEBHOOK_SECRET.encode("utf-8"), message, hashlib.sha256
        ).hexdigest()
        return self.client.post(
            CALLBACK_PATH,
            content=body,
            headers={
                "Content-Type": "application/json",
                "X-Scanner-Timestamp": str(issued_at),
                "X-Scanner-Signature": signature,
            },
        )

    def upload_to_intent(
        self,
        intent: dict[str, Any],
        content: bytes,
        *,
        token: str,
        filename: str,
        mime_type: str,
    ):
        return self.client.post(
            intent["upload_path"],
            headers={**self.account(token)["headers"], "X-Upload-Token": intent["upload_token"]},
            files={"file": (filename, content, mime_type)},
        )

    def grant_clean(self, version_id: UUID) -> dict[str, Any]:
        job = self.claim_job_for_version(version_id)
        response = self.deliver_verdict(job, verdict="clean")
        assert response.status_code == 200, response.text
        assert response.json() == {"accepted": True, "duplicate": False, "verdict": "clean"}
        return job

    def read_version_state(self, version_id: UUID) -> dict[str, Any]:
        with self.engine.begin() as connection:
            row = connection.execute(
                text(
                    """
                    SELECT scan_status, availability_status, provider_code,
                           verified_at, last_scan_job_id
                    FROM file_asset_version_scan_state
                    WHERE file_asset_version_id = :version_id
                    """
                ),
                {"version_id": version_id},
            ).mappings().one()
        return dict(row)

    def close(self) -> None:
        account_ids = [str(a) for a in self.account_ids]
        enterprise_ids = [str(e) for e in self.enterprise_ids]
        if not account_ids and not enterprise_ids:
            self.engine.dispose()
            return
        with self.engine.begin() as connection:
            storage_keys = connection.execute(
                text(
                    """
                    SELECT storage_key FROM file_asset
                    WHERE uploaded_by_account_id = ANY(CAST(:accounts AS uuid[]))
                    """
                ),
                {"accounts": account_ids},
            ).scalars().all()
            connection.execute(
                text("DELETE FROM platform_audit_event WHERE actor_account_id = ANY(CAST(:accounts AS uuid[]))"),
                {"accounts": account_ids},
            )
            connection.execute(
                text(
                    """
                    DELETE FROM upload_session
                    WHERE created_by_account_id = ANY(CAST(:accounts AS uuid[]))
                       OR owner_enterprise_id = ANY(CAST(:enterprises AS uuid[]))
                    """
                ),
                {"accounts": account_ids, "enterprises": enterprise_ids},
            )
            application_ids = connection.execute(
                text(
                    """
                    SELECT id FROM supplier_application
                    WHERE applicant_account_id = ANY(CAST(:accounts AS uuid[]))
                       OR enterprise_id = ANY(CAST(:enterprises AS uuid[]))
                    """
                ),
                {"accounts": account_ids, "enterprises": enterprise_ids},
            ).scalars().all()
            asset_ids = connection.execute(
                text(
                    """
                    SELECT id FROM file_asset
                    WHERE uploaded_by_account_id = ANY(CAST(:accounts AS uuid[]))
                    """
                ),
                {"accounts": account_ids},
            ).scalars().all()
            if application_ids:
                connection.execute(
                    text(
                        "DELETE FROM supplier_attachment_upload_intent "
                        "WHERE application_id = ANY(CAST(:applications AS uuid[]))"
                    ),
                    {"applications": [str(a) for a in application_ids]},
                )
                connection.execute(
                    text(
                        "DELETE FROM supplier_attachment_scan_job WHERE attachment_id IN ("
                        "SELECT id FROM supplier_application_attachment "
                        "WHERE application_id = ANY(CAST(:applications AS uuid[])))"
                    ),
                    {"applications": [str(a) for a in application_ids]},
                )
                connection.execute(
                    text(
                        "DELETE FROM supplier_application_attachment "
                        "WHERE application_id = ANY(CAST(:applications AS uuid[]))"
                    ),
                    {"applications": [str(a) for a in application_ids]},
                )
            if asset_ids:
                asset_strings = [str(a) for a in asset_ids]
                connection.execute(
                    text(
                        "DELETE FROM supplier_attachment_scan_job WHERE file_asset_version_id IN ("
                        "SELECT id FROM file_asset_version "
                        "WHERE file_asset_id = ANY(CAST(:assets AS uuid[])))"
                    ),
                    {"assets": asset_strings},
                )
                connection.execute(
                    text("DELETE FROM product_image WHERE file_asset_id = ANY(CAST(:assets AS uuid[]))"),
                    {"assets": asset_strings},
                )
                connection.execute(
                    text("DELETE FROM file_asset_relation WHERE file_asset_id = ANY(CAST(:assets AS uuid[]))"),
                    {"assets": asset_strings},
                )
                connection.execute(
                    text("DELETE FROM file_asset_version WHERE file_asset_id = ANY(CAST(:assets AS uuid[]))"),
                    {"assets": asset_strings},
                )
                connection.execute(
                    text("DELETE FROM file_asset WHERE id = ANY(CAST(:assets AS uuid[]))"),
                    {"assets": asset_strings},
                )
            if application_ids:
                connection.execute(
                    text(
                        "DELETE FROM supplier_application_step "
                        "WHERE application_id = ANY(CAST(:applications AS uuid[]))"
                    ),
                    {"applications": [str(a) for a in application_ids]},
                )
                connection.execute(
                    text(
                        "DELETE FROM supplier_application "
                        "WHERE id = ANY(CAST(:applications AS uuid[]))"
                    ),
                    {"applications": [str(a) for a in application_ids]},
                )
            product_ids = connection.execute(
                text("SELECT id FROM product WHERE enterprise_id = ANY(CAST(:enterprises AS uuid[]))"),
                {"enterprises": enterprise_ids},
            ).scalars().all()
            if product_ids:
                product_strings = [str(p) for p in product_ids]
                connection.execute(
                    text("DELETE FROM product_image WHERE product_id = ANY(CAST(:products AS uuid[]))"),
                    {"products": product_strings},
                )
                connection.execute(
                    text(
                        "DELETE FROM product_variant WHERE model_id IN ("
                        "SELECT id FROM product_model WHERE product_id = ANY(CAST(:products AS uuid[])))"
                    ),
                    {"products": product_strings},
                )
                connection.execute(
                    text(
                        "DELETE FROM product_model "
                        "WHERE product_id = ANY(CAST(:products AS uuid[]))"
                    ),
                    {"products": product_strings},
                )
                connection.execute(
                    text("DELETE FROM product WHERE id = ANY(CAST(:products AS uuid[]))"),
                    {"products": product_strings},
                )
            connection.execute(
                text(
                    "DELETE FROM enterprise_membership "
                    "WHERE enterprise_id = ANY(CAST(:enterprises AS uuid[])) "
                    "OR user_account_id = ANY(CAST(:accounts AS uuid[]))"
                ),
                {"enterprises": enterprise_ids, "accounts": account_ids},
            )
            connection.execute(
                text("DELETE FROM enterprise WHERE id = ANY(CAST(:enterprises AS uuid[]))"),
                {"enterprises": enterprise_ids},
            )
            connection.execute(
                text("DELETE FROM user_account WHERE id = ANY(CAST(:accounts AS uuid[]))"),
                {"accounts": account_ids},
            )
        for key in storage_keys:
            try:
                self.storage.delete(key)
            except (FileNotFoundError, ValueError, OSError):
                pass
        self.engine.dispose()


@pytest.fixture
def env(monkeypatch: pytest.MonkeyPatch):
    settings = get_settings()
    monkeypatch.setattr(settings, "supplier_scanner_provider_id", PROVIDER_ID)
    monkeypatch.setattr(settings, "supplier_scanner_webhook_secret", WEBHOOK_SECRET)
    subjects: dict[str, str] = {}

    def fake_verify(token: str, _settings: Any) -> VerifiedIdentity:
        subject = subjects.setdefault(token, f"lifecycle-{token}-{uuid4()}")
        return VerifiedIdentity(
            issuer="https://identity.example.test/",
            subject=subject,
            email=f"{subject}@example.test",
            email_verified=True,
            display_name=subject,
        )

    monkeypatch.setattr("app.core.auth.verify_identity_token", fake_verify)
    engine = create_engine(settings.database_url.replace("+asyncpg", "+psycopg"))
    with TestClient(create_app(), raise_server_exceptions=False) as client:
        lifecycle = LifecycleEnv(engine, client, settings)
        try:
            yield lifecycle
        finally:
            lifecycle.close()


def test_generic_product_image_upload_scan_bind_read_and_cross_tenant_denials(env: LifecycleEnv) -> None:
    writer = env.account("lifecycle-writer")
    viewer = env.account("lifecycle-viewer")
    outsider = env.account("lifecycle-outsider")
    outsider_peer = env.account("lifecycle-outsider-peer")
    enterprise_id = env.create_enterprise(
        "Lifecycle Enterprise A",
        {"lifecycle-writer": "owner", "lifecycle-viewer": "viewer"},
    )
    outsider_enterprise_id = env.create_enterprise(
        "Lifecycle Enterprise B",
        {"lifecycle-outsider": "owner", "lifecycle-outsider-peer": "owner"},
    )
    product_id = env.create_product(enterprise_id)
    model_id, variant_id = env.create_model_and_variant(product_id)
    # An approved application does not block the generic enterprise upload path.
    approved_application_id = env.create_application(
        applicant_account_id=writer["id"],
        enterprise_id=enterprise_id,
        status="approved",
    )

    intent_response = env.client.post(
        f"/api/v1/workbench/products/{product_id}/images/upload-intents",
        headers=writer["headers"],
        json={
            "enterprise_id": str(enterprise_id),
            "model_id": str(model_id),
            "variant_id": str(variant_id),
            "filename": "lifecycle-product.png",
            "mime_type": "image/png",
            "size_bytes": len(PNG_BYTES),
            "sha256": hashlib.sha256(PNG_BYTES).hexdigest(),
        },
    )
    assert intent_response.status_code == 201, intent_response.text
    intent = intent_response.json()
    assert intent["purpose"] == "product_image"
    assert intent["upload_session_id"]
    assert intent["upload_path"] == (
        f"/api/v1/workbench/upload-sessions/{intent['upload_session_id']}/content"
    )
    session_id = UUID(intent["upload_session_id"])

    with env.engine.begin() as connection:
        session_row = connection.execute(
            text(
                """
                SELECT application_id, owner_enterprise_id::text AS owner_enterprise_id,
                       created_by_account_id::text AS created_by_account_id,
                       purpose, token_hash, provider_id, product_id, model_id, variant_id,
                       expires_at > created_at AS valid_expiry, consumed_at
                FROM upload_session
                WHERE id = :session_id
                """
            ),
            {"session_id": session_id},
        ).mappings().one()
    assert session_row["application_id"] is None
    assert session_row["owner_enterprise_id"] == str(enterprise_id)
    assert session_row["created_by_account_id"] == writer["id"]
    assert session_row["purpose"] == "product_image"
    assert session_row["token_hash"] == hashlib.sha256(intent["upload_token"].encode()).hexdigest()
    assert session_row["token_hash"] != intent["upload_token"]
    assert session_row["provider_id"] == PROVIDER_ID
    assert str(session_row["product_id"]) == str(product_id)
    assert str(session_row["model_id"]) == str(model_id)
    assert str(session_row["variant_id"]) == str(variant_id)
    assert session_row["valid_expiry"] is True
    assert session_row["consumed_at"] is None

    # Wrong token and wrong account are rejected before any object is stored.
    wrong_token = env.client.post(
        intent["upload_path"],
        headers={**writer["headers"], "X-Upload-Token": "x" * 43},
        files={"file": ("lifecycle-product.png", PNG_BYTES, "image/png")},
    )
    assert wrong_token.status_code == 401, wrong_token.text
    wrong_account = env.upload_to_intent(
        intent,
        PNG_BYTES,
        token="lifecycle-outsider",
        filename="lifecycle-product.png",
        mime_type="image/png",
    )
    assert wrong_account.status_code == 403, wrong_account.text

    uploaded = env.upload_to_intent(
        intent,
        PNG_BYTES,
        token="lifecycle-writer",
        filename="ignored-client-name.png",
        mime_type="image/png",
    )
    assert uploaded.status_code == 201, uploaded.text
    upload = uploaded.json()
    assert upload["upload_session_id"] == str(session_id)
    assert upload["attachment_id"] is None
    assert upload["scan_job_id"] is not None
    assert upload["scan_status"] == "pending"
    assert upload["availability_status"] == "unavailable"
    assert upload["filename"] == "lifecycle-product.png"
    assert upload["mime_type"] == "image/png"
    assert upload["sha256"] == hashlib.sha256(PNG_BYTES).hexdigest()
    asset_id = UUID(upload["file_asset_id"])
    version_id = UUID(upload["file_asset_version_id"])
    job_id = UUID(upload["scan_job_id"])

    with env.engine.begin() as connection:
        session_row = connection.execute(
            text(
                """
                SELECT consumed_at, consumed_asset_id, consumed_version_id,
                       consumed_attachment_id, consumed_scan_job_id, consumed_object_sha256
                FROM upload_session
                WHERE id = :session_id
                """
            ),
            {"session_id": session_id},
        ).mappings().one()
        assert session_row["consumed_at"] is not None
        assert str(session_row["consumed_asset_id"]) == str(asset_id)
        assert str(session_row["consumed_version_id"]) == str(version_id)
        assert session_row["consumed_attachment_id"] is None
        assert str(session_row["consumed_scan_job_id"]) == str(job_id)
        assert session_row["consumed_object_sha256"] == upload["sha256"]

        asset_row = connection.execute(
            text(
                """
                SELECT owner_enterprise_id::text AS owner_enterprise_id,
                       ownership_scope, visibility, original_name, mime_type, sha256
                FROM file_asset WHERE id = :asset_id
                """
            ),
            {"asset_id": asset_id},
        ).mappings().one()
        assert asset_row["owner_enterprise_id"] == str(enterprise_id)
        assert asset_row["ownership_scope"] == "enterprise_owned"
        assert asset_row["visibility"] == "private"

        version_row = connection.execute(
            text(
                """
                SELECT original_name, detected_mime_type, storage_key, sha256
                FROM file_asset_version WHERE id = :version_id
                """
            ),
            {"version_id": version_id},
        ).mappings().one()
        assert version_row["original_name"] == "lifecycle-product.png"
        assert version_row["detected_mime_type"] == "image/png"
        assert version_row["storage_key"] == f"enterprise-uploads/{enterprise_id}/" + version_row["storage_key"].split("/")[-1]

        job_row = connection.execute(
            text(
                """
                SELECT attachment_id, file_asset_version_id, object_sha256, provider_id,
                       status, lease_expires_at
                FROM supplier_attachment_scan_job WHERE id = :job_id
                """
            ),
            {"job_id": job_id},
        ).mappings().one()
        assert job_row["attachment_id"] is None
        assert str(job_row["file_asset_version_id"]) == str(version_id)
        assert job_row["object_sha256"] == upload["sha256"]
        assert job_row["provider_id"] == PROVIDER_ID
        assert job_row["status"] == "queued"
        assert job_row["lease_expires_at"] is None

        attachment_count = connection.execute(
            text(
                "SELECT count(*) FROM supplier_application_attachment "
                "WHERE file_asset_version_id = :version_id"
            ),
            {"version_id": version_id},
        ).scalar_one()
        assert attachment_count == 0

    state = env.read_version_state(version_id)
    assert state["scan_status"] == "pending"
    assert state["availability_status"] == "unavailable"

    # Exact replay is idempotent and creates no duplicate artifacts or jobs.
    replay = env.upload_to_intent(
        intent,
        PNG_BYTES,
        token="lifecycle-writer",
        filename="lifecycle-product.png",
        mime_type="image/png",
    )
    assert replay.status_code == 201, replay.text
    replay_body = replay.json()
    assert replay_body["file_asset_id"] == upload["file_asset_id"]
    assert replay_body["file_asset_version_id"] == upload["file_asset_version_id"]
    assert replay_body["scan_job_id"] == upload["scan_job_id"]
    with env.engine.begin() as connection:
        assert connection.execute(
            text("SELECT count(*) FROM file_asset WHERE id = :id"), {"id": asset_id}
        ).scalar_one() == 1
        assert connection.execute(
            text("SELECT count(*) FROM file_asset_version WHERE file_asset_id = :id"),
            {"id": asset_id},
        ).scalar_one() == 1
        assert connection.execute(
            text("SELECT count(*) FROM supplier_attachment_scan_job WHERE file_asset_version_id = :id"),
            {"id": version_id},
        ).scalar_one() == 1

    changed = bytearray(PNG_BYTES)
    changed[-1] ^= 0xFF
    mismatch_replay = env.upload_to_intent(
        intent,
        bytes(changed),
        token="lifecycle-writer",
        filename="lifecycle-product.png",
        mime_type="image/png",
    )
    assert mismatch_replay.status_code == 422, mismatch_replay.text
    assert "checksum does not match" in mismatch_replay.json()["detail"]

    bind_payload = {
        "enterprise_id": str(enterprise_id),
        "file_asset_id": str(asset_id),
        "file_asset_version_id": str(version_id),
        "model_id": str(model_id),
        "variant_id": str(variant_id),
    }
    pending_bind = env.client.post(
        f"/api/v1/workbench/products/{product_id}/images",
        headers=writer["headers"],
        json=bind_payload,
    )
    assert pending_bind.status_code == 409, pending_bind.text
    assert "awaiting the security scan" in pending_bind.json()["detail"]

    pending_detail = env.client.get(
        f"/api/v1/workbench/files/{asset_id}",
        params={"enterprise_id": str(enterprise_id)},
        headers=writer["headers"],
    )
    assert pending_detail.status_code == 200, pending_detail.text
    assert pending_detail.json()["versions"][0]["scan_status"] == "pending"
    assert pending_detail.json()["versions"][0]["attachment_status"] == "pending_validation"
    for content_request in (
        env.client.get(
            f"/api/v1/workbench/files/{asset_id}/content",
            params={"enterprise_id": str(enterprise_id)},
            headers=writer["headers"],
        ),
        env.client.get(
            f"/api/v1/workbench/files/{asset_id}/content",
            params={"enterprise_id": str(enterprise_id), "version_id": str(version_id)},
            headers=writer["headers"],
        ),
    ):
        assert content_request.status_code == 409, content_request.text
    pending_relation = env.client.post(
        f"/api/v1/workbench/files/{asset_id}/relations",
        headers=writer["headers"],
        json={"enterprise_id": str(enterprise_id), "relation_type": "enterprise_document"},
    )
    assert pending_relation.status_code == 409, pending_relation.text

    # Viewer, non-member and cross-enterprise actors cannot create intents or read.
    viewer_intent = env.client.post(
        f"/api/v1/workbench/products/{product_id}/images/upload-intents",
        headers=viewer["headers"],
        json={
            "enterprise_id": str(enterprise_id),
            "filename": "viewer.png",
            "mime_type": "image/png",
            "size_bytes": len(PNG_BYTES),
        },
    )
    assert viewer_intent.status_code == 403, viewer_intent.text
    outsider_intent = env.client.post(
        f"/api/v1/workbench/products/{product_id}/images/upload-intents",
        headers=outsider["headers"],
        json={
            "enterprise_id": str(enterprise_id),
            "filename": "outsider.png",
            "mime_type": "image/png",
            "size_bytes": len(PNG_BYTES),
        },
    )
    assert outsider_intent.status_code == 403, outsider_intent.text
    cross_enterprise_intent = env.client.post(
        f"/api/v1/workbench/products/{product_id}/images/upload-intents",
        headers=outsider_peer["headers"],
        json={
            "enterprise_id": str(outsider_enterprise_id),
            "filename": "cross.png",
            "mime_type": "image/png",
            "size_bytes": len(PNG_BYTES),
        },
    )
    assert cross_enterprise_intent.status_code == 404, cross_enterprise_intent.text
    outsider_detail = env.client.get(
        f"/api/v1/workbench/files/{asset_id}",
        params={"enterprise_id": str(enterprise_id)},
        headers=outsider["headers"],
    )
    assert outsider_detail.status_code == 403, outsider_detail.text
    outsider_own_scope = env.client.get(
        f"/api/v1/workbench/files/{asset_id}",
        params={"enterprise_id": str(outsider_enterprise_id)},
        headers=outsider["headers"],
    )
    assert outsider_own_scope.status_code == 404, outsider_own_scope.text

    job = env.grant_clean(version_id)
    assert job["attachment_id"] is None
    state = env.read_version_state(version_id)
    assert state["scan_status"] == "clean"
    assert state["availability_status"] == "available"
    assert state["verified_at"] is not None
    assert str(state["last_scan_job_id"]) == str(job_id)

    with env.engine.begin() as connection:
        job_row = connection.execute(
            text(
                """
                SELECT status, verdict, failure_code, callback_event_id,
                       callback_received_at, lease_expires_at
                FROM supplier_attachment_scan_job WHERE id = :job_id
                """
            ),
            {"job_id": job_id},
        ).mappings().one()
    assert job_row["status"] == "clean"
    assert job_row["verdict"] == "clean"
    assert job_row["callback_event_id"] is not None
    assert job_row["callback_received_at"] is not None
    assert job_row["lease_expires_at"] is None

    # Reusing a persisted event id with a different body is rejected.
    conflicting = env.deliver_verdict(
        job,
        verdict="malicious",
        event_id=job_row["callback_event_id"],
        failure_code="infected",
    )
    assert conflicting.status_code == 409, conflicting.text
    assert conflicting.json()["detail"] == "Scanner event ID was already used"

    viewer_bind = env.client.post(
        f"/api/v1/workbench/products/{product_id}/images",
        headers=viewer["headers"],
        json=bind_payload,
    )
    assert viewer_bind.status_code == 403, viewer_bind.text
    bound = env.client.post(
        f"/api/v1/workbench/products/{product_id}/images",
        headers=writer["headers"],
        json={**bind_payload, "caption": "Lifecycle primary", "is_primary": True},
    )
    assert bound.status_code == 201, bound.text
    image_id = bound.json()["image_id"]
    duplicate_bind = env.client.post(
        f"/api/v1/workbench/products/{product_id}/images",
        headers=writer["headers"],
        json=bind_payload,
    )
    assert duplicate_bind.status_code == 409, duplicate_bind.text

    images = env.client.get(
        f"/api/v1/workbench/products/{product_id}/images",
        params={"enterprise_id": str(enterprise_id)},
        headers=viewer["headers"],
    )
    assert images.status_code == 200, images.text
    assert [item["image_id"] for item in images.json()["items"]] == [image_id]
    product_detail = env.client.get(
        f"/api/v1/workbench/products/{product_id}",
        params={"enterprise_id": str(enterprise_id)},
        headers=viewer["headers"],
    )
    assert product_detail.status_code == 200, product_detail.text
    assert [item["image_id"] for item in product_detail.json()["images"]] == [image_id]
    image_content = env.client.get(
        f"/api/v1/workbench/products/{product_id}/images/{image_id}/content",
        params={"enterprise_id": str(enterprise_id)},
        headers=viewer["headers"],
    )
    assert image_content.status_code == 200, image_content.text
    assert image_content.content == PNG_BYTES

    file_list = env.client.get(
        "/api/v1/workbench/files",
        params={"enterprise_id": str(enterprise_id)},
        headers=writer["headers"],
    )
    assert file_list.status_code == 200, file_list.text
    listed = next(item for item in file_list.json()["items"] if item["file_asset_id"] == str(asset_id))
    assert listed["scan_status"] == "clean"
    assert listed["attachment_status"] == "available"

    file_detail = env.client.get(
        f"/api/v1/workbench/files/{asset_id}",
        params={"enterprise_id": str(enterprise_id)},
        headers=writer["headers"],
    )
    assert file_detail.status_code == 200, file_detail.text
    assert file_detail.json()["versions"][0]["scan_status"] == "clean"
    assert file_detail.json()["versions"][0]["attachment_status"] == "available"
    file_content = env.client.get(
        f"/api/v1/workbench/files/{asset_id}/content",
        params={"enterprise_id": str(enterprise_id)},
        headers=writer["headers"],
    )
    assert file_content.status_code == 200, file_content.text
    assert file_content.content == PNG_BYTES
    relation = env.client.post(
        f"/api/v1/workbench/files/{asset_id}/relations",
        headers=writer["headers"],
        json={"enterprise_id": str(enterprise_id), "relation_type": "enterprise_document"},
    )
    assert relation.status_code == 201, relation.text
    # Approved applications remain independent of the generic asset.
    with env.engine.begin() as connection:
        approved_status = connection.execute(
            text("SELECT status FROM supplier_application WHERE id = :id"),
            {"id": approved_application_id},
        ).scalar_one()
    assert approved_status == "approved"


def test_verdict_gates_and_unconfigured_provider_fail_closed(env: LifecycleEnv) -> None:
    writer = env.account("lifecycle-gate-writer")
    enterprise_id = env.create_enterprise(
        "Lifecycle Gate Enterprise",
        {"lifecycle-gate-writer": "owner"},
    )
    product_id = env.create_product(enterprise_id, "Gate Product")

    def start_image_upload(filename: str) -> tuple[dict[str, Any], dict[str, Any]]:
        intent_response = env.client.post(
            f"/api/v1/workbench/products/{product_id}/images/upload-intents",
            headers=writer["headers"],
            json={
                "enterprise_id": str(enterprise_id),
                "filename": filename,
                "mime_type": "image/png",
                "size_bytes": len(PNG_BYTES),
            },
        )
        assert intent_response.status_code == 201, intent_response.text
        intent = intent_response.json()
        uploaded = env.upload_to_intent(
            intent,
            PNG_BYTES,
            token="lifecycle-gate-writer",
            filename=filename,
            mime_type="image/png",
        )
        assert uploaded.status_code == 201, uploaded.text
        return intent, uploaded.json()

    # Malicious verdict: canonical state quarantines the version and blocks bind/read.
    _, malicious_upload = start_image_upload("malicious.png")
    malicious_version = UUID(malicious_upload["file_asset_version_id"])
    malicious_job = env.claim_job_for_version(malicious_version)
    malicious_response = env.deliver_verdict(
        malicious_job, verdict="malicious", failure_code="infected"
    )
    assert malicious_response.status_code == 200, malicious_response.text
    malicious_state = env.read_version_state(malicious_version)
    assert malicious_state["scan_status"] == "infected"
    assert malicious_state["availability_status"] == "quarantined"
    assert malicious_state["verified_at"] is None
    malicious_bind = env.client.post(
        f"/api/v1/workbench/products/{product_id}/images",
        headers=writer["headers"],
        json={
            "enterprise_id": str(enterprise_id),
            "file_asset_id": malicious_upload["file_asset_id"],
            "file_asset_version_id": malicious_upload["file_asset_version_id"],
        },
    )
    assert malicious_bind.status_code == 409, malicious_bind.text
    assert "quarantined" in malicious_bind.json()["detail"]
    malicious_detail = env.client.get(
        f"/api/v1/workbench/files/{malicious_upload['file_asset_id']}",
        params={"enterprise_id": str(enterprise_id)},
        headers=writer["headers"],
    )
    assert malicious_detail.status_code == 200, malicious_detail.text
    assert malicious_detail.json()["versions"][0]["scan_status"] == "infected"
    assert malicious_detail.json()["versions"][0]["attachment_status"] == "quarantined"
    malicious_content = env.client.get(
        f"/api/v1/workbench/files/{malicious_upload['file_asset_id']}/content",
        params={"enterprise_id": str(enterprise_id)},
        headers=writer["headers"],
    )
    assert malicious_content.status_code == 409, malicious_content.text

    # Error verdict: state unconfirmed, fails closed.
    _, error_upload = start_image_upload("scanner-error.png")
    error_version = UUID(error_upload["file_asset_version_id"])
    error_job = env.claim_job_for_version(error_version)
    error_response = env.deliver_verdict(
        error_job, verdict="error", failure_code="scanner_error"
    )
    assert error_response.status_code == 200, error_response.text
    error_state = env.read_version_state(error_version)
    assert error_state["scan_status"] == "error"
    assert error_state["availability_status"] == "unavailable"
    error_bind = env.client.post(
        f"/api/v1/workbench/products/{product_id}/images",
        headers=writer["headers"],
        json={
            "enterprise_id": str(enterprise_id),
            "file_asset_id": error_upload["file_asset_id"],
            "file_asset_version_id": error_upload["file_asset_version_id"],
        },
    )
    assert error_bind.status_code == 409, error_bind.text
    assert "could not be confirmed" in error_bind.json()["detail"]
    error_content = env.client.get(
        f"/api/v1/workbench/files/{error_upload['file_asset_id']}/content",
        params={"enterprise_id": str(enterprise_id)},
        headers=writer["headers"],
    )
    assert error_content.status_code == 409, error_content.text

    # No configured provider: no scan job is fabricated and state stays pending.
    original_provider = env.settings.supplier_scanner_provider_id
    try:
        env.settings.supplier_scanner_provider_id = ""
        _, no_provider_upload = start_image_upload("no-provider.png")
        assert no_provider_upload["scan_job_id"] is None
        assert no_provider_upload["scan_status"] == "pending"
        assert no_provider_upload["availability_status"] == "unavailable"
        no_provider_version = UUID(no_provider_upload["file_asset_version_id"])
        no_provider_state = env.read_version_state(no_provider_version)
        assert no_provider_state["scan_status"] == "pending"
        assert no_provider_state["availability_status"] == "unavailable"
        assert no_provider_state["provider_code"] is None
        with env.engine.begin() as connection:
            jobs = connection.execute(
                text(
                    "SELECT count(*) FROM supplier_attachment_scan_job "
                    "WHERE file_asset_version_id = :version_id"
                ),
                {"version_id": no_provider_version},
            ).scalar_one()
        assert jobs == 0
        no_provider_bind = env.client.post(
            f"/api/v1/workbench/products/{product_id}/images",
            headers=writer["headers"],
            json={
                "enterprise_id": str(enterprise_id),
                "file_asset_id": no_provider_upload["file_asset_id"],
                "file_asset_version_id": no_provider_upload["file_asset_version_id"],
            },
        )
        assert no_provider_bind.status_code == 409, no_provider_bind.text
        assert "awaiting the security scan" in no_provider_bind.json()["detail"]

        env.settings.supplier_scanner_provider_id = "unavailable"
        file_intent = env.client.post(
            "/api/v1/workbench/files/upload-intents",
            headers=writer["headers"],
            json={
                "enterprise_id": str(enterprise_id),
                "step_code": "quality_qualification",
                "filename": "unavailable.pdf",
                "mime_type": "application/pdf",
                "size_bytes": len(PDF_BYTES),
            },
        )
        assert file_intent.status_code == 201, file_intent.text
        file_uploaded = env.upload_to_intent(
            file_intent.json(),
            PDF_BYTES,
            token="lifecycle-gate-writer",
            filename="unavailable.pdf",
            mime_type="application/pdf",
        )
        assert file_uploaded.status_code == 201, file_uploaded.text
        assert file_uploaded.json()["scan_job_id"] is None
        assert file_uploaded.json()["scan_status"] == "pending"
        unavailable_content = env.client.get(
            f"/api/v1/workbench/files/{file_uploaded.json()['file_asset_id']}/content",
            params={"enterprise_id": str(enterprise_id)},
            headers=writer["headers"],
        )
        assert unavailable_content.status_code == 409, unavailable_content.text
    finally:
        env.settings.supplier_scanner_provider_id = original_provider


def test_upload_session_validation_expiry_revoke_and_mismatches(env: LifecycleEnv) -> None:
    writer = env.account("lifecycle-validation-writer")
    viewer = env.account("lifecycle-validation-viewer")
    outsider = env.account("lifecycle-validation-outsider")
    enterprise_id = env.create_enterprise(
        "Lifecycle Validation Enterprise",
        {"lifecycle-validation-writer": "owner", "lifecycle-validation-viewer": "viewer"},
    )
    outsider_enterprise_id = env.create_enterprise(
        "Lifecycle Validation Outsider",
        {"lifecycle-validation-outsider": "owner"},
    )

    def create_file_intent(
        *,
        filename: str = "validation.pdf",
        content: bytes = PDF_BYTES,
        mime_type: str = "application/pdf",
        sha256: str | None = None,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "enterprise_id": str(enterprise_id),
            "step_code": "quality_qualification",
            "filename": filename,
            "mime_type": mime_type,
            "size_bytes": len(content),
        }
        if sha256 is not None:
            payload["sha256"] = sha256
        response = env.client.post(
            "/api/v1/workbench/files/upload-intents",
            headers=writer["headers"],
            json=payload,
        )
        assert response.status_code == 201, response.text
        return response.json()

    # Viewer and non-member cannot create an enterprise upload session.
    viewer_create = env.client.post(
        "/api/v1/workbench/files/upload-intents",
        headers=viewer["headers"],
        json={
            "enterprise_id": str(enterprise_id),
            "filename": "viewer.pdf",
            "mime_type": "application/pdf",
            "size_bytes": len(PDF_BYTES),
        },
    )
    assert viewer_create.status_code == 403, viewer_create.text
    outsider_create = env.client.post(
        "/api/v1/workbench/files/upload-intents",
        headers=outsider["headers"],
        json={
            "enterprise_id": str(enterprise_id),
            "filename": "outsider.pdf",
            "mime_type": "application/pdf",
            "size_bytes": len(PDF_BYTES),
        },
    )
    assert outsider_create.status_code == 403, outsider_create.text

    # Size mismatch rolls back cleanly; the same intent remains usable.
    size_intent = create_file_intent()
    size_mismatch = env.upload_to_intent(
        size_intent,
        PDF_BYTES + b"x",
        token="lifecycle-validation-writer",
        filename="validation.pdf",
        mime_type="application/pdf",
    )
    assert size_mismatch.status_code == 422, size_mismatch.text
    assert "size does not match" in size_mismatch.json()["detail"]
    with env.engine.begin() as connection:
        assert connection.execute(
            text("SELECT consumed_at FROM upload_session WHERE id = :id"),
            {"id": UUID(size_intent["upload_session_id"])},
        ).scalar_one() is None
    correct_upload = env.upload_to_intent(
        size_intent,
        PDF_BYTES,
        token="lifecycle-validation-writer",
        filename="validation.pdf",
        mime_type="application/pdf",
    )
    assert correct_upload.status_code == 201, correct_upload.text
    consumed_version_id = correct_upload.json()["file_asset_version_id"]
    changed_pdf = PDF_BYTES[:-1] + b"Y"
    consumed_mismatch = env.upload_to_intent(
        size_intent,
        changed_pdf,
        token="lifecycle-validation-writer",
        filename="validation.pdf",
        mime_type="application/pdf",
    )
    assert consumed_mismatch.status_code == 409, consumed_mismatch.text
    assert "different or unavailable content" in consumed_mismatch.json()["detail"]
    with env.engine.begin() as connection:
        assert connection.execute(
            text("SELECT count(*) FROM file_asset_version WHERE id = :id"),
            {"id": UUID(consumed_version_id)},
        ).scalar_one() == 1

    # MIME mismatch is rejected with 415.
    mime_intent = create_file_intent(filename="mismatch.png", mime_type="image/png")
    mime_mismatch = env.upload_to_intent(
        mime_intent,
        PDF_BYTES,
        token="lifecycle-validation-writer",
        filename="mismatch.png",
        mime_type="image/png",
    )
    assert mime_mismatch.status_code == 415, mime_mismatch.text
    assert "type does not match" in mime_mismatch.json()["detail"]

    # Expected SHA-256 mismatch is rejected with 422.
    sha_intent = create_file_intent(
        sha256=hashlib.sha256(b"different content").hexdigest()
    )
    sha_mismatch = env.upload_to_intent(
        sha_intent,
        PDF_BYTES,
        token="lifecycle-validation-writer",
        filename="validation.pdf",
        mime_type="application/pdf",
    )
    assert sha_mismatch.status_code == 422, sha_mismatch.text
    assert "checksum does not match" in sha_mismatch.json()["detail"]

    # Revocation: viewer cannot revoke, writer revokes idempotently, upload fails.
    revoke_intent = create_file_intent(filename="revoked.pdf")
    session_id = revoke_intent["upload_session_id"]
    viewer_revoke = env.client.post(
        f"/api/v1/workbench/upload-sessions/{session_id}/revoke",
        headers=viewer["headers"],
        json={"enterprise_id": str(enterprise_id)},
    )
    assert viewer_revoke.status_code == 403, viewer_revoke.text
    revoked = env.client.post(
        f"/api/v1/workbench/upload-sessions/{session_id}/revoke",
        headers=writer["headers"],
        json={"enterprise_id": str(enterprise_id)},
    )
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["revoked"] is True
    revoked_again = env.client.post(
        f"/api/v1/workbench/upload-sessions/{session_id}/revoke",
        headers=writer["headers"],
        json={"enterprise_id": str(enterprise_id)},
    )
    assert revoked_again.status_code == 200, revoked_again.text
    assert revoked_again.json()["revoked_at"] == revoked.json()["revoked_at"]
    revoked_upload = env.upload_to_intent(
        revoke_intent,
        PDF_BYTES,
        token="lifecycle-validation-writer",
        filename="revoked.pdf",
        mime_type="application/pdf",
    )
    assert revoked_upload.status_code == 409, revoked_upload.text
    assert revoked_upload.json()["detail"] == "Upload credential has been revoked"

    # Expiry is enforced at upload time with 410.
    expiry_intent = create_file_intent(filename="expired.pdf")
    with env.engine.begin() as connection:
        connection.execute(
            text(
                """
                UPDATE upload_session
                SET created_at = now() - interval '2 hours',
                    expires_at = now() - interval '1 hour'
                WHERE id = :id
                """
            ),
            {"id": UUID(expiry_intent["upload_session_id"])},
        )
    expired_upload = env.upload_to_intent(
        expiry_intent,
        PDF_BYTES,
        token="lifecycle-validation-writer",
        filename="expired.pdf",
        mime_type="application/pdf",
    )
    assert expired_upload.status_code == 410, expired_upload.text
    assert expired_upload.json()["detail"] == "Upload credential has expired"

    # Unknown credential and wrong-account credential are rejected.
    unknown = env.client.post(
        "/api/v1/workbench/upload-sessions/" + str(uuid4()) + "/content",
        headers={**writer["headers"], "X-Upload-Token": "y" * 43},
        files={"file": ("validation.pdf", PDF_BYTES, "application/pdf")},
    )
    assert unknown.status_code == 401, unknown.text
    cross_account = env.upload_to_intent(
        size_intent,
        PDF_BYTES,
        token="lifecycle-validation-viewer",
        filename="validation.pdf",
        mime_type="application/pdf",
    )
    # The session is already consumed by the writer; account identity is
    # checked before replay, so another account is always forbidden.
    assert cross_account.status_code == 403, cross_account.text
    outsider_revoke = env.client.post(
        f"/api/v1/workbench/upload-sessions/{revoke_intent['upload_session_id']}/revoke",
        headers=outsider["headers"],
        json={"enterprise_id": str(outsider_enterprise_id)},
    )
    assert outsider_revoke.status_code == 404, outsider_revoke.text

    # Direct generic upload-session endpoint accepts a purpose/target payload.
    direct = env.client.post(
        "/api/v1/workbench/upload-sessions",
        headers=writer["headers"],
        json={
            "enterprise_id": str(enterprise_id),
            "purpose": "enterprise_file",
            "step_code": "factory",
            "filename": "direct.pdf",
            "mime_type": "application/pdf",
            "size_bytes": len(PDF_BYTES),
        },
    )
    assert direct.status_code == 201, direct.text
    direct_upload = env.upload_to_intent(
        direct.json(),
        PDF_BYTES,
        token="lifecycle-validation-writer",
        filename="direct.pdf",
        mime_type="application/pdf",
    )
    assert direct_upload.status_code == 201, direct_upload.text
    assert direct_upload.json()["purpose"] == "enterprise_file"


def test_legacy_supplier_attachment_upload_scan_download_regression(env: LifecycleEnv) -> None:
    applicant = env.account("lifecycle-applicant")
    writer = env.account("lifecycle-legacy-writer")
    enterprise_id = env.create_enterprise(
        "Lifecycle Legacy Enterprise",
        {"lifecycle-legacy-writer": "owner"},
    )
    created = env.client.post(
        "/api/v1/supplier-applications",
        headers=applicant["headers"],
        json={"application_kind": "new_supplier"},
    )
    assert created.status_code == 201, created.text
    application_id = created.json()["id"]

    intent_response = env.client.post(
        f"/api/v1/supplier-applications/{application_id}/upload-intents",
        headers=applicant["headers"],
        json={
            "step_code": "site_media",
            "filename": "legacy-evidence.pdf",
            "mime_type": "application/pdf",
            "size_bytes": len(PDF_BYTES),
        },
    )
    assert intent_response.status_code == 201, intent_response.text
    intent = intent_response.json()
    upload_url = f"/api/v1/supplier-applications/{application_id}/attachments"
    upload_headers = {**applicant["headers"], "X-Upload-Token": intent["upload_token"]}

    uploaded = env.client.post(
        upload_url,
        headers=upload_headers,
        files={"file": ("legacy-evidence.pdf", PDF_BYTES, "application/pdf")},
    )
    assert uploaded.status_code == 201, uploaded.text
    upload = uploaded.json()
    assert upload["attachment_status"] == "pending_validation"
    assert upload["scan_status"] == "pending"
    attachment_id = UUID(upload["attachment_id"])
    version_id = UUID(upload["file_asset_version_id"])

    state = env.read_version_state(version_id)
    assert state["scan_status"] == "pending"
    assert state["availability_status"] == "unavailable"

    job = env.claim_job_for_version(version_id)
    assert str(job["attachment_id"]) == str(attachment_id)
    assert job["provider_id"] == PROVIDER_ID

    # Exact retry is idempotent; altered content is rejected with 409.
    retry = env.client.post(
        upload_url,
        headers=upload_headers,
        files={"file": ("legacy-evidence.pdf", PDF_BYTES, "application/pdf")},
    )
    assert retry.status_code == 201, retry.text
    assert retry.json() == upload
    changed = PDF_BYTES[:-1] + b"X"
    mismatch = env.client.post(
        upload_url,
        headers=upload_headers,
        files={"file": ("legacy-evidence.pdf", changed, "application/pdf")},
    )
    assert mismatch.status_code == 409, mismatch.text

    callback = env.deliver_verdict(job, verdict="clean")
    assert callback.status_code == 200, callback.text
    assert callback.json() == {"accepted": True, "duplicate": False, "verdict": "clean"}
    state = env.read_version_state(version_id)
    assert state["scan_status"] == "clean"
    assert state["availability_status"] == "available"
    assert state["provider_code"] == PROVIDER_ID
    assert str(state["last_scan_job_id"]) == str(job["id"])

    with env.engine.begin() as connection:
        attachment = connection.execute(
            text(
                """
                SELECT attachment_status, scan_status, verified_at
                FROM supplier_application_attachment WHERE id = :id
                """
            ),
            {"id": attachment_id},
        ).mappings().one()
    assert attachment["attachment_status"] == "available"
    assert attachment["scan_status"] == "clean"
    assert attachment["verified_at"] is not None

    listed = env.client.get(
        f"/api/v1/supplier-applications/{application_id}/attachments",
        headers=applicant["headers"],
    )
    assert listed.status_code == 200, listed.text
    assert listed.json()["items"][0]["attachment_status"] == "available"
    assert listed.json()["items"][0]["scan_status"] == "clean"
    download = env.client.get(
        f"/api/v1/supplier-applications/{application_id}/attachments/{attachment_id}/download",
        headers=applicant["headers"],
    )
    assert download.status_code == 200, download.text
    assert download.content == PDF_BYTES

    # Legacy application-bound uploads remain limited to editable applications,
    # even after the generic upload lifecycle is available to the enterprise.
    approved_application_id = env.create_application(
        applicant_account_id=writer["id"],
        enterprise_id=enterprise_id,
        status="approved",
    )
    blocked_intent = env.client.post(
        f"/api/v1/supplier-applications/{approved_application_id}/upload-intents",
        headers=writer["headers"],
        json={
            "step_code": "products",
            "filename": "approved.pdf",
            "mime_type": "application/pdf",
            "size_bytes": len(PDF_BYTES),
        },
    )
    assert blocked_intent.status_code == 409, blocked_intent.text
    assert "editable applications" in blocked_intent.json()["detail"]

    # A submitted application that was draft during intent creation also fails
    # closed at upload time.
    draft_application_id = env.create_application(
        applicant_account_id=writer["id"],
        enterprise_id=enterprise_id,
        status="draft",
    )
    draft_intent = env.client.post(
        f"/api/v1/supplier-applications/{draft_application_id}/upload-intents",
        headers=writer["headers"],
        json={
            "step_code": "products",
            "filename": "submitted-later.pdf",
            "mime_type": "application/pdf",
            "size_bytes": len(PDF_BYTES),
        },
    )
    assert draft_intent.status_code == 201, draft_intent.text
    with env.engine.begin() as connection:
        connection.execute(
            text("UPDATE supplier_application SET status = 'submitted' WHERE id = :id"),
            {"id": draft_application_id},
        )
    submitted_upload = env.client.post(
        f"/api/v1/supplier-applications/{draft_application_id}/attachments",
        headers={**writer["headers"], "X-Upload-Token": draft_intent.json()["upload_token"]},
        files={"file": ("submitted-later.pdf", PDF_BYTES, "application/pdf")},
    )
    assert submitted_upload.status_code == 409, submitted_upload.text
    assert submitted_upload.json()["detail"] == "Supplier application is not editable"
