"""Create the reviewed Nomi initial schema from an empty PostgreSQL database.

Revision ID: 0001_initial_schema
Revises:
"""

import re
from pathlib import Path

import sqlparse

from alembic import op

revision = "0001_initial_schema"
down_revision = None
branch_labels = None
depends_on = None

SQL_DIR = Path(__file__).resolve().parents[1] / "sql"
SQL_FILES = [
    "0001_001_enterprise_factory_base.sql",
    "0002_002_product_catalog.sql",
    "0003_003_supplier_enrollment_capability_extension.sql",
    "0004_004_identity_geography_research_ai.sql",
]


def upgrade() -> None:
    connection = op.get_bind()
    for filename in SQL_FILES:
        sql_text = (SQL_DIR / filename).read_text(encoding="utf-8")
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
        "The initial schema baseline is intentionally non-destructive. "
        "Restore a verified backup or create a forward repair migration."
    )
