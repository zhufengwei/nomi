import asyncio
import os
import sys

import db_guard
import pytest

from app.core.config import get_settings

# psycopg's async connections cannot run on Windows' default ProactorEventLoop.
# TestClient drives the app through anyio, so select the selector loop before any
# test module creates a portal. This is a no-op on Linux and macOS.
if sys.platform == "win32":
    asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())

# Runs while pytest imports this conftest, before any test module is collected:
# the engine wrappers therefore see every create_engine/create_async_engine
# call made by tests or by the application under TestClient.
db_guard.install()


def pytest_configure(config: pytest.Config) -> None:
    error = db_guard.startup_error()
    if error is not None:
        raise pytest.UsageError(f"test database guard: {error}")

    try:
        storage_root = db_guard.validate_storage_environment(
            os.environ,
            get_settings().private_storage_root,
        )
    except db_guard.DbGuardError as exc:
        raise pytest.UsageError(f"test storage guard: {exc}") from None
    if db_guard.settings() is not None and storage_root is None:
        raise pytest.UsageError(
            "test storage guard: NOMI_TEST_STORAGE_ROOT and "
            "NOMI_TEST_STORAGE_DISPOSABLE=1 are required when the disposable "
            "test database is configured"
        )


@pytest.fixture
def admin_database_url():
    """Explicit grant for the two Alembic precheck tests.

    Yields the URL of the ``postgres`` maintenance database on the validated
    test server and allows uniquely named ``nomi_*_<32hex>`` temporary
    databases for the duration of the test. Every other engine creation stays
    restricted to the disposable test database.
    """
    previous = db_guard.grant_admin_database()
    try:
        yield db_guard.admin_database_url()
    finally:
        db_guard.restore_admin_database(previous)
