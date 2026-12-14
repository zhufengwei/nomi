import hashlib
import io
from uuid import uuid4

import db_guard
import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine, text

from app.api.workbench_files import FileRelationCreate, FileUploadIntentCreate, FileVisibilityUpdate
from app.api.workbench_product_media import (
    ProductImageBind,
    ProductImageUpdate,
    ProductImageUploadIntent,
)
from app.core.config import get_settings
from app.core.identity import VerifiedIdentity
from app.main import create_app
from app.storage.local import LocalPrivateStorage


def test_product_image_schemas_require_safe_binding() -> None:
    with pytest.raises(ValidationError):
        ProductImageBind(
            enterprise_id=uuid4(),
            file_asset_id=uuid4(),
            file_asset_version_id=uuid4(),
            variant_id=uuid4(),
        )

    with pytest.raises(ValidationError):
        ProductImageUpdate.model_validate({})

    with pytest.raises(ValidationError):
        ProductImageUpdate.model_validate({"sort_order": None})

    upload = ProductImageUploadIntent(
        enterprise_id=uuid4(),
        application_id=uuid4(),
        filename="product.png",
        mime_type="image/png",
        size_bytes=128,
    )
    assert upload.mime_type == "image/png"


def test_file_center_schemas_and_routes_are_registered() -> None:
    with pytest.raises(ValidationError):
        FileRelationCreate(
            enterprise_id=uuid4(),
            relation_type="factory_document",
            product_id=uuid4(),
        )
    upload = FileUploadIntentCreate(
        enterprise_id=uuid4(),
        application_id=uuid4(),
        filename="drawing.pdf",
        mime_type="application/pdf",
        size_bytes=64,
    )
    assert upload.step_code == "site_media"
    assert FileVisibilityUpdate(
        enterprise_id=uuid4(),
        visibility="restricted",
    ).visibility == "restricted"

    paths = set(create_app().openapi()["paths"])
    assert "/api/v1/workbench/files" in paths
    assert "/api/v1/workbench/files/upload-intents" in paths
    assert "/api/v1/workbench/files/{asset_id}/content" in paths


def test_product_image_media_routes_are_registered() -> None:
    paths = set(create_app().openapi()["paths"])
    assert "/api/v1/workbench/products/{product_id}/images/upload-intents" in paths
    assert "/api/v1/workbench/products/{product_id}/images" in paths
    assert "/api/v1/workbench/products/{product_id}/images/{image_id}/content" in paths


def test_clean_application_asset_can_be_bound_and_served_as_product_image(monkeypatch) -> None:
    suffix = uuid4()
    token = "product-image-owner-token"
    viewer_token = "product-image-viewer-token"
    subjects = {
        token: f"product-image-owner-{suffix}",
        viewer_token: f"product-image-viewer-{suffix}",
    }

    def fake_verify(_token, _settings):
        subject = subjects[_token]
        return VerifiedIdentity(
            issuer="https://identity.example.test/",
            subject=subject,
            email=f"{subject}@example.test",
            email_verified=True,
            display_name=subject,
        )

    monkeypatch.setattr("app.core.auth.verify_identity_token", fake_verify)
    settings = get_settings()
    db_guard.require_isolated_storage_root(settings.private_storage_root)
    engine = create_engine(settings.database_url.replace("+asyncpg", "+psycopg"))
    storage = LocalPrivateStorage(settings.private_storage_root)
    enterprise_id = None
    outsider_enterprise_id = None
    product_id = None
    application_id = None
    asset_id = uuid4()
    version_id = uuid4()
    attachment_id = uuid4()
    storage_key = f"product-media-tests/{uuid4().hex}.png"
    png_bytes = (
        b"\x89PNG\r\n\x1a\n"
        b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01"
        b"\x08\x06\x00\x00\x00\x1f\x15\xc4\x89"
    )
    digest = hashlib.sha256(png_bytes).hexdigest()
    stored = False

    try:
        storage.put(storage_key, io.BytesIO(png_bytes), max_bytes=1024)
        stored = True
        with TestClient(create_app()) as client:
            account = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {token}"},
            )
            viewer = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": f"Bearer {viewer_token}"},
            )
            assert account.status_code == viewer.status_code == 200
            headers = {"Authorization": f"Bearer {token}"}
            viewer_headers = {"Authorization": f"Bearer {viewer_token}"}

            with engine.begin() as connection:
                enterprise_id = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Product Image Test Enterprise', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_membership
                            (user_account_id, enterprise_id, membership_role,
                             membership_status, joined_at)
                        VALUES
                            (CAST(:account_id AS uuid), :enterprise_id, 'owner', 'active', now()),
                            (CAST(:viewer_id AS uuid), :enterprise_id, 'viewer', 'active', now())
                        """
                    ),
                    {
                        "account_id": account.json()["id"],
                        "viewer_id": viewer.json()["id"],
                        "enterprise_id": enterprise_id,
                    },
                )
                product_id = connection.execute(
                    text(
                        """
                        INSERT INTO product (enterprise_id, product_name)
                        VALUES (:enterprise_id, 'Product Image Target')
                        RETURNING id
                        """
                    ),
                    {"enterprise_id": enterprise_id},
                ).scalar_one()
                outsider_enterprise_id = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Product Image Outsider Enterprise', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_membership
                            (user_account_id, enterprise_id, membership_role,
                             membership_status, joined_at)
                        VALUES
                            (CAST(:account_id AS uuid), :enterprise_id, 'owner', 'active', now())
                        """
                    ),
                    {
                        "account_id": account.json()["id"],
                        "enterprise_id": outsider_enterprise_id,
                    },
                )
                application_id = connection.execute(
                    text(
                        """
                        INSERT INTO supplier_application
                            (applicant_account_id, application_kind, enterprise_id, status)
                        VALUES
                            (CAST(:account_id AS uuid), 'new_supplier', :enterprise_id, 'draft')
                        RETURNING id
                        """
                    ),
                    {"account_id": account.json()["id"], "enterprise_id": enterprise_id},
                ).scalar_one()
                connection.execute(
                    text(
                        """
                        INSERT INTO file_asset
                            (id, storage_key, original_name, mime_type, byte_size, sha256,
                             uploaded_by_account_id, ownership_scope, visibility)
                        VALUES
                            (:asset_id, :storage_key, 'product.png', 'image/png', :size_bytes,
                             :sha256, CAST(:account_id AS uuid), 'enterprise_owned', 'private')
                        """
                    ),
                    {
                        "asset_id": asset_id,
                        "storage_key": storage_key,
                        "size_bytes": len(png_bytes),
                        "sha256": digest,
                        "account_id": account.json()["id"],
                    },
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO file_asset_version
                            (id, file_asset_id, version_no, storage_key, sha256, byte_size)
                        VALUES (:version_id, :asset_id, 1, :storage_key, :sha256, :size_bytes)
                        """
                    ),
                    {
                        "version_id": version_id,
                        "asset_id": asset_id,
                        "storage_key": storage_key,
                        "sha256": digest,
                        "size_bytes": len(png_bytes),
                    },
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO supplier_application_attachment
                            (id, application_id, step_code, storage_key, file_name, mime_type,
                             file_size_bytes, uploaded_by_account_id, file_asset_id,
                             file_asset_version_id, attachment_category, attachment_status,
                             declared_mime_type, detected_mime_type, sha256, scan_status, verified_at)
                        VALUES
                            (:attachment_id, :application_id, 'products', :storage_key,
                             'product.png', 'image/png', :size_bytes, CAST(:account_id AS uuid),
                             :asset_id, :version_id, 'evidence', 'available', 'image/png',
                             'image/png', :sha256, 'clean', now())
                        """
                    ),
                    {
                        "attachment_id": attachment_id,
                        "application_id": application_id,
                        "storage_key": storage_key,
                        "size_bytes": len(png_bytes),
                        "account_id": account.json()["id"],
                        "asset_id": asset_id,
                        "version_id": version_id,
                        "sha256": digest,
                    },
                )

            upload_intent = client.post(
                f"/api/v1/workbench/products/{product_id}/images/upload-intents",
                headers=headers,
                json={
                    "enterprise_id": str(enterprise_id),
                    "application_id": str(application_id),
                    "filename": "another-product.png",
                    "mime_type": "image/png",
                    "size_bytes": 128,
                },
            )
            assert upload_intent.status_code == 201, upload_intent.text
            assert "upload_path" in upload_intent.json()

            file_upload_intent = client.post(
                "/api/v1/workbench/files/upload-intents",
                headers=headers,
                json={
                    "enterprise_id": str(enterprise_id),
                    "application_id": str(application_id),
                    "filename": "drawing.pdf",
                    "mime_type": "application/pdf",
                    "size_bytes": 64,
                },
            )
            assert file_upload_intent.status_code == 201, file_upload_intent.text

            bound = client.post(
                f"/api/v1/workbench/products/{product_id}/images",
                headers=headers,
                json={
                    "enterprise_id": str(enterprise_id),
                    "file_asset_id": str(asset_id),
                    "file_asset_version_id": str(version_id),
                    "caption": "Front view",
                    "sort_order": 0,
                    "is_primary": True,
                },
            )
            assert bound.status_code == 201, bound.text
            image_id = bound.json()["image_id"]

            duplicate_bind = client.post(
                f"/api/v1/workbench/products/{product_id}/images",
                headers=headers,
                json={
                    "enterprise_id": str(enterprise_id),
                    "file_asset_id": str(asset_id),
                    "file_asset_version_id": str(version_id),
                },
            )
            assert duplicate_bind.status_code == 409, duplicate_bind.text
            assert bound.json()["is_primary"] is True

            def _set_scan_state(attachment_status: str, scan_status: str) -> None:
                with engine.begin() as connection:
                    connection.execute(
                        text(
                            "UPDATE supplier_application_attachment "
                            "SET attachment_status = :attachment_status, "
                            "scan_status = :scan_status "
                            "WHERE id = :attachment_id"
                        ),
                        {
                            "attachment_id": attachment_id,
                            "attachment_status": attachment_status,
                            "scan_status": scan_status,
                        },
                    )

            bind_body = {
                "enterprise_id": str(enterprise_id),
                "file_asset_id": str(asset_id),
                "file_asset_version_id": str(version_id),
            }

            viewer_bind = client.post(
                f"/api/v1/workbench/products/{product_id}/images",
                headers=viewer_headers,
                json=bind_body,
            )
            assert viewer_bind.status_code == 403, viewer_bind.text

            outsider_list = client.get(
                f"/api/v1/workbench/products/{product_id}/images",
                params={"enterprise_id": str(outsider_enterprise_id)},
                headers=headers,
            )
            assert outsider_list.status_code == 404, outsider_list.text
            outsider_content = client.get(
                f"/api/v1/workbench/products/{product_id}/images/{image_id}/content",
                params={"enterprise_id": str(outsider_enterprise_id)},
                headers=headers,
            )
            assert outsider_content.status_code == 404, outsider_content.text
            outsider_bind = client.post(
                f"/api/v1/workbench/products/{product_id}/images",
                headers=headers,
                json={**bind_body, "enterprise_id": str(outsider_enterprise_id)},
            )
            assert outsider_bind.status_code == 404, outsider_bind.text

            _set_scan_state("quarantined", "infected")
            quarantined_bind = client.post(
                f"/api/v1/workbench/products/{product_id}/images",
                headers=headers,
                json=bind_body,
            )
            assert quarantined_bind.status_code == 409, quarantined_bind.text
            assert "quarantined" in quarantined_bind.json()["detail"]

            _set_scan_state("pending_validation", "pending")
            pending_bind = client.post(
                f"/api/v1/workbench/products/{product_id}/images",
                headers=headers,
                json=bind_body,
            )
            assert pending_bind.status_code == 409, pending_bind.text
            assert "awaiting the security scan" in pending_bind.json()["detail"]

            _set_scan_state("rejected", "clean")
            rejected_bind = client.post(
                f"/api/v1/workbench/products/{product_id}/images",
                headers=headers,
                json=bind_body,
            )
            assert rejected_bind.status_code == 409, rejected_bind.text
            assert "rejected by security validation" in rejected_bind.json()["detail"]

            _set_scan_state("pending_validation", "error")
            unknown_bind = client.post(
                f"/api/v1/workbench/products/{product_id}/images",
                headers=headers,
                json=bind_body,
            )
            assert unknown_bind.status_code == 409, unknown_bind.text
            assert "could not be confirmed" in unknown_bind.json()["detail"]

            _set_scan_state("available", "clean")

            images = client.get(
                f"/api/v1/workbench/products/{product_id}/images",
                params={"enterprise_id": str(enterprise_id)},
                headers=headers,
            )
            assert images.status_code == 200
            assert len(images.json()["items"]) == 1
            assert images.json()["items"][0]["file_asset_id"] == str(asset_id)

            file_list = client.get(
                "/api/v1/workbench/files",
                params={"enterprise_id": str(enterprise_id)},
                headers=headers,
            )
            assert file_list.status_code == 200, file_list.text
            assert any(item["file_asset_id"] == str(asset_id) for item in file_list.json()["items"])

            file_detail = client.get(
                f"/api/v1/workbench/files/{asset_id}",
                params={"enterprise_id": str(enterprise_id)},
                headers=headers,
            )
            assert file_detail.status_code == 200, file_detail.text
            assert len(file_detail.json()["versions"]) == 1

            file_relation = client.post(
                f"/api/v1/workbench/files/{asset_id}/relations",
                headers=headers,
                json={
                    "enterprise_id": str(enterprise_id),
                    "relation_type": "enterprise_document",
                },
            )
            assert file_relation.status_code == 201, file_relation.text
            relation_id = file_relation.json()["relation_id"]

            restricted = client.patch(
                f"/api/v1/workbench/files/{asset_id}/visibility",
                headers=headers,
                json={"enterprise_id": str(enterprise_id), "visibility": "restricted"},
            )
            assert restricted.status_code == 200, restricted.text
            assert restricted.json()["visibility"] == "restricted"

            viewer_cannot_read_restricted = client.get(
                f"/api/v1/workbench/files/{asset_id}",
                params={"enterprise_id": str(enterprise_id)},
                headers=viewer_headers,
            )
            assert viewer_cannot_read_restricted.status_code == 403

            viewer_file_list = client.get(
                "/api/v1/workbench/files",
                params={"enterprise_id": str(enterprise_id)},
                headers=viewer_headers,
            )
            assert viewer_file_list.status_code == 200
            assert all(item["file_asset_id"] != str(asset_id) for item in viewer_file_list.json()["items"])

            viewer_images = client.get(
                f"/api/v1/workbench/products/{product_id}/images",
                params={"enterprise_id": str(enterprise_id)},
                headers=viewer_headers,
            )
            assert viewer_images.status_code == 200
            assert viewer_images.json()["items"] == []

            viewer_image_content = client.get(
                f"/api/v1/workbench/products/{product_id}/images/{image_id}/content",
                params={"enterprise_id": str(enterprise_id)},
                headers=viewer_headers,
            )
            assert viewer_image_content.status_code == 403

            file_content = client.get(
                f"/api/v1/workbench/files/{asset_id}/content",
                params={"enterprise_id": str(enterprise_id)},
                headers=headers,
            )
            assert file_content.status_code == 200, file_content.text
            assert file_content.content == png_bytes

            content = client.get(
                f"/api/v1/workbench/products/{product_id}/images/{image_id}/content",
                params={"enterprise_id": str(enterprise_id)},
                headers=headers,
            )
            assert content.status_code == 200
            assert content.content == png_bytes
            assert content.headers["cache-control"] == "private, no-store"

            updated = client.patch(
                f"/api/v1/workbench/products/{product_id}/images/{image_id}",
                params={"enterprise_id": str(enterprise_id)},
                headers=headers,
                json={"caption": "Main product view", "sort_order": 1},
            )
            assert updated.status_code == 200, updated.text
            assert updated.json()["caption"] == "Main product view"

            deleted = client.delete(
                f"/api/v1/workbench/products/{product_id}/images/{image_id}",
                params={"enterprise_id": str(enterprise_id)},
                headers=headers,
            )
            assert deleted.status_code == 200, deleted.text
            assert deleted.json()["unbound"] is True

            relation_deleted = client.delete(
                f"/api/v1/workbench/files/{asset_id}/relations/{relation_id}",
                params={"enterprise_id": str(enterprise_id)},
                headers=headers,
            )
            assert relation_deleted.status_code == 200, relation_deleted.text
    finally:
        if enterprise_id is not None:
            with engine.begin() as connection:
                connection.execute(
                    text("DELETE FROM supplier_attachment_upload_intent WHERE application_id = :id"),
                    {"id": application_id},
                )
                connection.execute(
                    text("DELETE FROM product_image WHERE product_id = :product_id"),
                    {"product_id": product_id},
                )
                connection.execute(
                    text("DELETE FROM supplier_application_attachment WHERE application_id = :id"),
                    {"id": application_id},
                )
                connection.execute(
                    text("DELETE FROM file_asset_relation WHERE file_asset_id = :asset_id"),
                    {"asset_id": asset_id},
                )
                connection.execute(
                    text("DELETE FROM file_asset_version WHERE file_asset_id = :asset_id"),
                    {"asset_id": asset_id},
                )
                connection.execute(
                    text("DELETE FROM file_asset WHERE id = :asset_id"),
                    {"asset_id": asset_id},
                )
                connection.execute(
                    text("DELETE FROM supplier_application WHERE id = :id"),
                    {"id": application_id},
                )
                connection.execute(
                    text("DELETE FROM product WHERE id = :id"),
                    {"id": product_id},
                )
                connection.execute(
                    text("DELETE FROM enterprise_membership WHERE enterprise_id = :id"),
                    {"id": enterprise_id},
                )
                connection.execute(
                    text("DELETE FROM enterprise WHERE id = :id"),
                    {"id": enterprise_id},
                )
                if outsider_enterprise_id is not None:
                    connection.execute(
                        text("DELETE FROM enterprise_membership WHERE enterprise_id = :id"),
                        {"id": outsider_enterprise_id},
                    )
                    connection.execute(
                        text("DELETE FROM enterprise WHERE id = :id"),
                        {"id": outsider_enterprise_id},
                    )
        if stored:
            storage.delete(storage_key)
        engine.dispose()
