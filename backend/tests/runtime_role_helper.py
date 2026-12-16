"""Test helper: exercise append-only triggers as a non-superuser role.

The migration grants its maintenance bypass only to the exact
``nomi_maintenance`` role (or a superuser, which can bypass any trigger).
Tests that must prove an ordinary application connection cannot rewrite
history switch to this NOLOGIN role for the mutation attempt.
"""

from typing import Any

from sqlalchemy import text

RUNTIME_ROLE = "nomi_runtime_test"


def ensure_runtime_role(connection: Any, *tables: str) -> None:
    connection.execute(
        text(
            f"""
            DO $$
            BEGIN
                IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{RUNTIME_ROLE}') THEN
                    CREATE ROLE {RUNTIME_ROLE} NOLOGIN;
                END IF;
            END;
            $$
            """
        )
    )
    for table in tables:
        connection.execute(
            text(f"GRANT SELECT, UPDATE, DELETE ON TABLE {table} TO {RUNTIME_ROLE}")
        )


class as_runtime_role:
    """SET LOCAL ROLE for the duration of a block, then RESET ROLE."""

    def __init__(self, connection: Any) -> None:
        self.connection = connection

    def __enter__(self) -> Any:
        self.connection.execute(text(f"SET LOCAL ROLE {RUNTIME_ROLE}"))
        return self.connection

    def __exit__(self, *exc_info: object) -> bool:
        self.connection.execute(text("RESET ROLE"))
        return False
