"""Add NOMI product taxonomy classification and enterprise capability declarations.

Revision ID: 0025_nomi_product_taxonomy_v1
Revises: 0024_file_visibility_shared

The NOMI taxonomy itself reuses ``gnb_product_category`` (scheme_code=NOMI,
scheme_version=v1). This revision only adds the enterprise capability
declaration tables; it does not create, alter or backfill product rows and it
does not seed taxonomy categories.
"""

from alembic import op

revision = "0025_nomi_product_taxonomy_v1"
down_revision = "0024_file_visibility_shared"
branch_labels = None
depends_on = None

_UPGRADE_SQL = """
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
    factory_profile_id UUID NOT NULL REFERENCES factory_profile(id) ON DELETE RESTRICT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (capability_id, factory_profile_id),
    FOREIGN KEY (capability_id, enterprise_id)
        REFERENCES enterprise_product_capability(id, enterprise_id) ON DELETE CASCADE
);
CREATE INDEX ix_enterprise_product_capability_factory_factory
    ON enterprise_product_capability_factory (factory_profile_id);
"""

_DOWNGRADE_SQL = """
-- Rollback only removes objects created by this revision. Product, taxonomy
-- and existing enterprise relations are untouched; declarations are lost.
DROP TABLE IF EXISTS enterprise_product_capability_factory;
DROP TABLE IF EXISTS enterprise_product_capability;
"""


def upgrade() -> None:
    op.execute(_UPGRADE_SQL)


def downgrade() -> None:
    op.execute(_DOWNGRADE_SQL)
