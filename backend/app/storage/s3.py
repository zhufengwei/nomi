"""Private S3-compatible object storage adapter."""

from __future__ import annotations

import base64
import hashlib
import logging
import tempfile
from typing import Any, BinaryIO, Self

from botocore.exceptions import BotoCoreError, ClientError

from app.storage.base import (
    StorageUnavailableError,
    StoredObject,
    validate_storage_key,
)

logger = logging.getLogger("nomi.storage.s3")


class _S3ObjectStream:
    """Streaming object body with the file-object/context-manager surface callers expect."""

    def __init__(self, body: Any) -> None:
        self._body = body

    def read(self, size: int = -1) -> bytes:
        return self._body.read(size)

    def close(self) -> None:
        self._body.close()

    def __enter__(self) -> Self:
        return self

    def __exit__(self, *_args: object) -> bool:
        self.close()
        return False


def _error_code(exc: ClientError) -> str:
    return str(exc.response.get("Error", {}).get("Code", ""))


def _http_status(exc: ClientError) -> int | None:
    status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
    return status if isinstance(status, int) else None


def _is_not_found(exc: ClientError) -> bool:
    return _http_status(exc) == 404 or _error_code(exc) in {"NoSuchKey", "NotFound", "404"}


class S3PrivateStorage:
    """Private S3-compatible storage for immutable, server-keyed objects.

    Writes use conditional create semantics (``IfNoneMatch='*'``) so an existing
    key is never overwritten, plus a SHA-256 checksum header so the service can
    reject a corrupted transfer. Buckets must be provisioned privately outside
    this adapter; public access and public ACLs are never configured here.
    """

    def __init__(self, *, client: Any, bucket: str, read_only: bool = False) -> None:
        if not isinstance(bucket, str) or not bucket.strip():
            raise ValueError("S3 bucket is required")
        if client is None:
            raise ValueError("S3 client is required")
        self.client = client
        self.bucket = bucket.strip()
        self.read_only = read_only

    def _log_failure(self, operation: str, exc: Exception) -> None:
        if isinstance(exc, ClientError):
            logger.warning(
                "S3 storage operation failed operation=%s code=%s status=%s",
                operation,
                _error_code(exc) or "unknown",
                _http_status(exc),
            )
            return
        logger.warning(
            "S3 storage operation failed operation=%s error=%s",
            operation,
            type(exc).__name__,
        )

    def put(self, key: str, source: BinaryIO, *, max_bytes: int) -> StoredObject:
        if max_bytes <= 0:
            raise ValueError("max_bytes must be greater than zero")
        if self.read_only:
            raise PermissionError("Private storage is read-only")
        validate_storage_key(key)

        digest = hashlib.sha256()
        size_bytes = 0
        with tempfile.TemporaryFile() as staged:
            while chunk := source.read(1024 * 1024):
                if not isinstance(chunk, bytes):
                    raise TypeError("Storage input must be a binary stream")
                size_bytes += len(chunk)
                if size_bytes > max_bytes:
                    raise ValueError("Uploaded object exceeds the configured size limit")
                digest.update(chunk)
                staged.write(chunk)
            staged.seek(0)
            checksum = base64.b64encode(digest.digest()).decode("ascii")
            try:
                self.client.put_object(
                    Bucket=self.bucket,
                    Key=key,
                    Body=staged,
                    ContentLength=size_bytes,
                    ContentType="application/octet-stream",
                    ChecksumSHA256=checksum,
                    IfNoneMatch="*",
                )
            except ClientError as exc:
                if _http_status(exc) == 412 or _error_code(exc) == "PreconditionFailed":
                    raise FileExistsError(
                        "Storage keys are immutable and cannot be overwritten"
                    ) from exc
                self._log_failure("put", exc)
                raise StorageUnavailableError("Private object storage put failed") from exc
            except BotoCoreError as exc:
                self._log_failure("put", exc)
                raise StorageUnavailableError("Private object storage put failed") from exc
        return StoredObject(key=key, size_bytes=size_bytes, sha256=digest.hexdigest())

    def open(self, key: str) -> BinaryIO:
        validate_storage_key(key)
        try:
            response = self.client.get_object(Bucket=self.bucket, Key=key)
        except ClientError as exc:
            if _is_not_found(exc):
                raise FileNotFoundError("Private storage object does not exist") from exc
            self._log_failure("open", exc)
            raise StorageUnavailableError("Private object storage open failed") from exc
        except BotoCoreError as exc:
            self._log_failure("open", exc)
            raise StorageUnavailableError("Private object storage open failed") from exc

        body = response.get("Body")
        if body is None or not hasattr(body, "read") or not hasattr(body, "close"):
            raise StorageUnavailableError("Private object storage returned an invalid stream")
        return _S3ObjectStream(body)

    def delete(self, key: str) -> None:
        if self.read_only:
            raise PermissionError("Private storage is read-only")
        validate_storage_key(key)
        try:
            self.client.delete_object(Bucket=self.bucket, Key=key)
        except ClientError as exc:
            if _is_not_found(exc):
                return
            self._log_failure("delete", exc)
            raise StorageUnavailableError("Private object storage delete failed") from exc
        except BotoCoreError as exc:
            self._log_failure("delete", exc)
            raise StorageUnavailableError("Private object storage delete failed") from exc

    def exists(self, key: str) -> bool:
        validate_storage_key(key)
        try:
            self.client.head_object(Bucket=self.bucket, Key=key)
        except ClientError as exc:
            if _is_not_found(exc):
                return False
            self._log_failure("exists", exc)
            raise StorageUnavailableError("Private object storage existence check failed") from exc
        except BotoCoreError as exc:
            self._log_failure("exists", exc)
            raise StorageUnavailableError("Private object storage existence check failed") from exc
        return True
