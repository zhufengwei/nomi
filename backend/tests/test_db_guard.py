"""Negative tests for the Phase A test-database guard (no connection is opened)."""

import asyncio
import contextvars
import os
import subprocess
import sys
import threading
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


def configured_settings() -> db_guard.GuardSettings:
    settings = db_guard.validate_environment(env())
    assert settings is not None
    return settings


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
    settings = configured_settings()
    db_guard.check_engine_url(TEST_URL, settings)
    with pytest.raises(DbGuardError, match="not the disposable test database"):
        db_guard.check_engine_url(
            "postgresql+psycopg://tester:pw@localhost:5432/some_other_db", settings
        )
    with pytest.raises(DbGuardError, match="not the validated test server"):
        db_guard.check_engine_url(
            "postgresql+psycopg://tester:pw@otherhost:5432/nomi_backend_test", settings
        )


def test_test_database_requires_an_allowed_username() -> None:
    settings = configured_settings()
    with pytest.raises(DbGuardError, match="not permitted"):
        db_guard.check_engine_url(
            "postgresql+psycopg://other_user:pw@localhost:5432/nomi_backend_test",
            settings,
        )
    # The configured user and the dedicated runtime role are the only allowed
    # usernames on the disposable test database.
    db_guard.check_engine_url(
        "postgresql+psycopg://nomi_runtime_test:pw@localhost:5432/nomi_backend_test",
        settings,
    )
    db_guard.check_engine_url(
        f"postgresql+psycopg://{settings.username}:pw@localhost:5432/nomi_backend_test",
        settings,
    )


def test_inactive_guard_blocks_engine_creation() -> None:
    with pytest.raises(DbGuardInactive, match="not configured"):
        db_guard.check_engine_url(TEST_URL, None)
    with pytest.raises(DbGuardError):
        sqlalchemy.create_engine("postgresql+psycopg://u:pw@localhost:59999/gnb")


def test_admin_database_requires_an_explicit_capability() -> None:
    settings = configured_settings()
    admin = "postgresql+psycopg://tester:pw@localhost:5432/postgres"
    with pytest.raises(DbGuardError, match="admin_database_url capability"):
        db_guard.check_engine_url(admin, settings)
    with pytest.raises(DbGuardError, match="admin_database_url capability"):
        db_guard.check_engine_url(
            "postgresql+psycopg://nomi_runtime_test:pw@localhost:5432/postgres",
            settings,
        )


def test_temporary_database_requires_an_explicit_capability() -> None:
    settings = configured_settings()
    temporary = "postgresql+psycopg://tester:pw@localhost:5432/nomi_precheck_" + "a" * 32
    with pytest.raises(DbGuardError, match="admin_database_url capability"):
        db_guard.check_engine_url(temporary, settings)


def _require_configured() -> None:
    if db_guard.settings() is None:
        pytest.skip("test database guard is not configured")


def test_admin_capability_is_minted_only_by_the_fixture() -> None:
    _require_configured()
    settings = db_guard.settings()
    assert settings is not None
    grant = db_guard.grant_admin_database()
    try:
        capability = db_guard.admin_database_url()
        assert isinstance(capability, db_guard.GuardedAdminURL)
        db_guard.check_engine_url(capability, settings)
        # The same URL text without the capability is not authorised.
        with pytest.raises(DbGuardError, match="admin_database_url capability"):
            db_guard.check_engine_url(str(capability), settings)
        tampered = db_guard.GuardedAdminURL(
            settings.url.set(
                database="postgres", username="other_user"
            ).render_as_string(hide_password=False),
            capability=capability.capability,
        )
        with pytest.raises(DbGuardError, match="capability was modified"):
            db_guard.check_engine_url(tampered, settings)
    finally:
        db_guard.restore_admin_database(grant)
    with pytest.raises(DbGuardError, match="not valid in the current thread/task"):
        db_guard.check_engine_url(capability, settings)


def test_admin_capability_is_not_inherited_by_a_same_thread_copied_context() -> None:
    _require_configured()
    grant = db_guard.grant_admin_database()
    try:
        capability = db_guard.admin_database_url()
        copied = contextvars.copy_context()
        # A copied context that only sees the URL text must not inherit the
        # grant: Python cannot distinguish a context from its copy, so the
        # capability object itself is the only authorisation.
        with pytest.raises(DbGuardError, match="admin_database_url capability"):
            copied.run(lambda: sqlalchemy.create_engine(str(capability)))
    finally:
        db_guard.restore_admin_database(grant)


def test_admin_capability_is_scoped_to_the_current_thread_and_task() -> None:
    _require_configured()
    settings = db_guard.settings()
    assert settings is not None
    grant = db_guard.grant_admin_database()
    try:
        capability = db_guard.admin_database_url()
        db_guard.check_engine_url(capability, settings)

        thread_errors: list[Exception] = []

        def worker() -> None:
            try:
                sqlalchemy.create_engine(capability)
            except DbGuardError as exc:
                thread_errors.append(exc)

        thread = threading.Thread(target=worker)
        thread.start()
        thread.join()
        assert len(thread_errors) == 1
        assert "not valid in the current thread/task" in str(thread_errors[0])

        copied_errors: list[Exception] = []
        copied = contextvars.copy_context()

        def copied_worker() -> None:
            try:
                copied.run(lambda: sqlalchemy.create_engine(str(capability)))
            except DbGuardError as exc:
                copied_errors.append(exc)

        thread = threading.Thread(target=copied_worker)
        thread.start()
        thread.join()
        assert len(copied_errors) == 1
        assert "admin_database_url capability" in str(copied_errors[0])

        async def probe() -> Exception | None:
            try:
                sqlalchemy.create_engine(capability)
            except DbGuardError as exc:
                return exc
            return None

        task_error = asyncio.run(probe())
        assert task_error is not None
        assert "not valid in the current thread/task" in str(task_error)
    finally:
        db_guard.restore_admin_database(grant)


def test_only_the_exact_registered_temporary_database_is_allowed() -> None:
    _require_configured()
    settings = db_guard.settings()
    assert settings is not None
    grant = db_guard.grant_admin_database()
    try:
        first = settings.url.set(database="nomi_precheck_" + "c" * 32)
        with pytest.raises(DbGuardError, match="admin_database_url capability"):
            sqlalchemy.create_engine(first)
        capability = db_guard.authorize_subprocess_database_url(first)
        engine = sqlalchemy.create_engine(capability)
        engine.dispose()

        # Registration does not turn the bare URL text into a capability.
        with pytest.raises(DbGuardError, match="admin_database_url capability"):
            sqlalchemy.create_engine(first)

        second = settings.url.set(database="nomi_precheck_" + "d" * 32)
        with pytest.raises(DbGuardError, match="admin_database_url capability"):
            sqlalchemy.create_engine(second)
        with pytest.raises(DbGuardError, match="validated test database user"):
            db_guard.authorize_subprocess_database_url(first.set(username="other_user"))
        with pytest.raises(DbGuardError, match="uniquely named"):
            db_guard.authorize_subprocess_database_url(
                settings.url.set(database="nomi_precheck_short")
            )
    finally:
        db_guard.restore_admin_database(grant)


def test_engine_factory_rejects_a_different_user_on_the_test_database() -> None:
    _require_configured()
    settings = db_guard.settings()
    assert settings is not None
    other_user = settings.url.set(
        drivername="postgresql+psycopg", username="other_user"
    )
    with pytest.raises(DbGuardError, match="not permitted"):
        sqlalchemy.create_engine(other_user)

    runtime_url = settings.url.set(
        drivername="postgresql+psycopg", username="nomi_runtime_test"
    )
    runtime_engine = sqlalchemy.create_engine(runtime_url)
    runtime_engine.dispose()


def test_all_sqlalchemy_engine_factory_aliases_are_wrapped() -> None:
    import sqlalchemy.engine as sqlalchemy_engine
    import sqlalchemy.engine.create as sqlalchemy_engine_create
    import sqlalchemy.ext.asyncio as sqlalchemy_asyncio
    import sqlalchemy.ext.asyncio.engine as sqlalchemy_asyncio_engine

    for factory in (
        sqlalchemy.create_engine,
        sqlalchemy_engine.create_engine,
        sqlalchemy_engine_create.create_engine,
    ):
        assert getattr(factory, "_nomi_db_guard", False), factory
    for factory in (
        sqlalchemy_asyncio.create_async_engine,
        sqlalchemy_asyncio_engine.create_async_engine,
    ):
        assert getattr(factory, "_nomi_db_guard", False), factory

    with pytest.raises(DbGuardError):
        sqlalchemy_engine.create_engine("postgresql+psycopg://u:pw@localhost:59999/gnb")
    with pytest.raises(DbGuardError):
        sqlalchemy_asyncio_engine.create_async_engine(
            "postgresql+asyncpg://u:pw@localhost:59999/gnb"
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
