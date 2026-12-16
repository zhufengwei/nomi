"""Test-only scan dispatcher for the isolated browser media-upload E2E.

The browser E2E uploads an image through the real product workbench UI. The
upload endpoint enqueues a durable scan job just like production. This helper
claims that job through the production ``claim_scan_jobs`` primitive and sends
a properly signed callback to the real FastAPI scanner callback route. It
never mutates attachment or scan status directly.

Safety guardrails:
- requires ``NOMI_E2E_SCANNER_TEST_ONLY=1``;
- only accepts loopback database/callback hosts;
- refuses to use an unconfigured/``unavailable`` provider or a short secret;
- prints only sanitized identifiers and the callback response body.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import hmac
import json
import os
import sys
import time
import urllib.request
from urllib.parse import quote, urlparse
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.config import get_settings
from app.storage.scan_jobs import claim_scan_jobs

LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}


def _require_loopback(url: str, label: str) -> None:
    hostname = (urlparse(url).hostname or "").lower()
    if hostname not in LOOPBACK_HOSTS:
        raise ValueError(f"{label} must point to a loopback host")


def _parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--version-id", required=True, type=UUID)
    parser.add_argument("--verdict", required=True, choices=("clean", "malicious", "error"))
    parser.add_argument("--failure-code", default=None)
    return parser.parse_args()


def _post_callback(
    *, callback_base: str, body: bytes, timestamp: str, signature: str
) -> tuple[int, dict[str, object]]:
    request = urllib.request.Request(
        callback_base,
        data=body,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "X-Scanner-Timestamp": timestamp,
            "X-Scanner-Signature": signature,
        },
    )
    with urllib.request.urlopen(request, timeout=15) as response:
        status_code = response.status
        response_body = json.loads(response.read().decode("utf-8"))
    return status_code, response_body


async def _dispatch(args: argparse.Namespace) -> dict[str, object]:
    if os.environ.get("NOMI_E2E_SCANNER_TEST_ONLY") != "1":
        raise RuntimeError("NOMI_E2E_SCANNER_TEST_ONLY=1 is required for the test dispatcher")

    settings = get_settings()
    provider_id = settings.supplier_scanner_provider_id.strip()
    if not provider_id or provider_id.casefold() == "unavailable":
        raise RuntimeError("A configured test scanner provider id is required")
    secret = settings.supplier_scanner_webhook_secret.encode("utf-8")
    if len(secret) < 32:
        raise RuntimeError("A test scanner webhook secret of at least 32 bytes is required")

    database_url = settings.database_url
    _require_loopback(database_url, "database URL")
    callback_base = os.environ.get(
        "NOMI_SCANNER_CALLBACK_BASE_URL",
        "http://127.0.0.1:8000/api/v1/internal/scanner",
    ).rstrip("/")
    _require_loopback(callback_base, "callback base URL")

    engine = create_async_engine(database_url, pool_pre_ping=True)
    session_factory = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with session_factory() as session, session.begin():
            jobs = await claim_scan_jobs(
                session,
                provider_id=provider_id,
                batch_size=20,
                lease_seconds=90,
            )
        matching = [
            job for job in jobs if str(job["file_asset_version_id"]) == str(args.version_id)
        ]
        if len(jobs) != 1 or len(matching) != 1:
            raise RuntimeError(
                "Expected exactly one queued scan job for the uploaded image; "
                f"claimed={len(jobs)} matching={len(matching)}"
            )
        job = matching[0]
        if str(job["provider_id"]) != provider_id:
            raise RuntimeError("Claimed scan job provider mismatch")

        payload: dict[str, object] = {
            "event_id": f"nomi-browser-e2e-{uuid4()}",
            "job_id": str(job["id"]),
            "file_asset_version_id": str(job["file_asset_version_id"]),
            "object_sha256": str(job["object_sha256"]),
            "verdict": args.verdict,
        }
        if job["attachment_id"] is not None:
            payload["attachment_id"] = str(job["attachment_id"])
        if args.verdict != "clean":
            payload["failure_code"] = args.failure_code or (
                "e2e_simulated_malware" if args.verdict == "malicious" else "e2e_simulated_error"
            )

        body = json.dumps(payload, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
        timestamp = str(int(time.time()))
        signature = "sha256=" + hmac.new(
            secret, timestamp.encode("ascii") + b"." + body, hashlib.sha256
        ).hexdigest()
        status_code, response_body = await asyncio.to_thread(
            _post_callback,
            callback_base=f"{callback_base}/{quote(provider_id, safe='')}/callback",
            body=body,
            timestamp=timestamp,
            signature=signature,
        )
        return {
            "status": status_code,
            "response": response_body,
            "job_id": str(job["id"]),
            "attachment_id": (
                str(job["attachment_id"]) if job["attachment_id"] is not None else None
            ),
            "file_asset_version_id": str(job["file_asset_version_id"]),
            "verdict": args.verdict,
        }
    finally:
        await engine.dispose()


def main() -> int:
    try:
        result = asyncio.run(_dispatch(_parse_args()))
    except Exception as exc:  # noqa: BLE001 - test helper reports a clear non-zero failure
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1
    print(json.dumps(result, separators=(",", ":"), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
