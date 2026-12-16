"""Allow explicitly shared enterprise files for partner read access.

Revision ID: 0024_file_visibility_shared
Revises: 0023_product_config_version
"""

import re

import sqlalchemy as sa

from alembic import op

revision = "0024_file_visibility_shared"
down_revision = "0023_product_config_version"
branch_labels = None
depends_on = None

_LEGACY_CONSTRAINT = "file_asset_visibility_check"
_NEW_CONSTRAINT = "ck_file_asset_visibility"
_LEGACY_VALUES = {"private", "shared_with_operator", "restricted", "public"}
_NEW_VALUES = _LEGACY_VALUES | {"shared"}


def _assert_legacy_visibility_constraint(bind: sa.Connection) -> None:
    rows = bind.execute(
        sa.text(
            """
            SELECT conname, pg_get_constraintdef(oid) AS definition
            FROM pg_constraint
            WHERE conrelid = 'file_asset'::regclass
              AND contype = 'c'
              AND pg_get_constraintdef(oid) ILIKE '%visibility%'
            ORDER BY conname
            """
        )
    ).mappings().all()
    if len(rows) != 1 or rows[0]["conname"] != _LEGACY_CONSTRAINT:
        found = ", ".join(f"{row['conname']}: {row['definition']}" for row in rows)
        raise RuntimeError(
            "Expected exactly one legacy file_asset visibility CHECK named "
            f"{_LEGACY_CONSTRAINT}; found {len(rows)} constraint(s): {found or 'none'}"
        )
    definition = rows[0]["definition"]
    values = set(re.findall(r"'([a-z_]+)'(?:::character varying)?", definition))
    if values != _LEGACY_VALUES:
        raise RuntimeError(
            f"Unexpected values in {_LEGACY_CONSTRAINT}: {sorted(values)}; "
            f"expected {sorted(_LEGACY_VALUES)}. Refusing to replace it."
        )
    existing_new = bind.execute(
        sa.text(
            """
            SELECT 1
            FROM pg_constraint
            WHERE conrelid = 'file_asset'::regclass
              AND conname = :name
            """
        ),
        {"name": _NEW_CONSTRAINT},
    ).scalar_one_or_none()
    if existing_new is not None:
        raise RuntimeError(
            f"Constraint {_NEW_CONSTRAINT} already exists on file_asset; "
            "this migration is not applicable to the current schema."
        )


def upgrade() -> None:
    bind = op.get_bind()
    _assert_legacy_visibility_constraint(bind)
    op.drop_constraint(_LEGACY_CONSTRAINT, "file_asset", type_="check")
    op.create_check_constraint(
        _NEW_CONSTRAINT,
        "file_asset",
        f"visibility IN ({', '.join(repr(value) for value in sorted(_NEW_VALUES))})",
    )


def downgrade() -> None:
    raise RuntimeError(
        "Enterprise file shared visibility is forward-only. Restore a verified "
        "backup or create a reviewed forward repair migration."
    )
