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

Phase B closes the remaining connection entry points:

* Bare driver connectors (``psycopg.connect``, ``psycopg.Connection.connect``,
  ``psycopg.AsyncConnection.connect``, ``asyncpg.connect``) are wrapped and
  validate host/port/database/user before any connection is opened. Only the
  disposable test database and targets registered by a live fixture grant are
  allowed.
* The SQLAlchemy ``Engine`` constructor and ``engine_from_config`` are guarded,
  so bypassing ``create_engine`` does not bypass the checks. A static
  executable test additionally forbids low-level construction outside this
  module.
* Subprocess migrations must go through :func:`run_db_subprocess`, which
  validates the exact ``DATABASE_URL`` handed to the child against the
  fixture-authorized temporary database *before* spawning.

No connection is opened by this module; every check is string/parse level.
Error messages never include the password.
"""

from __future__ import annotations

import inspect
import os
import re
import tempfile
import threading
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Self
from uuid import uuid4

from sqlalchemy.engine import URL, make_url

ENV_TEST_URL = "NOMI_TEST_DATABASE_URL"
ENV_DISPOSABLE = "NOMI_TEST_DATABASE_DISPOSABLE"
ENV_DATABASE_URL = "DATABASE_URL"
ENV_HOST_ALLOWLIST = "NOMI_TEST_DATABASE_HOST_ALLOWLIST"
# Set by :func:`run_db_subprocess` so a child environment can prove it was
# produced by the guard helper instead of hand-assembled.
ENV_SUBPROCESS_DATABASE = "NOMI_TEST_SUBPROCESS_DATABASE"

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
# (host, port, database, user) -> grant nonce. Only targets minted through a
# live fixture capability are registered, so low-level construction and bare
# driver connections can prove they came from an authorised engine URL.
_authorized_targets: dict[tuple[str, int, str, str], str] = {}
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


def _target_of(url: URL) -> tuple[str, int, str, str]:
    return (
        (url.host or "").lower(),
        _normalised_port(url),
        url.database or "",
        url.username or "",
    )


def _register_authorized_target(url: URL, grant_nonce: str) -> None:
    with _state_lock:
        _authorized_targets[_target_of(url)] = grant_nonce


def _target_is_authorized(target: tuple[str, int, str, str]) -> bool:
    with _state_lock:
        nonce = _authorized_targets.get(target)
        grant = _grants.get(nonce) if nonce is not None else None
    if grant is None:
        return False
    if grant.thread_id != threading.get_ident():
        return False
    return grant.task is _current_asyncio_task()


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
        _register_authorized_target(url, capability.grant_nonce)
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
    """Revoke the grant, every capability issued from it and its targets."""
    with _state_lock:
        _grants.pop(grant.nonce, None)
        for target in [t for t, n in _authorized_targets.items() if n == grant.nonce]:
            _authorized_targets.pop(target, None)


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


# --- Phase B: bare driver connectors -------------------------------------


def _conninfo_params(text: str) -> dict[str, str]:
    """Parse a libpq conninfo string without opening a connection."""
    text = text.strip()
    if not text:
        return {}
    if "://" in text:
        try:
            url = make_url(text)
        except Exception as exc:  # noqa: BLE001
            raise DbGuardError(
                f"cannot parse driver URL ({type(exc).__name__}); refusing to connect"
            ) from None
        return {
            "host": url.host or "",
            "port": str(_normalised_port(url)),
            "dbname": url.database or "",
            "user": url.username or "",
        }
    try:
        from psycopg.conninfo import conninfo_to_dict
    except Exception:  # noqa: BLE001 - psycopg missing or unparsable
        raise DbGuardError("cannot parse driver conninfo; refusing to connect") from None
    try:
        info = conninfo_to_dict(text)
    except Exception as exc:  # noqa: BLE001
        raise DbGuardError(
            f"cannot parse driver conninfo ({type(exc).__name__}); refusing to connect"
        ) from None
    return {str(key): str(value) for key, value in info.items() if value is not None}


def driver_target(args: tuple[Any, ...], kwargs: Mapping[str, Any]) -> tuple[str, int, str, str]:
    """Resolve the (host, port, database, user) a driver call would use."""
    params: dict[str, str] = {}
    if args:
        first = args[0]
        if isinstance(first, URL):
            params.update(_conninfo_params(str(first)))
        elif isinstance(first, str) and first.strip():
            params.update(_conninfo_params(first))
    conninfo = kwargs.get("conninfo")
    if isinstance(conninfo, str) and conninfo.strip():
        params.update(_conninfo_params(conninfo))
    if "host" in kwargs and kwargs["host"] is not None:
        params["host"] = str(kwargs["host"])
    if "port" in kwargs and kwargs["port"] is not None:
        params["port"] = str(kwargs["port"])
    for key in ("database", "dbname"):
        if key in kwargs and kwargs[key] is not None:
            params["dbname"] = str(kwargs[key])
    for key in ("user", "username"):
        if key in kwargs and kwargs[key] is not None:
            params["user"] = str(kwargs[key])

    host = (params.get("host") or "").strip().lower()
    database = (params.get("dbname") or "").strip()
    user = (params.get("user") or "").strip()
    port_text = (params.get("port") or "").strip()
    if not host or not database or not user or not port_text:
        raise DbGuardError(
            "driver connection target is incomplete (host/port/database/user); "
            "refusing to connect"
        )
    try:
        port = int(port_text)
    except ValueError:
        raise DbGuardError("driver connection port must be numeric") from None

    # Conflicting aliases (dbname and database) must agree.
    if (
        "database" in kwargs
        and "dbname" in kwargs
        and str(kwargs["database"]) != str(kwargs["dbname"])
    ):
        raise DbGuardError("driver connection names two different databases")
    return host, port, database, user


def check_driver_target(*, host: str, port: int, database: str, user: str) -> None:
    """Fail closed unless a bare driver call targets an authorised database."""
    settings = _settings
    if settings is None:
        raise DbGuardInactive(
            f"test database access is not configured: set {ENV_TEST_URL} and "
            f"{ENV_DISPOSABLE} to an explicit disposable PostgreSQL test database"
        )
    if (host, port) != (settings.host, settings.port):
        raise DbGuardError(
            f"driver connection {host}:{port} is not the validated test server "
            f"{settings.host}:{settings.port}"
        )
    if database == settings.database:
        _require_allowed_test_user(user, settings)
        return
    if _target_is_authorized((host, port, database, user)):
        return
    raise DbGuardError(
        f"driver connection database {database!r} requires an engine created "
        "from an authorised test-fixture URL"
    )


def _wrap_driver(real: Callable[..., Any]) -> Callable[..., Any]:
    def _check(args: tuple[Any, ...], kwargs: Mapping[str, Any]) -> None:
        host, port, database, user = driver_target(args, kwargs)
        check_driver_target(host=host, port=port, database=database, user=user)

    if inspect.iscoroutinefunction(real):

        async def guarded(*args: Any, **kwargs: Any) -> Any:
            _check(args, kwargs)
            return await real(*args, **kwargs)

    else:

        def guarded(*args: Any, **kwargs: Any) -> Any:  # type: ignore[misc]
            _check(args, kwargs)
            return real(*args, **kwargs)

    guarded._nomi_db_guard = True  # type: ignore[attr-defined]
    guarded.__name__ = getattr(real, "__name__", "connect")
    return guarded


def _wrap_driver_classmethod(real: Callable[..., Any]) -> classmethod:
    """Wrap a ``@classmethod connect`` without double-binding ``cls``."""
    wrapped = _wrap_driver(real)

    if inspect.iscoroutinefunction(wrapped):

        async def method(cls: Any, *args: Any, **kwargs: Any) -> Any:
            return await wrapped(*args, **kwargs)

    else:

        def method(cls: Any, *args: Any, **kwargs: Any) -> Any:  # type: ignore[misc]
            return wrapped(*args, **kwargs)

    method._nomi_db_guard = True  # type: ignore[attr-defined]
    return classmethod(method)


def _patch_drivers() -> None:
    try:
        import psycopg
    except ImportError:  # pragma: no cover - psycopg is a project dependency
        psycopg = None
    if psycopg is not None:
        if not getattr(psycopg.connect, "_nomi_db_guard", False):
            psycopg.connect = _wrap_driver(psycopg.connect)  # type: ignore[assignment]
        for cls in (psycopg.Connection, psycopg.AsyncConnection):
            if getattr(cls.connect, "_nomi_db_guard", False):
                continue
            cls.connect = _wrap_driver_classmethod(cls.connect)

    try:
        import asyncpg
    except ImportError:  # pragma: no cover - asyncpg is a project dependency
        return
    if not getattr(asyncpg.connect, "_nomi_db_guard", False):
        asyncpg.connect = _wrap_driver(asyncpg.connect)  # type: ignore[assignment]


# --- Phase B: low-level SQLAlchemy construction ---------------------------


def check_low_level_engine_url(url_value: object) -> None:
    """Guard the ``Engine(...)`` constructor and ``engine_from_config``."""
    settings = _settings
    if settings is None:
        raise DbGuardInactive(
            f"test database access is not configured: set {ENV_TEST_URL} and "
            f"{ENV_DISPOSABLE} to an explicit disposable PostgreSQL test database"
        )
    try:
        url = url_value if isinstance(url_value, URL) else make_url(str(url_value))
    except Exception as exc:  # noqa: BLE001
        raise DbGuardError(
            f"cannot parse engine URL ({type(exc).__name__}); refusing to construct an engine"
        ) from None
    if url.drivername not in POSTGRES_SCHEMES:
        raise DbGuardError(
            f"engine URL scheme must be PostgreSQL, got {url.drivername!r}"
        )
    host = (url.host or "").lower()
    port = _normalised_port(url)
    if (host, port) != (settings.host, settings.port):
        raise DbGuardError(
            f"engine URL {host}:{port} is not the validated test server "
            f"{settings.host}:{settings.port}"
        )
    database = url.database or ""
    user = url.username or ""
    if database == settings.database:
        _require_allowed_test_user(user, settings)
        return
    if _target_is_authorized((host, port, database, user)):
        return
    raise DbGuardError(
        f"Engine(...) construction for database {database!r} requires the "
        "disposable test database or an authorised fixture URL"
    )


def _wrap_engine_init(real):
    def guarded_init(self, *args, **kwargs):
        url_value = args[2] if len(args) > 2 else kwargs.get("url")
        check_low_level_engine_url(url_value)
        return real(self, *args, **kwargs)

    guarded_init._nomi_db_guard = True  # type: ignore[attr-defined]
    guarded_init.__name__ = "__init__"
    guarded_init.__doc__ = getattr(real, "__doc__", None)
    return guarded_init


def _wrap_engine_from_config(real):
    def guarded(configuration, prefix="sqlalchemy.", **kwargs):
        try:
            url_value = configuration.get(f"{prefix}url")
        except Exception:  # noqa: BLE001 - broken configs fail in the real call
            url_value = None
        check_low_level_engine_url(url_value)
        return real(configuration, prefix=prefix, **kwargs)

    guarded._nomi_db_guard = True  # type: ignore[attr-defined]
    guarded.__name__ = getattr(real, "__name__", "engine_from_config")
    return guarded


def _patch_low_level_engines() -> None:
    from sqlalchemy.engine.base import Engine

    if not getattr(Engine.__init__, "_nomi_db_guard", False):
        Engine.__init__ = _wrap_engine_init(Engine.__init__)  # type: ignore[method-assign]

    import sqlalchemy
    import sqlalchemy.engine as sqlalchemy_engine
    import sqlalchemy.engine.create as sqlalchemy_engine_create

    for module in (sqlalchemy, sqlalchemy_engine, sqlalchemy_engine_create):
        current = getattr(module, "engine_from_config", None)
        if current is None or getattr(current, "_nomi_db_guard", False):
            continue
        module.engine_from_config = _wrap_engine_from_config(current)


# --- Phase B: controlled subprocess migrations ----------------------------


def subprocess_database_env(
    url_capability: object, *, base_env: Mapping[str, str] | None = None
) -> dict[str, str]:
    """Build a child environment whose ``DATABASE_URL`` is fixture-authorised."""
    if not isinstance(url_capability, GuardedAdminURL):
        raise DbGuardError(
            "subprocess DATABASE_URL requires the capability returned by "
            "authorize_subprocess_database_url()"
        )
    capability = url_capability.capability
    if not _capability_is_live(capability):
        raise DbGuardError(
            "subprocess capability is not valid in the current thread/task; "
            "obtain it from the admin_database_url fixture"
        )
    if str(url_capability) != capability.url:
        raise DbGuardError(
            "subprocess capability was modified; request a new one from the fixture"
        )
    database = make_url(capability.url).database or ""
    if database not in capability.registered_databases:
        raise DbGuardError(
            f"subprocess database {database!r} was not granted by the fixture"
        )
    env = dict(base_env if base_env is not None else os.environ)
    env[ENV_DATABASE_URL] = capability.url
    env[ENV_SUBPROCESS_DATABASE] = database
    return env


def check_subprocess_environment(
    env: Mapping[str, str], *, capability: GuardedAdminURL | None = None
) -> str:
    """Verify the exact child environment immediately before spawning.

    The marker and database name are structural sanity checks only. When the
    issuing capability is supplied (as ``run_db_subprocess`` always does), the
    entire ``DATABASE_URL`` -- host, port, database, user and password -- must
    render identically to the capability URL, so a swapped host/port/user with
    an unchanged database name and marker still fails before spawn.
    """
    value = (env.get(ENV_DATABASE_URL) or "").strip()
    marker = (env.get(ENV_SUBPROCESS_DATABASE) or "").strip()
    if not value:
        raise DbGuardError("subprocess environment has no DATABASE_URL; refusing to spawn")
    try:
        url = make_url(value)
    except Exception as exc:  # noqa: BLE001
        raise DbGuardError(
            f"subprocess DATABASE_URL cannot be parsed ({type(exc).__name__}); "
            "refusing to spawn"
        ) from None
    if url.drivername not in POSTGRES_SCHEMES:
        raise DbGuardError(
            f"subprocess DATABASE_URL scheme must be PostgreSQL, got {url.drivername!r}"
        )
    database = url.database or ""
    if marker != database:
        raise DbGuardError(
            "subprocess DATABASE_URL was replaced after authorisation; refusing to spawn"
        )
    if not TEMP_DATABASE_RE.match(database):
        raise DbGuardError(
            f"subprocess DATABASE_URL {database!r} must be a uniquely named "
            "nomi_*_<32hex> temporary database"
        )
    if capability is not None:
        if not isinstance(capability, GuardedAdminURL):
            raise DbGuardError(
                "subprocess DATABASE_URL requires the capability returned by "
                "authorize_subprocess_database_url()"
            )
        if not _capability_is_live(capability.capability):
            raise DbGuardError(
                "subprocess capability is not valid in the current thread/task; "
                "obtain it from the admin_database_url fixture"
            )
        expected = make_url(capability.capability.url)
        if url.render_as_string(hide_password=False) != expected.render_as_string(
            hide_password=False
        ):
            raise DbGuardError(
                "subprocess DATABASE_URL does not exactly match the authorised "
                "capability (host/port/database/user); refusing to spawn"
            )
    with _state_lock:
        authorised = any(database in grant.registered_databases for grant in _grants.values())
    if not authorised:
        raise DbGuardError(
            f"subprocess database {database!r} is not authorised by a live fixture grant"
        )
    return database


def run_db_subprocess(
    command: list[str],
    *,
    url: object,
    cwd: str | os.PathLike[str] | None = None,
    base_env: Mapping[str, str] | None = None,
    env: Mapping[str, str] | None = None,
    **run_kwargs: Any,
):
    """Run a child process with a validated, fixture-authorised DATABASE_URL.

    ``env`` lets a caller pass a pre-built environment (used by the negative
    tests); it is validated against the same capability before spawning.
    """
    import subprocess

    if not isinstance(url, GuardedAdminURL):
        raise DbGuardError(
            "subprocess DATABASE_URL requires the capability returned by "
            "authorize_subprocess_database_url()"
        )
    child_env = subprocess_database_env(url, base_env=base_env) if env is None else dict(env)
    check_subprocess_environment(child_env, capability=url)
    check = bool(run_kwargs.pop("check", False))
    return subprocess.run(
        [str(part) for part in command], check=check, cwd=cwd, env=child_env, **run_kwargs
    )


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
    _patch_low_level_engines()
    _patch_drivers()
    _installed = True
    return _settings


# ---------------------------------------------------------------------------
# Storage isolation
#
# Product-media tests write files through ``LocalPrivateStorage`` using
# ``settings.private_storage_root``. The database guard above proves the test
# is pointed at a disposable database; these checks prove the same process is
# pointed at a disposable *storage* root. Without them a mistaken .env could
# make a test delete or overwrite files under a real deployment directory.
# ---------------------------------------------------------------------------

ENV_TEST_STORAGE_ROOT = "NOMI_TEST_STORAGE_ROOT"
ENV_TEST_STORAGE_TOKEN = "NOMI_TEST_STORAGE_RUN_TOKEN"
ENV_STORAGE_DISPOSABLE = "NOMI_TEST_STORAGE_DISPOSABLE"
ENV_STORAGE_ROOT = "PRIVATE_STORAGE_ROOT"
DISPOSABLE_TRUTHY = frozenset({"1", "true", "yes", "on"})
# A run must create its root with ``tempfile.mkdtemp`` (or the workflow's
# ``mktemp -d``) using this prefix. The marker file inside it carries a random
# token that only the creating run knows; together they prove the directory was
# created for this run rather than borrowed, shared or supplied by the caller.
STORAGE_RUN_DIR_PREFIX = "nomi-test-storage-"
STORAGE_RUN_MARKER = ".nomi-test-run-token"
STORAGE_TOKEN_RE = re.compile(r"^[0-9a-f]{32,128}$")


def validate_storage_environment(
    environ: Mapping[str, str],
    configured_root: str | os.PathLike[str],
) -> Path | None:
    """Validate a disposable storage root; return None when the guard is off.

    Both the explicit root and the disposable marker must be present, and the
    root must exactly equal ``settings.private_storage_root`` (the path the
    application will actually write).

    A storage root is accepted only when its real path is a strict child of the
    system temporary directory. Directory-name markers such as ``test-storage``
    are deliberately not accepted: an ordinary persistent path can carry that
    name. ``Path.resolve`` follows symlinks first, so a temporary symlink that
    points at a persistent directory is rejected as well.

    Containment alone does not prove the directory belongs to this run, so the
    guard additionally requires the mkdtemp-style name prefix and a marker file
    whose token equals ``NOMI_TEST_STORAGE_RUN_TOKEN``. A borrowed, shared or
    pre-existing temporary directory therefore fails even when it is empty.
    """
    root_value = environ.get(ENV_TEST_STORAGE_ROOT, "").strip()
    disposable = environ.get(ENV_STORAGE_DISPOSABLE, "").strip().lower()
    if not root_value and not disposable:
        return None
    if not root_value or disposable not in DISPOSABLE_TRUTHY:
        raise DbGuardError(
            f"{ENV_TEST_STORAGE_ROOT} and {ENV_STORAGE_DISPOSABLE}=1 must be set "
            "together; an explicit disposable storage opt-in is required"
        )

    root = Path(root_value).expanduser().resolve()
    configured = Path(configured_root).expanduser().resolve()
    if root != configured:
        raise DbGuardError(
            f"{ENV_TEST_STORAGE_ROOT} must equal the application "
            f"{ENV_STORAGE_ROOT} ({configured}); refusing to write test files "
            "to a different storage directory"
        )

    normalised = root.as_posix().lower()
    if normalised.endswith("var/private-uploads") or "/var/private-uploads/" in normalised:
        raise DbGuardError(
            "the repository default var/private-uploads is not a disposable "
            "test storage root"
        )

    temp_root = Path(tempfile.gettempdir()).resolve()
    if root == temp_root or temp_root not in root.parents:
        raise DbGuardError(
            f"test storage root {root} must be a unique directory under the "
            f"system temporary directory {temp_root}; persistent paths are "
            "rejected even when their name contains a test marker"
        )

    token = environ.get(ENV_TEST_STORAGE_TOKEN, "").strip().lower()
    if not STORAGE_TOKEN_RE.fullmatch(token):
        raise DbGuardError(
            f"{ENV_TEST_STORAGE_TOKEN} must hold a per-run random hex token "
            "(at least 32 characters); a shared or caller-supplied directory "
            "cannot prove it belongs to this run"
        )
    if not root.name.startswith(STORAGE_RUN_DIR_PREFIX):
        raise DbGuardError(
            f"test storage root {root} must be created by this run with the "
            f"{STORAGE_RUN_DIR_PREFIX!r} prefix (e.g. tempfile.mkdtemp or "
            "mktemp -d); fixed or shared paths are rejected"
        )
    marker = root / STORAGE_RUN_MARKER
    try:
        marker_token = marker.read_text(encoding="utf-8").strip().lower()
    except OSError as exc:
        raise DbGuardError(
            f"test storage root {root} has no readable {STORAGE_RUN_MARKER} "
            "written when the run created it; an existing or shared temporary "
            "directory is not a disposable run root"
        ) from exc
    if marker_token != token:
        raise DbGuardError(
            f"test storage root {root} belongs to a different run "
            f"({STORAGE_RUN_MARKER} does not match "
            f"{ENV_TEST_STORAGE_TOKEN}); concurrent runs must not share a root"
        )
    return root


def require_isolated_storage_root(configured_root: str | os.PathLike[str]) -> Path:
    """Fail closed unless the application storage root is disposable."""
    root = validate_storage_environment(os.environ, configured_root)
    if root is None:
        raise DbGuardError(
            f"{ENV_TEST_STORAGE_ROOT} and {ENV_STORAGE_DISPOSABLE}=1 are not "
            "configured; refusing to write test files"
        )
    return root
