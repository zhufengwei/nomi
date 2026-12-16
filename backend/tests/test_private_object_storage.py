"""Unit and loopback integration tests for the private object-storage adapters."""

from __future__ import annotations

import base64
import hashlib
import io
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

import pytest
from botocore.exceptions import ClientError, EndpointConnectionError

from app.core.config import Settings
from app.storage.base import StorageUnavailableError, validate_storage_key
from app.storage.factory import (
    clear_private_storage_cache,
    get_private_storage,
    validate_private_storage_settings,
)
from app.storage.local import LocalPrivateStorage
from app.storage.s3 import S3PrivateStorage

BUCKET = "nomi-private"
KEY = "enterprise-uploads/ent-1/object.bin"


def sha256_hex(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def client_error(code: str, status: int) -> ClientError:
    return ClientError(
        {
            "Error": {"Code": code, "Message": "test error"},
            "ResponseMetadata": {"HTTPStatusCode": status},
        },
        "TestOperation",
    )


def s3_settings(**overrides: Any) -> Settings:
    values: dict[str, Any] = {
        "private_storage_backend": "s3",
        "private_storage_s3_endpoint_url": "http://storage.internal:9000",
        "private_storage_s3_bucket": BUCKET,
        "private_storage_s3_region": "us-east-1",
        "private_storage_s3_access_key_id": "test-access-key",
        "private_storage_s3_secret_access_key": "test-secret-key",
        "private_storage_s3_addressing_style": "path",
        "private_storage_s3_timeout_seconds": 10,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


class FakeS3Client:
    def __init__(self, objects: dict[str, bytes] | None = None) -> None:
        self.objects: dict[str, bytes] = dict(objects or {})
        self.put_calls: list[dict[str, Any]] = []
        self.put_payloads: list[bytes] = []
        self.get_calls: list[dict[str, Any]] = []
        self.head_calls: list[dict[str, Any]] = []
        self.delete_calls: list[dict[str, Any]] = []
        self.error: Exception | None = None
        self.invalid_body = False

    def _maybe_fail(self) -> None:
        if self.error is not None:
            raise self.error

    def put_object(self, **kwargs: Any) -> dict[str, Any]:
        self._maybe_fail()
        payload = kwargs["Body"].read()
        self.put_calls.append({k: v for k, v in kwargs.items() if k != "Body"})
        self.put_payloads.append(payload)
        key = kwargs["Key"]
        if key in self.objects:
            raise client_error("PreconditionFailed", 412)
        self.objects[key] = payload
        return {"ETag": '"test-etag"'}

    def get_object(self, **kwargs: Any) -> dict[str, Any]:
        self._maybe_fail()
        self.get_calls.append(kwargs)
        key = kwargs["Key"]
        if key not in self.objects:
            raise client_error("NoSuchKey", 404)
        if self.invalid_body:
            return {"Body": None}
        return {"Body": io.BytesIO(self.objects[key])}

    def head_object(self, **kwargs: Any) -> dict[str, Any]:
        self._maybe_fail()
        self.head_calls.append(kwargs)
        key = kwargs["Key"]
        if key not in self.objects:
            raise client_error("404", 404)
        return {"ContentLength": len(self.objects[key])}

    def delete_object(self, **kwargs: Any) -> dict[str, Any]:
        self._maybe_fail()
        self.delete_calls.append(kwargs)
        self.objects.pop(kwargs["Key"], None)
        return {}


def test_validate_storage_key_rejects_traversal_and_control_keys() -> None:
    assert validate_storage_key(KEY) == ("enterprise-uploads", "ent-1", "object.bin")
    for invalid in (
        "",
        "../escape.bin",
        "/absolute.bin",
        "a//b.bin",
        "a/./b.bin",
        "a/../b.bin",
        "a\\b.bin",
        "a:b.bin",
        "a\x00b.bin",
    ):
        with pytest.raises(ValueError):
            validate_storage_key(invalid)


def test_factory_defaults_to_local_and_local_read_only_blocks_mutations(
    tmp_path: Path,
) -> None:
    settings = Settings(
        _env_file=None,
        private_storage_backend="local",
        private_storage_root=str(tmp_path / "private"),
    )
    assert validate_private_storage_settings(settings) == "local"
    writable = get_private_storage(settings)
    assert isinstance(writable, LocalPrivateStorage)
    writable.put("uploads/object.bin", io.BytesIO(b"private"), max_bytes=32)

    read_only = get_private_storage(settings, read_only=True)
    assert isinstance(read_only, LocalPrivateStorage)
    assert read_only.exists("uploads/object.bin")
    with read_only.open("uploads/object.bin") as stream:
        assert stream.read() == b"private"
    with pytest.raises(PermissionError):
        read_only.put("uploads/other.bin", io.BytesIO(b"x"), max_bytes=32)
    with pytest.raises(PermissionError):
        read_only.delete("uploads/object.bin")

    with pytest.raises(FileNotFoundError):
        LocalPrivateStorage(tmp_path / "missing", read_only=True)


@pytest.mark.parametrize(
    "overrides",
    [
        {"private_storage_backend": "gcs"},
        {"private_storage_backend": "s3", "private_storage_s3_endpoint_url": ""},
        {"private_storage_backend": "s3", "private_storage_s3_endpoint_url": "ftp://host:21"},
        {
            "private_storage_backend": "s3",
            "private_storage_s3_endpoint_url": "http://user:pass@host:9000",
        },
        {
            "private_storage_backend": "s3",
            "private_storage_s3_endpoint_url": "https://host:9000/prefix",
        },
        {"private_storage_backend": "s3", "private_storage_s3_bucket": ""},
        {"private_storage_backend": "s3", "private_storage_s3_bucket": "Upper_Case"},
        {"private_storage_backend": "s3", "private_storage_s3_bucket": "bad..bucket"},
        {"private_storage_backend": "s3", "private_storage_s3_region": " "},
        {"private_storage_backend": "s3", "private_storage_s3_access_key_id": ""},
        {"private_storage_backend": "s3", "private_storage_s3_secret_access_key": ""},
        {"private_storage_backend": "s3", "private_storage_s3_addressing_style": "dns"},
        {"private_storage_backend": "local", "private_storage_root": ""},
    ],
)
def test_factory_rejects_unknown_or_incomplete_storage_settings(
    overrides: dict[str, Any],
) -> None:
    with pytest.raises(ValueError):
        validate_private_storage_settings(s3_settings(**overrides))


def test_factory_builds_s3_storage_and_reuses_cached_client(monkeypatch) -> None:
    calls: list[dict[str, Any]] = []
    sentinel_client = object()

    def fake_boto3_client(service: str, **kwargs: Any) -> object:
        calls.append({"service": service, **kwargs})
        return sentinel_client

    monkeypatch.setattr("app.storage.factory.boto3.client", fake_boto3_client)
    clear_private_storage_cache()
    try:
        settings = s3_settings(private_storage_s3_endpoint_url="http://storage.internal:9000/")
        assert validate_private_storage_settings(settings) == "s3"
        first = get_private_storage(settings, read_only=True)
        second = get_private_storage(settings, read_only=True)
        assert isinstance(first, S3PrivateStorage)
        assert first.client is sentinel_client
        assert second.client is sentinel_client
        assert first.bucket == BUCKET and first.read_only is True
        assert len(calls) == 1
        call = calls[0]
        assert call["service"] == "s3"
        assert call["endpoint_url"] == "http://storage.internal:9000"
        assert call["region_name"] == "us-east-1"
        assert call["aws_access_key_id"] == "test-access-key"
        assert call["aws_secret_access_key"] == "test-secret-key"
        config = call["config"]
        assert config.signature_version == "s3v4"
        assert config.read_timeout == 10
        assert config.s3 == {"addressing_style": "path"}
    finally:
        clear_private_storage_cache()


def test_s3_put_streams_bounded_immutable_checksummed_object() -> None:
    client = FakeS3Client()
    storage = S3PrivateStorage(client=client, bucket=BUCKET)
    payload = b"immutable private enterprise object"
    stored = storage.put(KEY, io.BytesIO(payload), max_bytes=1024)

    assert stored.key == KEY
    assert stored.size_bytes == len(payload)
    assert stored.sha256 == sha256_hex(payload)
    assert client.objects == {KEY: payload}
    assert client.put_payloads == [payload]
    call = client.put_calls[0]
    assert call["Bucket"] == BUCKET
    assert call["Key"] == KEY
    assert call["ContentLength"] == len(payload)
    assert call["IfNoneMatch"] == "*"
    assert call["ChecksumSHA256"] == base64.b64encode(hashlib.sha256(payload).digest()).decode(
        "ascii"
    )

    with pytest.raises(FileExistsError):
        storage.put(KEY, io.BytesIO(b"replacement"), max_bytes=1024)
    assert client.objects[KEY] == payload

    with pytest.raises(ValueError, match="size limit"):
        storage.put("enterprise-uploads/too-large.bin", io.BytesIO(b"0123456789"), max_bytes=4)
    assert "enterprise-uploads/too-large.bin" not in client.objects


def test_s3_put_maps_storage_failures_without_faking_success() -> None:
    client = FakeS3Client()
    storage = S3PrivateStorage(client=client, bucket=BUCKET)
    client.error = client_error("InternalError", 500)
    with pytest.raises(StorageUnavailableError):
        storage.put(KEY, io.BytesIO(b"data"), max_bytes=32)
    client.error = EndpointConnectionError(endpoint_url="http://storage.internal:9000")
    with pytest.raises(StorageUnavailableError):
        storage.put(KEY, io.BytesIO(b"data"), max_bytes=32)
    assert client.objects == {}


def test_s3_open_exists_delete_and_read_only_boundaries() -> None:
    client = FakeS3Client({KEY: b"streamed bytes"})
    storage = S3PrivateStorage(client=client, bucket=BUCKET)

    assert storage.exists(KEY) is True
    assert storage.exists("enterprise-uploads/missing.bin") is False
    with storage.open(KEY) as stream:
        assert stream.read(4) == b"stre"
        assert stream.read() == b"amed bytes"
    with pytest.raises(FileNotFoundError):
        storage.open("enterprise-uploads/missing.bin")

    read_only = S3PrivateStorage(client=client, bucket=BUCKET, read_only=True)
    assert read_only.exists(KEY) is True
    with read_only.open(KEY) as stream:
        assert stream.read() == b"streamed bytes"
    with pytest.raises(PermissionError):
        read_only.put("enterprise-uploads/new.bin", io.BytesIO(b"x"), max_bytes=4)
    with pytest.raises(PermissionError):
        read_only.delete(KEY)

    storage.delete(KEY)
    storage.delete(KEY)
    assert client.objects == {}

    client.invalid_body = True
    client.objects[KEY] = b"x"
    with pytest.raises(StorageUnavailableError):
        storage.open(KEY)
    client.invalid_body = False


@pytest.mark.parametrize(
    "operation",
    ["exists", "open", "delete", "put"],
)
def test_s3_transient_failures_are_storage_unavailable(operation: str) -> None:
    client = FakeS3Client({KEY: b"data"})
    storage = S3PrivateStorage(client=client, bucket=BUCKET)
    client.error = client_error("AccessDenied", 403)
    with pytest.raises(StorageUnavailableError):
        if operation == "put":
            storage.put("enterprise-uploads/fail.bin", io.BytesIO(b"x"), max_bytes=4)
        elif operation == "open":
            storage.open(KEY)
        elif operation == "delete":
            storage.delete(KEY)
        else:
            storage.exists(KEY)


class _FakeS3Server:
    """Tiny loopback S3 REST surface for exercising the real boto3 client."""

    def __init__(self, bucket: str) -> None:
        self.bucket = bucket
        self.objects: dict[str, bytes] = {}
        self.requests: list[tuple[str, str, dict[str, str]]] = []
        server_ref = self

        class Handler(BaseHTTPRequestHandler):
            server_version = "FakeS3/1.0"

            def log_message(self, format: str, *args: Any) -> None:
                return

            def _key(self) -> str | None:
                parsed = urlparse(self.path)
                path = unquote(parsed.path).lstrip("/")
                if "/" not in path:
                    return None
                bucket, key = path.split("/", 1)
                if bucket != server_ref.bucket or not key:
                    return None
                return key

            def _send(self, status: int, payload: bytes = b"", *, headers: dict[str, str] | None = None) -> None:
                self.send_response(status)
                response_headers = dict(headers or {})
                if "Content-Length" not in response_headers:
                    response_headers["Content-Length"] = str(len(payload))
                for name, value in response_headers.items():
                    self.send_header(name, value)
                self.end_headers()
                if payload:
                    self.wfile.write(payload)

            def _error(self, status: int, code: str) -> None:
                body = f"<Error><Code>{code}</Code><Message>test</Message></Error>".encode()
                self._send(status, body, headers={"Content-Type": "application/xml"})

            def do_PUT(self) -> None:
                key = self._key()
                if key is None:
                    self._error(404, "NoSuchBucket")
                    return
                length = int(self.headers.get("Content-Length", "0"))
                payload = self.rfile.read(length)
                server_ref.requests.append(("PUT", key, dict(self.headers)))
                if key in server_ref.objects:
                    self._error(412, "PreconditionFailed")
                    return
                checksum = base64.b64encode(hashlib.sha256(payload).digest()).decode("ascii")
                if self.headers.get("x-amz-checksum-sha256") != checksum:
                    self._error(400, "BadDigest")
                    return
                server_ref.objects[key] = payload
                self._send(200, headers={"ETag": '"fake-etag"'})

            def do_GET(self) -> None:
                key = self._key()
                if key is None or key not in server_ref.objects:
                    self._error(404, "NoSuchKey")
                    return
                server_ref.requests.append(("GET", key, dict(self.headers)))
                self._send(
                    200,
                    server_ref.objects[key],
                    headers={"Content-Type": "application/octet-stream"},
                )

            def do_HEAD(self) -> None:
                key = self._key()
                if key is None or key not in server_ref.objects:
                    self._send(404)
                    return
                server_ref.requests.append(("HEAD", key, dict(self.headers)))
                self._send(200, headers={"Content-Length": str(len(server_ref.objects[key]))})

            def do_DELETE(self) -> None:
                key = self._key()
                if key is None:
                    self._error(404, "NoSuchBucket")
                    return
                server_ref.requests.append(("DELETE", key, dict(self.headers)))
                server_ref.objects.pop(key, None)
                self._send(204)

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self.thread.start()

    @property
    def endpoint(self) -> str:
        return f"http://127.0.0.1:{self.httpd.server_port}"

    def close(self) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()
        self.thread.join(timeout=2)


def test_real_boto3_client_round_trip_against_loopback_s3_surface() -> None:
    server = _FakeS3Server(BUCKET)
    clear_private_storage_cache()
    try:
        settings = s3_settings(private_storage_s3_endpoint_url=server.endpoint)
        storage = get_private_storage(settings)
        assert isinstance(storage, S3PrivateStorage)
        payload = b"\x89PNG\r\n\x1a\nreal-boto3-object"
        stored = storage.put(KEY, io.BytesIO(payload), max_bytes=1024)
        assert stored.sha256 == sha256_hex(payload)
        assert server.objects == {KEY: payload}
        assert server.requests[0][0] == "PUT"
        assert server.requests[0][1] == KEY
        assert server.requests[0][2].get("If-None-Match") == "*"

        assert storage.exists(KEY) is True
        with storage.open(KEY) as stream:
            assert stream.read() == payload
        assert storage.exists("enterprise-uploads/missing.bin") is False
        with pytest.raises(FileNotFoundError):
            storage.open("enterprise-uploads/missing.bin")
        with pytest.raises(FileExistsError):
            storage.put(KEY, io.BytesIO(b"replacement"), max_bytes=1024)

        read_only = get_private_storage(settings, read_only=True)
        with pytest.raises(PermissionError):
            read_only.delete(KEY)
        storage.delete(KEY)
        assert storage.exists(KEY) is False
    finally:
        clear_private_storage_cache()
        server.close()
