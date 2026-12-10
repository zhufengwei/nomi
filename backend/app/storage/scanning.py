from dataclasses import dataclass
from enum import StrEnum
from typing import BinaryIO, Protocol


class MalwareScanStatus(StrEnum):
    CLEAN = "clean"
    MALICIOUS = "malicious"
    UNAVAILABLE = "unavailable"
    ERROR = "error"


@dataclass(frozen=True, slots=True)
class MalwareScanResult:
    status: MalwareScanStatus
    scanner: str
    detail_code: str


class MalwareScanner(Protocol):
    """Provider-neutral malware scanning contract.

    Implementations must return CLEAN only after a successful scan of the
    complete immutable object. Transport failures, timeouts, unsupported
    formats, and missing providers must never be translated to CLEAN.
    """

    def scan(self, source: BinaryIO, *, expected_sha256: str) -> MalwareScanResult: ...


class UnavailableMalwareScanner:
    """Safe default until a trusted scanner is explicitly configured."""

    def scan(self, source: BinaryIO, *, expected_sha256: str) -> MalwareScanResult:
        # Deliberately do not consume or approve the object. The upload remains
        # pending/quarantined and the download API must continue to deny it.
        del source, expected_sha256
        return MalwareScanResult(
            status=MalwareScanStatus.UNAVAILABLE,
            scanner="unavailable",
            detail_code="scanner_not_configured",
        )


def is_scan_approved(result: MalwareScanResult) -> bool:
    """Only an explicit clean verdict from a scanner may pass this gate."""
    scanner_id = result.scanner.strip() if isinstance(result.scanner, str) else ""
    return (
        result.status is MalwareScanStatus.CLEAN
        and bool(scanner_id)
        and scanner_id.casefold() != "unavailable"
    )
