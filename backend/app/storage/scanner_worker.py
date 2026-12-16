"""Production scan-job dispatcher worker.

Claims durable scan jobs through the controlled ``claim_scan_jobs`` function,
streams the immutable stored object to the configured ClamAV TCP endpoint,
verifies its SHA-256 digest, and reports the verdict only through the signed
scanner callback route (``nomi_apply_scan_verdict``). It never mutates scan
state directly.

Fail-closed behavior:
- refuses to start without a configured non-``unavailable`` provider id, a
  >=32-byte webhook secret, a callback base URL and a ClamAV host;
- scanner transport/protocol/integrity errors become explicit ``error``
  verdicts, never ``clean``;
- callback delivery failures release the job for bounded retry through
  ``release_scan_job_dispatch_failure``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import signal
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, urlparse
from uuid import UUID, uuid4

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.core.config import Settings, get_settings
from app.storage.base import StorageAdapter
from app.storage.clamav import ClamAvTcpScanner
from app.storage.factory import get_private_storage
from app.storage.scan_jobs import claim_scan_jobs, release_scan_job_dispatch_failure
from app.storage.scanning import MalwareScanResult, MalwareScanStatus, is_scan_approved
from app.storage.scanning_webhook import sign_scanner_webhook

logger = logging.getLogger("nomi.scanner_worker")

CallbackSender = Callable[[str, bytes, dict[str, str]], tuple[int, dict[str, Any]]]


def _sanitize_failure_code(value: str | None, fallback: str = "scan_failed") -> str:
    safe = "".join(char for char in (value or "") if char.isalnum() or char in "._-")[:80]
    return safe or fallback


@dataclass(frozen=True)
class ScanWorkerConfig:
    provider_id: str
    webhook_secret: bytes
    callback_base_url: str
    clamav_host: str
    clamav_port: int = 3310
    clamav_timeout_seconds: float = 30.0
    max_object_bytes: int = 20 * 1024 * 1024
    batch_size: int = 10
    lease_seconds: int = 90
    max_dispatch_attempts: int = 5
    poll_interval_seconds: float = 5.0
    callback_timeout_seconds: float = 15.0

    def __post_init__(self) -> None:
        provider_id = self.provider_id.strip()
        if not provider_id or provider_id.casefold() == "unavailable":
            raise ValueError("SUPPLIER_SCANNER_PROVIDER_ID must be configured for the worker")
        if len(provider_id) > 120 or any(
            char.isspace() or char in "/?#%" or ord(char) < 32 for char in provider_id
        ):
            raise ValueError(
                "SUPPLIER_SCANNER_PROVIDER_ID must be a single callback path segment"
            )
        if len(self.webhook_secret) < 32:
            raise ValueError("SUPPLIER_SCANNER_WEBHOOK_SECRET must be at least 32 bytes")
        parsed = urlparse(self.callback_base_url.strip())
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("SUPPLIER_SCANNER_CALLBACK_BASE_URL must be an http(s) URL")
        if not self.clamav_host.strip():
            raise ValueError("SUPPLIER_SCANNER_CLAMAV_HOST must be configured")
        if not 1 <= self.clamav_port <= 65535:
            raise ValueError("SUPPLIER_SCANNER_CLAMAV_PORT must be between 1 and 65535")
        if self.clamav_timeout_seconds <= 0 or self.clamav_timeout_seconds > 300:
            raise ValueError("ClamAV timeout must be between 1 and 300 seconds")
        if self.max_object_bytes <= 0:
            raise ValueError("max_object_bytes must be positive")
        if not 1 <= self.batch_size <= 100:
            raise ValueError("batch_size must be between 1 and 100")
        if not 15 <= self.lease_seconds <= 900:
            raise ValueError("lease_seconds must be between 15 and 900")
        if not 1 <= self.max_dispatch_attempts <= 20:
            raise ValueError("max_dispatch_attempts must be between 1 and 20")
        if self.poll_interval_seconds <= 0 or self.poll_interval_seconds > 300:
            raise ValueError("poll_interval_seconds must be between 1 and 300")
        if self.callback_timeout_seconds <= 0 or self.callback_timeout_seconds > 120:
            raise ValueError("callback_timeout_seconds must be between 1 and 120")
        # Jobs in one claim share the same lease timestamp and are scanned
        # sequentially. Refuse configurations where later jobs could start
        # after their lease has already expired.
        worst_case_batch_seconds = self.batch_size * (
            self.clamav_timeout_seconds + self.callback_timeout_seconds
        )
        if self.lease_seconds < worst_case_batch_seconds + 15:
            raise ValueError(
                "lease_seconds must cover batch_size sequential scan/callback "
                "timeouts plus 15 seconds headroom"
            )

    @property
    def provider(self) -> str:
        return self.provider_id.strip()

    @property
    def callback_url(self) -> str:
        base = self.callback_base_url.strip().rstrip("/")
        return f"{base}/{quote(self.provider, safe='')}/callback"

    @classmethod
    def from_settings(cls, settings: Settings) -> ScanWorkerConfig:
        return cls(
            provider_id=settings.supplier_scanner_provider_id.strip(),
            webhook_secret=settings.supplier_scanner_webhook_secret.encode("utf-8"),
            callback_base_url=settings.supplier_scanner_callback_base_url.strip(),
            clamav_host=settings.supplier_scanner_clamav_host.strip(),
            clamav_port=settings.supplier_scanner_clamav_port,
            clamav_timeout_seconds=float(settings.supplier_scanner_clamav_timeout_seconds),
            max_object_bytes=settings.supplier_attachment_max_bytes,
            batch_size=settings.supplier_scanner_worker_batch_size,
            lease_seconds=settings.supplier_scanner_worker_lease_seconds,
            max_dispatch_attempts=settings.supplier_scanner_worker_max_dispatch_attempts,
            poll_interval_seconds=float(settings.supplier_scanner_worker_poll_interval_seconds),
            callback_timeout_seconds=float(settings.supplier_scanner_callback_timeout_seconds),
        )


def post_scanner_callback(
    url: str,
    body: bytes,
    headers: dict[str, str],
    *,
    timeout_seconds: float,
) -> tuple[int, dict[str, Any]]:
    """Deliver one signed callback over HTTP and return status plus JSON body."""
    request = urllib.request.Request(url, data=body, method="POST", headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout_seconds) as response:
            raw = response.read(64 * 1024)
            try:
                payload = json.loads(raw.decode("utf-8")) if raw else {}
            except (UnicodeDecodeError, json.JSONDecodeError):
                payload = {}
            return response.status, payload if isinstance(payload, dict) else {}
    except urllib.error.HTTPError as exc:
        try:
            raw = exc.read(64 * 1024)
            payload = json.loads(raw.decode("utf-8")) if raw else {}
        except Exception:  # noqa: BLE001 - malformed error body is reported as empty
            payload = {}
        return exc.code, payload if isinstance(payload, dict) else {}


def verdict_from_scan_result(result: MalwareScanResult) -> tuple[str, str | None]:
    if is_scan_approved(result):
        return "clean", None
    detail = _sanitize_failure_code(result.detail_code)
    if result.status is MalwareScanStatus.MALICIOUS:
        return "malicious", detail
    if result.status is MalwareScanStatus.CLEAN:
        # A CLEAN result without an approved configured scanner identity must
        # never be forwarded as clean.
        return "error", _sanitize_failure_code("untrusted_scanner_result", detail)
    return "error", detail


class ScanWorker:
    """One-shot or polling scanner worker over the durable scan-job queue."""

    def __init__(
        self,
        *,
        config: ScanWorkerConfig,
        session_factory: async_sessionmaker[AsyncSession],
        scanner: Any,
        storage: StorageAdapter,
        callback_sender: CallbackSender | None = None,
    ) -> None:
        self.config = config
        self._session_factory = session_factory
        self._scanner = scanner
        self._storage = storage
        self._callback_sender: CallbackSender = callback_sender or (
            lambda url, body, headers: post_scanner_callback(
                url,
                body,
                headers,
                timeout_seconds=config.callback_timeout_seconds,
            )
        )

    async def _load_version(self, version_id: UUID) -> dict[str, Any] | None:
        async with self._session_factory() as session:
            result = await session.execute(
                text(
                    """
                    SELECT storage_key, sha256, byte_size
                    FROM file_asset_version
                    WHERE id = CAST(:version_id AS uuid)
                    """
                ),
                {"version_id": version_id},
            )
            row = result.mappings().one_or_none()
        return dict(row) if row is not None else None

    def _scan_stored_object(self, storage_key: str, expected_sha256: str) -> MalwareScanResult:
        try:
            with self._storage.open(storage_key) as source:
                return self._scanner.scan(source, expected_sha256=expected_sha256)
        except FileNotFoundError:
            return MalwareScanResult(
                status=MalwareScanStatus.ERROR,
                scanner="clamav",
                detail_code="object_not_found",
            )
        except ValueError:
            return MalwareScanResult(
                status=MalwareScanStatus.ERROR,
                scanner="clamav",
                detail_code="object_invalid",
            )
        except Exception as exc:  # noqa: BLE001 - any read/scan failure is non-clean
            logger.warning(
                "scanner object read/scan failed error=%s", type(exc).__name__
            )
            return MalwareScanResult(
                status=MalwareScanStatus.ERROR,
                scanner="clamav",
                detail_code="scan_failed",
            )

    async def _release_failed_delivery(self, job_id: UUID, error_code: str) -> bool:
        try:
            async with self._session_factory() as session, session.begin():
                return await release_scan_job_dispatch_failure(
                    session,
                    job_id=job_id,
                    provider_id=self.config.provider,
                    error_code=_sanitize_failure_code(error_code, "callback_failed"),
                    max_dispatch_attempts=self.config.max_dispatch_attempts,
                )
        except Exception as exc:  # noqa: BLE001 - release failure is logged and fail-closed
            logger.warning(
                "scanner dispatch release failed job=%s error=%s",
                job_id,
                type(exc).__name__,
            )
            return False

    async def _process_job(self, job: dict[str, Any]) -> str:
        job_id = UUID(str(job["id"]))
        version_id = UUID(str(job["file_asset_version_id"]))
        attachment_id = job.get("attachment_id")
        object_sha256 = str(job["object_sha256"])

        version = await self._load_version(version_id)
        if (
            version is None
            or not version.get("storage_key")
            or str(version.get("sha256")) != object_sha256
        ):
            verdict, failure_code = "error", "object_metadata_mismatch"
        elif int(version.get("byte_size") or 0) > self.config.max_object_bytes:
            verdict, failure_code = "error", "object_too_large"
        else:
            result = await asyncio.to_thread(
                self._scan_stored_object,
                str(version["storage_key"]),
                object_sha256,
            )
            verdict, failure_code = verdict_from_scan_result(result)

        payload: dict[str, Any] = {
            "event_id": f"nomi-scanner-worker-{uuid4()}",
            "job_id": str(job_id),
            "file_asset_version_id": str(version_id),
            "object_sha256": object_sha256,
            "verdict": verdict,
        }
        if attachment_id is not None:
            payload["attachment_id"] = str(attachment_id)
        if failure_code is not None:
            payload["failure_code"] = failure_code

        body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        timestamp = str(int(time.time()))
        signature = sign_scanner_webhook(
            body=body,
            timestamp=timestamp,
            secret=self.config.webhook_secret,
        )
        headers = {
            "Content-Type": "application/json",
            "X-Scanner-Timestamp": timestamp,
            "X-Scanner-Signature": signature,
        }
        try:
            status_code, response_payload = self._callback_sender(
                self.config.callback_url, body, headers
            )
        except Exception as exc:  # noqa: BLE001 - callback transport errors are retried
            logger.warning(
                "scanner callback transport failed job=%s error=%s",
                job_id,
                type(exc).__name__,
            )
            status_code, response_payload = 0, {}

        accepted = (
            status_code == 200
            and isinstance(response_payload, dict)
            and response_payload.get("accepted") is True
        )
        if accepted:
            logger.info(
                "scanner job applied job=%s version=%s verdict=%s",
                job_id,
                version_id,
                verdict,
            )
            return verdict

        error_code = (
            f"callback_http_{status_code}" if status_code else "callback_delivery_failed"
        )
        released = await self._release_failed_delivery(job_id, error_code)
        logger.warning(
            "scanner callback rejected job=%s status=%s released=%s",
            job_id,
            status_code,
            released,
        )
        return "released" if released else "release_failed"

    async def run_once(self) -> dict[str, int]:
        async with self._session_factory() as session, session.begin():
            jobs = await claim_scan_jobs(
                session,
                provider_id=self.config.provider,
                batch_size=self.config.batch_size,
                lease_seconds=self.config.lease_seconds,
                max_dispatch_attempts=self.config.max_dispatch_attempts,
            )
        summary = {
            "claimed": len(jobs),
            "clean": 0,
            "malicious": 0,
            "error": 0,
            "released": 0,
            "release_failed": 0,
        }
        for job in jobs:
            outcome = await self._process_job(job)
            summary[outcome] += 1
        return summary


def build_worker(settings: Settings) -> tuple[ScanWorker, Any, str]:
    config = ScanWorkerConfig.from_settings(settings)
    engine = create_async_engine(settings.database_url, pool_pre_ping=True)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    scanner = ClamAvTcpScanner(
        host=config.clamav_host,
        port=config.clamav_port,
        timeout_seconds=config.clamav_timeout_seconds,
        max_bytes=config.max_object_bytes,
    )
    storage = get_private_storage(settings, read_only=True)
    worker = ScanWorker(
        config=config,
        session_factory=session_factory,
        scanner=scanner,
        storage=storage,
    )
    return worker, engine, config.provider


async def _run(once: bool) -> int:
    try:
        worker, engine, provider = build_worker(get_settings())
    except Exception as exc:  # noqa: BLE001 - fail closed with a clear startup error
        print(json.dumps({"error": str(exc)}, ensure_ascii=False), file=sys.stderr)
        return 1
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except (NotImplementedError, RuntimeError):
            pass
    try:
        if once:
            try:
                summary = await worker.run_once()
            except Exception as exc:  # noqa: BLE001 - never leak connection details in tracebacks
                logger.error("scanner worker run failed error=%s", type(exc).__name__)
                return 1
            print(json.dumps(summary, separators=(",", ":"), ensure_ascii=False))
            return 0
        logger.info("scanner worker started provider=%s", provider)
        while not stop.is_set():
            claimed = 0
            try:
                summary = await worker.run_once()
                claimed = summary["claimed"]
                if claimed:
                    logger.info("scanner worker batch summary=%s", json.dumps(summary))
            except Exception as exc:  # noqa: BLE001 - keep worker alive for transient errors
                logger.error("scanner worker cycle failed error=%s", type(exc).__name__)
            if claimed == 0:
                try:
                    await asyncio.wait_for(stop.wait(), timeout=worker.config.poll_interval_seconds)
                except TimeoutError:
                    pass
        logger.info("scanner worker stopped")
        return 0
    finally:
        await engine.dispose()


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--once",
        action="store_true",
        help="Claim and process at most one batch, print a JSON summary and exit",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    return asyncio.run(_run(args.once))


if __name__ == "__main__":
    raise SystemExit(main())
