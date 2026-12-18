"""Add canonical external site directory and pull snapshots.

Revision ID: 0032_nomi_site_directory
Revises: 0031_enterprise_upload_lifecycle
"""
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision = "0032_nomi_site_directory"
down_revision = "0031_enterprise_upload_lifecycle"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "nomi_site",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("slug", sa.String(96), nullable=False, unique=True),
        sa.Column("site_url", sa.Text(), nullable=False),
        sa.Column("site_origin", sa.Text(), nullable=False),
        sa.Column("feed_url", sa.Text(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False, server_default="draft"),
        sa.Column("name_zh", sa.String(300)),
        sa.Column("name_en", sa.String(300)),
        sa.Column("summary_zh", sa.Text()),
        sa.Column("summary_en", sa.Text()),
        sa.Column("location_zh", sa.String(500)),
        sa.Column("location_en", sa.String(500)),
        sa.Column("categories", postgresql.JSONB(), nullable=False,
                  server_default=sa.text("'[]'::jsonb")),
        sa.Column("product_count", sa.Integer()),
        sa.Column("logo_url", sa.Text()),
        sa.Column("approved_snapshot_id", postgresql.UUID(as_uuid=True)),
        sa.Column("latest_snapshot_id", postgresql.UUID(as_uuid=True)),
        sa.Column("schema_version", sa.String(24)),
        sa.Column("consent_version", sa.String(120)),
        sa.Column("consent_accepted_at", sa.String(80)),
        sa.Column("last_fetch_at", sa.DateTime(timezone=True)),
        sa.Column("last_fetch_status", sa.String(24)),
        sa.Column("last_fetch_error", sa.Text()),
        sa.Column("review_note", sa.Text()),
        sa.Column("reviewed_by", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("user_account.id", ondelete="RESTRICT")),
        sa.Column("reviewed_at", sa.DateTime(timezone=True)),
        sa.Column("created_by_account_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("user_account.id", ondelete="RESTRICT")),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.UniqueConstraint("site_origin", name="uq_nomi_site_canonical_origin"),
        sa.CheckConstraint(
            "status IN ('draft','pending_review','published','rejected','withdrawn','archived')",
            name="ck_nomi_site_status",
        ),
        sa.CheckConstraint(
            "product_count IS NULL OR product_count >= 0",
            name="ck_nomi_site_product_count_nonnegative",
        ),
    )
    op.create_index("ix_nomi_site_status_updated", "nomi_site", ["status", "updated_at"])
    op.create_index("ix_nomi_site_slug_status", "nomi_site", ["slug", "status"])

    op.create_table(
        "nomi_site_snapshot",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("site_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("nomi_site.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("ingest_method", sa.String(12), nullable=False, server_default="pull"),
        sa.Column("schema_version", sa.String(24), nullable=False),
        sa.Column("generated_at", sa.String(80)),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        sa.Column("payload_sha256", sa.String(64), nullable=False),
        sa.Column("validation_status", sa.String(24), nullable=False),
        sa.Column("review_status", sa.String(24), nullable=False, server_default="pending_review"),
        sa.Column("validation_report", postgresql.JSONB(), nullable=False,
                  server_default=sa.text("'{}'::jsonb")),
        sa.CheckConstraint("ingest_method IN ('pull','push')", name="ck_nomi_site_snapshot_method"),
        sa.CheckConstraint(
            "review_status IN ('pending_review','approved','rejected')",
            name="ck_nomi_site_snapshot_review_status",
        ),
        sa.UniqueConstraint("id", "site_id", name="uq_nomi_site_snapshot_id_site"),
    )
    op.create_index(
        "ix_nomi_site_snapshot_site_received",
        "nomi_site_snapshot", ["site_id", "received_at"],
    )
    op.create_index(
        "ix_nomi_site_snapshot_review",
        "nomi_site_snapshot", ["review_status", "received_at"],
    )
    op.create_foreign_key(
        "fk_nomi_site_approved_snapshot",
        "nomi_site", "nomi_site_snapshot",
        ["approved_snapshot_id", "id"], ["id", "site_id"], ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_nomi_site_latest_snapshot",
        "nomi_site", "nomi_site_snapshot",
        ["latest_snapshot_id", "id"], ["id", "site_id"], ondelete="RESTRICT",
    )

    op.execute("""
        CREATE FUNCTION public.nomi_site_snapshot_protect_evidence()
        RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'NOMI site snapshots are immutable';
            END IF;
            IF ROW(OLD.site_id, OLD.ingest_method, OLD.schema_version, OLD.generated_at,
                   OLD.received_at, OLD.payload, OLD.payload_sha256, OLD.validation_status,
                   OLD.validation_report)
               IS DISTINCT FROM
               ROW(NEW.site_id, NEW.ingest_method, NEW.schema_version, NEW.generated_at,
                   NEW.received_at, NEW.payload, NEW.payload_sha256, NEW.validation_status,
                   NEW.validation_report)
            THEN
                RAISE EXCEPTION 'NOMI site snapshot evidence is immutable';
            END IF;
            RETURN NEW;
        END;
        $$;
    """)
    op.execute("""
        CREATE TRIGGER trg_nomi_site_snapshot_immutable
        BEFORE UPDATE OR DELETE ON public.nomi_site_snapshot
        FOR EACH ROW EXECUTE FUNCTION public.nomi_site_snapshot_protect_evidence();
    """)

    op.create_table(
        "nomi_site_click",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True,
                  server_default=sa.text("gen_random_uuid()")),
        sa.Column("site_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("nomi_site.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False,
                  server_default=sa.func.now()),
        sa.Column("source_page", sa.String(80)),
        sa.Column("placement", sa.String(40)),
    )
    op.create_index(
        "ix_nomi_site_click_site_occurred",
        "nomi_site_click", ["site_id", "occurred_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_nomi_site_click_site_occurred", table_name="nomi_site_click")
    op.drop_table("nomi_site_click")
    op.drop_constraint("fk_nomi_site_latest_snapshot", "nomi_site", type_="foreignkey")
    op.drop_constraint("fk_nomi_site_approved_snapshot", "nomi_site", type_="foreignkey")
    op.drop_index("ix_nomi_site_snapshot_review", table_name="nomi_site_snapshot")
    op.drop_index("ix_nomi_site_snapshot_site_received", table_name="nomi_site_snapshot")
    op.execute("DROP TRIGGER IF EXISTS trg_nomi_site_snapshot_immutable ON public.nomi_site_snapshot")
    op.execute("DROP FUNCTION IF EXISTS public.nomi_site_snapshot_protect_evidence()")
    op.drop_table("nomi_site_snapshot")
    op.drop_index("ix_nomi_site_slug_status", table_name="nomi_site")
    op.drop_index("ix_nomi_site_status_updated", table_name="nomi_site")
    op.drop_table("nomi_site")
