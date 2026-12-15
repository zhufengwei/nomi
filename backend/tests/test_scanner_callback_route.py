"""Real PostgreSQL/asyncpg route tests for authenticated scanner callbacks.

These tests exercise the production FastAPI callback route through the app's
asyncpg session dependency against the migrated PostgreSQL database. They seed
only pending attachment/scan-job fixtures; all state transitions come from the
callback route itself.
"""

import asyncio
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.db import session as app_db_session
from app.db.session import dispose_engine
from app.main import create_app

PROVIDER_ID = "nomi_scanner_route_test"
WEBHOOK_SECRET = "scanner-route-test-only-webhook-secret-32bytes"
CALLBACK_PATH = f"/api/v1/internal/scanner/{PROVIDER_ID}/callback"


@dataclass
class SeededScan:
    account_id: UUID
    application_id: UUID
    asset_id: UUID
    version_id: UUID
    attachment_id: UUID
    job_id: UUID
    object_sha256: str
    storage_key: str


class CallbackTestEnv:
    """Owns one sync engine for seeding/readback and the real asyncpg app client."""

    def __init__(self, sync_url: str, asyncpg_url: str) -> None:
        self.sync_url = sync_url
        self.asyncpg_url = asyncpg_url
        self.engine = create_engine(sync_url)
        self.created: list[SeededScan] = []

    def create_scan(
        self,
        *,
        lease_expires_at: datetime | None = None,
        job_provider_id: str = PROVIDER_ID,
        job_status: str = "submitted",
    ) -> SeededScan:
        account_id = uuid4()
        application_id = uuid4()
        asset_id = uuid4()
        version_id = uuid4()
        attachment_id = uuid4()
        job_id = uuid4()
        digest = hashlib.sha256(uuid4().bytes).hexdigest()
        storage_key = f"scanner-callback-tests/{uuid4().hex}.png"
        lease = (
            lease_expires_at
            if lease_expires_at is not None
            else datetime.now(UTC) + timedelta(minutes=5)
        )
        idempotency_key = f"scanner-callback-test-{uuid4().hex}"
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO user_account
                        (id, identity_provider, subject_id, email, display_name)
                    VALUES
                        (:id, 'scanner_callback_test', :subject_id, :email, 'Scan Callback Test')
                    """
                ),
                {
                    "id": account_id,
                    "subject_id": f"scan-callback-{account_id}",
                    "email": f"scan-callback-{account_id}@example.test",
                },
            )
            connection.execute(
                text(
                    """
                    INSERT INTO supplier_application
                        (id, applicant_account_id, application_kind, status)
                    VALUES (:id, :account_id, 'new_supplier', 'draft')
                    """
                ),
                {"id": application_id, "account_id": account_id},
            )
            connection.execute(
                text(
                    """
                    INSERT INTO file_asset
                        (id, storage_key, original_name, mime_type, byte_size, sha256,
                         uploaded_by_account_id, ownership_scope, visibility)
                    VALUES
                        (:asset_id, :storage_key, 'scan-test.png', 'image/png', 128,
                         :sha256, :account_id, 'enterprise_owned', 'private')
                    """
                ),
                {
                    "asset_id": asset_id,
                    "storage_key": storage_key,
                    "sha256": digest,
                    "account_id": account_id,
                },
            )
            connection.execute(
                text(
                    """
                    INSERT INTO file_asset_version
                        (id, file_asset_id, version_no, storage_key, sha256, byte_size)
                    VALUES (:version_id, :asset_id, 1, :storage_key, :sha256, 128)
                    """
                ),
                {
                    "version_id": version_id,
                    "asset_id": asset_id,
                    "storage_key": storage_key,
                    "sha256": digest,
                },
            )
            connection.execute(
                text(
                    """
                    INSERT INTO supplier_application_attachment
                        (id, application_id, step_code, storage_key, file_name, mime_type,
                         file_size_bytes, uploaded_by_account_id, file_asset_id,
                         file_asset_version_id, attachment_category, attachment_status,
                         declared_mime_type, detected_mime_type, sha256, scan_status)
                    VALUES
                        (:attachment_id, :application_id, 'products', :storage_key,
                         'scan-test.png', 'image/png', 128, :account_id, :asset_id,
                         :version_id, 'evidence', 'pending_validation', 'image/png',
                         'image/png', :sha256, 'pending')
                    """
                ),
                {
                    "attachment_id": attachment_id,
                    "application_id": application_id,
                    "storage_key": storage_key,
                    "account_id": account_id,
                    "asset_id": asset_id,
                    "version_id": version_id,
                    "sha256": digest,
                },
            )
            connection.execute(
                text(
                    """
                    INSERT INTO supplier_attachment_scan_job
                        (id, attachment_id, file_asset_version_id, object_sha256,
                         provider_id, status, attempt_number, idempotency_key,
                         dispatch_attempts, lease_expires_at)
                    VALUES
                        (:job_id, :attachment_id, :version_id, :sha256,
                         :provider_id, :status, 1, :idempotency_key, 1, :lease)
                    """
                ),
                {
                    "job_id": job_id,
                    "attachment_id": attachment_id,
                    "version_id": version_id,
                    "sha256": digest,
                    "provider_id": job_provider_id,
                    "status": job_status,
                    "idempotency_key": idempotency_key,
                    "lease": lease if job_status == "submitted" else None,
                },
            )
        scan = SeededScan(
            account_id=account_id,
            application_id=application_id,
            asset_id=asset_id,
            version_id=version_id,
            attachment_id=attachment_id,
            job_id=job_id,
            object_sha256=digest,
            storage_key=storage_key,
        )
        self.created.append(scan)
        return scan

    def read_state(self, scan: SeededScan) -> tuple[dict[str, Any], dict[str, Any]]:
        with self.engine.begin() as connection:
            job = connection.execute(
                text(
                    """
                    SELECT status, verdict, failure_code, callback_event_id,
                           callback_received_at, callback_timestamp,
                           callback_body_sha256, lease_expires_at
                    FROM supplier_attachment_scan_job
                    WHERE id = :job_id
                    """
                ),
                {"job_id": scan.job_id},
            ).mappings().one()
            attachment = connection.execute(
                text(
                    """
                    SELECT attachment_status, scan_status, verified_at
                    FROM supplier_application_attachment
                    WHERE id = :attachment_id
                    """
                ),
                {"attachment_id": scan.attachment_id},
            ).mappings().one()
        return dict(job), dict(attachment)

    def close(self) -> None:
        with self.engine.begin() as connection:
            for scan in reversed(self.created):
                connection.execute(
                    text("DELETE FROM supplier_attachment_scan_job WHERE id = :job_id"),
                    {"job_id": scan.job_id},
                )
                connection.execute(
                    text(
                        "DELETE FROM supplier_application_attachment "
                        "WHERE id = :attachment_id"
                    ),
                    {"attachment_id": scan.attachment_id},
                )
                connection.execute(
                    text("DELETE FROM supplier_application WHERE id = :id"),
                    {"id": scan.application_id},
                )
                connection.execute(
                    text("DELETE FROM file_asset_version WHERE id = :id"),
                    {"id": scan.version_id},
                )
                connection.execute(
                    text("DELETE FROM file_asset WHERE id = :id"),
                    {"id": scan.asset_id},
                )
                connection.execute(
                    text("DELETE FROM user_account WHERE id = :id"),
                    {"id": scan.account_id},
                )
        self.engine.dispose()


@pytest.fixture
def callback_env(monkeypatch: pytest.MonkeyPatch):
    settings = get_settings()
    sync_url = settings.database_url.replace("+asyncpg", "+psycopg")
    asyncpg_url = sync_url.replace("+psycopg", "+asyncpg")
    monkeypatch.setattr(settings, "database_url", asyncpg_url)
    monkeypatch.setattr(settings, "supplier_scanner_provider_id", PROVIDER_ID)
    monkeypatch.setattr(settings, "supplier_scanner_webhook_secret", WEBHOOK_SECRET)
    if app_db_session._engine is not None:
        asyncio.run(dispose_engine())
    env = CallbackTestEnv(sync_url, asyncpg_url)
    try:
        yield env
    finally:
        env.close()


@pytest.fixture
def callback_client(callback_env: CallbackTestEnv):
    with TestClient(create_app(), raise_server_exceptions=False) as client:
        yield client


def signed_headers(body: bytes, timestamp: int | None = None) -> dict[str, str]:
    issued_at = int(time.time()) if timestamp is None else timestamp
    message = str(issued_at).encode("ascii") + b"." + body
    signature = "sha256=" + hmac.new(
        WEBHOOK_SECRET.encode("utf-8"), message, hashlib.sha256
    ).hexdigest()
    return {
        "Content-Type": "application/json",
        "X-Scanner-Timestamp": str(issued_at),
        "X-Scanner-Signature": signature,
    }


def callback_body(
    scan: SeededScan,
    *,
    event_id: str,
    verdict: str,
    failure_code: str | None = None,
    **overrides: Any,
) -> bytes:
    payload: dict[str, Any] = {
        "event_id": event_id,
        "job_id": str(scan.job_id),
        "attachment_id": str(scan.attachment_id),
        "file_asset_version_id": str(scan.version_id),
        "object_sha256": scan.object_sha256,
        "verdict": verdict,
    }
    if failure_code is not None:
        payload["failure_code"] = failure_code
    payload.update(overrides)
    return json.dumps(payload, separators=(",", ":")).encode("utf-8")


def post_callback(
    client: TestClient,
    body: bytes,
    *,
    path: str = CALLBACK_PATH,
    headers: dict[str, str] | None = None,
):
    return client.post(path, content=body, headers=headers or signed_headers(body))


def assert_pending_state(
    job: dict[str, Any], attachment: dict[str, Any], *, lease_present: bool = True
) -> None:
    assert job["status"] == "submitted"
    assert job["verdict"] is None
    assert job["failure_code"] is None
    assert job["callback_event_id"] is None
    assert job["callback_received_at"] is None
    assert job["callback_timestamp"] is None
    assert job["callback_body_sha256"] is None
    assert (job["lease_expires_at"] is not None) is lease_present
    assert attachment["attachment_status"] == "pending_validation"
    assert attachment["scan_status"] == "pending"
    assert attachment["verified_at"] is None


def test_clean_callback_persists_job_and_attachment_atomically(
    callback_env: CallbackTestEnv, callback_client: TestClient
) -> None:
    scan = callback_env.create_scan()
    event_id = f"evt-clean-{uuid4().hex}"
    body = callback_body(scan, event_id=event_id, verdict="clean")
    headers = signed_headers(body)

    response = post_callback(callback_client, body, headers=headers)

    assert response.status_code == 200, response.text
    assert response.json() == {"accepted": True, "duplicate": False, "verdict": "clean"}
    assert app_db_session._engine is not None
    assert app_db_session._engine.dialect.driver == "asyncpg"
    job, attachment = callback_env.read_state(scan)
    assert job["status"] == "clean"
    assert job["verdict"] == "clean"
    assert job["failure_code"] is None
    assert job["callback_event_id"] == event_id
    assert job["callback_received_at"] is not None
    assert job["callback_timestamp"] == int(headers["X-Scanner-Timestamp"])
    assert job["callback_body_sha256"] == hashlib.sha256(body).hexdigest()
    assert job["lease_expires_at"] is None
    assert attachment["attachment_status"] == "available"
    assert attachment["scan_status"] == "clean"
    assert attachment["verified_at"] is not None


def test_malicious_callback_quarantines_attachment(
    callback_env: CallbackTestEnv, callback_client: TestClient
) -> None:
    scan = callback_env.create_scan()
    event_id = f"evt-malicious-{uuid4().hex}"
    body = callback_body(
        scan, event_id=event_id, verdict="malicious", failure_code="infected"
    )
    headers = signed_headers(body)

    response = post_callback(callback_client, body, headers=headers)

    assert response.status_code == 200, response.text
    assert response.json()["verdict"] == "malicious"
    job, attachment = callback_env.read_state(scan)
    assert job["status"] == "infected"
    assert job["verdict"] == "malicious"
    assert job["failure_code"] == "infected"
    assert job["callback_event_id"] == event_id
    assert job["callback_body_sha256"] == hashlib.sha256(body).hexdigest()
    assert job["lease_expires_at"] is None
    assert attachment["attachment_status"] == "quarantined"
    assert attachment["scan_status"] == "infected"
    assert attachment["verified_at"] is None


def test_error_callback_leaves_attachment_pending_validation(
    callback_env: CallbackTestEnv, callback_client: TestClient
) -> None:
    scan = callback_env.create_scan()
    event_id = f"evt-error-{uuid4().hex}"
    body = callback_body(
        scan, event_id=event_id, verdict="error", failure_code="scanner_error"
    )
    headers = signed_headers(body)

    response = post_callback(callback_client, body, headers=headers)

    assert response.status_code == 200, response.text
    assert response.json()["verdict"] == "error"
    job, attachment = callback_env.read_state(scan)
    assert job["status"] == "error"
    assert job["verdict"] == "error"
    assert job["failure_code"] == "scanner_error"
    assert job["callback_event_id"] == event_id
    assert job["lease_expires_at"] is None
    assert attachment["attachment_status"] == "pending_validation"
    assert attachment["scan_status"] == "error"
    assert attachment["verified_at"] is None


def test_exact_duplicate_clean_callback_is_idempotent(
    callback_env: CallbackTestEnv, callback_client: TestClient
) -> None:
    scan = callback_env.create_scan()
    event_id = f"evt-duplicate-{uuid4().hex}"
    body = callback_body(scan, event_id=event_id, verdict="clean")
    headers = signed_headers(body)

    first = post_callback(callback_client, body, headers=headers)
    assert first.status_code == 200, first.text
    job_after_first, attachment_after_first = callback_env.read_state(scan)

    replay = post_callback(callback_client, body, headers=headers)

    assert replay.status_code == 200, replay.text
    assert replay.json() == {"accepted": True, "duplicate": True}
    job_after_replay, attachment_after_replay = callback_env.read_state(scan)
    assert job_after_replay == job_after_first
    assert attachment_after_replay == attachment_after_first


def test_conflicting_event_replay_is_rejected_without_state_change(
    callback_env: CallbackTestEnv, callback_client: TestClient
) -> None:
    scan = callback_env.create_scan()
    event_id = f"evt-conflict-{uuid4().hex}"
    first_body = callback_body(scan, event_id=event_id, verdict="clean")
    first = post_callback(callback_client, first_body)
    assert first.status_code == 200, first.text
    job_before, attachment_before = callback_env.read_state(scan)

    conflicting_body = callback_body(
        scan, event_id=event_id, verdict="error", failure_code="reused_event"
    )
    conflict = post_callback(callback_client, conflicting_body)

    assert conflict.status_code == 409, conflict.text
    assert conflict.json()["detail"] == "Scanner event ID was already used"
    job_after, attachment_after = callback_env.read_state(scan)
    assert job_after == job_before
    assert attachment_after == attachment_before


def test_new_event_after_terminal_job_is_rejected_by_state_guard(
    callback_env: CallbackTestEnv, callback_client: TestClient
) -> None:
    scan = callback_env.create_scan()
    first = post_callback(
        callback_client,
        callback_body(scan, event_id=f"evt-first-{uuid4().hex}", verdict="clean"),
    )
    assert first.status_code == 200, first.text
    job_before, attachment_before = callback_env.read_state(scan)

    second = post_callback(
        callback_client,
        callback_body(scan, event_id=f"evt-second-{uuid4().hex}", verdict="clean"),
    )

    assert second.status_code == 409, second.text
    assert second.json()["detail"] == "Scan job is not awaiting a live dispatch lease"
    job_after, attachment_after = callback_env.read_state(scan)
    assert job_after == job_before
    assert attachment_after == attachment_before


def test_expired_lease_callback_is_rejected_without_state_change(
    callback_env: CallbackTestEnv, callback_client: TestClient
) -> None:
    scan = callback_env.create_scan(
        lease_expires_at=datetime.now(UTC) - timedelta(minutes=1)
    )
    job_before, attachment_before = callback_env.read_state(scan)

    response = post_callback(
        callback_client,
        callback_body(scan, event_id=f"evt-expired-{uuid4().hex}", verdict="clean"),
    )

    assert response.status_code == 409, response.text
    assert response.json()["detail"] == "Scan job is not awaiting a live dispatch lease"
    job_after, attachment_after = callback_env.read_state(scan)
    assert job_after == job_before
    assert attachment_after == attachment_before
    assert_pending_state(job_after, attachment_after)


@pytest.mark.parametrize(
    ("field", "replacement"),
    [
        ("object_sha256", hashlib.sha256(b"wrong-object-digest").hexdigest()),
        ("file_asset_version_id", str(uuid4())),
        ("attachment_id", str(uuid4())),
    ],
)
def test_mismatched_callback_binding_is_rejected(
    callback_env: CallbackTestEnv,
    callback_client: TestClient,
    field: str,
    replacement: str,
) -> None:
    scan = callback_env.create_scan()
    job_before, attachment_before = callback_env.read_state(scan)
    body = callback_body(
        scan,
        event_id=f"evt-mismatch-{uuid4().hex}",
        verdict="clean",
        **{field: replacement},
    )

    response = post_callback(callback_client, body)

    assert response.status_code == 409, response.text
    assert response.json()["detail"] == "Scanner callback does not match the scan job"
    job_after, attachment_after = callback_env.read_state(scan)
    assert job_after == job_before
    assert attachment_after == attachment_before
    assert_pending_state(job_after, attachment_after)


def test_wrong_provider_path_and_job_provider_are_rejected(
    callback_env: CallbackTestEnv, callback_client: TestClient
) -> None:
    scan = callback_env.create_scan()
    job_before, attachment_before = callback_env.read_state(scan)
    body = callback_body(scan, event_id=f"evt-provider-{uuid4().hex}", verdict="clean")

    wrong_path = post_callback(
        callback_client,
        body,
        path="/api/v1/internal/scanner/some-other-provider/callback",
    )
    assert wrong_path.status_code == 404, wrong_path.text
    assert wrong_path.json()["detail"] == "Scanner callback is not configured"

    wrong_job_scan = callback_env.create_scan(job_provider_id="some-other-provider")
    wrong_job_body = callback_body(
        wrong_job_scan, event_id=f"evt-provider-job-{uuid4().hex}", verdict="clean"
    )
    wrong_job = post_callback(callback_client, wrong_job_body)
    assert wrong_job.status_code == 409, wrong_job.text
    assert wrong_job.json()["detail"] == "Scanner callback does not match the scan job"

    job_after, attachment_after = callback_env.read_state(scan)
    assert (job_after, attachment_after) == (job_before, attachment_before)
    assert_pending_state(job_after, attachment_after)
    job_after, attachment_after = callback_env.read_state(wrong_job_scan)
    assert_pending_state(job_after, attachment_after)


def test_invalid_signature_is_rejected_without_state_change(
    callback_env: CallbackTestEnv, callback_client: TestClient
) -> None:
    scan = callback_env.create_scan()
    job_before, attachment_before = callback_env.read_state(scan)
    body = callback_body(scan, event_id=f"evt-signature-{uuid4().hex}", verdict="clean")
    headers = signed_headers(body)
    headers["X-Scanner-Signature"] = "sha256=" + "0" * 64

    response = post_callback(callback_client, body, headers=headers)

    assert response.status_code == 401, response.text
    assert response.json()["detail"] == "Invalid scanner callback signature"
    job_after, attachment_after = callback_env.read_state(scan)
    assert job_after == job_before
    assert attachment_after == attachment_before
    assert_pending_state(job_after, attachment_after)


def test_zero_row_attachment_update_rolls_back_job_transition(
    callback_env: CallbackTestEnv, callback_client: TestClient
) -> None:
    scan = callback_env.create_scan()
    job_before, attachment_before = callback_env.read_state(scan)
    with callback_env.engine.begin() as connection:
        connection.execute(
            text(
                """
                CREATE OR REPLACE FUNCTION nomi_test_skip_attachment_update()
                RETURNS trigger AS $$
                BEGIN
                    RETURN NULL;
                END;
                $$ LANGUAGE plpgsql
                """
            )
        )
        connection.execute(
            text(
                """
                CREATE TRIGGER trg_nomi_test_skip_attachment_update
                BEFORE UPDATE ON supplier_application_attachment
                FOR EACH ROW EXECUTE FUNCTION nomi_test_skip_attachment_update()
                """
            )
        )
    try:
        body = callback_body(scan, event_id=f"evt-zero-row-{uuid4().hex}", verdict="clean")
        response = post_callback(callback_client, body)
    finally:
        with callback_env.engine.begin() as connection:
            connection.execute(
                text(
                    "DROP TRIGGER IF EXISTS trg_nomi_test_skip_attachment_update "
                    "ON supplier_application_attachment"
                )
            )
            connection.execute(
                text("DROP FUNCTION IF EXISTS nomi_test_skip_attachment_update()")
            )

    assert response.status_code == 409, response.text
    assert response.json()["detail"] == "Attachment is no longer awaiting this scan result"
    job_after, attachment_after = callback_env.read_state(scan)
    assert job_after == job_before
    assert attachment_after == attachment_before
    assert_pending_state(job_after, attachment_after)
