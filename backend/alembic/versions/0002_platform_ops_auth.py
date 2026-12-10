"""Add platform operator roles and permissions.

Revision ID: 0002_platform_ops_auth
Revises: 0001_initial_schema
"""
import re
from pathlib import Path

import sqlparse

from alembic import op

revision = "0002_platform_ops_auth"
down_revision = "0001_initial_schema"
branch_labels = None
depends_on = None

SQL_FILE = Path(__file__).resolve().parents[1] / "sql" / "0005_005_platform_operations_authorization.sql"


def upgrade() -> None:
    connection = op.get_bind()
    sql_text = SQL_FILE.read_text(encoding="utf-8")
    for statement in sqlparse.split(sql_text):
        normalized = re.sub(
            r"^(?:\s*--[^\n]*\n|\s*/\*.*?\*/)*",
            "",
            statement,
            flags=re.DOTALL,
        ).strip()
        if not normalized or normalized.upper().startswith(("BEGIN", "COMMIT")):
            continue
        connection.exec_driver_sql(statement)


def downgrade() -> None:
    raise RuntimeError(
        "Platform authorization is forward-only. Restore a verified backup "
        "or create a reviewed forward repair migration."
    )
