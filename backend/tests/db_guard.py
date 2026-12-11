"""Phase A fail-closed guard for test database access.

Design (see the Phase A report):

* ``conftest.py`` imports this module and calls :func:`install` before pytest
  collects any test module. ``install`` validates the test-database environment
  and replaces ``sqlalchemy.create_engine`` and
  ``sqlalchemy.ext.asyncio.create_async_engine`` with wrappers.
* When the environment is not configured, the wrappers raise
  :class:`DbGuardInactive` *before* an engine is created, so any test that
  touches the database (direct engine, ``TestClient`` request that resolves a
  session, or async session) fails before connecting. Pure unit tests that
  never create an engine still run.
* When the environment is configured, the wrappers reject any engine URL that
  is not the validated disposable test database. The ``postgres`` maintenance
  database and uniquely named temporary ``nomi_*_<32hex>`` databases are
  allowed only inside the ``admin_database_url`` fixture (explicit grant).
* A partially configured or inconsistent environment (missing opt-in, non-PG
  URL, default ``gnb`` database, disposable mismatch, remote host without an
  allowlist, ``DATABASE_URL`` mismatch) is reported by ``pytest_configure`` as
  ``pytest.UsageError`` before collection.

No connection is opened by this module; every check is string/parse level.
Error messages never include the password.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from dataclasses import dataclass

from sqlalchemy.engine import URL, make_url

ENV_TEST_URL = "NOMI_TEST_DATABASE_URL"
ENV_DISPOSABLE = "NOMI_TEST_DATABASE_DISPOSABLE"
ENV_DATABASE_URL = "DATABASE_URL"
ENV_HOST_ALLOWLIST = "NOMI_TEST_DATABASE_HOST_ALLOWLIST"

ADMIN_DATABASE = "postgres"
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
SAFE_DATABASE_RE = re.compile(r"^nomi_[a-z0-9_]*_test$")
TEMP_DATABASE_RE = re.compile(r"^nomi_[a-z0-9_]+_[0-9a-f]{32}$")
POSTGRES_SCHEMES = frozenset({"postgresql", "postgresql+psycopg", "postgresql+asyncpg"})


class DbGuardError(RuntimeError):
    """A test-database guard rule was violated."""


class DbGuardInactive(DbGuardError):
    """The test database is not explicitly configured."""


@dataclass(frozen=True)
class GuardSettings:
    url: URL
    database: str
    host: str
    port: int
    username: str


_settings: GuardSettings | None = None
_startup_error: DbGuardError | None = None
_installed = False
_admin_grant_depth = 0


def _safe_label(url: URL) -> str:
    return f"{url.host}:{url.port or 5432}/{url.database}"


def _normalised_port(url: URL) -> int:
    return url.port or 5432


def parse_database_url(value: str, *, context: str) -> URL:
    """Parse a PostgreSQL test URL without ever echoing the password."""
    try:
        url = make_url(value)
    except Exception as exc:  # noqa: BLE001 - SQLAlchemy raises several types
        raise DbGuardError(f"{context}: cannot parse the URL ({type(exc).__name__})") from None
    if url.drivername not in POSTGRES_SCHEMES:
        raise DbGuardError(f"{context}: scheme must be PostgreSQL, got {url.drivername!r}")
    if not url.host or not url.database or not url.username:
        raise DbGuardError(f"{context}: host, database and username are required")
    return url


def validate_environment(environ: Mapping[str, str]) -> GuardSettings | None:
    """Validate the process environment; return None when the guard is off."""
    test_url_value = environ.get(ENV_TEST_URL, "").strip()
    disposable = environ.get(ENV_DISPOSABLE, "").strip()
    if not test_url_value and not disposable:
        return None
    if not test_url_value or not disposable:
        raise DbGuardError(
            f"{ENV_TEST_URL} and {ENV_DISPOSABLE} must be set together; "
            "an explicit disposable database opt-in is required"
        )

    url = parse_database_url(test_url_value, context=ENV_TEST_URL)
    database = url.database or ""
    if disposable != database:
        raise DbGuardError(
            f"{ENV_DISPOSABLE} must equal the database name in {ENV_TEST_URL} ({database})"
        )
    if not SAFE_DATABASE_RE.match(database):
        raise DbGuardError(
            f"{ENV_TEST_URL}: database {database!r} must match nomi_*_test; "
            "the opt-in must point at a disposable test database"
        )

    host = (url.host or "").lower()
    allowlist = {
        entry.strip().lower()
        for entry in environ.get(ENV_HOST_ALLOWLIST, "").split(",")
        if entry.strip()
    }
    if host not in LOCAL_HOSTS and host not in allowlist:
        raise DbGuardError(
            f"{ENV_TEST_URL}: host {host!r} is not local; add it to "
            f"{ENV_HOST_ALLOWLIST} explicitly"
        )

    app_url_value = environ.get(ENV_DATABASE_URL, "").strip()
    if app_url_value:
        app_url = parse_database_url(app_url_value, context=ENV_DATABASE_URL)
        left = (app_url.host, _normalised_port(app_url), app_url.database, app_url.username)
        right = (url.host, _normalised_port(url), url.database, url.username)
        if left != right:
            raise DbGuardError(
                f"{ENV_DATABASE_URL} must point at the same test database as "
                f"{ENV_TEST_URL} (host/port/database/user)"
            )

    return GuardSettings(
        url=url,
        database=database,
        host=host,
        port=_normalised_port(url),
        username=url.username or "",
    )


def check_engine_url(url_value: object, settings: GuardSettings | None, *, admin_granted: bool) -> None:
    """Fail closed unless an engine URL targets the validated test database."""
    if settings is None:
        raise DbGuardInactive(
            f"test database access is not configured: set {ENV_TEST_URL} and "
            f"{ENV_DISPOSABLE} to an explicit disposable PostgreSQL test database"
        )

    if isinstance(url_value, URL):
        url = url_value
    else:
        try:
            url = make_url(str(url_value))
        except Exception as exc:  # noqa: BLE001
            raise DbGuardError(
                f"cannot parse engine URL ({type(exc).__name__}); refusing to connect"
            ) from None

    if url.drivername not in POSTGRES_SCHEMES:
        raise DbGuardError(f"engine URL scheme must be PostgreSQL, got {url.drivername!r}")

    host = (url.host or "").lower()
    port = _normalised_port(url)
    if (host, port) != (settings.host, settings.port):
        raise DbGuardError(
            f"engine URL {host}:{port} is not the validated test server "
            f"{settings.host}:{settings.port}"
        )

    database = url.database or ""
    if database == settings.database:
        return
    if database == ADMIN_DATABASE or TEMP_DATABASE_RE.match(database):
        if not admin_granted:
            raise DbGuardError(
                f"engine URL database {database!r} requires the admin_database_url "
                "fixture (explicit admin grant)"
            )
        return
    raise DbGuardError(
        f"engine URL database {database!r} is not the disposable test database "
        f"{settings.database!r}"
    )


def settings() -> GuardSettings | None:
    return _settings


def startup_error() -> DbGuardError | None:
    return _startup_error


def is_installed() -> bool:
    return _installed


def admin_database_url() -> URL:
    if _settings is None:
        raise DbGuardInactive("test database is not configured; no admin URL is available")
    return _settings.url.set(database=ADMIN_DATABASE)


def grant_admin_database() -> int:
    """Grant admin/temporary-database engine creation for one test."""
    global _admin_grant_depth
    if _settings is None:
        raise DbGuardInactive("test database is not configured; admin access is refused")
    previous = _admin_grant_depth
    _admin_grant_depth += 1
    return previous


def restore_admin_database(previous: int) -> None:
    global _admin_grant_depth
    _admin_grant_depth = previous


def authorize_subprocess_database_url(url_value: object) -> None:
    """Allow a subprocess/Alembic URL only inside an explicit admin grant."""
    if _settings is None:
        raise DbGuardInactive("test database is not configured; subprocess access is refused")
    if _admin_grant_depth <= 0:
        raise DbGuardError(
            "subprocess Alembic URLs require the admin_database_url fixture"
        )
    check_engine_url(url_value, _settings, admin_granted=True)


def _wrap_create_engine(real):
    def guarded(url, *args, **kwargs):
        check_engine_url(url, _settings, admin_granted=_admin_grant_depth > 0)
        return real(url, *args, **kwargs)

    guarded.__name__ = getattr(real, "__name__", "create_engine")
    guarded.__doc__ = getattr(real, "__doc__", None)
    return guarded


def _patch_engines() -> None:
    import sqlalchemy
    from sqlalchemy.ext import asyncio as sqlalchemy_asyncio

    if not getattr(sqlalchemy.create_engine, "_nomi_db_guard", False):
        wrapped = _wrap_create_engine(sqlalchemy.create_engine)
        wrapped._nomi_db_guard = True  # type: ignore[attr-defined]
        sqlalchemy.create_engine = wrapped

    if not getattr(sqlalchemy_asyncio.create_async_engine, "_nomi_db_guard", False):
        wrapped_async = _wrap_create_engine(sqlalchemy_asyncio.create_async_engine)
        wrapped_async._nomi_db_guard = True  # type: ignore[attr-defined]
        sqlalchemy_asyncio.create_async_engine = wrapped_async

    # app.db.session imports the function by name; patch the bound name too when
    # the module happens to be imported before the guard is installed.
    try:
        import app.db.session as db_session
    except Exception:  # noqa: BLE001 - app import must never break the guard
        return
    current = getattr(db_session, "create_async_engine", None)
    if current is not None and not getattr(current, "_nomi_db_guard", False):
        db_session.create_async_engine = sqlalchemy_asyncio.create_async_engine


def install() -> GuardSettings | None:
    """Validate the environment and install the engine wrappers (idempotent)."""
    global _settings, _startup_error, _installed
    try:
        _settings = validate_environment(os.environ)
        _startup_error = None
    except DbGuardError as exc:
        _settings = None
        _startup_error = exc

    if _settings is not None and not os.environ.get(ENV_DATABASE_URL):
        os.environ[ENV_DATABASE_URL] = os.environ[ENV_TEST_URL]

    _patch_engines()
    _installed = True
    return _settings
