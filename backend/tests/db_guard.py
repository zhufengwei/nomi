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
  database and temporary databases are authorised only by an explicit
  :class:`GuardedAdminURL` capability minted by the ``admin_database_url``
  fixture; the capability records the issuing grant nonce, thread, asyncio task
  and exact URL. A copied context that merely holds the URL text therefore does
  not inherit admin access. Python cannot distinguish a context from its copy,
  so this is an explicit-handle model, not a claim that ``ContextVar`` alone
  isolates copies: code in the same thread/task that deliberately calls
  ``admin_database_url()`` again asks for a new capability and receives one.
* The disposable test database is allowed for the configured user and the
  ``nomi_runtime_test`` role; any other username is rejected before connecting.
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
import threading
from collections.abc import Mapping
from dataclasses import dataclass, field, replace
from typing import Self
from uuid import uuid4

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
# Application roles that tests may use against the disposable test database.
# They never grant admin/temporary database access.
TEST_ROLE_ALLOWLIST = frozenset({"nomi_runtime_test"})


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


@dataclass(frozen=True)
class AdminGrant:
    """A fixture-scoped grant, bound to one thread and one asyncio task.

    The grant by itself authorises nothing: fixtures must mint an explicit
    :class:`GuardedAdminURL` capability from it.
    """

    thread_id: int
    task: object | None
    nonce: str
    admin_database: str = ADMIN_DATABASE
    registered_databases: frozenset[str] = field(default_factory=frozenset)


@dataclass(frozen=True)
class AdminCapability:
    """A non-propagating handle for one exact admin/temporary URL."""

    url: str
    grant_nonce: str
    thread_id: int
    task: object | None
    admin_database: str
    username: str
    registered_databases: frozenset[str] = field(default_factory=frozenset)


class GuardedAdminURL(str):
    """Explicit capability for the postgres/temporary database.

    It behaves as a plain string for SQLAlchemy, but authorisation comes from
    the attached :class:`AdminCapability` — not from the URL text and not from
    a ``ContextVar``. Copying a context that only sees the text therefore does
    not grant access; the holder must pass this object explicitly.
    """

    capability: AdminCapability

    def __new__(cls, value: str, *, capability: AdminCapability) -> Self:
        instance = super().__new__(cls, value)
        instance.capability = capability
        return instance


_settings: GuardSettings | None = None
_startup_error: DbGuardError | None = None
_installed = False
_grants: dict[str, AdminGrant] = {}
_state_lock = threading.RLock()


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


def _require_allowed_test_user(username: str, settings: GuardSettings) -> None:
    if username == settings.username or username in TEST_ROLE_ALLOWLIST:
        return
    raise DbGuardError(
        f"engine URL user {username!r} is not permitted for the disposable test database"
    )


def check_engine_url(url_value: object, settings: GuardSettings | None) -> None:
    """Fail closed unless an engine URL is explicitly authorised.

    The disposable test database is allowed for the configured user and the
    ``nomi_runtime_test`` role. Admin and temporary databases require a
    :class:`GuardedAdminURL` capability; the same URL text without the
    capability is rejected, even inside a copied context.
    """
    if settings is None:
        raise DbGuardInactive(
            f"test database access is not configured: set {ENV_TEST_URL} and "
            f"{ENV_DISPOSABLE} to an explicit disposable PostgreSQL test database"
        )

    capability = url_value.capability if isinstance(url_value, GuardedAdminURL) else None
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
    username = url.username or ""
    if capability is None:
        if database == settings.database:
            _require_allowed_test_user(username, settings)
            return
        if database == ADMIN_DATABASE or TEMP_DATABASE_RE.match(database):
            raise DbGuardError(
                f"engine URL database {database!r} requires an explicit "
                "admin_database_url capability from the fixture"
            )
        raise DbGuardError(
            f"engine URL database {database!r} is not the disposable test database "
            f"{settings.database!r}"
        )

    if not _capability_is_live(capability):
        raise DbGuardError(
            "admin URL capability is not valid in the current thread/task; "
            "obtain it from the admin_database_url fixture"
        )
    if str(url_value) != capability.url:
        raise DbGuardError(
            "admin URL capability was modified; request a new one from the fixture"
        )
    if username != capability.username:
        raise DbGuardError("engine URL user must match the granted test database user")
    if database == capability.admin_database or database in capability.registered_databases:
        return
    raise DbGuardError(
        f"engine URL database {database!r} was not granted by the "
        "admin_database_url fixture"
    )


def settings() -> GuardSettings | None:
    return _settings


def startup_error() -> DbGuardError | None:
    return _startup_error


def is_installed() -> bool:
    return _installed


def _capability_for(
    grant: AdminGrant, value: str, registered_databases: frozenset[str]
) -> AdminCapability:
    if _settings is None:  # pragma: no cover - callers check this first
        raise DbGuardInactive("test database is not configured")
    return AdminCapability(
        url=value,
        grant_nonce=grant.nonce,
        thread_id=grant.thread_id,
        task=grant.task,
        admin_database=grant.admin_database,
        username=_settings.username,
        registered_databases=registered_databases,
    )


def _capability_is_live(capability: AdminCapability) -> bool:
    if capability.thread_id != threading.get_ident():
        return False
    if capability.task is not _current_asyncio_task():
        return False
    with _state_lock:
        grant = _grants.get(capability.grant_nonce)
    return (
        grant is not None
        and grant.thread_id == capability.thread_id
        and grant.task is capability.task
    )


def admin_database_url() -> GuardedAdminURL:
    """Mint an explicit capability for the maintenance database."""
    if _settings is None:
        raise DbGuardInactive("test database is not configured; no admin URL is available")
    grant = _active_grant()
    if grant is None:
        raise DbGuardError(
            "admin database access requires the admin_database_url fixture "
            "in the current thread and task"
        )
    url = _settings.url.set(database=grant.admin_database)
    value = url.render_as_string(hide_password=False)
    return GuardedAdminURL(
        value, capability=_capability_for(grant, value, grant.registered_databases)
    )


def _current_asyncio_task() -> object | None:
    try:
        import asyncio

        return asyncio.current_task()
    except RuntimeError:
        return None


def _active_grant() -> AdminGrant | None:
    thread_id = threading.get_ident()
    task = _current_asyncio_task()
    with _state_lock:
        for grant in _grants.values():
            if grant.thread_id == thread_id and grant.task is task:
                return grant
    return None


def grant_admin_database() -> AdminGrant:
    """Register a fixture-scoped grant for the current thread/task."""
    if _settings is None:
        raise DbGuardInactive("test database is not configured; admin access is refused")
    grant = AdminGrant(
        thread_id=threading.get_ident(),
        task=_current_asyncio_task(),
        nonce=uuid4().hex,
    )
    with _state_lock:
        _grants[grant.nonce] = grant
    return grant


def restore_admin_database(grant: AdminGrant) -> None:
    """Revoke the grant and every capability issued from it."""
    with _state_lock:
        _grants.pop(grant.nonce, None)


def authorize_subprocess_database_url(url_value: object) -> GuardedAdminURL:
    """Register one exact temporary database and return its capability."""
    if _settings is None:
        raise DbGuardInactive("test database is not configured; subprocess access is refused")
    grant = _active_grant()
    if grant is None:
        raise DbGuardError(
            "subprocess Alembic URLs require the admin_database_url fixture "
            "in the current thread and task"
        )
    if isinstance(url_value, URL):
        url = url_value
    else:
        try:
            url = make_url(str(url_value))
        except Exception as exc:  # noqa: BLE001
            raise DbGuardError(
                f"cannot parse subprocess URL ({type(exc).__name__})"
            ) from None
    if url.drivername not in POSTGRES_SCHEMES:
        raise DbGuardError(f"subprocess URL scheme must be PostgreSQL, got {url.drivername!r}")
    host = (url.host or "").lower()
    if (host, _normalised_port(url)) != (_settings.host, _settings.port):
        raise DbGuardError(
            f"subprocess URL {host}:{_normalised_port(url)} is not the validated test server"
        )
    if (url.username or "") != _settings.username:
        raise DbGuardError("subprocess URL user must be the validated test database user")
    database = url.database or ""
    if not TEMP_DATABASE_RE.match(database):
        raise DbGuardError(
            f"subprocess URL database {database!r} must be a uniquely named "
            "nomi_*_<32hex> temporary database"
        )
    registered = grant.registered_databases | {database}
    updated = replace(grant, registered_databases=registered)
    with _state_lock:
        _grants[grant.nonce] = updated
    value = url.render_as_string(hide_password=False)
    return GuardedAdminURL(
        value, capability=_capability_for(updated, value, registered)
    )


def _wrap_create_engine(real):
    def guarded(url, *args, **kwargs):
        check_engine_url(url, _settings)
        return real(url, *args, **kwargs)

    guarded.__name__ = getattr(real, "__name__", "create_engine")
    guarded.__doc__ = getattr(real, "__doc__", None)
    return guarded


def _patch_engines() -> None:
    import sqlalchemy
    import sqlalchemy.engine as sqlalchemy_engine
    import sqlalchemy.engine.create as sqlalchemy_engine_create
    import sqlalchemy.ext.asyncio as sqlalchemy_asyncio
    import sqlalchemy.ext.asyncio.engine as sqlalchemy_asyncio_engine

    sync_wrapper = sqlalchemy.create_engine
    if not getattr(sync_wrapper, "_nomi_db_guard", False):
        sync_wrapper = _wrap_create_engine(sync_wrapper)
        sync_wrapper._nomi_db_guard = True  # type: ignore[attr-defined]
    # The public alias and both defining-module aliases point at the same wrapper.
    sqlalchemy.create_engine = sync_wrapper
    sqlalchemy_engine.create_engine = sync_wrapper
    sqlalchemy_engine_create.create_engine = sync_wrapper

    async_wrapper = sqlalchemy_asyncio.create_async_engine
    if not getattr(async_wrapper, "_nomi_db_guard", False):
        async_wrapper = _wrap_create_engine(async_wrapper)
        async_wrapper._nomi_db_guard = True  # type: ignore[attr-defined]
    sqlalchemy_asyncio.create_async_engine = async_wrapper
    sqlalchemy_asyncio_engine.create_async_engine = async_wrapper

    # app.db.session imports the function by name; patch the bound name too when
    # the module happens to be imported before the guard is installed.
    try:
        import app.db.session as db_session
    except Exception:  # noqa: BLE001 - app import must never break the guard
        return
    db_session.create_async_engine = async_wrapper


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
