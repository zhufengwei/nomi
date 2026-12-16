import hashlib
import os
import stat
import tempfile
from pathlib import Path
from typing import BinaryIO

from app.storage.base import StoredObject


class LocalPrivateStorage:
    """Private local filesystem storage with immutable keys and atomic publication."""

    def __init__(self, root: str | Path, *, read_only: bool = False) -> None:
        self.root = Path(root).expanduser().resolve()
        if read_only:
            if not self.root.is_dir():
                raise FileNotFoundError("Private storage root does not exist")
            return
        self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
        os.chmod(self.root, 0o700)

    def _target_path(self, key: str, *, create_parents: bool = False) -> Path:
        if not isinstance(key, str) or not key or "\\" in key or "\x00" in key:
            raise ValueError("Invalid storage key")

        parts = key.split("/")
        if any(part in ("", ".", "..") or ":" in part for part in parts):
            raise ValueError("Invalid storage key")

        current = self.root
        for part in parts[:-1]:
            current = current / part
            if current.is_symlink():
                raise ValueError("Storage key traverses a symbolic link")
            if create_parents:
                current.mkdir(mode=0o700, exist_ok=True)
                os.chmod(current, 0o700)
            if not current.resolve().is_relative_to(self.root):
                raise ValueError("Storage key escapes the storage root")
        target = current / parts[-1]
        if target.is_symlink():
            raise ValueError("Storage object must not be a symbolic link")
        if not target.resolve().is_relative_to(self.root):
            raise ValueError("Storage key escapes the storage root")
        return target

    def put(self, key: str, source: BinaryIO, *, max_bytes: int) -> StoredObject:
        if max_bytes <= 0:
            raise ValueError("max_bytes must be greater than zero")

        target = self._target_path(key, create_parents=True)
        if target.exists():
            raise FileExistsError("Storage keys are immutable and cannot be overwritten")

        digest = hashlib.sha256()
        size_bytes = 0
        temporary_path: Path | None = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=target.parent,
                prefix=".nomi-upload-",
                delete=False,
            ) as temporary:
                temporary_path = Path(temporary.name)
                os.chmod(temporary_path, 0o600)
                while chunk := source.read(1024 * 1024):
                    if not isinstance(chunk, bytes):
                        raise TypeError("Storage input must be a binary stream")
                    size_bytes += len(chunk)
                    if size_bytes > max_bytes:
                        raise ValueError("Uploaded object exceeds the configured size limit")
                    digest.update(chunk)
                    temporary.write(chunk)
                temporary.flush()
                os.fsync(temporary.fileno())

            # A hard link publishes the complete object atomically and fails if
            # another writer already claimed the immutable key.
            os.link(temporary_path, target, follow_symlinks=False)
            return StoredObject(
                key=key,
                size_bytes=size_bytes,
                sha256=digest.hexdigest(),
            )
        finally:
            if temporary_path is not None:
                temporary_path.unlink(missing_ok=True)

    def open(self, key: str) -> BinaryIO:
        target = self._target_path(key)
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        descriptor = os.open(target, flags)
        try:
            if not stat.S_ISREG(os.fstat(descriptor).st_mode):
                raise ValueError("Storage object is not a regular file")
            return os.fdopen(descriptor, "rb")
        except Exception:
            os.close(descriptor)
            raise

    def delete(self, key: str) -> None:
        target = self._target_path(key)
        target.unlink(missing_ok=True)

    def exists(self, key: str) -> bool:
        target = self._target_path(key)
        return target.is_file()
