from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.exc import IntegrityError, ProgrammingError

from app.core.config import get_settings


def _engine():
    return create_engine(get_settings().database_url.replace("+asyncpg", "+psycopg"))


def _scalar(connection, sql: str, params: dict):
    return connection.execute(text(sql), params).scalar_one()


def _account(connection, suffix: str, label: str):
    return _scalar(
        connection,
        """
        INSERT INTO user_account (identity_provider, subject_id)
        VALUES ('test', :subject) RETURNING id
        """,
        {"subject": f"product-image-{label}-{suffix}"},
    )


def _enterprise(connection, suffix: str, label: str):
    return _scalar(
        connection,
        """
        INSERT INTO enterprise (legal_name, country_code)
        VALUES (:name, 'CN') RETURNING id
        """,
        {"name": f"Product Image Enterprise {label} {suffix}"},
    )


def _product(connection, enterprise_id, suffix: str, label: str):
    return _scalar(
        connection,
        """
        INSERT INTO product (enterprise_id, product_name)
        VALUES (:enterprise_id, :name) RETURNING id
        """,
        {"enterprise_id": enterprise_id, "name": f"Product Image Product {label} {suffix}"},
    )


def _application(connection, applicant, enterprise_id, suffix: str, label: str):
    return _scalar(
        connection,
        """
        INSERT INTO supplier_application (applicant_account_id, application_kind, enterprise_id)
        VALUES (:account_id, 'new_supplier', :enterprise_id)
        RETURNING id
        """,
        {"account_id": applicant, "enterprise_id": enterprise_id},
    )


def _asset_with_version(connection, uploader, suffix: str, label: str, *, scope: str):
    storage_key = f"product-image-asset-{label}-{suffix}"
    asset_id = _scalar(
        connection,
        """
        INSERT INTO file_asset
            (storage_key, original_name, mime_type, byte_size, uploaded_by_account_id,
             ownership_scope)
        VALUES (:storage_key, :name, 'image/png', 128, :uploader, :scope)
        RETURNING id
        """,
        {
            "storage_key": storage_key,
            "name": f"{label}.png",
            "uploader": uploader,
            "scope": scope,
        },
    )
    version_id = _scalar(
        connection,
        """
        INSERT INTO file_asset_version
            (file_asset_id, version_no, storage_key, byte_size)
        VALUES (:file_asset_id, 1, :storage_key, 128)
        RETURNING id
        """,
        {"file_asset_id": asset_id, "storage_key": f"{storage_key}-v1"},
    )
    return asset_id, version_id, f"{storage_key}-v1"


def _attachment(
    connection,
    application_id,
    uploader,
    asset_id,
    version_id,
    *,
    scan_status: str,
    mime_type: str = "image/png",
):
    return _scalar(
        connection,
        """
        INSERT INTO supplier_application_attachment
            (application_id, step_code, storage_key, uploaded_by_account_id,
             file_asset_id, file_asset_version_id, detected_mime_type,
             attachment_status, scan_status)
        VALUES (:application_id, 'products', :storage_key, :uploader,
                :file_asset_id, :file_asset_version_id, :mime_type,
                'available', :scan_status)
        RETURNING id
        """,
        {
            "application_id": application_id,
            "storage_key": f"attachment-{uuid4().hex}",
            "uploader": uploader,
            "file_asset_id": asset_id,
            "file_asset_version_id": version_id,
            "mime_type": mime_type,
            "scan_status": scan_status,
        },
    )


def _insert_image(
    connection,
    *,
    product_id,
    enterprise_id,
    asset_id,
    version_id,
    storage_key,
    mime_type="image/png",
):
    return connection.execute(
        text(
            """
            INSERT INTO product_image
                (product_id, enterprise_id, file_asset_id, file_asset_version_id,
                 storage_key, original_filename, mime_type, size_bytes)
            VALUES (:product_id, :enterprise_id, :file_asset_id, :file_asset_version_id,
                    :storage_key, 'photo.png', :mime_type, 128)
            RETURNING id
            """
        ),
        {
            "product_id": product_id,
            "enterprise_id": enterprise_id,
            "file_asset_id": asset_id,
            "file_asset_version_id": version_id,
            "storage_key": storage_key,
            "mime_type": mime_type,
        },
    ).scalar_one()


def test_product_image_requires_clean_enterprise_attachment() -> None:
    engine = _engine()
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            suffix = uuid4().hex
            uploader = _account(connection, suffix, "uploader")
            enterprise_a = _enterprise(connection, suffix, "A")
            enterprise_b = _enterprise(connection, suffix, "B")
            product_a = _product(connection, enterprise_a, suffix, "A")
            product_b = _product(connection, enterprise_b, suffix, "B")
            application_a = _application(connection, uploader, enterprise_a, suffix, "A")
            application_b = _application(connection, uploader, enterprise_b, suffix, "B")

            asset_a, version_a, storage_a = _asset_with_version(
                connection, uploader, suffix, "a", scope="enterprise_owned"
            )
            _attachment(
                connection,
                application_a,
                uploader,
                asset_a,
                version_a,
                scan_status="clean",
            )

            asset_b, version_b, storage_b = _asset_with_version(
                connection, uploader, suffix, "b", scope="enterprise_owned"
            )
            _attachment(
                connection,
                application_b,
                uploader,
                asset_b,
                version_b,
                scan_status="clean",
            )

            asset_pending, version_pending, storage_pending = _asset_with_version(
                connection, uploader, suffix, "pending", scope="enterprise_owned"
            )
            _attachment(
                connection,
                application_a,
                uploader,
                asset_pending,
                version_pending,
                scan_status="pending",
            )

            asset_private, version_private, storage_private = _asset_with_version(
                connection, uploader, suffix, "private", scope="applicant_owned"
            )
            _attachment(
                connection,
                application_a,
                uploader,
                asset_private,
                version_private,
                scan_status="clean",
            )

            # A clean enterprise attachment of the product enterprise may bind.
            _insert_image(
                connection,
                product_id=product_a,
                enterprise_id=enterprise_a,
                asset_id=asset_a,
                version_id=version_a,
                storage_key=storage_a,
            )

            # A row whose ids are valid but whose storage_key does not match the
            # referenced version must be rejected: storage_key is identity, not
            # free display text.
            with pytest.raises(ProgrammingError), connection.begin_nested():
                _insert_image(
                    connection,
                    product_id=product_a,
                    enterprise_id=enterprise_a,
                    asset_id=asset_a,
                    version_id=version_a,
                    storage_key=f"tampered-storage-{suffix}",
                )

            # The same file asset cannot be bound twice, even through a different
            # clean version and storage key. This is a database invariant, not
            # only the API duplicate SELECT.
            storage_a2 = f"{storage_a}-v2"
            version_a2 = _scalar(
                connection,
                """
                INSERT INTO file_asset_version
                    (file_asset_id, version_no, storage_key, byte_size)
                VALUES (:file_asset_id, 2, :storage_key, 128)
                RETURNING id
                """,
                {"file_asset_id": asset_a, "storage_key": storage_a2},
            )
            _attachment(
                connection,
                application_a,
                uploader,
                asset_a,
                version_a2,
                scan_status="clean",
            )
            with pytest.raises(IntegrityError), connection.begin_nested():
                _insert_image(
                    connection,
                    product_id=product_a,
                    enterprise_id=enterprise_a,
                    asset_id=asset_a,
                    version_id=version_a2,
                    storage_key=storage_a2,
                )

            # Cross-enterprise asset: product A cannot attach enterprise B's asset.
            with pytest.raises((IntegrityError, ProgrammingError)), connection.begin_nested():
                _insert_image(
                    connection,
                    product_id=product_a,
                    enterprise_id=enterprise_a,
                    asset_id=asset_b,
                    version_id=version_b,
                    storage_key=storage_b,
                )

            # Unscanned asset cannot be presented as a product image.
            with pytest.raises((IntegrityError, ProgrammingError)), connection.begin_nested():
                _insert_image(
                    connection,
                    product_id=product_a,
                    enterprise_id=enterprise_a,
                    asset_id=asset_pending,
                    version_id=version_pending,
                    storage_key=storage_pending,
                )

            # Applicant-owned assets are outside the enterprise asset lifecycle.
            with pytest.raises((IntegrityError, ProgrammingError)), connection.begin_nested():
                _insert_image(
                    connection,
                    product_id=product_a,
                    enterprise_id=enterprise_a,
                    asset_id=asset_private,
                    version_id=version_private,
                    storage_key=storage_private,
                )

            # Version of another asset cannot be paired with this asset id.
            with pytest.raises((IntegrityError, ProgrammingError)), connection.begin_nested():
                _insert_image(
                    connection,
                    product_id=product_b,
                    enterprise_id=enterprise_b,
                    asset_id=asset_b,
                    version_id=version_a,
                    storage_key=f"mismatched-version-{suffix}",
                )

            # Product must belong to the image enterprise.
            with pytest.raises((IntegrityError, ProgrammingError)), connection.begin_nested():
                _insert_image(
                    connection,
                    product_id=product_a,
                    enterprise_id=enterprise_b,
                    asset_id=asset_b,
                    version_id=version_b,
                    storage_key=f"cross-enterprise-product-{suffix}",
                )
        finally:
            transaction.rollback()
