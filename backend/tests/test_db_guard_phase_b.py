"""Phase B negative tests: bare drivers, low-level engines and subprocess env.

No connection is opened to a shared database; the only live connections are to
the disposable test database configured through ``NOMI_TEST_DATABASE_URL``.
"""

import ast
import asyncio
import os
import subprocess
import sys
import textwrap
import threading
from pathlib import Path

import db_guard
import pytest
import sqlalchemy
from db_guard import DbGuardError
from sqlalchemy import pool
from sqlalchemy.dialects import postgresql
from sqlalchemy.engine import make_url

TESTS_DIR = Path(__file__).resolve().parent
BACKEND_DIR = TESTS_DIR.parent
# alembic/env.py is exempt: it only runs inside the child process that
# db_guard.run_db_subprocess() validated before spawning. This module is
# exempt because it deliberately calls the guarded wrappers to prove they block.
STATIC_ALLOWED = {
    TESTS_DIR / "db_guard.py",
    TESTS_DIR / "test_db_guard_phase_b.py",
    BACKEND_DIR / "alembic" / "env.py",
}


def _require_configured() -> db_guard.GuardSettings:
    settings = db_guard.settings()
    if settings is None:
        pytest.skip("test database guard is not configured")
    return settings


def _configured_child_env() -> dict[str, str]:
    """Fresh process environment: guard active, no real server contacted."""
    return {
        key: value
        for key, value in os.environ.items()
        if key != "DATABASE_URL" and not key.startswith("NOMI_TEST_DATABASE")
    } | {
        db_guard.ENV_TEST_URL: "postgresql+psycopg://tester:pw@127.0.0.1:59999/nomi_backend_test",
        db_guard.ENV_DISPOSABLE: "nomi_backend_test",
        "PYTHONPATH": os.pathsep.join(
            [str(TESTS_DIR), str(BACKEND_DIR), os.environ.get("PYTHONPATH", "")]
        ).strip(os.pathsep),
    }


def _run_child(code: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-c", code],
        cwd=BACKEND_DIR,
        env=_configured_child_env(),
        capture_output=True,
        text=True,
        check=False,
    )


# --- wrapping is installed -------------------------------------------------


def test_every_connection_entry_point_is_wrapped() -> None:
    import asyncpg
    import psycopg
    import sqlalchemy.engine
    import sqlalchemy.engine.base
    import sqlalchemy.engine.create

    assert getattr(psycopg.connect, "_nomi_db_guard", False)
    assert getattr(psycopg.Connection.connect, "_nomi_db_guard", False)
    assert getattr(psycopg.AsyncConnection.connect, "_nomi_db_guard", False)
    assert getattr(asyncpg.connect, "_nomi_db_guard", False)
    assert getattr(sqlalchemy.engine.base.Engine.__init__, "_nomi_db_guard", False)
    for module in (sqlalchemy, sqlalchemy.engine, sqlalchemy.engine.create):
        assert getattr(module.engine_from_config, "_nomi_db_guard", False)


# --- driver target parsing and checks -------------------------------------


def test_driver_target_supports_conninfo_url_and_kwargs() -> None:
    host, port, database, user = db_guard.driver_target(
        ("host=127.0.0.1 port=6543 dbname=nomi_backend_test user=tester",), {}
    )
    assert (host, port, database, user) == (
        "127.0.0.1",
        6543,
        "nomi_backend_test",
        "tester",
    )
    assert db_guard.driver_target(
        (), {"host": "localhost", "port": 5432, "dbname": "nomi_backend_test", "user": "u"}
    ) == ("localhost", 5432, "nomi_backend_test", "u")
    assert db_guard.driver_target(
        (),
        {
            "conninfo": "postgresql://u@localhost:5432/nomi_backend_test",
            "user": "tester",
        },
    ) == ("localhost", 5432, "nomi_backend_test", "tester")


def test_driver_target_rejects_incomplete_targets() -> None:
    with pytest.raises(DbGuardError, match="incomplete"):
        db_guard.driver_target((), {"dbname": "nomi_backend_test"})
    with pytest.raises(DbGuardError, match="numeric"):
        db_guard.driver_target(
            (),
            {"host": "localhost", "port": "abc", "dbname": "nomi_backend_test", "user": "u"},
        )


def test_driver_target_rejects_conflicting_database_aliases() -> None:
    with pytest.raises(DbGuardError, match="two different databases"):
        db_guard.driver_target(
            (),
            {
                "host": "localhost",
                "port": 5432,
                "database": "nomi_backend_test",
                "dbname": "gnb",
                "user": "u",
            },
        )


def test_driver_target_check_fails_closed_for_unregistered_databases() -> None:
    settings = _require_configured()
    db_guard.check_driver_target(
        host=settings.host, port=settings.port, database=settings.database, user=settings.username
    )
    for database, host, port, user in (
        ("gnb", settings.host, settings.port, settings.username),
        ("postgres", settings.host, settings.port, settings.username),
        (settings.database, "otherhost", settings.port, settings.username),
        (settings.database, settings.host, 1, settings.username),
    ):
        with pytest.raises(DbGuardError):
            db_guard.check_driver_target(
                host=host, port=port, database=database, user=user
            )


def test_engine_constructor_rejects_unregistered_urls() -> None:
    settings = _require_configured()
    url = settings.url.set(database="gnb")
    with pytest.raises(DbGuardError, match="Engine"):
        sqlalchemy.Engine(pool.NullPool(lambda: None), postgresql.dialect(), url)


def test_engine_from_config_rejects_unregistered_urls() -> None:
    settings = _require_configured()
    url = settings.url.set(database="gnb")
    with pytest.raises(DbGuardError, match="Engine"):
        sqlalchemy.engine_from_config(
            {"sqlalchemy.url": url.render_as_string(hide_password=False)}
        )


def test_registered_admin_target_is_bound_to_the_issuing_thread(
    admin_database_url,
) -> None:
    settings = _require_configured()
    engine = sqlalchemy.create_engine(admin_database_url)
    try:
        # Registered by the engine creation above, so this thread may use the
        # maintenance database through a bare driver check.
        db_guard.check_driver_target(
            host=settings.host,
            port=settings.port,
            database="postgres",
            user=settings.username,
        )

        errors: list[Exception] = []

        def worker() -> None:
            try:
                db_guard.check_driver_target(
                    host=settings.host,
                    port=settings.port,
                    database="postgres",
                    user=settings.username,
                )
            except DbGuardError as exc:
                errors.append(exc)

        thread = threading.Thread(target=worker)
        thread.start()
        thread.join()
        assert errors
        assert "requires an engine created" in str(errors[0])
    finally:
        engine.dispose()


# --- fresh subprocess: every bare entry point blocked before connecting ----


def test_fresh_subprocess_blocks_every_bare_connection_entry_point() -> None:
    code = textwrap.dedent(
        """\
        import conftest  # installs the guard before any driver import
        import asyncio
        import sys
        from db_guard import DbGuardError
        import psycopg
        import asyncpg
        import sqlalchemy
        from sqlalchemy import pool
        from sqlalchemy.dialects import postgresql
        from sqlalchemy.engine import make_url

        def report(name, fn):
            try:
                fn()
            except DbGuardError:
                print('BLOCKED', name)
            except Exception as exc:
                raise SystemExit(f'{name} reached the connection layer: {type(exc).__name__}')
            else:
                raise SystemExit(f'{name} was not blocked')

        report('psycopg.connect', lambda: psycopg.connect(
            'host=127.0.0.1 port=59999 dbname=gnb user=u'))
        report('psycopg.Connection.connect', lambda: psycopg.Connection.connect(
            'host=127.0.0.1 port=59999 dbname=gnb user=u'))
        report('psycopg.AsyncConnection.connect', lambda: asyncio.run(
            psycopg.AsyncConnection.connect(
                'host=127.0.0.1 port=59999 dbname=gnb user=u')))
        report('asyncpg.connect', lambda: asyncio.run(asyncpg.connect(
            host='127.0.0.1', port=59999, database='gnb', user='u')))
        report('sqlalchemy.Engine', lambda: sqlalchemy.Engine(
            pool.NullPool(lambda: None), postgresql.dialect(),
            make_url('postgresql://u:pw@127.0.0.1:59999/gnb')))
        report('engine_from_config', lambda: sqlalchemy.engine_from_config(
            {'sqlalchemy.url': 'postgresql+psycopg://u:pw@127.0.0.1:59999/gnb'}))
        """
    )
    result = _run_child(code)
    assert result.returncode == 0, result.stderr
    for name in (
        "psycopg.connect",
        "psycopg.Connection.connect",
        "psycopg.AsyncConnection.connect",
        "asyncpg.connect",
        "sqlalchemy.Engine",
        "engine_from_config",
    ):
        assert f"BLOCKED {name}" in result.stdout, (name, result.stdout, result.stderr)


# --- authorised disposable database still works ---------------------------


def test_authorised_psycopg_connection_to_the_disposable_database() -> None:
    settings = _require_configured()
    import psycopg

    conninfo = settings.url.set(drivername="postgresql").render_as_string(
        hide_password=False
    )
    with psycopg.connect(conninfo) as connection:
        assert connection.execute("select 1").fetchone() == (1,)


def test_authorised_asyncpg_connection_to_the_disposable_database() -> None:
    settings = _require_configured()
    import asyncpg

    dsn = settings.url.set(drivername="postgresql").render_as_string(hide_password=False)

    async def connect() -> int:
        connection = await asyncpg.connect(dsn)
        try:
            return await connection.fetchval("select 1")
        finally:
            await connection.close()

    assert asyncio.run(connect()) == 1


# --- subprocess helper -----------------------------------------------------


def _authorized_temporary_url() -> db_guard.GuardedAdminURL:
    settings = _require_configured()
    database = f"nomi_phase_b_{os.urandom(16).hex()}"
    return db_guard.authorize_subprocess_database_url(
        settings.url.set(database=database)
    )


def test_subprocess_env_requires_the_capability(admin_database_url) -> None:
    settings = _require_configured()
    with pytest.raises(DbGuardError, match="requires the capability"):
        db_guard.subprocess_database_env(
            settings.url.set(database=f"nomi_phase_b_{os.urandom(16).hex()}")
        )


def test_subprocess_env_is_marker_checked_before_spawn(admin_database_url) -> None:
    capability = _authorized_temporary_url()
    env = db_guard.subprocess_database_env(capability, base_env={})
    database = make_url(capability.capability.url).database
    assert db_guard.check_subprocess_environment(env) == database

    replaced = dict(env)
    replaced[db_guard.ENV_DATABASE_URL] = capability.capability.url.replace(
        "nomi_phase_b_", "nomi_other_"
    )
    with pytest.raises(DbGuardError, match="replaced"):
        db_guard.check_subprocess_environment(replaced)

    missing_marker = dict(env)
    missing_marker.pop(db_guard.ENV_SUBPROCESS_DATABASE)
    with pytest.raises(DbGuardError, match="replaced"):
        db_guard.check_subprocess_environment(missing_marker)


def test_tampered_subprocess_env_fails_before_spawning(admin_database_url, tmp_path) -> None:
    capability = _authorized_temporary_url()
    env = db_guard.subprocess_database_env(capability, base_env={})
    env[db_guard.ENV_DATABASE_URL] = capability.capability.url.replace(
        "nomi_phase_b_", "nomi_swapped_"
    )
    marker = tmp_path / "should-not-exist"
    code = f"open({str(marker)!r}, 'w').close()"

    with pytest.raises(DbGuardError, match="replaced"):
        # The same validation run_db_subprocess performs before spawn.
        db_guard.check_subprocess_environment(env)
    assert not marker.exists()
    # And the public helper refuses a plain string instead of a capability.
    with pytest.raises(DbGuardError, match="requires the capability"):
        db_guard.run_db_subprocess(
            [sys.executable, "-c", code], url=capability.capability.url, cwd=BACKEND_DIR
        )
    assert not marker.exists()


@pytest.mark.parametrize("mutation", ["host", "port", "username"])
def test_subprocess_target_tamper_fails_before_spawn(
    admin_database_url, monkeypatch, mutation: str
) -> None:
    capability = _authorized_temporary_url()
    env = db_guard.subprocess_database_env(capability, base_env={})
    authorised = make_url(capability.capability.url)
    tampered = {
        "host": authorised.set(host="127.0.0.2"),
        "port": authorised.set(port=(authorised.port or 5432) + 1),
        "username": authorised.set(username="other_user"),
    }[mutation]
    # The database name and marker stay untouched: only the target changes.
    env[db_guard.ENV_DATABASE_URL] = tampered.render_as_string(hide_password=False)
    assert env[db_guard.ENV_SUBPROCESS_DATABASE] == authorised.database

    spawned: list[object] = []
    monkeypatch.setattr(
        subprocess, "run", lambda *args, **kwargs: spawned.append(args)
    )
    with pytest.raises(DbGuardError, match="does not exactly match"):
        db_guard.run_db_subprocess(
            [sys.executable, "-c", "pass"],
            url=capability,
            env=env,
            cwd=BACKEND_DIR,
        )
    assert spawned == []


def test_subprocess_capability_is_bound_to_the_issuing_thread(admin_database_url) -> None:
    settings = _require_configured()
    capability: list[db_guard.GuardedAdminURL] = []
    errors: list[Exception] = []

    def worker() -> None:
        try:
            grant = db_guard.grant_admin_database()
            try:
                capability.append(
                    db_guard.authorize_subprocess_database_url(
                        settings.url.set(database=f"nomi_phase_b_{os.urandom(16).hex()}")
                    )
                )
            finally:
                db_guard.restore_admin_database(grant)
        except Exception as exc:  # noqa: BLE001 - reported below
            errors.append(exc)

    thread = threading.Thread(target=worker)
    thread.start()
    thread.join()
    assert not errors, errors
    assert capability
    with pytest.raises(DbGuardError, match="not valid in the current thread/task"):
        db_guard.subprocess_database_env(capability[0], base_env={})


# --- static executable constraint -----------------------------------------


def _call_path(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        parts = [node.attr]
        current = node.value
        while isinstance(current, ast.Attribute):
            parts.append(current.attr)
            current = current.value
        if isinstance(current, ast.Name):
            parts.append(current.id)
            return ".".join(reversed(parts))
    return None


def test_low_level_engine_and_driver_calls_exist_only_in_the_guard() -> None:
    violations: list[str] = []
    for directory in ("app", "tests", "alembic", "scripts"):
        root = BACKEND_DIR / directory
        if not root.is_dir():
            continue
        for path in root.rglob("*.py"):
            if ".venv" in path.parts or path in STATIC_ALLOWED:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
            for node in ast.walk(tree):
                if not isinstance(node, ast.Call):
                    continue
                name = _call_path(node.func)
                if name is None:
                    continue
                if name in {
                    "Engine",
                    "AsyncEngine",
                    "engine_from_config",
                    "psycopg.connect",
                    "psycopg.Connection.connect",
                    "psycopg.AsyncConnection.connect",
                    "asyncpg.connect",
                }:
                    violations.append(f"{path}:{node.lineno} {name}()")
    assert not violations, "\n".join(violations)
