import hashlib
import socket
from io import BytesIO

from clamav_test_server import FakeClamdServer

from app.storage.clamav import ClamAvTcpScanner
from app.storage.scanning import MalwareScanStatus, is_scan_approved


def sha256_hex(payload: bytes) -> str:
    return hashlib.sha256(payload).hexdigest()


def test_clamav_clean_streams_exact_bytes_and_verifies_digest() -> None:
    payload = b"\x89PNG\r\n\x1a\nclean-object-bytes"
    server = FakeClamdServer()
    try:
        scanner = ClamAvTcpScanner(
            host="127.0.0.1",
            port=server.port,
            timeout_seconds=3,
            chunk_size=7,
        )
        result = scanner.scan(BytesIO(payload), expected_sha256=sha256_hex(payload))
        server.close()
        assert result.status is MalwareScanStatus.CLEAN
        assert result.scanner == "clamav"
        assert is_scan_approved(result)
        assert server.commands == [b"zINSTREAM\x00"]
        assert server.payloads == [payload]
        assert server.errors == []
    finally:
        server.close()


def test_clamav_found_is_malicious_and_never_approved() -> None:
    payload = b"eicar-like-test-payload"
    server = FakeClamdServer(b"stream: Eicar-Test-Signature FOUND\x00")
    try:
        scanner = ClamAvTcpScanner(host="127.0.0.1", port=server.port, timeout_seconds=3)
        result = scanner.scan(BytesIO(payload), expected_sha256=sha256_hex(payload))
        server.close()
        assert result.status is MalwareScanStatus.MALICIOUS
        assert result.scanner == "clamav"
        assert result.detail_code == "malware_found"
        assert not is_scan_approved(result)
        assert server.payloads == [payload]
    finally:
        server.close()


def test_clamav_clean_response_with_digest_mismatch_fails_closed() -> None:
    payload = b"expected-content"
    server = FakeClamdServer()
    try:
        scanner = ClamAvTcpScanner(host="127.0.0.1", port=server.port, timeout_seconds=3)
        result = scanner.scan(BytesIO(payload), expected_sha256="0" * 64)
        server.close()
        assert result.status is MalwareScanStatus.ERROR
        assert result.detail_code == "object_sha256_mismatch"
        assert not is_scan_approved(result)
    finally:
        server.close()


def test_clamav_error_response_is_error() -> None:
    payload = b"some-bytes"
    server = FakeClamdServer(b"stream: ERROR\x00")
    try:
        scanner = ClamAvTcpScanner(host="127.0.0.1", port=server.port, timeout_seconds=3)
        result = scanner.scan(BytesIO(payload), expected_sha256=sha256_hex(payload))
        server.close()
        assert result.status is MalwareScanStatus.ERROR
        assert result.detail_code == "clamav_scan_error"
        assert not is_scan_approved(result)
    finally:
        server.close()


def test_clamav_unexpected_and_empty_responses_are_errors() -> None:
    for response in (
        b"stream: unexpected\x00",
        b"NOT OK\x00",
        b"garbage stream: OK\x00",
        b"",
    ):
        payload = b"some-bytes"
        server = FakeClamdServer(response)
        try:
            scanner = ClamAvTcpScanner(
                host="127.0.0.1", port=server.port, timeout_seconds=3
            )
            result = scanner.scan(BytesIO(payload), expected_sha256=sha256_hex(payload))
            server.close()
            assert result.status is MalwareScanStatus.ERROR
            assert result.detail_code in {
                "clamav_unexpected_response",
                "clamav_protocol_error",
            }
            assert not is_scan_approved(result)
        finally:
            server.close()


def test_clamav_unterminated_oversized_response_is_protocol_error() -> None:
    payload = b"some-bytes"
    server = FakeClamdServer(b"stream: " + b"A" * 5000)
    try:
        scanner = ClamAvTcpScanner(host="127.0.0.1", port=server.port, timeout_seconds=3)
        result = scanner.scan(BytesIO(payload), expected_sha256=sha256_hex(payload))
        server.close()
        assert result.status is MalwareScanStatus.ERROR
        assert result.detail_code == "clamav_protocol_error"
        assert not is_scan_approved(result)
    finally:
        server.close()


def test_clamav_timeout_is_error() -> None:
    payload = b"slow-scan"
    server = FakeClamdServer(response=None, delay=0.4)
    try:
        scanner = ClamAvTcpScanner(
            host="127.0.0.1", port=server.port, timeout_seconds=0.1
        )
        result = scanner.scan(BytesIO(payload), expected_sha256=sha256_hex(payload))
        assert result.status is MalwareScanStatus.ERROR
        assert result.detail_code == "clamav_timeout"
        assert not is_scan_approved(result)
    finally:
        server.close()


def test_clamav_connection_failure_is_error() -> None:
    payload = b"no-server"
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    probe.bind(("127.0.0.1", 0))
    unused_port = int(probe.getsockname()[1])
    probe.close()
    scanner = ClamAvTcpScanner(
        host="127.0.0.1", port=unused_port, timeout_seconds=0.5
    )
    result = scanner.scan(BytesIO(payload), expected_sha256=sha256_hex(payload))
    assert result.status is MalwareScanStatus.ERROR
    assert result.detail_code in {"clamav_unavailable", "clamav_timeout"}
    assert not is_scan_approved(result)


def test_clamav_oversized_object_is_rejected_without_clean() -> None:
    payload = b"0123456789"
    server = FakeClamdServer()
    try:
        scanner = ClamAvTcpScanner(
            host="127.0.0.1",
            port=server.port,
            timeout_seconds=3,
            max_bytes=8,
            chunk_size=4,
        )
        result = scanner.scan(BytesIO(payload), expected_sha256=sha256_hex(payload))
        server.close()
        assert result.status is MalwareScanStatus.ERROR
        assert result.detail_code == "object_too_large"
        assert not is_scan_approved(result)
        assert server.payloads == [b"01234567"]
    finally:
        server.close()


def test_clamav_invalid_expected_digest_is_rejected_before_connecting() -> None:
    scanner = ClamAvTcpScanner(host="127.0.0.1", port=1, timeout_seconds=1)
    result = scanner.scan(BytesIO(b"data"), expected_sha256="not-a-digest")
    assert result.status is MalwareScanStatus.ERROR
    assert result.detail_code == "invalid_expected_sha256"
    assert not is_scan_approved(result)
