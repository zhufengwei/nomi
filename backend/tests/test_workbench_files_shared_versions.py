import hashlib
import io
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.core.identity import VerifiedIdentity
from app.main import create_app
from app.storage.local import LocalPrivateStorage


def test_shared_reader_only_sees_and_downloads_the_current_version(monkeypatch) -> None:
    suffix = uuid4()
    owner_token = "shared-versions-owner-token"
    partner_token = "shared-versions-partner-token"
    subjects = {
        owner_token: f"shared-versions-owner-{suffix}",
        partner_token: f"shared-versions-partner-{suffix}",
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
    application_id = None
    asset_id = uuid4()
    relation_id = uuid4()
    conversation_id = uuid4()
    v1 = uuid4()
    v2 = uuid4()
    v3 = uuid4()
    storage_keys = {version: f"file-center-tests/{uuid4().hex}.png" for version in (v1, v2, v3)}
    contents = {
        "v1": b"\x89PNG\r\n\x1a\nv1-old-version",
        "v2": b"\x89PNG\r\n\x1a\nv2-current-version",
        "v3": b"\x89PNG\r\n\x1a\nv3-new-version",
    }
    stored: list[str] = []

    def insert_attachment(
        connection,
        version_id,
        payload: bytes,
        status: str,
        scan_status: str,
    ) -> None:
        connection.execute(
            text(
                """
                INSERT INTO supplier_application_attachment
                    (id, application_id, step_code, storage_key, file_name, mime_type,
                     file_size_bytes, uploaded_by_account_id, file_asset_id,
                     file_asset_version_id, attachment_category, attachment_status,
                     declared_mime_type, detected_mime_type, sha256, scan_status,
                     verified_at, deleted_at)
                VALUES
                    (:attachment_id, :application_id, 'products', :storage_key,
                     :file_name, 'image/png', :size_bytes,
                     CAST(:owner_account AS uuid), :asset_id, :version_id,
                     'evidence', :attachment_status, 'image/png', 'image/png', :sha256,
                     :scan_status, now(), :deleted_at)
                """
            ),
            {
                "attachment_id": uuid4(),
                "application_id": application_id,
                "storage_key": storage_keys[version_id],
                "file_name": f"shared-{version_id}.png",
                "size_bytes": len(payload),
                "owner_account": owner_account_id,
                "asset_id": asset_id,
                "version_id": version_id,
                "attachment_status": status,
                "sha256": digests[version_id],
                "scan_status": scan_status,
                "deleted_at": None,
            },
        )

    def insert_version(connection, version_id, version_no: int, payload: bytes) -> None:
        connection.execute(
            text(
                """
                INSERT INTO file_asset_version
                    (id, file_asset_id, version_no, storage_key, sha256, byte_size)
                VALUES (:version_id, :asset_id, :version_no, :storage_key, :sha256, :size_bytes)
                """
            ),
            {
                "version_id": version_id,
                "asset_id": asset_id,
                "version_no": version_no,
                "storage_key": storage_keys[version_id],
                "sha256": digests[version_id],
                "size_bytes": len(payload),
            },
        )

    owner_account_id = None
    digests = {
        version: hashlib.sha256(payload).hexdigest()
        for version, payload in ((v1, contents["v1"]), (v2, contents["v2"]), (v3, contents["v3"]))
    }

    try:
        for key, payload in (
            (storage_keys[v1], contents["v1"]),
            (storage_keys[v2], contents["v2"]),
            (storage_keys[v3], contents["v3"]),
        ):
            storage.put(key, io.BytesIO(payload), max_bytes=1024)
            stored.append(key)
        with TestClient(create_app()) as client:
            owner = client.get("/api/v1/auth/me", headers=owner_headers)
            partner = client.get("/api/v1/auth/me", headers=partner_headers)
            assert owner.status_code == partner.status_code == 200
            owner_account_id = owner.json()["id"]

            with engine.begin() as connection:
                owner_enterprise_id = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Shared Version Owner Enterprise', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                partner_enterprise_id = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Shared Version Partner Enterprise', 'CN')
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
                    {"owner_account": owner_account_id, "owner_enterprise": owner_enterprise_id},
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
                        VALUES ('Shared Version Factory')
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
                    {"owner_account": owner_account_id, "owner_enterprise": owner_enterprise_id},
                ).scalar_one()
                connection.execute(
                    text(
                        """
                        INSERT INTO file_asset
                            (id, storage_key, original_name, mime_type, byte_size, sha256,
                             uploaded_by_account_id, ownership_scope, visibility)
                        VALUES
                            (:asset_id, :storage_key, 'shared-versions.png', 'image/png',
                             :size_bytes, :sha256, CAST(:owner_account AS uuid),
                             'enterprise_owned', 'shared')
                        """
                    ),
                    {
                        "asset_id": asset_id,
                        "storage_key": storage_keys[v1],
                        "size_bytes": len(contents["v1"]),
                        "sha256": digests[v1],
                        "owner_account": owner_account_id,
                    },
                )
                for version_id, version_no, name in ((v1, 1, "v1"), (v2, 2, "v2")):
                    insert_version(connection, version_id, version_no, contents[name])
                    insert_attachment(connection, version_id, contents[name], "available", "clean")
                connection.execute(
                    text(
                        """
                        INSERT INTO file_asset_relation
                            (id, file_asset_id, relation_type, factory_profile_id)
                        VALUES (:relation_id, :asset_id, 'factory_document', :factory_id)
                        """
                    ),
                    {"relation_id": relation_id, "asset_id": asset_id, "factory_id": factory_id},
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
                             'Shared version cooperation',
                             CAST(:owner_account AS uuid), :owner_enterprise,
                             :owner_membership_id, :partner_enterprise, 'accepted')
                        """
                    ),
                    {
                        "conversation_id": conversation_id,
                        "owner_account": owner_account_id,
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

            detail_url = f"/api/v1/workbench/files/{asset_id}"
            owner_params = {"enterprise_id": str(owner_enterprise_id)}
            partner_params = {"enterprise_id": str(partner_enterprise_id)}

            # The owner keeps full history: both clean versions are listed and
            # the owner can still download the older one explicitly.
            owner_detail = client.get(detail_url, params=owner_params, headers=owner_headers)
            assert owner_detail.status_code == 200, owner_detail.text
            assert [item["file_asset_version_id"] for item in owner_detail.json()["versions"]] == [
                str(v2),
                str(v1),
            ]
            owner_v1 = client.get(
                f"{detail_url}/content", params={**owner_params, "version_id": str(v1)},
                headers=owner_headers,
            )
            assert owner_v1.status_code == 200, owner_v1.text
            assert owner_v1.content == contents["v1"]

            # A shared reader only sees the current highest version. The older
            # version ID must not appear anywhere in the detail payload.
            partner_detail = client.get(detail_url, params=partner_params, headers=partner_headers)
            assert partner_detail.status_code == 200, partner_detail.text
            partner_payload = partner_detail.json()
            assert [item["file_asset_version_id"] for item in partner_payload["versions"]] == [str(v2)]
            assert str(v1) not in partner_detail.text
            # Asset-level content identity must describe the current version,
            # not the original upload.
            assert partner_payload["sha256"] == digests[v2]
            assert digests[v1] not in partner_detail.text

            partner_latest = client.get(
                f"{detail_url}/content", params=partner_params, headers=partner_headers
            )
            assert partner_latest.status_code == 200, partner_latest.text
            assert partner_latest.content == contents["v2"]

            # Guessing an older version ID is rejected server-side, not just
            # hidden in the frontend.
            partner_old = client.get(
                f"{detail_url}/content", params={**partner_params, "version_id": str(v1)},
                headers=partner_headers,
            )
            assert partner_old.status_code == 404

            # A newer version is being published in an uncommitted transaction:
            # the in-flight download still resolves to v2, and the next request
            # after commit resolves to v3.
            with engine.connect() as publishing:
                publishing_transaction = publishing.begin()
                insert_version(publishing, v3, 3, contents["v3"])
                insert_attachment(publishing, v3, contents["v3"], "available", "clean")
                during_publish = client.get(
                    f"{detail_url}/content", params=partner_params, headers=partner_headers
                )
                assert during_publish.status_code == 200, during_publish.text
                assert during_publish.content == contents["v2"]
                publishing_transaction.commit()
            after_publish = client.get(
                f"{detail_url}/content", params=partner_params, headers=partner_headers
            )
            assert after_publish.status_code == 200, after_publish.text
            assert after_publish.content == contents["v3"]

            # The newest version is now pending: the partner must not fall back
            # to the previous clean version, and must not see v1/v2 IDs.
            with engine.begin() as connection:
                connection.execute(
                    text(
                        """
                        UPDATE supplier_application_attachment
                        SET attachment_status = 'pending_validation', scan_status = 'pending',
                            verified_at = NULL
                        WHERE file_asset_version_id = :version_id
                        """
                    ),
                    {"version_id": v3},
                )
            partner_pending_detail = client.get(
                detail_url, params=partner_params, headers=partner_headers
            )
            assert partner_pending_detail.status_code == 200, partner_pending_detail.text
            assert [
                item["file_asset_version_id"] for item in partner_pending_detail.json()["versions"]
            ] == [str(v3)]
            assert partner_pending_detail.json()["versions"][0]["scan_status"] == "pending"
            assert str(v2) not in partner_pending_detail.text
            partner_pending_latest = client.get(
                f"{detail_url}/content", params=partner_params, headers=partner_headers
            )
            assert partner_pending_latest.status_code == 409
            partner_pending_fallback = client.get(
                f"{detail_url}/content", params={**partner_params, "version_id": str(v2)},
                headers=partner_headers,
            )
            assert partner_pending_fallback.status_code == 404

            # Infected and deleted projections fail closed the same way.
            with engine.begin() as connection:
                connection.execute(
                    text(
                        """
                        UPDATE supplier_application_attachment
                        SET attachment_status = 'quarantined', scan_status = 'infected'
                        WHERE file_asset_version_id = :version_id
                        """
                    ),
                    {"version_id": v3},
                )
            assert client.get(
                f"{detail_url}/content", params=partner_params, headers=partner_headers
            ).status_code == 409
            with engine.begin() as connection:
                connection.execute(
                    text(
                        """
                        UPDATE supplier_application_attachment
                        SET attachment_status = 'deleted', scan_status = 'clean',
                            deleted_at = now()
                        WHERE file_asset_version_id = :version_id
                        """
                    ),
                    {"version_id": v3},
                )
            assert client.get(
                f"{detail_url}/content", params=partner_params, headers=partner_headers
            ).status_code == 409

            # While the newest version is unavailable the owner keeps the
            # original history semantics: all versions listed, latest clean
            # content still downloadable.
            owner_history = client.get(detail_url, params=owner_params, headers=owner_headers)
            assert owner_history.status_code == 200, owner_history.text
            assert len(owner_history.json()["versions"]) == 3
            owner_default = client.get(
                f"{detail_url}/content", params=owner_params, headers=owner_headers
            )
            assert owner_default.status_code == 200, owner_default.text
            assert owner_default.content == contents["v2"]

            # Revoking sharing, cooperation or the factory relation takes effect
            # on the very next request.
            with engine.begin() as connection:
                connection.execute(
                    text("UPDATE file_asset SET visibility = 'private' WHERE id = :asset_id"),
                    {"asset_id": asset_id},
                )
            assert client.get(
                detail_url, params=partner_params, headers=partner_headers
            ).status_code == 404
            assert client.get(
                f"{detail_url}/content", params=partner_params, headers=partner_headers
            ).status_code == 404
            with engine.begin() as connection:
                connection.execute(
                    text("UPDATE file_asset SET visibility = 'shared' WHERE id = :asset_id"),
                    {"asset_id": asset_id},
                )

            with engine.begin() as connection:
                connection.execute(
                    text(
                        """
                        UPDATE enterprise_cooperation_relationship
                        SET relationship_status = 'ended', ended_at = now(),
                            ended_by_account_id = CAST(:owner_account AS uuid)
                        WHERE source_conversation_id = :conversation_id
                        """
                    ),
                    {"conversation_id": conversation_id, "owner_account": owner_account_id},
                )
            assert client.get(
                detail_url, params=partner_params, headers=partner_headers
            ).status_code == 404
            assert client.get(
                f"{detail_url}/content", params=partner_params, headers=partner_headers
            ).status_code == 404
            with engine.begin() as connection:
                connection.execute(
                    text(
                        """
                        UPDATE enterprise_cooperation_relationship
                        SET relationship_status = 'active', ended_at = NULL,
                            ended_by_account_id = NULL
                        WHERE source_conversation_id = :conversation_id
                        """
                    ),
                    {"conversation_id": conversation_id},
                )

            with engine.begin() as connection:
                connection.execute(
                    text(
                        """
                        UPDATE enterprise_factory_relation
                        SET relation_status = 'ended'
                        WHERE enterprise_id = :partner_enterprise
                          AND factory_profile_id = :factory_id
                        """
                    ),
                    {"partner_enterprise": partner_enterprise_id, "factory_id": factory_id},
                )
            assert client.get(
                detail_url, params=partner_params, headers=partner_headers
            ).status_code == 404
            with engine.begin() as connection:
                connection.execute(
                    text(
                        """
                        UPDATE enterprise_factory_relation
                        SET relation_status = 'active'
                        WHERE enterprise_id = :partner_enterprise
                          AND factory_profile_id = :factory_id
                        """
                    ),
                    {"partner_enterprise": partner_enterprise_id, "factory_id": factory_id},
                )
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
                    text("DELETE FROM factory_profile WHERE id = :factory_id"),
                    {"factory_id": factory_id},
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
        for key in stored:
            storage.delete(key)
        engine.dispose()
