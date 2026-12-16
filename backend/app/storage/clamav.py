"""ClamAV TCP (clamd INSTREAM) malware scanner adapter.

The adapter streams the immutable stored object directly to clamd while
computing its SHA-256 digest. It returns CLEAN only when clamd explicitly
reports OK *and* the streamed bytes match the expected digest. Every transport,
protocol, size, integrity or parsing failure is converted to a non-clean
verdict so callers remain fail-closed.
"""

from __future__ import annotations

import hashlib
import socket
import struct
import time
from typing import BinaryIO

from app.storage.scanning import MalwareScanResult, MalwareScanStatus


def _error(detail_code: str) -> MalwareScanResult:
    return MalwareScanResult(
        status=MalwareScanStatus.ERROR,
        scanner="clamav",
        detail_code=detail_code,
    )


class ClamAvTcpScanner:
    """Stream a file to a clamd TCP endpoint using the ``zINSTREAM`` protocol."""

    def __init__(
        self,
        *,
        host: str,
        port: int = 3310,
        timeout_seconds: float = 30.0,
        max_bytes: int = 20 * 1024 * 1024,
        chunk_size: int = 64 * 1024,
    ) -> None:
        if not isinstance(host, str) or not host.strip():
            raise ValueError("ClamAV host is required")
        if not isinstance(port, int) or isinstance(port, bool) or not 1 <= port <= 65535:
            raise ValueError("ClamAV port must be between 1 and 65535")
        if timeout_seconds <= 0:
            raise ValueError("ClamAV timeout must be positive")
        if max_bytes <= 0:
            raise ValueError("ClamAV max_bytes must be positive")
        if chunk_size <= 0:
            raise ValueError("ClamAV chunk_size must be positive")
        self.host = host.strip()
        self.port = port
        self.timeout_seconds = float(timeout_seconds)
        self.max_bytes = max_bytes
        self.chunk_size = chunk_size

    def scan(self, source: BinaryIO, *, expected_sha256: str) -> MalwareScanResult:
        if (
            len(expected_sha256) != 64
            or any(char not in "0123456789abcdef" for char in expected_sha256)
        ):
            return _error("invalid_expected_sha256")

        digest = hashlib.sha256()
        total_bytes = 0
        deadline = time.monotonic() + self.timeout_seconds

        def remaining() -> float:
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError("ClamAV scan deadline exceeded")
            return left

        try:
            with socket.create_connection(
                (self.host, self.port), timeout=self.timeout_seconds
            ) as connection:
                connection.settimeout(remaining())
                connection.sendall(b"zINSTREAM\x00")
                while True:
                    try:
                        chunk = source.read(self.chunk_size)
                    except OSError:
                        return _error("object_read_failed")
                    if not chunk:
                        break
                    if not isinstance(chunk, bytes):
                        return _error("object_read_failed")
                    total_bytes += len(chunk)
                    if total_bytes > self.max_bytes:
                        try:
                            connection.settimeout(remaining())
                            connection.sendall(struct.pack(">I", 0))
                        except OSError:
                            pass
                        return _error("object_too_large")
                    digest.update(chunk)
                    connection.settimeout(remaining())
                    connection.sendall(struct.pack(">I", len(chunk)) + chunk)
                connection.settimeout(remaining())
                connection.sendall(struct.pack(">I", 0))
                response_bytes = b""
                while b"\x00" not in response_bytes and len(response_bytes) < 4096:
                    connection.settimeout(remaining())
                    part = connection.recv(1024)
                    if not part:
                        break
                    response_bytes += part
        except TimeoutError:
            return _error("clamav_timeout")
        except OSError:
            return _error("clamav_unavailable")
        except (TypeError, ValueError):
            return _error("object_read_failed")

        if b"\x00" not in response_bytes and len(response_bytes) >= 4096:
            return _error("clamav_protocol_error")
        response = response_bytes.split(b"\x00", 1)[0].decode("utf-8", "replace").strip()
        if not response:
            return _error("clamav_protocol_error")
        upper = response.upper()
        if "ERROR" in upper:
            return _error("clamav_scan_error")
        if not response.lower().startswith("stream:"):
            return _error("clamav_unexpected_response")
        if upper.endswith("FOUND"):
            return MalwareScanResult(
                status=MalwareScanStatus.MALICIOUS,
                scanner="clamav",
                detail_code="malware_found",
            )
        if response == "stream: OK":
            if digest.hexdigest() != expected_sha256:
                return _error("object_sha256_mismatch")
            return MalwareScanResult(
                status=MalwareScanStatus.CLEAN,
                scanner="clamav",
                detail_code="scan_clean",
            )
        return _error("clamav_unexpected_response")
