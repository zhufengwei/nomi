from dataclasses import dataclass
from typing import BinaryIO, Protocol


@dataclass(frozen=True, slots=True)
class StoredObject:
    key: str
    size_bytes: int
    sha256: str


class StorageUnavailableError(OSError):
    """The configured private storage backend could not complete the operation."""


def validate_storage_key(key: str) -> tuple[str, ...]:
    """Validate a server-generated object key and return its path parts."""
    if not isinstance(key, str) or not key or "\\" in key or "\x00" in key:
        raise ValueError("Invalid storage key")
    parts = key.split("/")
    if any(part in ("", ".", "..") or ":" in part for part in parts):
        raise ValueError("Invalid storage key")
    return tuple(parts)


class StorageAdapter(Protocol):
    """Provider-neutral interface for immutable private objects."""

    def put(
        self,
        key: str,
        source: BinaryIO,
        *,
        max_bytes: int,
    ) -> StoredObject: ...

    def open(self, key: str) -> BinaryIO: ...

    def delete(self, key: str) -> None: ...

    def exists(self, key: str) -> bool: ...
