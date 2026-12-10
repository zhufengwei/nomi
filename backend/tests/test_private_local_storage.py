import hashlib
import io
import os
from pathlib import Path

import pytest

from app.storage.local import LocalPrivateStorage


def test_local_storage_writes_and_reads_private_immutable_object(tmp_path: Path) -> None:
    storage = LocalPrivateStorage(tmp_path / "private")
    payload = b"private supplier evidence"
    stored = storage.put(
        "supplier-applications/123/evidence.bin",
        io.BytesIO(payload),
        max_bytes=1024,
    )

    assert stored.size_bytes == len(payload)
    assert stored.sha256 == hashlib.sha256(payload).hexdigest()
    assert storage.exists(stored.key)
    with storage.open(stored.key) as stream:
        assert stream.read() == payload

    with pytest.raises(FileExistsError):
        storage.put(stored.key, io.BytesIO(b"replacement"), max_bytes=1024)


def test_local_storage_rejects_path_traversal_and_absolute_keys(tmp_path: Path) -> None:
    storage = LocalPrivateStorage(tmp_path / "private")
    for key in ("../outside.bin", "/absolute.bin", "a/../../outside.bin", "a\\outside.bin"):
        with pytest.raises(ValueError):
            storage.put(key, io.BytesIO(b"x"), max_bytes=10)


def test_local_storage_enforces_size_limit_and_cleans_temporary_file(tmp_path: Path) -> None:
    root = tmp_path / "private"
    storage = LocalPrivateStorage(root)

    with pytest.raises(ValueError, match="size limit"):
        storage.put("uploads/too-large.bin", io.BytesIO(b"0123456789"), max_bytes=4)

    assert not (root / "uploads" / "too-large.bin").exists()
    assert list((root / "uploads").iterdir()) == []


@pytest.mark.skipif(os.name == "nt", reason="Directory symlink creation may require elevated Windows privileges")
def test_local_storage_rejects_symbolic_link_traversal(tmp_path: Path) -> None:
    root = tmp_path / "private"
    outside = tmp_path / "outside"
    outside.mkdir()
    storage = LocalPrivateStorage(root)
    (root / "linked").symlink_to(outside, target_is_directory=True)

    with pytest.raises(ValueError, match="symbolic link"):
        storage.put("linked/escape.bin", io.BytesIO(b"x"), max_bytes=10)


def test_local_storage_delete_is_idempotent(tmp_path: Path) -> None:
    storage = LocalPrivateStorage(tmp_path / "private")
    storage.put("uploads/file.bin", io.BytesIO(b"x"), max_bytes=10)

    storage.delete("uploads/file.bin")
    storage.delete("uploads/file.bin")

    assert not storage.exists("uploads/file.bin")

@pytest.mark.skipif(os.name == "nt", reason="POSIX permission bits are not available on Windows")
def test_local_storage_uses_private_directory_and_file_permissions(tmp_path: Path) -> None:
    root = tmp_path / "private"
    storage = LocalPrivateStorage(root)
    stored = storage.put("uploads/private.bin", io.BytesIO(b"private"), max_bytes=20)

    assert root.stat().st_mode & 0o777 == 0o700
    assert (root / "uploads").stat().st_mode & 0o777 == 0o700
    assert (root / stored.key).stat().st_mode & 0o777 == 0o600
