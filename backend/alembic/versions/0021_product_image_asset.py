"""Bind product images to canonical file assets and scanned versions.

Revision ID: 0021_product_image_asset
Revises: 0020_claim_evidence

product_image stored only storage_key, filename, MIME, size and checksum. It
could not prove which file_asset/version it came from, whether that version was
clean, or which enterprise owned it. The API joined back through storage_key,
leaving the media path outside the unified asset and scan lifecycle.

This migration persists enterprise_id, file_asset_id and file_asset_version_id,
adds identity foreign keys, and validates at write time that the version belongs
to a clean, available attachment of the product's enterprise. storage_key must
equal the referenced version's storage_key; original_filename, mime_type,
size_bytes and checksum_sha256 remain display snapshots taken at bind time,
while the ids and version storage_key are the canonical identity. Legacy rows
are backfilled by storage_key; unmatched or inconsistent rows block the migration.

Public product-media rendering is NOT introduced here. Product images remain
enterprise-authenticated private content until a separate derivative/public
media policy is designed.
"""

import sqlalchemy as sa

from alembic import op

revision = "0021_product_image_asset"
down_revision = "0020_claim_evidence"
branch_labels = None
depends_on = None


def upgrade() -> None:
    bind = op.get_bind()

    op.add_column(
        "product_image",
        sa.Column("enterprise_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "product_image",
        sa.Column("file_asset_id", sa.Uuid(), nullable=True),
    )
    op.add_column(
        "product_image",
        sa.Column("file_asset_version_id", sa.Uuid(), nullable=True),
    )
    op.execute(
        sa.text(
            """
            UPDATE product_image AS image
            SET enterprise_id = (
                    SELECT product.enterprise_id
                    FROM product
                    WHERE product.id = image.product_id
                ),
                file_asset_id = (
                    SELECT version.file_asset_id
                    FROM file_asset_version AS version
                    WHERE version.storage_key = image.storage_key
                ),
                file_asset_version_id = (
                    SELECT version.id
                    FROM file_asset_version AS version
                    WHERE version.storage_key = image.storage_key
                )
            """
        )
    )

    unbound_images = bind.execute(
        sa.text(
            """
            SELECT count(*)
            FROM product_image
            WHERE enterprise_id IS NULL
               OR file_asset_id IS NULL
               OR file_asset_version_id IS NULL
            """
        )
    ).scalar_one()
    if unbound_images:
        raise RuntimeError(
            "Cannot bind product images to file assets: "
            f"{unbound_images} image(s) have no storage_key match. "
            "Run backend/scripts/audit_product_image_assets.sql and reconcile."
        )

    invalid_images = bind.execute(
        sa.text(
            """
            SELECT count(*)
            FROM product_image AS image
            JOIN file_asset AS asset ON asset.id = image.file_asset_id
            WHERE asset.ownership_scope <> 'enterprise_owned'
               OR asset.archived_at IS NOT NULL
               OR NOT EXISTS (
                   SELECT 1
                   FROM supplier_application_attachment AS attachment
                   JOIN supplier_application AS application
                     ON application.id = attachment.application_id
                   WHERE attachment.file_asset_id = image.file_asset_id
                     AND attachment.file_asset_version_id = image.file_asset_version_id
                     AND application.enterprise_id = image.enterprise_id
                     AND attachment.detected_mime_type IN ('image/jpeg', 'image/png')
                     AND attachment.attachment_status = 'available'
                     AND attachment.scan_status = 'clean'
                     AND attachment.deleted_at IS NULL
               )
            """
        )
    ).scalar_one()
    if invalid_images:
        raise RuntimeError(
            "Cannot bind product images to file assets: "
            f"{invalid_images} image(s) are not clean/available enterprise attachments. "
            "Run backend/scripts/audit_product_image_assets.sql and reconcile."
        )

    duplicate_assets = bind.execute(
        sa.text(
            """
            SELECT count(*)
            FROM (
                SELECT file_asset_id
                FROM product_image
                GROUP BY file_asset_id
                HAVING count(*) > 1
            ) AS duplicates
            """
        )
    ).scalar_one()
    if duplicate_assets:
        raise RuntimeError(
            "Cannot bind product images to file assets: "
            f"{duplicate_assets} file_asset(s) are bound to more than one product image. "
            "Run backend/scripts/audit_product_image_assets.sql and reconcile explicitly."
        )

    storage_key_mismatches = bind.execute(
        sa.text(
            """
            SELECT count(*)
            FROM product_image AS image
            JOIN file_asset_version AS version
              ON version.id = image.file_asset_version_id
            WHERE version.storage_key <> image.storage_key
            """
        )
    ).scalar_one()
    if storage_key_mismatches:
        raise RuntimeError(
            "Cannot bind product images to file assets: "
            f"{storage_key_mismatches} image(s) store a storage_key different from the "
            "referenced version. Run backend/scripts/audit_product_image_assets.sql and "
            "reconcile explicitly; the migration does not overwrite identity fields."
        )

    op.alter_column("product_image", "enterprise_id", nullable=False)
    op.alter_column("product_image", "file_asset_id", nullable=False)
    op.alter_column("product_image", "file_asset_version_id", nullable=False)
    # file_asset_version(id, file_asset_id) is already unique from
    # 0003_attachment_metadata (uq_file_asset_version_id_asset); reuse it.
    op.create_unique_constraint(
        "uq_product_image_file_asset",
        "product_image",
        ["file_asset_id"],
    )
    op.create_foreign_key(
        "fk_product_image_product_enterprise",
        "product_image",
        "product",
        ["product_id", "enterprise_id"],
        ["id", "enterprise_id"],
        ondelete="RESTRICT",
    )
    op.create_foreign_key(
        "fk_product_image_asset_version",
        "product_image",
        "file_asset_version",
        ["file_asset_version_id", "file_asset_id"],
        ["id", "file_asset_id"],
        ondelete="RESTRICT",
    )
    op.create_index(
        "ix_product_image_file_asset",
        "product_image",
        ["file_asset_id", "file_asset_version_id"],
    )
    op.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION nomi_validate_product_image_asset()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1
                    FROM file_asset AS asset
                    JOIN file_asset_version AS version
                      ON version.id = NEW.file_asset_version_id
                     AND version.file_asset_id = asset.id
                     AND version.storage_key = NEW.storage_key
                    JOIN supplier_application_attachment AS attachment
                      ON attachment.file_asset_id = asset.id
                     AND attachment.file_asset_version_id = version.id
                    JOIN supplier_application AS application
                      ON application.id = attachment.application_id
                    WHERE asset.id = NEW.file_asset_id
                      AND asset.ownership_scope = 'enterprise_owned'
                      AND asset.archived_at IS NULL
                      AND application.enterprise_id = NEW.enterprise_id
                      AND attachment.detected_mime_type IN ('image/jpeg', 'image/png')
                      AND attachment.attachment_status = 'available'
                      AND attachment.scan_status = 'clean'
                      AND attachment.deleted_at IS NULL
                ) THEN
                    RAISE EXCEPTION
                        'product image must reference a clean available attachment of the product enterprise';
                END IF;
                RETURN NEW;
            END;
            $$
            """
        )
    )
    op.execute(
        sa.text(
            """
            CREATE TRIGGER trg_validate_product_image_asset
            BEFORE INSERT OR UPDATE ON product_image
            FOR EACH ROW EXECUTE FUNCTION nomi_validate_product_image_asset()
            """
        )
    )


def downgrade() -> None:
    raise RuntimeError(
        "Product image asset identity is forward-only. Restore a verified backup "
        "or create a reviewed forward repair migration."
    )
