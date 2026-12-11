from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import DBAPIError, ProgrammingError

from app.core.config import get_settings

RUNTIME_ROLE = "nomi_runtime_test"
MIGRATION_ROLE = "nomi_migration_test"
RUNTIME_PASSWORD = "nomi_runtime_test_only"


def _admin_engine():
    return create_engine(get_settings().database_url.replace("+asyncpg", "+psycopg"))


def _runtime_environ(url) -> str:
    return (
        f"postgresql+psycopg://{RUNTIME_ROLE}:{RUNTIME_PASSWORD}"
        f"@{url.host}:{url.port}/{url.database}"
    )


def _provision_runtime_role(admin, database: str) -> None:
    admin.execute(
        text(
            f"""
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{RUNTIME_ROLE}') THEN
                    CREATE ROLE {RUNTIME_ROLE} LOGIN PASSWORD '{RUNTIME_PASSWORD}'
                        NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
                END IF;
                IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{MIGRATION_ROLE}') THEN
                    CREATE ROLE {MIGRATION_ROLE} NOLOGIN
                        NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
                END IF;
            END;
            $$
            """
        )
    )
    admin.execute(text(f'GRANT CONNECT ON DATABASE "{database}" TO {RUNTIME_ROLE}'))
    admin.execute(text(f"GRANT USAGE ON SCHEMA public TO {RUNTIME_ROLE}"))
    admin.execute(
        text(
            "GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public "
            f"TO {RUNTIME_ROLE}"
        )
    )
    admin.execute(
        text(f"GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {RUNTIME_ROLE}")
    )


def _cleanup_runtime_role(admin, database: str) -> None:
    admin.execute(text(f"DROP OWNED BY {RUNTIME_ROLE}"))
    admin.execute(text(f'REVOKE ALL ON DATABASE "{database}" FROM {RUNTIME_ROLE}'))
    admin.execute(text(f"DROP ROLE IF EXISTS {RUNTIME_ROLE}"))
    admin.execute(text(f"DROP ROLE IF EXISTS {MIGRATION_ROLE}"))


def test_runtime_role_has_no_ddl_or_role_administration() -> None:
    admin_engine = _admin_engine()
    url = make_url(get_settings().database_url.replace("+asyncpg", "+psycopg"))
    database = url.database

    with admin_engine.begin() as admin:
        _provision_runtime_role(admin, database)

    runtime_engine = create_engine(_runtime_environ(url))
    try:
        with runtime_engine.connect() as connection:
            attributes = connection.execute(
                text(
                    """
                    SELECT rolsuper, rolcreatedb, rolcreaterole, rolreplication, rolbypassrls
                    FROM pg_roles WHERE rolname = current_user
                    """
                )
            ).one()
            assert attributes == (False, False, False, False, False)

            owner = connection.execute(
                text(
                    """
                    SELECT tableowner FROM pg_tables
                    WHERE schemaname = 'public' AND tablename = 'enterprise'
                    """
                )
            ).scalar_one()
            assert owner != RUNTIME_ROLE

            with pytest.raises((ProgrammingError, DBAPIError)):
                connection.execute(text(f"SET ROLE {MIGRATION_ROLE}"))

            with pytest.raises((ProgrammingError, DBAPIError)):
                connection.execute(text("ALTER TABLE enterprise ADD COLUMN runtime_probe integer"))

            with pytest.raises((ProgrammingError, DBAPIError)):
                connection.execute(text("DROP TABLE enterprise"))

            with pytest.raises((ProgrammingError, DBAPIError)):
                connection.execute(text("TRUNCATE enterprise"))

            with pytest.raises((ProgrammingError, DBAPIError)):
                connection.execute(text("ALTER TABLE enterprise DISABLE TRIGGER ALL"))

            with pytest.raises((ProgrammingError, DBAPIError)):
                connection.execute(text(f"CREATE ROLE runtime_probe_{uuid4().hex[:8]}"))

        # Normal business CRUD remains available.
        with runtime_engine.connect() as connection:
            transaction = connection.begin()
            count = connection.execute(text("SELECT count(*) FROM enterprise")).scalar_one()
            assert count >= 0
            connection.execute(
                text(
                    """
                    INSERT INTO user_account (identity_provider, subject_id)
                    VALUES ('test', :subject)
                    """
                ),
                {"subject": f"runtime-role-{uuid4().hex}"},
            )
            transaction.rollback()
    finally:
        runtime_engine.dispose()
        with admin_engine.begin() as admin:
            _cleanup_runtime_role(admin, database)
        admin_engine.dispose()
