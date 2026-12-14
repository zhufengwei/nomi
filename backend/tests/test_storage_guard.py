"""Negative tests for the disposable storage-root guard.

These tests never create an engine or write application files: they prove a
mistaken or disguised storage configuration is rejected before the application
can write or delete a real file.
"""

from __future__ import annotations

import os

import db_guard
import pytest


def _symlink_or_skip(target, link) -> None:
    try:
        os.symlink(target, link, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"symlink creation is unavailable on this host: {exc}")


def test_storage_guard_is_off_when_both_values_are_absent(tmp_path) -> None:
    assert db_guard.validate_storage_environment({}, tmp_path / "private") is None


@pytest.mark.parametrize(
    "environ",
    [
        {"NOMI_TEST_STORAGE_ROOT": "ignored"},
        {"NOMI_TEST_STORAGE_DISPOSABLE": "1"},
    ],
)
def test_storage_guard_requires_both_values(environ, tmp_path) -> None:
    with pytest.raises(db_guard.DbGuardError, match="must be set together"):
        db_guard.validate_storage_environment(environ, tmp_path / "private")


@pytest.mark.parametrize("marker", ["", "0", "false", "no", "maybe"])
def test_storage_guard_rejects_non_disposable_marker(marker, tmp_path) -> None:
    environ = {
        "NOMI_TEST_STORAGE_ROOT": str(tmp_path / "private"),
        "NOMI_TEST_STORAGE_DISPOSABLE": marker,
    }
    with pytest.raises(db_guard.DbGuardError, match="must be set together"):
        db_guard.validate_storage_environment(environ, tmp_path / "private")


def test_storage_guard_rejects_a_root_the_app_would_not_use(tmp_path) -> None:
    environ = {
        "NOMI_TEST_STORAGE_ROOT": str(tmp_path / "test-storage"),
        "NOMI_TEST_STORAGE_DISPOSABLE": "1",
    }
    with pytest.raises(db_guard.DbGuardError, match="must equal the application"):
        db_guard.validate_storage_environment(environ, tmp_path / "other-root")


def test_storage_guard_rejects_the_repository_default(tmp_path) -> None:
    default_root = tmp_path / "var" / "private-uploads"
    environ = {
        "NOMI_TEST_STORAGE_ROOT": str(default_root),
        "NOMI_TEST_STORAGE_DISPOSABLE": "1",
    }
    with pytest.raises(db_guard.DbGuardError, match="var/private-uploads"):
        db_guard.validate_storage_environment(environ, default_root)


@pytest.mark.parametrize(
    "persistent_root",
    [
        "/srv/nomi/customer-test-storage",
        "/data/nomi-test-uploads",
        "/var/lib/nomi/.test-storage",
    ],
)
def test_storage_guard_rejects_disguised_persistent_paths(persistent_root, tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(db_guard.tempfile, "gettempdir", lambda: str(tmp_path))
    environ = {
        "NOMI_TEST_STORAGE_ROOT": persistent_root,
        "NOMI_TEST_STORAGE_DISPOSABLE": "1",
    }
    with pytest.raises(db_guard.DbGuardError, match="must be a unique directory under the system temporary directory"):
        db_guard.validate_storage_environment(environ, persistent_root)


def test_storage_guard_rejects_the_temporary_root_itself(tmp_path, monkeypatch) -> None:
    monkeypatch.setattr(db_guard.tempfile, "gettempdir", lambda: str(tmp_path))
    environ = {
        "NOMI_TEST_STORAGE_ROOT": str(tmp_path),
        "NOMI_TEST_STORAGE_DISPOSABLE": "1",
    }
    with pytest.raises(db_guard.DbGuardError, match="must be a unique directory under the system temporary directory"):
        db_guard.validate_storage_environment(environ, tmp_path)


def test_storage_guard_rejects_a_temporary_symlink_to_a_persistent_directory(tmp_path, monkeypatch) -> None:
    persistent = tmp_path / "persistent" / "customer-test-storage"
    persistent.mkdir(parents=True)
    temporary_root = tmp_path / "tmp-root"
    temporary_root.mkdir()
    link = temporary_root / "uploads"
    _symlink_or_skip(persistent, link)
    monkeypatch.setattr(db_guard.tempfile, "gettempdir", lambda: str(temporary_root))
    environ = {
        "NOMI_TEST_STORAGE_ROOT": str(link),
        "NOMI_TEST_STORAGE_DISPOSABLE": "1",
    }
    with pytest.raises(db_guard.DbGuardError, match="must be a unique directory under the system temporary directory"):
        db_guard.validate_storage_environment(environ, link)


def test_storage_guard_accepts_a_unique_temporary_directory(tmp_path, monkeypatch) -> None:
    root = tmp_path / "nomi-test-storage-4f3a2c1b"
    monkeypatch.setattr(db_guard.tempfile, "gettempdir", lambda: str(tmp_path))
    environ = {
        "NOMI_TEST_STORAGE_ROOT": str(root),
        "NOMI_TEST_STORAGE_DISPOSABLE": "true",
    }
    assert db_guard.validate_storage_environment(environ, root) == root.resolve()


def test_storage_guard_accepts_a_temporary_symlink_to_another_temporary_directory(
    tmp_path, monkeypatch
) -> None:
    real_root = tmp_path / "nomi-test-storage-9a8b7c6d"
    real_root.mkdir()
    link = tmp_path / "uploads-link"
    _symlink_or_skip(real_root, link)
    monkeypatch.setattr(db_guard.tempfile, "gettempdir", lambda: str(tmp_path))
    environ = {
        "NOMI_TEST_STORAGE_ROOT": str(link),
        "NOMI_TEST_STORAGE_DISPOSABLE": "1",
    }
    assert db_guard.validate_storage_environment(environ, link) == real_root.resolve()
