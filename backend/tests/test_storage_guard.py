"""Negative tests for the disposable storage-root guard.

These tests never create an engine or write application files: they prove a
mistaken or disguised storage configuration is rejected before the application
can write or delete a real file. They also prove the root must be created by
this run: a borrowed, shared or pre-existing temporary directory is rejected
even when it is empty and under the system temporary directory.
"""

from __future__ import annotations

import os

import db_guard
import pytest

TOKEN_A = "a1b2c3d4e5f60718293a4b5c6d7e8f90"
TOKEN_B = "ffeeddccbbaa99887766554433221100"


def _symlink_or_skip(target, link) -> None:
    try:
        os.symlink(target, link, target_is_directory=True)
    except OSError as exc:
        pytest.skip(f"symlink creation is unavailable on this host: {exc}")


def _make_run_root(parent, suffix: str = "4f3a2c1b", token: str = TOKEN_A):
    root = parent / f"{db_guard.STORAGE_RUN_DIR_PREFIX}{suffix}"
    root.mkdir()
    (root / db_guard.STORAGE_RUN_MARKER).write_text(token, encoding="utf-8")
    return root


def _environ(root, token: str = TOKEN_A) -> dict[str, str]:
    return {
        db_guard.ENV_TEST_STORAGE_ROOT: str(root),
        db_guard.ENV_TEST_STORAGE_TOKEN: token,
        db_guard.ENV_STORAGE_DISPOSABLE: "1",
    }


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


def test_storage_guard_accepts_a_run_created_temporary_directory(tmp_path, monkeypatch) -> None:
    root = _make_run_root(tmp_path)
    monkeypatch.setattr(db_guard.tempfile, "gettempdir", lambda: str(tmp_path))
    environ = _environ(root)
    environ[db_guard.ENV_STORAGE_DISPOSABLE] = "true"
    assert db_guard.validate_storage_environment(environ, root) == root.resolve()


def test_storage_guard_rejects_an_existing_shared_temporary_directory(tmp_path, monkeypatch) -> None:
    shared = tmp_path / f"{db_guard.STORAGE_RUN_DIR_PREFIX}shared"
    shared.mkdir()
    monkeypatch.setattr(db_guard.tempfile, "gettempdir", lambda: str(tmp_path))
    with pytest.raises(db_guard.DbGuardError, match="no readable .*run root"):
        db_guard.validate_storage_environment(_environ(shared), shared)


def test_storage_guard_rejects_a_directory_without_the_run_prefix(tmp_path, monkeypatch) -> None:
    caller_supplied = tmp_path / "caller-supplied-uploads"
    caller_supplied.mkdir()
    (caller_supplied / db_guard.STORAGE_RUN_MARKER).write_text(TOKEN_A, encoding="utf-8")
    monkeypatch.setattr(db_guard.tempfile, "gettempdir", lambda: str(tmp_path))
    with pytest.raises(db_guard.DbGuardError, match="must be created by this run"):
        db_guard.validate_storage_environment(_environ(caller_supplied), caller_supplied)


def test_storage_guard_requires_a_run_token(tmp_path, monkeypatch) -> None:
    root = _make_run_root(tmp_path)
    monkeypatch.setattr(db_guard.tempfile, "gettempdir", lambda: str(tmp_path))
    environ = _environ(root)
    del environ[db_guard.ENV_TEST_STORAGE_TOKEN]
    with pytest.raises(db_guard.DbGuardError, match="per-run random hex token"):
        db_guard.validate_storage_environment(environ, root)


def test_storage_guard_rejects_a_marker_from_another_run(tmp_path, monkeypatch) -> None:
    root = _make_run_root(tmp_path, token=TOKEN_A)
    monkeypatch.setattr(db_guard.tempfile, "gettempdir", lambda: str(tmp_path))
    with pytest.raises(db_guard.DbGuardError, match="belongs to a different run"):
        db_guard.validate_storage_environment(_environ(root, token=TOKEN_B), root)


def test_storage_guard_keeps_concurrent_runs_isolated(tmp_path, monkeypatch) -> None:
    first = _make_run_root(tmp_path, suffix="11111111", token=TOKEN_A)
    second = _make_run_root(tmp_path, suffix="22222222", token=TOKEN_B)
    monkeypatch.setattr(db_guard.tempfile, "gettempdir", lambda: str(tmp_path))

    assert db_guard.validate_storage_environment(_environ(first, TOKEN_A), first) == first.resolve()
    assert db_guard.validate_storage_environment(_environ(second, TOKEN_B), second) == second.resolve()

    with pytest.raises(db_guard.DbGuardError, match="belongs to a different run"):
        db_guard.validate_storage_environment(_environ(first, TOKEN_B), first)
    with pytest.raises(db_guard.DbGuardError, match="belongs to a different run"):
        db_guard.validate_storage_environment(_environ(second, TOKEN_A), second)


def test_storage_guard_accepts_a_temporary_symlink_to_another_temporary_directory(
    tmp_path, monkeypatch
) -> None:
    real_root = _make_run_root(tmp_path, suffix="9a8b7c6d")
    link = tmp_path / f"{db_guard.STORAGE_RUN_DIR_PREFIX}link"
    _symlink_or_skip(real_root, link)
    monkeypatch.setattr(db_guard.tempfile, "gettempdir", lambda: str(tmp_path))
    environ = _environ(link)
    assert db_guard.validate_storage_environment(environ, link) == real_root.resolve()
