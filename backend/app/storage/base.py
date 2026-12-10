from dataclasses import dataclass
from typing import BinaryIO, Protocol


@dataclass(frozen=True, slots=True)
class StoredObject:
    key: str
    size_bytes: int
    sha256: str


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
