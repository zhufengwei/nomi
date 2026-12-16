import asyncio
import hashlib
import json
import threading
from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
from typing import Any
from urllib.parse import urlparse
from uuid import UUID, uuid4

import pytest
from clamav_test_server import FakeClamdServer
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import Settings, get_settings
from app.db import session as app_db_session
from app.db.session import dispose_engine
from app.main import create_app
from app.storage.clamav import ClamAvTcpScanner
from app.storage.local import LocalPrivateStorage
from app.storage.scanner_worker import (
    ScanWorker,
    ScanWorkerConfig,
    post_scanner_callback,
    verdict_from_scan_result,
)
from app.storage.scanning import MalwareScanResult, MalwareScanStatus
from app.storage.scanning_webhook import sign_scanner_webhook, verify_scanner_webhook

PROVIDER_ID = "nomi_scanner_worker_test"
WEBHOOK_SECRET = "scanner-worker-test-only-webhook-secret-32b"
CALLBACK_BASE_URL = "http://testserver/api/v1/internal/scanner"


def sha256_hex(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def valid_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "supplier_scanner_provider_id": PROVIDER_ID,
        "supplier_scanner_webhook_secret": WEBHOOK_SECRET,
        "supplier_scanner_callback_base_url": CALLBACK_BASE_URL,
        "supplier_scanner_clamav_host": "127.0.0.1",
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def test_worker_config_fails_closed_without_provider_secret_callback_or_scanner() -> None:
    assert ScanWorkerConfig.from_settings(valid_settings()).provider == PROVIDER_ID
    for overrides in (
        {"supplier_scanner_provider_id": ""},
        {"supplier_scanner_provider_id": " unavailable "},
        {"supplier_scanner_provider_id": "bad/provider"},
        {"supplier_scanner_webhook_secret": "too-short"},
        {"supplier_scanner_callback_base_url": ""},
        {"supplier_scanner_callback_base_url": "file:///tmp/callback"},
        {"supplier_scanner_clamav_host": ""},
        {
            "supplier_scanner_worker_batch_size": 2,
            "supplier_scanner_worker_lease_seconds": 90,
        },
    ):
        with pytest.raises(ValueError):
            ScanWorkerConfig.from_settings(valid_settings(**overrides))


def test_scanner_webhook_signature_roundtrip_and_bad_timestamp() -> None:
    body = b'{"event_id":"evt-1","verdict":"clean"}'
    timestamp = "1790000000"
    signature = sign_scanner_webhook(
        body=body, timestamp=timestamp, secret=WEBHOOK_SECRET.encode("utf-8")
    )
    assert verify_scanner_webhook(
        body=body,
        timestamp=timestamp,
        signature=signature,
        secret=WEBHOOK_SECRET.encode("utf-8"),
        now_epoch=1790000000,
    )
    assert not verify_scanner_webhook(
        body=body + b" ",
        timestamp=timestamp,
        signature=signature,
        secret=WEBHOOK_SECRET.encode("utf-8"),
        now_epoch=1790000000,
    )
    with pytest.raises(ValueError):
        sign_scanner_webhook(body=body, timestamp="not-a-timestamp", secret=b"x" * 32)
    with pytest.raises(ValueError):
        sign_scanner_webhook(body=body, timestamp=timestamp, secret=b"")


def test_verdict_from_scan_result_never_approves_untrusted_clean() -> None:
    approved = MalwareScanResult(
        status=MalwareScanStatus.CLEAN,
        scanner="clamav",
        detail_code="scan_clean",
    )
    assert verdict_from_scan_result(approved) == ("clean", None)

    malicious = MalwareScanResult(
        status=MalwareScanStatus.MALICIOUS,
        scanner="clamav",
        detail_code="malware_found",
    )
    assert verdict_from_scan_result(malicious) == ("malicious", "malware_found")

    unavailable = MalwareScanResult(
        status=MalwareScanStatus.UNAVAILABLE,
        scanner="unavailable",
        detail_code="scanner_not_configured",
    )
    assert verdict_from_scan_result(unavailable) == ("error", "scanner_not_configured")

    untrusted_clean = MalwareScanResult(
        status=MalwareScanStatus.CLEAN,
        scanner="unavailable",
        detail_code="scan_clean",
    )
    assert verdict_from_scan_result(untrusted_clean) == (
        "error",
        "untrusted_scanner_result",
    )


def test_post_scanner_callback_reports_success_and_http_error_bodies() -> None:
    captured: list[tuple[str, dict[str, str], bytes]] = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length)
            lowered = {key.lower(): value for key, value in self.headers.items()}
            captured.append((self.path, lowered, body))
            if self.path == "/ok":
                status, payload = 200, {"accepted": True, "duplicate": False}
            else:
                status, payload = 409, {"detail": "conflict"}
            data = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, format: str, *args: Any) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        base = f"http://127.0.0.1:{server.server_port}"
        headers = {
            "Content-Type": "application/json",
            "X-Scanner-Timestamp": "1790000000",
            "X-Scanner-Signature": "sha256=" + "a" * 64,
        }
        ok_status, ok_payload = post_scanner_callback(
            f"{base}/ok", b'{"x":1}', headers, timeout_seconds=2
        )
        rejected_status, rejected_payload = post_scanner_callback(
            f"{base}/reject", b'{"x":2}', headers, timeout_seconds=2
        )
        assert ok_status == 200 and ok_payload == {"accepted": True, "duplicate": False}
        assert rejected_status == 409 and rejected_payload == {"detail": "conflict"}
        assert captured[0][0] == "/ok"
        assert captured[0][1]["x-scanner-signature"] == "sha256=" + "a" * 64
        assert captured[0][2] == b'{"x":1}'
        assert captured[1][2] == b'{"x":2}'
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


@dataclass
class SeededWorkerJob:
    account_id: UUID
    asset_id: UUID
    version_id: UUID
    job_id: UUID
    attachment_id: UUID | None
    application_id: UUID | None
    storage_key: str
    sha256: str


class WorkerDbEnv:
    def __init__(self, sync_url: str, asyncpg_url: str) -> None:
        self.sync_url = sync_url
        self.asyncpg_url = asyncpg_url
        self.engine = create_engine(sync_url)
        self.storage = LocalPrivateStorage(get_settings().private_storage_root)
        self.created: list[SeededWorkerJob] = []

    def seed_job(
        self,
        payload: bytes,
        *,
        provider_id: str = PROVIDER_ID,
        with_scan_state: bool = True,
        with_attachment: bool = False,
        file_exists: bool = True,
        object_sha256: str | None = None,
        version_sha256: str | None = None,
        byte_size: int | None = None,
    ) -> SeededWorkerJob:
        account_id = uuid4()
        asset_id = uuid4()
        version_id = uuid4()
        job_id = uuid4()
        attachment_id = uuid4() if with_attachment else None
        application_id = uuid4() if with_attachment else None
        actual_sha = sha256_hex(payload)
        version_sha = version_sha256 if version_sha256 is not None else actual_sha
        job_sha = object_sha256 if object_sha256 is not None else actual_sha
        size = len(payload) if byte_size is None else byte_size
        storage_key = f"worker-tests/{uuid4().hex}.bin"
        if file_exists:
            self.storage.put(storage_key, BytesIO(payload), max_bytes=10 * 1024 * 1024)
        idempotency_key = f"worker-test-{uuid4().hex}"
        with self.engine.begin() as connection:
            connection.execute(
                text(
                    """
                    INSERT INTO user_account
                        (id, identity_provider, subject_id, email, display_name)
                    VALUES
                        (:id, 'scanner_worker_test', :subject_id, :email, 'Scanner Worker Test')
                    """
                ),
                {
                    "id": account_id,
                    "subject_id": f"scanner-worker-{account_id}",
                    "email": f"scanner-worker-{account_id}@example.test",
                },
            )
            if application_id is not None:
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
                        (:asset_id, :storage_key, 'worker-test.bin',
                         'application/octet-stream', :size, :sha256,
                         :account_id, 'enterprise_owned', 'private')
                    """
                ),
                {
                    "asset_id": asset_id,
                    "storage_key": storage_key,
                    "size": size,
                    "sha256": actual_sha,
                    "account_id": account_id,
                },
            )
            connection.execute(
                text(
                    """
                    INSERT INTO file_asset_version
                        (id, file_asset_id, version_no, storage_key, sha256, byte_size)
                    VALUES
                        (:version_id, :asset_id, 1, :storage_key, :sha256, :size)
                    """
                ),
                {
                    "version_id": version_id,
                    "asset_id": asset_id,
                    "storage_key": storage_key,
                    "sha256": version_sha,
                    "size": size,
                },
            )
            if attachment_id is not None:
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
                             'worker-test.bin', 'application/octet-stream', :size,
                             :account_id, :asset_id, :version_id, 'evidence',
                             'pending_validation', 'application/octet-stream',
                             'application/octet-stream', :job_sha, 'pending')
                        """
                    ),
                    {
                        "attachment_id": attachment_id,
                        "application_id": application_id,
                        "storage_key": storage_key,
                        "size": size,
                        "account_id": account_id,
                        "asset_id": asset_id,
                        "version_id": version_id,
                        "job_sha": job_sha,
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
                        (:job_id, :attachment_id, :version_id, :job_sha,
                         :provider_id, 'queued', 1, :idempotency_key, 0, NULL)
                    """
                ),
                {
                    "job_id": job_id,
                    "attachment_id": attachment_id,
                    "version_id": version_id,
                    "job_sha": job_sha,
                    "provider_id": provider_id,
                    "idempotency_key": idempotency_key,
                },
            )
            if with_scan_state:
                connection.execute(
                    text(
                        """
                        INSERT INTO file_asset_version_scan_state
                            (file_asset_version_id, scan_status, availability_status,
                             provider_code, last_scan_job_id)
                        VALUES
                            (:version_id, 'pending', 'unavailable', :provider_id, :job_id)
                        """
                    ),
                    {
                        "version_id": version_id,
                        "provider_id": provider_id,
                        "job_id": job_id,
                    },
                )
        seeded = SeededWorkerJob(
            account_id=account_id,
            asset_id=asset_id,
            version_id=version_id,
            job_id=job_id,
            attachment_id=attachment_id,
            application_id=application_id,
            storage_key=storage_key,
            sha256=job_sha,
        )
        self.created.append(seeded)
        return seeded

    def read_job(self, job_id: UUID) -> dict[str, Any]:
        with self.engine.begin() as connection:
            row = connection.execute(
                text(
                    """
                    SELECT status, verdict, failure_code, callback_event_id,
                           dispatch_attempts, lease_expires_at, last_dispatch_error
                    FROM supplier_attachment_scan_job
                    WHERE id = :job_id
                    """
                ),
                {"job_id": job_id},
            ).mappings().one()
        return dict(row)

    def read_scan_state(self, version_id: UUID) -> dict[str, Any] | None:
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
            ).mappings().one_or_none()
        return dict(row) if row is not None else None

    def read_attachment(self, attachment_id: UUID) -> dict[str, Any]:
        with self.engine.begin() as connection:
            row = connection.execute(
                text(
                    """
                    SELECT attachment_status, scan_status, verified_at
                    FROM supplier_application_attachment
                    WHERE id = :attachment_id
                    """
                ),
                {"attachment_id": attachment_id},
            ).mappings().one()
        return dict(row)

    def close(self) -> None:
        with self.engine.begin() as connection:
            for seeded in reversed(self.created):
                connection.execute(
                    text(
                        "DELETE FROM file_asset_version_scan_state "
                        "WHERE file_asset_version_id = :version_id"
                    ),
                    {"version_id": seeded.version_id},
                )
                connection.execute(
                    text("DELETE FROM supplier_attachment_scan_job WHERE id = :job_id"),
                    {"job_id": seeded.job_id},
                )
                if seeded.attachment_id is not None:
                    connection.execute(
                        text(
                            "DELETE FROM supplier_application_attachment "
                            "WHERE id = :attachment_id"
                        ),
                        {"attachment_id": seeded.attachment_id},
                    )
                if seeded.application_id is not None:
                    connection.execute(
                        text("DELETE FROM supplier_application WHERE id = :id"),
                        {"id": seeded.application_id},
                    )
                connection.execute(
                    text("DELETE FROM file_asset_version WHERE id = :version_id"),
                    {"version_id": seeded.version_id},
                )
                connection.execute(
                    text("DELETE FROM file_asset WHERE id = :asset_id"),
                    {"asset_id": seeded.asset_id},
                )
                connection.execute(
                    text("DELETE FROM user_account WHERE id = :account_id"),
                    {"account_id": seeded.account_id},
                )
        for seeded in self.created:
            try:
                self.storage.delete(seeded.storage_key)
            except FileNotFoundError:
                pass
        self.engine.dispose()


@pytest.fixture
def worker_env(monkeypatch: pytest.MonkeyPatch):
    settings = get_settings()
    if "+asyncpg" in settings.database_url:
        asyncpg_url = settings.database_url
        sync_url = settings.database_url.replace("+asyncpg", "+psycopg")
    else:
        sync_url = settings.database_url
        asyncpg_url = sync_url.replace("+psycopg", "+asyncpg")
    monkeypatch.setattr(settings, "database_url", asyncpg_url)
    monkeypatch.setattr(settings, "supplier_scanner_provider_id", PROVIDER_ID)
    monkeypatch.setattr(settings, "supplier_scanner_webhook_secret", WEBHOOK_SECRET)
    if app_db_session._engine is not None:
        asyncio.run(dispose_engine())
    env = WorkerDbEnv(sync_url, asyncpg_url)
    try:
        yield env
    finally:
        if app_db_session._engine is not None:
            asyncio.run(dispose_engine())
        env.close()


@pytest.fixture
def worker_client(worker_env: WorkerDbEnv):
    with TestClient(create_app(), raise_server_exceptions=False) as client:
        yield client


def client_callback_sender(client: TestClient, captured: list[bytes] | None = None):
    def sender(url: str, body: bytes, headers: dict[str, str]) -> tuple[int, dict[str, Any]]:
        path = urlparse(url).path
        response = client.post(path, content=body, headers=headers)
        try:
            payload = response.json()
        except ValueError:
            payload = {}
        if captured is not None:
            captured.append(body)
        return response.status_code, payload if isinstance(payload, dict) else {}

    return sender


def worker_config(
    *,
    clamav_port: int,
    batch_size: int = 2,
    lease_seconds: int = 90,
    max_dispatch_attempts: int = 5,
) -> ScanWorkerConfig:
    return ScanWorkerConfig(
        provider_id=PROVIDER_ID,
        webhook_secret=WEBHOOK_SECRET.encode("utf-8"),
        callback_base_url=CALLBACK_BASE_URL,
        clamav_host="127.0.0.1",
        clamav_port=clamav_port,
        clamav_timeout_seconds=3.0,
        max_object_bytes=1024 * 1024,
        batch_size=batch_size,
        lease_seconds=lease_seconds,
        max_dispatch_attempts=max_dispatch_attempts,
        poll_interval_seconds=1.0,
        callback_timeout_seconds=5.0,
    )


def run_worker_once(
    env: WorkerDbEnv,
    *,
    server: FakeClamdServer,
    callback_sender,
    max_dispatch_attempts: int = 5,
) -> dict[str, int]:
    config = worker_config(
        clamav_port=server.port,
        max_dispatch_attempts=max_dispatch_attempts,
    )
    engine = create_async_engine(env.asyncpg_url, pool_pre_ping=True)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    worker = ScanWorker(
        config=config,
        session_factory=session_factory,
        scanner=ClamAvTcpScanner(
            host=config.clamav_host,
            port=config.clamav_port,
            timeout_seconds=config.clamav_timeout_seconds,
            max_bytes=config.max_object_bytes,
        ),
        storage=LocalPrivateStorage(get_settings().private_storage_root, read_only=True),
        callback_sender=callback_sender,
    )

    async def run() -> dict[str, int]:
        try:
            return await worker.run_once()
        finally:
            await engine.dispose()

    return asyncio.run(run())


def test_worker_claims_version_only_job_scans_and_applies_signed_clean_callback(
    worker_env: WorkerDbEnv, worker_client: TestClient
) -> None:
    payload = b"clean-worker-object"
    seeded = worker_env.seed_job(payload)
    server = FakeClamdServer()
    try:
        summary = run_worker_once(
            worker_env,
            server=server,
            callback_sender=client_callback_sender(worker_client),
        )
        server.close()
    finally:
        server.close()

    assert summary == {
        "claimed": 1,
        "clean": 1,
        "malicious": 0,
        "error": 0,
        "released": 0,
        "release_failed": 0,
    }
    job = worker_env.read_job(seeded.job_id)
    assert job["status"] == "clean" and job["verdict"] == "clean"
    assert job["failure_code"] is None
    assert job["callback_event_id"] is not None
    assert job["dispatch_attempts"] == 1
    assert job["lease_expires_at"] is None
    state = worker_env.read_scan_state(seeded.version_id)
    assert state is not None
    assert state["scan_status"] == "clean"
    assert state["availability_status"] == "available"
    assert state["verified_at"] is not None
    assert state["last_scan_job_id"] == seeded.job_id
    assert server.payloads == [payload]


@pytest.mark.parametrize(
    (
        "response",
        "expected_summary_verdict",
        "expected_job_status",
        "expected_job_verdict",
        "expected_failure",
        "expected_scan_status",
        "expected_availability",
    ),
    [
        (
            b"stream: Eicar-Test-Signature FOUND\x00",
            "malicious",
            "infected",
            "malicious",
            "malware_found",
            "infected",
            "quarantined",
        ),
        (
            b"stream: ERROR\x00",
            "error",
            "error",
            "error",
            "clamav_scan_error",
            "error",
            "unavailable",
        ),
    ],
)
def test_worker_applies_malicious_and_error_verdicts_without_clean(
    worker_env: WorkerDbEnv,
    worker_client: TestClient,
    response: bytes,
    expected_summary_verdict: str,
    expected_job_status: str,
    expected_job_verdict: str,
    expected_failure: str,
    expected_scan_status: str,
    expected_availability: str,
) -> None:
    seeded = worker_env.seed_job(b"non-clean-object")
    server = FakeClamdServer(response)
    try:
        summary = run_worker_once(
            worker_env,
            server=server,
            callback_sender=client_callback_sender(worker_client),
        )
        server.close()
    finally:
        server.close()

    assert summary["claimed"] == 1
    assert summary[expected_summary_verdict] == 1
    assert summary["clean"] == 0
    job = worker_env.read_job(seeded.job_id)
    assert job["status"] == expected_job_status
    assert job["verdict"] == expected_job_verdict
    assert job["failure_code"] == expected_failure
    state = worker_env.read_scan_state(seeded.version_id)
    assert state is not None
    assert state["scan_status"] == expected_scan_status
    assert state["availability_status"] == expected_availability
    assert state["verified_at"] is None


def test_worker_fails_closed_on_metadata_mismatch_and_missing_object(
    worker_env: WorkerDbEnv, worker_client: TestClient
) -> None:
    mismatched = worker_env.seed_job(b"integrity-object", object_sha256="0" * 64)
    missing = worker_env.seed_job(b"missing-object", file_exists=False)
    server = FakeClamdServer()
    try:
        summary = run_worker_once(
            worker_env,
            server=server,
            callback_sender=client_callback_sender(worker_client),
        )
        server.close()
    finally:
        server.close()

    assert summary["claimed"] == 2
    assert summary["error"] == 2
    assert summary["clean"] == 0
    assert server.payloads == []
    mismatch_job = worker_env.read_job(mismatched.job_id)
    assert mismatch_job["status"] == "error"
    assert mismatch_job["verdict"] == "error"
    assert mismatch_job["failure_code"] == "object_metadata_mismatch"
    mismatch_state = worker_env.read_scan_state(mismatched.version_id)
    assert mismatch_state is not None
    assert mismatch_state["scan_status"] == "error"
    assert mismatch_state["availability_status"] == "unavailable"
    missing_job = worker_env.read_job(missing.job_id)
    assert missing_job["status"] == "error"
    assert missing_job["failure_code"] == "object_not_found"
    missing_state = worker_env.read_scan_state(missing.version_id)
    assert missing_state is not None
    assert missing_state["scan_status"] == "error"
    assert missing_state["availability_status"] == "unavailable"


def test_worker_callback_failure_releases_for_retry_and_never_fakes_clean(
    worker_env: WorkerDbEnv, worker_client: TestClient
) -> None:
    payload = b"retryable-object"
    seeded = worker_env.seed_job(payload)
    server = FakeClamdServer()
    try:
        first = run_worker_once(
            worker_env,
            server=server,
            callback_sender=lambda url, body, headers: (503, {"detail": "unavailable"}),
            max_dispatch_attempts=2,
        )
        job_after_release = worker_env.read_job(seeded.job_id)
        state_after_release = worker_env.read_scan_state(seeded.version_id)
        second = run_worker_once(
            worker_env,
            server=server,
            callback_sender=client_callback_sender(worker_client),
            max_dispatch_attempts=2,
        )
        server.close()
    finally:
        server.close()

    assert first["claimed"] == 1 and first["released"] == 1
    assert job_after_release["status"] == "queued"
    assert job_after_release["verdict"] is None
    assert job_after_release["dispatch_attempts"] == 1
    assert job_after_release["last_dispatch_error"] == "callback_http_503"
    assert job_after_release["lease_expires_at"] is None
    assert state_after_release is not None
    assert state_after_release["scan_status"] == "pending"
    assert state_after_release["availability_status"] == "unavailable"
    assert state_after_release["verified_at"] is None

    assert second["claimed"] == 1 and second["clean"] == 1
    job_after_retry = worker_env.read_job(seeded.job_id)
    assert job_after_retry["status"] == "clean"
    assert job_after_retry["dispatch_attempts"] == 2
    assert job_after_retry["failure_code"] is None
    state_after_retry = worker_env.read_scan_state(seeded.version_id)
    assert state_after_retry is not None
    assert state_after_retry["scan_status"] == "clean"
    assert state_after_retry["availability_status"] == "available"
    assert server.payloads == [payload, payload]


def test_worker_stops_retrying_at_limit_without_clean_state(
    worker_env: WorkerDbEnv,
) -> None:
    seeded = worker_env.seed_job(b"callback-down-object")
    server = FakeClamdServer()
    try:
        summary = run_worker_once(
            worker_env,
            server=server,
            callback_sender=lambda url, body, headers: (503, {"detail": "unavailable"}),
            max_dispatch_attempts=1,
        )
        server.close()
    finally:
        server.close()

    assert summary["claimed"] == 1 and summary["released"] == 1
    job = worker_env.read_job(seeded.job_id)
    assert job["status"] == "error"
    assert job["verdict"] == "error"
    assert job["dispatch_attempts"] == 1
    assert job["last_dispatch_error"] == "callback_http_503"
    state = worker_env.read_scan_state(seeded.version_id)
    assert state is not None
    assert state["scan_status"] == "pending"
    assert state["availability_status"] == "unavailable"
    assert state["verified_at"] is None


def test_worker_handles_attachment_bound_job_payload(
    worker_env: WorkerDbEnv, worker_client: TestClient
) -> None:
    payload = b"legacy-attachment-object"
    seeded = worker_env.seed_job(payload, with_attachment=True)
    assert seeded.attachment_id is not None
    captured: list[bytes] = []
    server = FakeClamdServer()
    try:
        summary = run_worker_once(
            worker_env,
            server=server,
            callback_sender=client_callback_sender(worker_client, captured),
        )
        server.close()
    finally:
        server.close()

    assert summary["claimed"] == 1 and summary["clean"] == 1
    sent = json.loads(captured[0].decode("utf-8"))
    assert sent["attachment_id"] == str(seeded.attachment_id)
    job = worker_env.read_job(seeded.job_id)
    assert job["status"] == "clean" and job["verdict"] == "clean"
    attachment = worker_env.read_attachment(seeded.attachment_id)
    assert attachment["attachment_status"] == "available"
    assert attachment["scan_status"] == "clean"
    assert attachment["verified_at"] is not None
    state = worker_env.read_scan_state(seeded.version_id)
    assert state is not None
    assert state["scan_status"] == "clean"
    assert state["availability_status"] == "available"
