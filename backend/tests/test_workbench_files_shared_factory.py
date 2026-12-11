import hashlib
import io
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.core.identity import VerifiedIdentity
from app.main import create_app
from app.storage.local import LocalPrivateStorage


def test_shared_factory_can_read_but_not_mutate_owner_file(monkeypatch) -> None:
    suffix = uuid4()
    owner_token = "file-center-owner-token"
    partner_token = "file-center-partner-token"
    subjects = {
        owner_token: f"file-center-owner-{suffix}",
        partner_token: f"file-center-partner-{suffix}",
    }

    def fake_verify(token, _settings):
        subject = subjects[token]
        return VerifiedIdentity(
            issuer="https://identity.example.test/",
            subject=subject,
            email=f"{subject}@example.test",
            email_verified=True,
            display_name=subject,
        )

    monkeypatch.setattr("app.core.auth.verify_identity_token", fake_verify)
    settings = get_settings()
    engine = create_engine(settings.database_url.replace("+asyncpg", "+psycopg"))
    storage = LocalPrivateStorage(settings.private_storage_root)

    owner_headers = {"Authorization": f"Bearer {owner_token}"}
    partner_headers = {"Authorization": f"Bearer {partner_token}"}
    owner_enterprise_id = None
    partner_enterprise_id = None
    factory_id = None
    factory_b_id = uuid4()
    application_id = None
    asset_id = uuid4()
    version_id = uuid4()
    attachment_id = uuid4()
    relation_id = uuid4()
    conversation_id = uuid4()
    storage_key = f"file-center-tests/{uuid4().hex}.png"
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
            owner = client.get("/api/v1/auth/me", headers=owner_headers)
            partner = client.get("/api/v1/auth/me", headers=partner_headers)
            assert owner.status_code == partner.status_code == 200

            with engine.begin() as connection:
                owner_enterprise_id = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('File Center Owner Enterprise', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                partner_enterprise_id = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('File Center Shared Factory Partner', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                owner_membership_id = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_membership
                            (user_account_id, enterprise_id, membership_role,
                             membership_status, joined_at)
                        VALUES
                            (CAST(:owner_account AS uuid), :owner_enterprise, 'owner', 'active', now())
                        RETURNING id
                        """
                    ),
                    {
                        "owner_account": owner.json()["id"],
                        "owner_enterprise": owner_enterprise_id,
                    },
                ).scalar_one()
                partner_membership_id = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_membership
                            (user_account_id, enterprise_id, membership_role,
                             membership_status, joined_at)
                        VALUES
                            (CAST(:partner_account AS uuid), :partner_enterprise, 'owner', 'active', now())
                        RETURNING id
                        """
                    ),
                    {
                        "partner_account": partner.json()["id"],
                        "partner_enterprise": partner_enterprise_id,
                    },
                ).scalar_one()
                factory_id = connection.execute(
                    text(
                        """
                        INSERT INTO factory_profile (profile_name)
                        VALUES ('Shared Factory For File Center')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_factory_relation
                            (enterprise_id, factory_profile_id, relation_type)
                        VALUES
                            (:owner_enterprise, :factory_id, 'owner'),
                            (:partner_enterprise, :factory_id, 'partner')
                        """
                    ),
                    {
                        "owner_enterprise": owner_enterprise_id,
                        "partner_enterprise": partner_enterprise_id,
                        "factory_id": factory_id,
                    },
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO factory_profile (id, profile_name)
                        VALUES (:factory_b_id, 'Uncooperative Second Factory')
                        """
                    ),
                    {"factory_b_id": factory_b_id},
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_factory_relation
                            (enterprise_id, factory_profile_id, relation_type)
                        VALUES (:partner_enterprise, :factory_b_id, 'partner')
                        """
                    ),
                    {
                        "partner_enterprise": partner_enterprise_id,
                        "factory_b_id": factory_b_id,
                    },
                )
                application_id = connection.execute(
                    text(
                        """
                        INSERT INTO supplier_application
                            (applicant_account_id, application_kind, enterprise_id, status)
                        VALUES
                            (CAST(:owner_account AS uuid), 'new_supplier', :owner_enterprise, 'draft')
                        RETURNING id
                        """
                    ),
                    {
                        "owner_account": owner.json()["id"],
                        "owner_enterprise": owner_enterprise_id,
                    },
                ).scalar_one()
                connection.execute(
                    text(
                        """
                        INSERT INTO file_asset
                            (id, storage_key, original_name, mime_type, byte_size, sha256,
                             uploaded_by_account_id, ownership_scope, visibility)
                        VALUES
                            (:asset_id, :storage_key, 'shared-factory.png', 'image/png',
                             :size_bytes, :sha256, CAST(:owner_account AS uuid),
                             'enterprise_owned', 'shared')
                        """
                    ),
                    {
                        "asset_id": asset_id,
                        "storage_key": storage_key,
                        "size_bytes": len(png_bytes),
                        "sha256": digest,
                        "owner_account": owner.json()["id"],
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
                             'shared-factory.png', 'image/png', :size_bytes,
                             CAST(:owner_account AS uuid), :asset_id, :version_id,
                             'evidence', 'available', 'image/png', 'image/png', :sha256,
                             'clean', now())
                        """
                    ),
                    {
                        "attachment_id": attachment_id,
                        "application_id": application_id,
                        "storage_key": storage_key,
                        "size_bytes": len(png_bytes),
                        "owner_account": owner.json()["id"],
                        "asset_id": asset_id,
                        "version_id": version_id,
                        "sha256": digest,
                    },
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO file_asset_relation
                            (id, file_asset_id, relation_type, factory_profile_id)
                        VALUES (:relation_id, :asset_id, 'factory_document', :factory_id)
                        """
                    ),
                    {
                        "relation_id": relation_id,
                        "asset_id": asset_id,
                        "factory_id": factory_id,
                    },
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO file_asset_relation
                            (file_asset_id, relation_type, factory_profile_id)
                        VALUES (:asset_id, 'factory_document', :factory_b_id)
                        """
                    ),
                    {"asset_id": asset_id, "factory_b_id": factory_b_id},
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO platform_conversation
                            (id, conversation_type, subject, initiator_account_id,
                             initiator_enterprise_id, initiator_membership_id,
                             recipient_enterprise_id, status)
                        VALUES
                            (:conversation_id, 'cooperation_request',
                             'Shared factory file cooperation',
                             CAST(:owner_account AS uuid), :owner_enterprise,
                             :owner_membership_id, :partner_enterprise, 'accepted')
                        """
                    ),
                    {
                        "conversation_id": conversation_id,
                        "owner_account": owner.json()["id"],
                        "owner_enterprise": owner_enterprise_id,
                        "owner_membership_id": owner_membership_id,
                        "partner_enterprise": partner_enterprise_id,
                    },
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_cooperation_relationship
                            (initiator_enterprise_id, recipient_enterprise_id,
                             source_conversation_id, relationship_type,
                             relationship_status, accepted_by_account_id,
                             accepted_by_membership_id, accepted_at)
                        VALUES
                            (:owner_enterprise, :partner_enterprise, :conversation_id,
                             'cooperation_request', 'active',
                             CAST(:partner_account AS uuid), :partner_membership_id, now())
                        """
                    ),
                    {
                        "owner_enterprise": owner_enterprise_id,
                        "partner_enterprise": partner_enterprise_id,
                        "conversation_id": conversation_id,
                        "partner_account": partner.json()["id"],
                        "partner_membership_id": partner_membership_id,
                    },
                )

            # A shared-factory partner may read the owner's file metadata,
            # versions and clean content through the active factory relation.
            partner_list = client.get(
                "/api/v1/workbench/files",
                params={"enterprise_id": str(partner_enterprise_id)},
                headers=partner_headers,
            )
            assert partner_list.status_code == 200, partner_list.text
            assert any(
                item["file_asset_id"] == str(asset_id)
                for item in partner_list.json()["items"]
            )

            partner_detail = client.get(
                f"/api/v1/workbench/files/{asset_id}",
                params={"enterprise_id": str(partner_enterprise_id)},
                headers=partner_headers,
            )
            assert partner_detail.status_code == 200, partner_detail.text
            assert [item["file_asset_version_id"] for item in partner_detail.json()["versions"]] == [
                str(version_id)
            ]
            assert any(
                item["relation_id"] == str(relation_id)
                for item in partner_detail.json()["relations"]
            )
            # The second factory has no owner-side relation, so it must not be
            # projected even though the partner has an active relation to it.
            assert all(
                item["factory_profile_id"] != str(factory_b_id)
                for item in partner_detail.json()["relations"]
            )

            owner_detail = client.get(
                f"/api/v1/workbench/files/{asset_id}",
                params={"enterprise_id": str(owner_enterprise_id)},
                headers=owner_headers,
            )
            assert owner_detail.status_code == 200, owner_detail.text
            assert {
                item["factory_profile_id"] for item in owner_detail.json()["relations"]
            } == {str(factory_id), str(factory_b_id)}

            partner_content = client.get(
                f"/api/v1/workbench/files/{asset_id}/content",
                params={"enterprise_id": str(partner_enterprise_id)},
                headers=partner_headers,
            )
            assert partner_content.status_code == 200, partner_content.text
            assert partner_content.content == png_bytes

            # Read access must not become write access: the partner is not the
            # asset owner and cannot change its visibility, bind new relations or
            # delete the owner's relation.
            partner_visibility = client.patch(
                f"/api/v1/workbench/files/{asset_id}/visibility",
                headers=partner_headers,
                json={"enterprise_id": str(partner_enterprise_id), "visibility": "restricted"},
            )
            assert partner_visibility.status_code == 404

            partner_relation = client.post(
                f"/api/v1/workbench/files/{asset_id}/relations",
                headers=partner_headers,
                json={
                    "enterprise_id": str(partner_enterprise_id),
                    "relation_type": "factory_document",
                    "factory_profile_id": str(factory_id),
                },
            )
            assert partner_relation.status_code == 404

            partner_delete = client.delete(
                f"/api/v1/workbench/files/{asset_id}/relations/{relation_id}",
                params={"enterprise_id": str(partner_enterprise_id)},
                headers=partner_headers,
            )
            assert partner_delete.status_code == 404

            # A private file is not shared even when the factory relation exists.
            owner_private = client.patch(
                f"/api/v1/workbench/files/{asset_id}/visibility",
                headers=owner_headers,
                json={"enterprise_id": str(owner_enterprise_id), "visibility": "private"},
            )
            assert owner_private.status_code == 200, owner_private.text
            partner_private_detail = client.get(
                f"/api/v1/workbench/files/{asset_id}",
                params={"enterprise_id": str(partner_enterprise_id)},
                headers=partner_headers,
            )
            assert partner_private_detail.status_code == 404
            partner_private_content = client.get(
                f"/api/v1/workbench/files/{asset_id}/content",
                params={"enterprise_id": str(partner_enterprise_id)},
                headers=partner_headers,
            )
            assert partner_private_content.status_code == 404
            partner_private_list = client.get(
                "/api/v1/workbench/files",
                params={"enterprise_id": str(partner_enterprise_id)},
                headers=partner_headers,
            )
            assert all(
                item["file_asset_id"] != str(asset_id)
                for item in partner_private_list.json()["items"]
            )
            owner_shared_again = client.patch(
                f"/api/v1/workbench/files/{asset_id}/visibility",
                headers=owner_headers,
                json={"enterprise_id": str(owner_enterprise_id), "visibility": "shared"},
            )
            assert owner_shared_again.status_code == 200, owner_shared_again.text

            # Ending the cooperation relationship also revokes shared reads.
            with engine.begin() as connection:
                connection.execute(
                    text(
                        """
                        UPDATE enterprise_cooperation_relationship
                        SET relationship_status = 'ended',
                            ended_at = now(),
                            ended_by_account_id = CAST(:owner_account AS uuid)
                        WHERE source_conversation_id = :conversation_id
                        """
                    ),
                    {
                        "owner_account": owner.json()["id"],
                        "conversation_id": conversation_id,
                    },
                )
            partner_no_cooperation = client.get(
                f"/api/v1/workbench/files/{asset_id}",
                params={"enterprise_id": str(partner_enterprise_id)},
                headers=partner_headers,
            )
            assert partner_no_cooperation.status_code == 404
            partner_no_cooperation_list = client.get(
                "/api/v1/workbench/files",
                params={"enterprise_id": str(partner_enterprise_id)},
                headers=partner_headers,
            )
            assert all(
                item["file_asset_id"] != str(asset_id)
                for item in partner_no_cooperation_list.json()["items"]
            )
            with engine.begin() as connection:
                connection.execute(
                    text(
                        """
                        UPDATE enterprise_cooperation_relationship
                        SET relationship_status = 'active',
                            ended_at = NULL,
                            ended_by_account_id = NULL
                        WHERE source_conversation_id = :conversation_id
                        """
                    ),
                    {"conversation_id": conversation_id},
                )

            owner_visibility = client.patch(
                f"/api/v1/workbench/files/{asset_id}/visibility",
                headers=owner_headers,
                json={"enterprise_id": str(owner_enterprise_id), "visibility": "restricted"},
            )
            assert owner_visibility.status_code == 200, owner_visibility.text
            assert owner_visibility.json()["visibility"] == "restricted"
            partner_restricted = client.get(
                f"/api/v1/workbench/files/{asset_id}",
                params={"enterprise_id": str(partner_enterprise_id)},
                headers=partner_headers,
            )
            assert partner_restricted.status_code == 404
            partner_restricted_content = client.get(
                f"/api/v1/workbench/files/{asset_id}/content",
                params={"enterprise_id": str(partner_enterprise_id)},
                headers=partner_headers,
            )
            assert partner_restricted_content.status_code == 404
            partner_restricted_list = client.get(
                "/api/v1/workbench/files",
                params={"enterprise_id": str(partner_enterprise_id)},
                headers=partner_headers,
            )
            assert partner_restricted_list.status_code == 200
            assert all(
                item["file_asset_id"] != str(asset_id)
                for item in partner_restricted_list.json()["items"]
            )
            owner_restricted_list = client.get(
                "/api/v1/workbench/files",
                params={"enterprise_id": str(owner_enterprise_id)},
                headers=owner_headers,
            )
            assert owner_restricted_list.status_code == 200
            assert any(
                item["file_asset_id"] == str(asset_id)
                for item in owner_restricted_list.json()["items"]
            )
            owner_restricted_detail = client.get(
                f"/api/v1/workbench/files/{asset_id}",
                params={"enterprise_id": str(owner_enterprise_id)},
                headers=owner_headers,
            )
            assert owner_restricted_detail.status_code == 200
            owner_restricted_content = client.get(
                f"/api/v1/workbench/files/{asset_id}/content",
                params={"enterprise_id": str(owner_enterprise_id)},
                headers=owner_headers,
            )
            assert owner_restricted_content.status_code == 200
            assert owner_restricted_content.content == png_bytes

            owner_delete = client.delete(
                f"/api/v1/workbench/files/{asset_id}/relations/{relation_id}",
                params={"enterprise_id": str(owner_enterprise_id)},
                headers=owner_headers,
            )
            assert owner_delete.status_code == 200, owner_delete.text
            partner_after_unlink = client.get(
                f"/api/v1/workbench/files/{asset_id}",
                params={"enterprise_id": str(partner_enterprise_id)},
                headers=partner_headers,
            )
            assert partner_after_unlink.status_code == 404
            partner_after_unlink_content = client.get(
                f"/api/v1/workbench/files/{asset_id}/content",
                params={"enterprise_id": str(partner_enterprise_id)},
                headers=partner_headers,
            )
            assert partner_after_unlink_content.status_code == 404
    finally:
        if owner_enterprise_id is not None:
            with engine.begin() as connection:
                connection.execute(
                    text("DELETE FROM file_asset_relation WHERE file_asset_id = :asset_id"),
                    {"asset_id": asset_id},
                )
                connection.execute(
                    text("DELETE FROM supplier_application_attachment WHERE application_id = :id"),
                    {"id": application_id},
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
                    text(
                        """
                        DELETE FROM enterprise_cooperation_relationship
                        WHERE source_conversation_id = :conversation_id
                        """
                    ),
                    {"conversation_id": conversation_id},
                )
                connection.execute(
                    text(
                        "DELETE FROM platform_conversation_participant "
                        "WHERE conversation_id = :conversation_id"
                    ),
                    {"conversation_id": conversation_id},
                )
                connection.execute(
                    text("DELETE FROM platform_conversation WHERE id = :conversation_id"),
                    {"conversation_id": conversation_id},
                )
                connection.execute(
                    text(
                        """
                        DELETE FROM enterprise_factory_relation
                        WHERE enterprise_id = ANY(CAST(:ids AS uuid[]))
                        """
                    ),
                    {"ids": [str(owner_enterprise_id), str(partner_enterprise_id)]},
                )
                connection.execute(
                    text("DELETE FROM factory_profile WHERE id = ANY(CAST(:ids AS uuid[]))"),
                    {"ids": [str(factory_id), str(factory_b_id)]},
                )
                connection.execute(
                    text(
                        """
                        DELETE FROM enterprise_membership
                        WHERE enterprise_id = ANY(CAST(:ids AS uuid[]))
                        """
                    ),
                    {"ids": [str(owner_enterprise_id), str(partner_enterprise_id)]},
                )
                connection.execute(
                    text("DELETE FROM enterprise WHERE id = ANY(CAST(:ids AS uuid[]))"),
                    {"ids": [str(owner_enterprise_id), str(partner_enterprise_id)]},
                )
        if stored:
            storage.delete(storage_key)
        engine.dispose()
