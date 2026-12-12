"""Add NOMI product taxonomy classification and enterprise capability declarations.

Revision ID: 0025_nomi_product_taxonomy_v1
Revises: 0024_file_visibility_shared

The NOMI taxonomy itself reuses ``gnb_product_category`` (scheme_code=NOMI,
scheme_version=v1). This revision only adds the enterprise capability
declaration tables; it does not create, alter or backfill product rows and it
does not seed taxonomy categories.
"""

import sqlalchemy as sa

from alembic import op

revision = "0025_nomi_product_taxonomy_v1"
down_revision = "0024_file_visibility_shared"
branch_labels = None
depends_on = None

_INDEX_NAME = "uq_enterprise_factory_relation_id_enterprise"

_UPGRADE_TABLES_SQL = """
CREATE TABLE enterprise_product_capability (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    enterprise_id UUID NOT NULL REFERENCES enterprise(id) ON DELETE RESTRICT,
    category_id UUID NOT NULL REFERENCES gnb_product_category(id) ON DELETE RESTRICT,
    capability_scope VARCHAR(32) NOT NULL DEFAULT 'self_performed'
        CHECK (capability_scope IN (
            'self_performed', 'outsourced', 'partner_supported', 'mixed'
        )),
    declaration_note TEXT,
    source_kind VARCHAR(32) NOT NULL DEFAULT 'enterprise_declared'
        CHECK (source_kind = 'enterprise_declared'),
    status VARCHAR(16) NOT NULL DEFAULT 'active'
        CHECK (status IN ('draft', 'active', 'withdrawn')),
    declared_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (id, enterprise_id)
);
CREATE INDEX ix_enterprise_product_capability_enterprise
    ON enterprise_product_capability (enterprise_id, status);
CREATE INDEX ix_enterprise_product_capability_category
    ON enterprise_product_capability (category_id);

CREATE TABLE enterprise_product_capability_factory (
    capability_id UUID NOT NULL,
    enterprise_id UUID NOT NULL,
    enterprise_factory_relation_id UUID NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (capability_id, enterprise_factory_relation_id),
    FOREIGN KEY (capability_id, enterprise_id)
        REFERENCES enterprise_product_capability(id, enterprise_id) ON DELETE CASCADE,
    FOREIGN KEY (enterprise_factory_relation_id, enterprise_id)
        REFERENCES enterprise_factory_relation(id, enterprise_id) ON DELETE RESTRICT
);
CREATE INDEX ix_enterprise_product_capability_factory_relation
    ON enterprise_product_capability_factory (enterprise_factory_relation_id);
"""

_DOWNGRADE_TABLES_SQL = """
-- Rollback only removes tables created by this revision. Product, taxonomy and
-- existing enterprise relations are untouched.
DROP TABLE IF EXISTS enterprise_product_capability_factory;
DROP TABLE IF EXISTS enterprise_product_capability;
"""

_UPGRADE_GUARD_SQL = """
SELECT
    (SELECT count(*) FROM enterprise_product_capability)
    + (SELECT count(*) FROM enterprise_product_capability_factory)
"""


def upgrade() -> None:
    # The unique index is the composite-FK target for capability-factory links.
    # Build it CONCURRENTLY (SHARE UPDATE EXCLUSIVE) so existing
    # enterprise_factory_relation traffic is not blocked by the index build.
    # No object in this revision depends on the index yet, so dropping and
    # recreating it is safe; this also heals an INVALID index left behind by a
    # failed concurrent build on a previous attempt.
    with op.get_context().autocommit_block():
        op.execute(sa.text(f'DROP INDEX CONCURRENTLY IF EXISTS "{_INDEX_NAME}"'))
        op.execute(
            sa.text(
                f'CREATE UNIQUE INDEX CONCURRENTLY "{_INDEX_NAME}" '
                "ON enterprise_factory_relation (id, enterprise_id)"
            )
        )
    op.execute(_UPGRADE_TABLES_SQL)


def downgrade() -> None:
    bind = op.get_bind()
    tables_present = bind.execute(
        sa.text(
            "SELECT to_regclass('public.enterprise_product_capability') IS NOT NULL "
            "AND to_regclass('public.enterprise_product_capability_factory') IS NOT NULL"
        )
    ).scalar_one()
    if tables_present:
        row_count = bind.execute(sa.text(_UPGRADE_GUARD_SQL)).scalar_one()
        if row_count:
            raise RuntimeError(
                "enterprise product capability declarations contain "
                f"{row_count} row(s). Downgrade would delete business data. "
                "Back up and migrate the declarations explicitly before downgrading."
            )
        op.execute(_DOWNGRADE_TABLES_SQL)
    # DROP INDEX CONCURRENTLY cannot run inside the migration transaction. If a
    # previous downgrade dropped the tables but failed here, re-running only
    # drops the index; the to_regclass guard above makes that retry safe.
    with op.get_context().autocommit_block():
        op.execute(sa.text(f'DROP INDEX CONCURRENTLY IF EXISTS "{_INDEX_NAME}"'))
