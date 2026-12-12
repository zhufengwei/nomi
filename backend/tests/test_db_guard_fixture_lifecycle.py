"""P3: real pytest fixture lifecycle must revoke DB capabilities and grants.

These tests exercise the actual pytest fixture setup/teardown path instead of a
manual ``restore_admin_database()`` call:

* ``issued_temporary_capability`` mints a grant and a ``GuardedAdminURL`` from a
  function-scoped fixture; its finalizer revokes the grant.
* ``capability_probe`` is an outer fixture (the issuing fixture depends on it),
  so pytest finalizes it *after* the grant is gone. Its teardown then proves the
  capability can no longer reach ``subprocess_database_env()``, ``create_engine()``
  or the registered admin target.
* A child pytest process proves the same finalizer path runs when the test body
  itself raises.

Fixture dependencies make the teardown order deterministic, so no test depends
on execution order or on shared global state; the only thread/task assumption is
the existing one: a capability is live only in the thread/task that minted it.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from uuid import uuid4

import db_guard
import pytest
import sqlalchemy
from db_guard import DbGuardError
from sqlalchemy.engine import make_url

TESTS_DIR = Path(__file__).resolve().parent
BACKEND_DIR = TESTS_DIR.parent


class _Probe:
    capability: db_guard.GuardedAdminURL | None = None


@pytest.fixture
def capability_probe():
    """Outer fixture: teardown runs after the issuing fixture's finalizer."""
    probe = _Probe()
    yield probe
    capability = probe.capability
    assert capability is not None, "the issuing fixture never ran"
    with pytest.raises(DbGuardError, match="not valid in the current thread/task"):
        db_guard.subprocess_database_env(capability, base_env={})
    with pytest.raises(DbGuardError, match="not valid in the current thread/task"):
        sqlalchemy.create_engine(capability)
    url = make_url(str(capability))
    with pytest.raises(DbGuardError, match="requires an engine created"):
        db_guard.check_driver_target(
            host=(url.host or "").lower(),
            port=url.port or 5432,
            database=url.database or "",
            user=url.username or "",
        )


@pytest.fixture
def issued_temporary_capability(capability_probe):
    """Function-scoped grant + capability, revoked by the fixture finalizer."""
    settings = db_guard.settings()
    if settings is None:
        pytest.skip("test database guard is not configured")
    grant = db_guard.grant_admin_database()
    database = f"nomi_lifecycle_{uuid4().hex}"
    capability = db_guard.authorize_subprocess_database_url(
        settings.url.set(database=database)
    )
    capability_probe.capability = capability
    try:
        yield capability
    finally:
        db_guard.restore_admin_database(grant)


def test_fixture_teardown_revokes_the_capability_and_its_target(
    issued_temporary_capability,
) -> None:
    capability = issued_temporary_capability
    env = db_guard.subprocess_database_env(capability, base_env={})
    database = make_url(capability.capability.url).database
    assert db_guard.check_subprocess_environment(env, capability=capability) == database

    # The guarded engine factory accepts the capability while the fixture is
    # alive, and registers its target for the naked driver checks.
    engine = sqlalchemy.create_engine(capability)
    engine.dispose()
    url = make_url(str(capability))
    db_guard.check_driver_target(
        host=(url.host or "").lower(),
        port=url.port or 5432,
        database=url.database or "",
        user=url.username or "",
    )


_CHILD_TEST = """\
import sys

sys.path.insert(0, __TESTS_DIR__)

import conftest  # noqa: F401 - installs the guard before the fixtures run
import os

import db_guard
import pytest

MARKER = __MARKER__


class Probe:
    capability = None


@pytest.fixture
def probe():
    probe = Probe()
    yield probe
    try:
        db_guard.subprocess_database_env(probe.capability, base_env={})
    except db_guard.DbGuardError as exc:
        with open(MARKER, "w", encoding="utf-8") as handle:
            handle.write(type(exc).__name__)
    else:
        raise SystemExit("capability survived fixture teardown")


@pytest.fixture
def issued(probe):
    settings = db_guard.settings()
    grant = db_guard.grant_admin_database()
    capability = db_guard.authorize_subprocess_database_url(
        settings.url.set(database="nomi_lifecycle_" + os.urandom(16).hex())
    )
    probe.capability = capability
    yield capability
    db_guard.restore_admin_database(grant)


def test_body_raises_after_using_the_capability(issued):
    db_guard.subprocess_database_env(issued, base_env={})
    raise RuntimeError("intentional failure to exercise the finalizer")
"""


def test_fixture_finalizer_revokes_the_grant_when_the_test_body_fails(
    tmp_path: Path,
) -> None:
    if db_guard.settings() is None:
        pytest.skip("test database guard is not configured")
    marker = tmp_path / "teardown-revoked.txt"
    child = tmp_path / "test_lifecycle_child.py"
    child.write_text(
        _CHILD_TEST.replace("__TESTS_DIR__", repr(str(TESTS_DIR))).replace(
            "__MARKER__", repr(str(marker))
        ),
        encoding="utf-8",
    )

    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "pytest",
            str(child),
            "-q",
            "-p",
            "no:cacheprovider",
        ],
        cwd=tmp_path,
        env=os.environ.copy(),
        capture_output=True,
        text=True,
        check=False,
    )

    # The body failure is intentional; the finalizer must still have run.
    assert result.returncode != 0, result.stdout + result.stderr
    assert "intentional failure to exercise the finalizer" in (
        result.stdout + result.stderr
    )
    assert marker.exists(), result.stdout + result.stderr
    assert marker.read_text(encoding="utf-8") == "DbGuardError"
