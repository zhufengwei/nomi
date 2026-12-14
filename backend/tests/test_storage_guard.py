"""Negative tests for the disposable storage-root guard.

These tests never create an engine or touch the filesystem beyond pytest's
temporary directory: they prove a mistaken or partial storage configuration is
rejected before the application can write or delete a real file.
"""

from __future__ import annotations

import db_guard
import pytest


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


def test_storage_guard_rejects_an_unmarked_non_temporary_directory(tmp_path, monkeypatch) -> None:
    repo_like = tmp_path / "deployment" / "uploads"
    repo_like.mkdir(parents=True)
    monkeypatch.setattr(db_guard.tempfile, "gettempdir", lambda: str(tmp_path / "elsewhere"))
    environ = {
        "NOMI_TEST_STORAGE_ROOT": str(repo_like),
        "NOMI_TEST_STORAGE_DISPOSABLE": "yes",
    }
    with pytest.raises(db_guard.DbGuardError, match="carry a .test-/nomi-test-/test-storage"):
        db_guard.validate_storage_environment(environ, repo_like)


def test_storage_guard_accepts_a_marked_root(tmp_path) -> None:
    root = tmp_path / ".test-storage"
    environ = {
        "NOMI_TEST_STORAGE_ROOT": str(root),
        "NOMI_TEST_STORAGE_DISPOSABLE": "true",
    }
    assert db_guard.validate_storage_environment(environ, root) == root.resolve()


def test_storage_guard_accepts_a_directory_under_the_system_temp_root(tmp_path, monkeypatch) -> None:
    root = tmp_path / "uploads"
    root.mkdir()
    monkeypatch.setattr(db_guard.tempfile, "gettempdir", lambda: str(tmp_path))
    environ = {
        "NOMI_TEST_STORAGE_ROOT": str(root),
        "NOMI_TEST_STORAGE_DISPOSABLE": "1",
    }
    assert db_guard.validate_storage_environment(environ, root) == root.resolve()
