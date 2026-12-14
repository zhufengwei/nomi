import hashlib
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.core.config import get_settings
from app.core.identity import VerifiedIdentity
from app.main import create_app

SHA256 = hashlib.sha256(b"global-search-test").hexdigest()


def test_global_search_is_enterprise_scoped_and_respects_file_and_partner_rules(monkeypatch) -> None:
    suffix = uuid4().hex
    tokens = {
        "owner": f"global-search-owner-{suffix}",
        "viewer": f"global-search-viewer-{suffix}",
        "outsider": f"global-search-outsider-{suffix}",
        "no_membership": f"global-search-no-membership-{suffix}",
    }
    subjects = {token: f"{name}-{suffix}" for name, token in tokens.items()}

    def fake_verify(token, _settings):
        name = next(key for key, value in tokens.items() if value == token)
        return VerifiedIdentity(
            issuer="https://identity.example.test/",
            subject=subjects[token],
            email=f"{subjects[token]}@example.test",
            email_verified=True,
            display_name=f"Global Search {name}",
        )

    monkeypatch.setattr("app.core.auth.verify_identity_token", fake_verify)
    engine = create_engine(get_settings().database_url.replace("+asyncpg", "+psycopg"))
    headers = {name: {"Authorization": f"Bearer {token}"} for name, token in tokens.items()}
    ids: dict[str, list[str]] = {
        "enterprise": [],
        "membership": [],
        "factory": [],
        "facility": [],
        "product": [],
        "file_asset": [],
        "file_asset_version": [],
        "attachment": [],
        "application": [],
        "directory": [],
        "bookmark": [],
    }

    try:
        with TestClient(create_app()) as client:
            accounts = {
                name: client.get("/api/v1/auth/me", headers=header).json()["id"]
                for name, header in headers.items()
            }

            with engine.begin() as connection:
                enterprise_alpha = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code, registered_city)
                        VALUES ('Alpha Search Enterprise', 'CN', 'Hangzhou')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                enterprise_partner = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code, registered_city)
                        VALUES ('Alpha Partner Enterprise', 'CN', 'Ningbo')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                enterprise_hidden = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Alpha Hidden Partner', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                enterprise_other = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Alpha Other Tenant', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                ids["enterprise"].extend(
                    str(value)
                    for value in (
                        enterprise_alpha,
                        enterprise_partner,
                        enterprise_hidden,
                        enterprise_other,
                    )
                )

                for account_name, enterprise_id, role in (
                    ("owner", enterprise_alpha, "owner"),
                    ("viewer", enterprise_alpha, "viewer"),
                    ("outsider", enterprise_other, "owner"),
                ):
                    membership_id = connection.execute(
                        text(
                            """
                            INSERT INTO enterprise_membership
                                (user_account_id, enterprise_id, membership_role,
                                 membership_status, joined_at)
                            VALUES
                                (CAST(:account_id AS uuid), :enterprise_id, :role,
                                 'active', now())
                            RETURNING id
                            """
                        ),
                        {
                            "account_id": accounts[account_name],
                            "enterprise_id": enterprise_id,
                            "role": role,
                        },
                    ).scalar_one()
                    ids["membership"].append(str(membership_id))

                factory = connection.execute(
                    text(
                        """
                        INSERT INTO factory_profile (profile_name, profile_description)
                        VALUES ('Alpha Precision Factory', 'Alpha machining plant')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                archived_factory = connection.execute(
                    text(
                        """
                        INSERT INTO factory_profile (profile_name, profile_status)
                        VALUES ('Alpha Archived Factory', 'archived')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                ids["factory"].extend([str(factory), str(archived_factory)])
                for factory_id in (factory, archived_factory):
                    connection.execute(
                        text(
                            """
                            INSERT INTO enterprise_factory_relation
                                (enterprise_id, factory_profile_id, relation_type)
                            VALUES (:enterprise_id, :factory_id, 'owner')
                            """
                        ),
                        {"enterprise_id": enterprise_alpha, "factory_id": factory_id},
                    )

                facility = connection.execute(
                    text(
                        """
                        INSERT INTO facility
                            (facility_name, country_code, city, address_line)
                        VALUES ('Alpha Production Site', 'CN', 'Hangzhou', 'Alpha Road')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                ids["facility"].append(str(facility))
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_facility_relation
                            (enterprise_id, facility_id, relation_type)
                        VALUES (:enterprise_id, :facility_id, 'owner')
                        """
                    ),
                    {"enterprise_id": enterprise_alpha, "facility_id": facility},
                )
                connection.execute(
                    text(
                        """
                        INSERT INTO factory_profile_facility
                            (factory_profile_id, facility_id, relation_type)
                        VALUES (:factory_id, :facility_id, 'production_site')
                        """
                    ),
                    {"factory_id": factory, "facility_id": facility},
                )

                product = connection.execute(
                    text(
                        """
                        INSERT INTO product (enterprise_id, product_name)
                        VALUES (:enterprise_id, 'Alpha Industrial Valve')
                        RETURNING id
                        """
                    ),
                    {"enterprise_id": enterprise_alpha},
                ).scalar_one()
                other_product = connection.execute(
                    text(
                        """
                        INSERT INTO product (enterprise_id, product_name)
                        VALUES (:enterprise_id, 'Alpha Other Tenant Valve')
                        RETURNING id
                        """
                    ),
                    {"enterprise_id": enterprise_other},
                ).scalar_one()
                ids["product"].extend([str(product), str(other_product)])
                connection.execute(
                    text(
                        """
                        INSERT INTO product_factory_relation
                            (product_id, factory_profile_id, production_relation_type,
                             enterprise_id, enterprise_factory_relation_id)
                        VALUES
                            (:product_id, :factory_id, 'self_manufactured', :enterprise_id,
                             (SELECT id FROM enterprise_factory_relation
                              WHERE enterprise_id = :enterprise_id
                                AND factory_profile_id = :factory_id
                              ORDER BY created_at, id LIMIT 1))
                        """
                    ),
                    {
                        "product_id": product,
                        "factory_id": factory,
                        "enterprise_id": enterprise_alpha,
                    },
                )

                application = connection.execute(
                    text(
                        """
                        INSERT INTO supplier_application
                            (applicant_account_id, application_kind, enterprise_id, status)
                        VALUES
                            (CAST(:account_id AS uuid), 'new_supplier', :enterprise_id, 'draft')
                        RETURNING id
                        """
                    ),
                    {"account_id": accounts["owner"], "enterprise_id": enterprise_alpha},
                ).scalar_one()
                ids["application"].append(str(application))

                def insert_file(
                    name: str,
                    visibility: str,
                    scan_status: str,
                    attachment_status: str = "available",
                    archived: bool = False,
                ):
                    asset_id = uuid4()
                    version_id = uuid4()
                    attachment_id = uuid4()
                    storage_key = f"global-search-tests/{uuid4().hex}"
                    connection.execute(
                        text(
                            """
                            INSERT INTO file_asset
                                (id, storage_key, original_name, mime_type, byte_size,
                                 sha256, uploaded_by_account_id, ownership_scope,
                                 visibility, archived_at)
                            VALUES
                                (:asset_id, :storage_key, :name, 'application/pdf', 128,
                                 :sha256, CAST(:account_id AS uuid), 'enterprise_owned',
                                 :visibility,
                                 CASE WHEN :archived THEN now() ELSE NULL END)
                            """
                        ),
                        {
                            "asset_id": asset_id,
                            "storage_key": storage_key,
                            "name": name,
                            "sha256": SHA256,
                            "account_id": accounts["owner"],
                            "visibility": visibility,
                            "archived": archived,
                        },
                    )
                    connection.execute(
                        text(
                            """
                            INSERT INTO file_asset_version
                                (id, file_asset_id, version_no, storage_key, sha256, byte_size)
                            VALUES (:version_id, :asset_id, 1, :version_key, :sha256, 128)
                            """
                        ),
                        {
                            "version_id": version_id,
                            "asset_id": asset_id,
                            "version_key": f"{storage_key}-v1",
                            "sha256": SHA256,
                        },
                    )
                    connection.execute(
                        text(
                            """
                            INSERT INTO supplier_application_attachment
                                (id, application_id, step_code, storage_key, file_name,
                                 mime_type, file_size_bytes, uploaded_by_account_id,
                                 file_asset_id, file_asset_version_id, attachment_category,
                                 attachment_status, declared_mime_type, detected_mime_type,
                                 sha256, scan_status, verified_at, deleted_at)
                            VALUES
                                (:attachment_id, :application_id, 'site_media', :storage_key,
                                 :name, 'application/pdf', 128, CAST(:account_id AS uuid),
                                 :asset_id, :version_id, 'evidence', :attachment_status,
                                 'application/pdf', 'application/pdf', :sha256,
                                 :scan_status, now(), NULL)
                            """
                        ),
                        {
                            "attachment_id": attachment_id,
                            "application_id": application,
                            "storage_key": storage_key,
                            "name": name,
                            "account_id": accounts["owner"],
                            "asset_id": asset_id,
                            "version_id": version_id,
                            "attachment_status": attachment_status,
                            "sha256": SHA256,
                            "scan_status": scan_status,
                        },
                    )
                    ids["file_asset"].append(str(asset_id))
                    ids["file_asset_version"].append(str(version_id))
                    ids["attachment"].append(str(attachment_id))
                    return str(asset_id)

                clean_file = insert_file("Alpha Safety Certificate.pdf", "private", "clean")
                insert_file("Alpha Secret Spec.pdf", "restricted", "clean")
                insert_file("Alpha Pending Report.pdf", "private", "pending")
                insert_file("Alpha Archived File.pdf", "private", "clean", archived=True)

                for target, visibility in (
                    (enterprise_partner, "platform"),
                    (enterprise_hidden, "private"),
                ):
                    directory_id = connection.execute(
                        text(
                            """
                            INSERT INTO enterprise_directory_profile
                                (enterprise_id, visibility_scope, searchable_fields,
                                 updated_by_account_id)
                            VALUES
                                (:enterprise_id, :visibility,
                                 '["name", "business_types", "location", "products"]'::jsonb,
                                 CAST(:account_id AS uuid))
                            RETURNING enterprise_id
                            """
                        ),
                        {
                            "enterprise_id": target,
                            "visibility": visibility,
                            "account_id": accounts["owner"],
                        },
                    ).scalar_one()
                    ids["directory"].append(str(directory_id))
                    connection.execute(
                        text(
                            """
                            INSERT INTO enterprise_partner_bookmark
                                (owner_enterprise_id, target_enterprise_id,
                                 created_by_account_id, note)
                            VALUES
                                (:owner_enterprise_id, :target_enterprise_id,
                                 CAST(:account_id AS uuid), 'Alpha partner note')
                            """
                        ),
                        {
                            "owner_enterprise_id": enterprise_alpha,
                            "target_enterprise_id": target,
                            "account_id": accounts["owner"],
                        },
                    )
                    ids["bookmark"].append(f"{enterprise_alpha}:{target}")

            response = client.get(
                "/api/v1/workbench/global-search",
                params={
                    "enterprise_id": str(enterprise_alpha),
                    "q": "Alpha",
                    "entity_type": "all",
                    "limit": "20",
                },
                headers=headers["owner"],
            )
            assert response.status_code == 200, response.text
            payload = response.json()
            names = {item["name"] for item in payload["items"]}
            types = {item["entity_type"] for item in payload["items"]}
            assert {"product", "factory", "facility", "file", "partner"} <= types
            assert "Alpha Industrial Valve" in names
            assert "Alpha Precision Factory" in names
            assert "Alpha Production Site" in names
            assert "Alpha Safety Certificate.pdf" in names
            assert "Alpha Partner Enterprise" in names
            assert "Alpha Secret Spec.pdf" in names
            assert "Alpha Archived Factory" not in names
            assert "Alpha Archived File.pdf" not in names
            assert "Alpha Hidden Partner" not in names
            assert "Alpha Other Tenant Valve" not in names
            assert payload["scope"] == "current_enterprise"
            assert payload["total"] >= len(payload["items"])

            facility_result = next(item for item in payload["items"] if item["entity_type"] == "facility")
            assert facility_result["parent_id"] == str(factory)
            file_result = next(item for item in payload["items"] if item["name"] == "Alpha Pending Report.pdf")
            assert file_result["status"] == "pending"
            partner_result = next(item for item in payload["items"] if item["entity_type"] == "partner")
            assert partner_result["summary"] == "Alpha partner note"
            assert clean_file in {item["entity_id"] for item in payload["items"]}

            viewer_response = client.get(
                "/api/v1/workbench/global-search",
                params={"enterprise_id": str(enterprise_alpha), "q": "Alpha", "entity_type": "file"},
                headers=headers["viewer"],
            )
            assert viewer_response.status_code == 200, viewer_response.text
            viewer_names = {item["name"] for item in viewer_response.json()["items"]}
            assert "Alpha Safety Certificate.pdf" in viewer_names
            assert "Alpha Secret Spec.pdf" not in viewer_names

            list_response = client.get(
                "/api/v1/workbench/files",
                params={
                    "enterprise_id": str(enterprise_alpha),
                    "q": "Alpha",
                    "limit": "1",
                    "offset": "0",
                    "sort": "original_name",
                    "order": "asc",
                },
                headers=headers["owner"],
            )
            assert list_response.status_code == 200, list_response.text
            list_payload = list_response.json()
            assert list_payload["total"] == 3
            assert len(list_payload["items"]) == 1
            assert list_payload["items"][0]["is_owner"] is True
            assert list_payload["items"][0]["uploaded_by"] == "Global Search owner"

            pending_files = client.get(
                "/api/v1/workbench/files",
                params={
                    "enterprise_id": str(enterprise_alpha),
                    "q": "Alpha",
                    "scan_status": "pending",
                },
                headers=headers["owner"],
            )
            assert pending_files.status_code == 200, pending_files.text
            assert pending_files.json()["total"] == 1
            assert pending_files.json()["items"][0]["original_name"] == "Alpha Pending Report.pdf"

            viewer_files = client.get(
                "/api/v1/workbench/files",
                params={"enterprise_id": str(enterprise_alpha), "q": "Alpha"},
                headers=headers["viewer"],
            )
            assert viewer_files.status_code == 200, viewer_files.text
            assert viewer_files.json()["total"] == 2
            assert "Alpha Secret Spec.pdf" not in {
                item["original_name"] for item in viewer_files.json()["items"]
            }

            detail_response = client.get(
                f"/api/v1/workbench/files/{clean_file}",
                params={"enterprise_id": str(enterprise_alpha)},
                headers=headers["owner"],
            )
            assert detail_response.status_code == 200, detail_response.text
            assert detail_response.json()["is_owner"] is True
            assert detail_response.json()["uploaded_by"] == "Global Search owner"

            unknown_membership = client.get(
                "/api/v1/workbench/global-search",
                params={"enterprise_id": str(enterprise_alpha), "q": "Alpha"},
                headers=headers["no_membership"],
            )
            assert unknown_membership.status_code == 403

            cross_tenant = client.get(
                "/api/v1/workbench/global-search",
                params={"enterprise_id": str(enterprise_other), "q": "Alpha"},
                headers=headers["owner"],
            )
            assert cross_tenant.status_code == 403

            note_search = client.get(
                "/api/v1/workbench/global-search",
                params={
                    "enterprise_id": str(enterprise_alpha),
                    "q": "partner note",
                    "entity_type": "partner",
                },
                headers=headers["owner"],
            )
            assert note_search.status_code == 200, note_search.text
            assert [item["name"] for item in note_search.json()["items"]] == ["Alpha Partner Enterprise"]

            too_short = client.get(
                "/api/v1/workbench/global-search",
                params={"enterprise_id": str(enterprise_alpha), "q": "A"},
                headers=headers["owner"],
            )
            assert too_short.status_code == 422

            # P2-1: validation happens after trimming, so all-whitespace or a
            # single remaining character is rejected instead of becoming "%%".
            for invalid_query in ("  ", "\t\n ", " a ", "A ", "a" * 161, "  " + "a" * 161):
                invalid = client.get(
                    "/api/v1/workbench/global-search",
                    params={"enterprise_id": str(enterprise_alpha), "q": invalid_query},
                    headers=headers["owner"],
                )
                assert invalid.status_code == 422, (invalid_query, invalid.text)

            padded = client.get(
                "/api/v1/workbench/global-search",
                params={
                    "enterprise_id": str(enterprise_alpha),
                    "q": "  Alpha  ",
                    "entity_type": "all",
                    "limit": "20",
                },
                headers=headers["owner"],
            )
            assert padded.status_code == 200, padded.text
            padded_payload = padded.json()
            assert padded_payload["total"] == payload["total"]
            assert [item["entity_type"] + ":" + item["entity_id"] for item in padded_payload["items"]] == [
                item["entity_type"] + ":" + item["entity_id"] for item in payload["items"]
            ]

            # P2-2: offset is capped so per-entity LIMIT offset + limit stays
            # bounded; excessive offsets/limits and message entity search are 422.
            for bad_params in (
                {"offset": "-1"},
                {"offset": "1001"},
                {"offset": "5000", "limit": "50"},
                {"limit": "51"},
                {"limit": "0"},
                {"entity_type": "message"},
            ):
                rejected = client.get(
                    "/api/v1/workbench/global-search",
                    params={"enterprise_id": str(enterprise_alpha), "q": "Alpha", **bad_params},
                    headers=headers["owner"],
                )
                assert rejected.status_code == 422, (bad_params, rejected.text)

            bounded = client.get(
                "/api/v1/workbench/global-search",
                params={
                    "enterprise_id": str(enterprise_alpha),
                    "q": "Alpha",
                    "limit": "50",
                    "offset": "1000",
                },
                headers=headers["owner"],
            )
            assert bounded.status_code == 200, bounded.text
            bounded_payload = bounded.json()
            assert bounded_payload["offset"] == 1000
            assert bounded_payload["limit"] == 50
            assert bounded_payload["items"] == []

            first_page = client.get(
                "/api/v1/workbench/global-search",
                params={
                    "enterprise_id": str(enterprise_alpha),
                    "q": "Alpha",
                    "limit": "2",
                    "offset": "0",
                },
                headers=headers["owner"],
            )
            second_page = client.get(
                "/api/v1/workbench/global-search",
                params={
                    "enterprise_id": str(enterprise_alpha),
                    "q": "Alpha",
                    "limit": "2",
                    "offset": "2",
                },
                headers=headers["owner"],
            )
            assert first_page.status_code == 200, first_page.text
            assert second_page.status_code == 200, second_page.text
            first_keys = [
                (item["entity_type"], item["entity_id"]) for item in first_page.json()["items"]
            ]
            second_keys = [
                (item["entity_type"], item["entity_id"]) for item in second_page.json()["items"]
            ]
            assert len(first_keys) == 2
            assert len(second_keys) == 2
            assert set(first_keys).isdisjoint(second_keys)
            assert [item["name"] for item in first_page.json()["items"]] == sorted(
                [item["name"] for item in first_page.json()["items"]], key=str.casefold
            )
            response_text = response.text
            assert "storage_key" not in response_text
            assert "global-search-tests/" not in response_text
    finally:
        with engine.begin() as connection:
            for attachment_id in ids["attachment"]:
                connection.execute(
                    text("DELETE FROM supplier_application_attachment WHERE id = :id"),
                    {"id": attachment_id},
                )
            for version_id in ids["file_asset_version"]:
                connection.execute(
                    text("DELETE FROM file_asset_version WHERE id = :id"),
                    {"id": version_id},
                )
            for asset_id in ids["file_asset"]:
                connection.execute(
                    text("DELETE FROM file_asset WHERE id = :id"), {"id": asset_id}
                )
            for application_id in ids["application"]:
                connection.execute(
                    text("DELETE FROM supplier_application WHERE id = :id"),
                    {"id": application_id},
                )
            for pair in ids["bookmark"]:
                owner, target = pair.split(":")
                connection.execute(
                    text(
                        """
                        DELETE FROM enterprise_partner_bookmark
                        WHERE owner_enterprise_id = :owner
                          AND target_enterprise_id = :target
                        """
                    ),
                    {"owner": owner, "target": target},
                )
            for enterprise_id in ids["directory"]:
                connection.execute(
                    text("DELETE FROM enterprise_directory_profile WHERE enterprise_id = :id"),
                    {"id": enterprise_id},
                )
            for product_id in ids["product"]:
                connection.execute(
                    text("DELETE FROM product_factory_relation WHERE product_id = :id"),
                    {"id": product_id},
                )
                connection.execute(
                    text("DELETE FROM product WHERE id = :id"), {"id": product_id}
                )
            for facility_id in ids["facility"]:
                connection.execute(
                    text("DELETE FROM enterprise_facility_relation WHERE facility_id = :id"),
                    {"id": facility_id},
                )
                connection.execute(
                    text("DELETE FROM factory_profile_facility WHERE facility_id = :id"),
                    {"id": facility_id},
                )
                connection.execute(
                    text("DELETE FROM facility WHERE id = :id"), {"id": facility_id}
                )
            for factory_id in ids["factory"]:
                connection.execute(
                    text("DELETE FROM enterprise_factory_relation WHERE factory_profile_id = :id"),
                    {"id": factory_id},
                )
                connection.execute(
                    text("DELETE FROM factory_profile WHERE id = :id"), {"id": factory_id}
                )
            for membership_id in ids["membership"]:
                connection.execute(
                    text("DELETE FROM enterprise_membership WHERE id = :id"),
                    {"id": membership_id},
                )
            for enterprise_id in ids["enterprise"]:
                connection.execute(
                    text("DELETE FROM enterprise WHERE id = :id"), {"id": enterprise_id}
                )
