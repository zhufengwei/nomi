"""Negative tests for the Phase A test-database guard (no connection is opened)."""

import os
import subprocess
import sys
from pathlib import Path

import db_guard
import pytest
import sqlalchemy
from db_guard import DbGuardError, DbGuardInactive

TEST_URL = "postgresql+psycopg://tester:pw@localhost:5432/nomi_backend_test"


def env(**overrides: str) -> dict[str, str]:
    base = {
        db_guard.ENV_TEST_URL: TEST_URL,
        db_guard.ENV_DISPOSABLE: "nomi_backend_test",
    }
    base.update(overrides)
    return base


def test_guard_is_inactive_without_an_explicit_opt_in() -> None:
    assert db_guard.validate_environment({}) is None
    assert db_guard.is_installed()
    assert getattr(sqlalchemy.create_engine, "_nomi_db_guard", False)


def test_missing_disposable_opt_in_fails_closed() -> None:
    with pytest.raises(DbGuardError, match="must be set together"):
        db_guard.validate_environment({db_guard.ENV_TEST_URL: TEST_URL})


def test_non_postgresql_scheme_fails_closed() -> None:
    with pytest.raises(DbGuardError, match="must be PostgreSQL"):
        db_guard.validate_environment(
            env(**{db_guard.ENV_TEST_URL: "mysql+pymysql://u:p@localhost/nomi_backend_test"})
        )


def test_default_gnb_database_fails_closed() -> None:
    with pytest.raises(DbGuardError, match="nomi_\\*_test"):
        db_guard.validate_environment(
            env(
                **{
                    db_guard.ENV_TEST_URL: "postgresql+psycopg://gnb:p@localhost:5432/gnb",
                    db_guard.ENV_DISPOSABLE: "gnb",
                }
            )
        )


def test_disposable_mismatch_fails_closed() -> None:
    with pytest.raises(DbGuardError, match="must equal the database name"):
        db_guard.validate_environment(env(**{db_guard.ENV_DISPOSABLE: "nomi_other_test"}))


def test_app_and_test_url_mismatch_fails_closed() -> None:
    with pytest.raises(DbGuardError, match="same test database"):
        db_guard.validate_environment(
            env(**{db_guard.ENV_DATABASE_URL: "postgresql+psycopg://tester:pw@localhost:5432/gnb"})
        )


def test_matching_app_url_is_accepted_across_drivers() -> None:
    settings = db_guard.validate_environment(
        env(
            **{
                db_guard.ENV_DATABASE_URL: (
                    "postgresql+asyncpg://tester:pw@localhost:5432/nomi_backend_test"
                )
            }
        )
    )
    assert settings is not None
    assert settings.database == "nomi_backend_test"
    assert settings.port == 5432


def test_remote_host_requires_an_explicit_allowlist() -> None:
    remote = "postgresql+psycopg://tester:pw@db.example.test:5432/nomi_backend_test"
    with pytest.raises(DbGuardError, match="not local"):
        db_guard.validate_environment(env(**{db_guard.ENV_TEST_URL: remote}))
    settings = db_guard.validate_environment(
        env(
            **{
                db_guard.ENV_TEST_URL: remote,
                db_guard.ENV_HOST_ALLOWLIST: "db.example.test",
            }
        )
    )
    assert settings is not None


def test_engine_url_is_checked_before_any_connection() -> None:
    settings = db_guard.validate_environment(env())
    assert settings is not None
    db_guard.check_engine_url(TEST_URL, settings, admin_granted=False)
    with pytest.raises(DbGuardError, match="not the disposable test database"):
        db_guard.check_engine_url(
            "postgresql+psycopg://tester:pw@localhost:5432/some_other_db",
            settings,
            admin_granted=False,
        )
    with pytest.raises(DbGuardError, match="not the validated test server"):
        db_guard.check_engine_url(
            "postgresql+psycopg://tester:pw@otherhost:5432/nomi_backend_test",
            settings,
            admin_granted=False,
        )


def test_inactive_guard_blocks_engine_creation() -> None:
    with pytest.raises(DbGuardInactive, match="not configured"):
        db_guard.check_engine_url(TEST_URL, None, admin_granted=False)
    with pytest.raises(DbGuardError):
        sqlalchemy.create_engine("postgresql+psycopg://u:pw@localhost:59999/gnb")


def test_admin_database_requires_the_explicit_fixture_grant() -> None:
    settings = db_guard.validate_environment(env())
    assert settings is not None
    with pytest.raises(DbGuardError, match="admin_database_url"):
        db_guard.check_engine_url(
            "postgresql+psycopg://tester:pw@localhost:5432/postgres",
            settings,
            admin_granted=False,
        )
    db_guard.check_engine_url(
        "postgresql+psycopg://tester:pw@localhost:5432/postgres",
        settings,
        admin_granted=True,
    )


def test_temporary_database_requires_the_explicit_fixture_grant() -> None:
    settings = db_guard.validate_environment(env())
    assert settings is not None
    temporary = "postgresql+psycopg://tester:pw@localhost:5432/nomi_precheck_" + "a" * 32
    with pytest.raises(DbGuardError, match="admin_database_url"):
        db_guard.check_engine_url(temporary, settings, admin_granted=False)
    db_guard.check_engine_url(temporary, settings, admin_granted=True)
    with pytest.raises(DbGuardError, match="not the disposable test database"):
        db_guard.check_engine_url(
            "postgresql+psycopg://tester:pw@localhost:5432/nomi_precheck_short",
            settings,
            admin_granted=True,
        )


def test_subprocess_url_requires_the_fixture_grant() -> None:
    with pytest.raises(DbGuardError):
        db_guard.authorize_subprocess_database_url(
            "postgresql+psycopg://tester:pw@localhost:5432/nomi_precheck_" + "b" * 32
        )


def test_guard_errors_never_echo_the_password() -> None:
    secret = "super-secret-password"
    with pytest.raises(DbGuardError) as caught:
        db_guard.validate_environment(
            env(**{db_guard.ENV_TEST_URL: f"postgresql+psycopg://tester:{secret}@localhost:5432/gnb"})
        )
    assert secret not in str(caught.value)


def test_conftest_installs_the_guard_before_tests_can_connect() -> None:
    """A fresh process importing conftest must refuse engine creation first."""
    tests_dir = Path(__file__).resolve().parent
    backend_dir = tests_dir.parent
    child_env = {
        key: value
        for key, value in os.environ.items()
        if key != "DATABASE_URL" and not key.startswith("NOMI_TEST_DATABASE")
    }
    code = (
        "import sys\n"
        f"sys.path.insert(0, {str(tests_dir)!r})\n"
        "import conftest  # noqa: F401\n"
        "import sqlalchemy\n"
        "from db_guard import DbGuardError\n"
        "assert getattr(sqlalchemy.create_engine, '_nomi_db_guard', False)\n"
        "try:\n"
        "    sqlalchemy.create_engine("
        "'postgresql+psycopg://u:secret@localhost:5432/nomi_backend_test')\n"
        "except DbGuardError:\n"
        "    print('BLOCKED_BEFORE_CONNECT')\n"
        "else:\n"
        "    raise SystemExit('engine creation was not blocked')\n"
    )
    result = subprocess.run(
        [sys.executable, "-c", code],
        cwd=backend_dir,
        env=child_env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert "BLOCKED_BEFORE_CONNECT" in result.stdout
