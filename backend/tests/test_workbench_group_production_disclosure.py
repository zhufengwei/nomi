import os
from collections.abc import Mapping
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

from app.core.config import get_settings
from app.core.identity import VerifiedIdentity
from app.main import create_app

OWNER_NOTE = "OWNER INTERNAL GROUP NOTE"
PROGRESS_NOTE = "OWNER INTERNAL PROGRESS NOTE"
BUYER_NOTE = "BUYER PRIVATE PARTICIPATION NOTE"


def _headers(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _list_items(client: TestClient, enterprise_id, headers) -> list[dict]:
    response = client.get(
        "/api/v1/workbench/group-productions",
        params={"enterprise_id": str(enterprise_id)},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()["items"]


def _find_group(items: list[dict], group_id: str) -> dict:
    return next(item for item in items if item["group_production_id"] == group_id)


def _detail(client: TestClient, group_id: str, enterprise_id, headers) -> dict:
    response = client.get(
        f"/api/v1/workbench/group-productions/{group_id}",
        params={"enterprise_id": str(enterprise_id)},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()


def _progress(client: TestClient, group_id: str, enterprise_id, headers) -> list[dict]:
    response = client.get(
        f"/api/v1/workbench/group-productions/{group_id}/progress",
        params={"enterprise_id": str(enterprise_id)},
        headers=headers,
    )
    assert response.status_code == 200, response.text
    return response.json()["items"]


def _assert_no_creator(payload: dict) -> None:
    assert "created_by_account_id" not in payload


DISPOSABLE_OPT_IN_ENV = "NOMI_TEST_DATABASE_DISPOSABLE"


def _require_disposable_opt_in(environ: Mapping[str, str], database: str) -> None:
    """Require an explicit assertion that the target database is disposable.

    The operator must set NOMI_TEST_DATABASE_DISPOSABLE to the exact test
    database name; a bare flag value is rejected so the destination has to be
    named deliberately. CI sets the same variable to the same name in the job
    environment, so the rule is identical everywhere and cannot be satisfied by
    forgeable CI markers alone. This is an explicit assertion, not proof of
    ephemerality.
    """
    value = environ.get(DISPOSABLE_OPT_IN_ENV, "").strip()
    if value != database:
        raise RuntimeError(
            f"{DISPOSABLE_OPT_IN_ENV} must equal the test database name "
            f"({database}); set it explicitly for a disposable database"
        )


def _require_test_database_url(environ: Mapping[str, str]) -> str:
    raw = environ.get("NOMI_TEST_DATABASE_URL", "").strip()
    if not raw:
        raise RuntimeError(
            "NOMI_TEST_DATABASE_URL must be set to an explicit disposable test database"
        )
    parsed = make_url(raw)
    if parsed.get_backend_name() != "postgresql":
        raise RuntimeError("NOMI_TEST_DATABASE_URL must be a PostgreSQL URL")
    if not parsed.database or not parsed.database.endswith("_test"):
        raise RuntimeError(
            "NOMI_TEST_DATABASE_URL must name a database ending in _test"
        )
    _require_disposable_opt_in(environ, parsed.database)
    return raw


def _database_key(url: str) -> tuple[str | None, int | None, str | None, str | None]:
    """Identity of the target database, including the connecting role.

    The username is part of the key so the app URL and the test URL cannot
    diverge by role while still matching on host/port/database. The password is
    deliberately excluded: it is never compared, never reported, and never
    appears in any guard error message.
    """
    parsed = make_url(url)
    return (parsed.host, parsed.port, parsed.database, parsed.username)


def _assert_database_match(app_url: str, test_url: str) -> None:
    if _database_key(app_url) != _database_key(test_url):
        raise RuntimeError(
            "DATABASE_URL and NOMI_TEST_DATABASE_URL must target the same test database"
        )


def _assert_app_and_test_database_match(test_url: str) -> None:
    _assert_database_match(get_settings().database_url, test_url)


def _assert_connected_database(connection, test_url: str) -> None:
    """Recheck `current_database()` on a live connection before destructuring writes.

    Every test in this module that connects directly to the database to insert
    or delete rows must call this first, so a URL that points at some other
    database cannot be modified even if the string-level checks passed.
    """
    current_database = connection.execute(
        text("SELECT current_database()")
    ).scalar_one()
    expected_database = make_url(test_url).database
    if current_database != expected_database:
        raise RuntimeError(
            "NOMI_TEST_DATABASE_URL does not point at the connected database"
        )


def _delete_test_accounts(connection, subjects: list[str], provider: str) -> int:
    return connection.execute(
        text(
            """
            DELETE FROM user_account
            WHERE subject_id = ANY(CAST(:subjects AS text[]))
              AND identity_provider = :provider
            """
        ),
        {"subjects": subjects, "provider": provider},
    ).rowcount


def test_test_database_guard_fails_closed() -> None:
    with pytest.raises(RuntimeError, match="NOMI_TEST_DATABASE_URL"):
        _require_test_database_url({})
    with pytest.raises(RuntimeError, match="ending in _test"):
        _require_test_database_url(
            {"NOMI_TEST_DATABASE_URL": "postgresql+psycopg://u:p@localhost/gnb"}
        )
    with pytest.raises(RuntimeError, match="ending in _test"):
        _require_test_database_url(
            {"NOMI_TEST_DATABASE_URL": "postgresql+psycopg://u:p@localhost/"}
        )
    with pytest.raises(RuntimeError, match="PostgreSQL"):
        _require_test_database_url(
            {"NOMI_TEST_DATABASE_URL": "sqlite:///nomi_backend_test"}
        )
    test_url = "postgresql+psycopg://u:p@localhost/nomi_backend_test"
    with pytest.raises(RuntimeError, match="NOMI_TEST_DATABASE_DISPOSABLE"):
        _require_test_database_url({"NOMI_TEST_DATABASE_URL": test_url})
    with pytest.raises(RuntimeError, match="NOMI_TEST_DATABASE_DISPOSABLE"):
        _require_test_database_url(
            {
                "NOMI_TEST_DATABASE_URL": test_url,
                DISPOSABLE_OPT_IN_ENV: "1",
            }
        )
    with pytest.raises(RuntimeError, match="NOMI_TEST_DATABASE_DISPOSABLE"):
        _require_test_database_url(
            {
                "NOMI_TEST_DATABASE_URL": test_url,
                DISPOSABLE_OPT_IN_ENV: "some_other_test",
            }
        )
    accepted = _require_test_database_url(
        {
            "NOMI_TEST_DATABASE_URL": test_url,
            DISPOSABLE_OPT_IN_ENV: "nomi_backend_test",
        }
    )
    assert accepted == test_url


def test_disposable_opt_in_is_required_even_in_ci() -> None:
    test_url = "postgresql+psycopg://u:p@localhost/nomi_backend_test"
    accepted = _require_test_database_url(
        {
            "NOMI_TEST_DATABASE_URL": test_url,
            DISPOSABLE_OPT_IN_ENV: "nomi_backend_test",
            "CI": "true",
            "GITHUB_ACTIONS": "true",
            "GITHUB_RUN_ID": "1234567890",
        }
    )
    assert accepted == test_url

    # Forgeable CI markers alone never satisfy the opt-in: the exact database
    # name must still be asserted explicitly.
    for ci_markers in (
        {"CI": "true", "GITHUB_ACTIONS": "true", "GITHUB_RUN_ID": "1234567890"},
        {"CI": "true"},
        {"GITHUB_ACTIONS": "true"},
        {"GITHUB_RUN_ID": "1234567890"},
    ):
        with pytest.raises(RuntimeError, match="NOMI_TEST_DATABASE_DISPOSABLE"):
            _require_test_database_url(
                {"NOMI_TEST_DATABASE_URL": test_url, **ci_markers}
            )


def test_app_and_test_database_mismatch_fails_closed(monkeypatch) -> None:
    test_url = "postgresql+psycopg://u:p@localhost/nomi_backend_test"
    monkeypatch.setattr(get_settings(), "database_url", test_url)
    _assert_app_and_test_database_match(test_url)

    # The password is not part of the database identity; only host/port/database/role are.
    _assert_database_match(
        "postgresql+psycopg://u:different-password@localhost/nomi_backend_test",
        test_url,
    )

    for mismatched in (
        "postgresql+psycopg://u:p@otherhost/nomi_backend_test",
        "postgresql+psycopg://u:p@localhost:5433/nomi_backend_test",
        "postgresql+psycopg://u:p@localhost/nomi_app",
        "postgresql+psycopg://other_role:p@localhost/nomi_backend_test",
    ):
        monkeypatch.setattr(get_settings(), "database_url", mismatched)
        with pytest.raises(RuntimeError, match="same test database"):
            _assert_app_and_test_database_match(test_url)


class _FakeScalarResult:
    def __init__(self, value: str) -> None:
        self._value = value

    def scalar_one(self) -> str:
        return self._value


class _FakeConnection:
    """Minimal stand-in so the live-connection recheck is testable without a DB."""

    def __init__(self, database: str) -> None:
        self._database = database
        self.executed: list[str] = []

    def execute(self, statement) -> _FakeScalarResult:
        self.executed.append(str(statement))
        return _FakeScalarResult(self._database)


def test_connected_database_recheck_fails_closed() -> None:
    test_url = "postgresql+psycopg://u:p@localhost/nomi_backend_test"

    accepted = _FakeConnection("nomi_backend_test")
    assert _assert_connected_database(accepted, test_url) is None
    assert len(accepted.executed) == 1
    assert "current_database()" in accepted.executed[0]

    for connected in ("nomI_backend_test", "nomi_app", "postgres"):
        with pytest.raises(RuntimeError, match="does not point at the connected database"):
            _assert_connected_database(_FakeConnection(connected), test_url)


def test_guard_errors_never_echo_the_password(monkeypatch) -> None:
    password = "do-not-leak-this-password"
    url = f"postgresql+psycopg://u:{password}@localhost/nomi_backend_test"

    with pytest.raises(RuntimeError) as opt_in_error:
        _require_test_database_url({"NOMI_TEST_DATABASE_URL": url})
    assert password not in str(opt_in_error.value)

    monkeypatch.setattr(get_settings(), "database_url", url)
    with pytest.raises(RuntimeError) as mismatch_error:
        _assert_app_and_test_database_match(
            "postgresql+psycopg://u:x@otherhost/nomi_backend_test"
        )
    assert password not in str(mismatch_error.value)


def test_cleanup_removes_account_by_subject_and_provider_without_recorded_id() -> None:
    """Cleanup-key regression: the inserted row's id is never carried into DELETE.

    This proves the subject/provider predicate used by the shared cleanup helper.
    It does not inject an API-level dropped-response window; the main disclosure
    test's finally path is what covers accounts created through /auth/me.
    """
    test_url = _require_test_database_url(os.environ)
    _assert_app_and_test_database_match(test_url)
    provider = get_settings().oidc_provider_id
    subject = f"g5-unrecorded-{uuid4()}"
    engine = create_engine(test_url)
    before_accounts = None

    try:
        with engine.begin() as connection:
            _assert_connected_database(connection, test_url)
            before_accounts = connection.execute(
                text("SELECT count(*) FROM user_account")
            ).scalar_one()
            colliding = connection.execute(
                text(
                    """
                    SELECT count(*) FROM user_account
                    WHERE identity_provider = :provider AND subject_id = :subject
                    """
                ),
                {"provider": provider, "subject": subject},
            ).scalar_one()
            if colliding:
                raise RuntimeError("Test subject already exists; refusing to delete it")
            connection.execute(
                text(
                    """
                    INSERT INTO user_account (identity_provider, subject_id)
                    VALUES (:provider, :subject)
                    """
                ),
                {"provider": provider, "subject": subject},
            )
            created = connection.execute(
                text("SELECT count(*) FROM user_account")
            ).scalar_one()
            assert created == before_accounts + 1

        # No account id from the insert above is carried into cleanup.
        with engine.begin() as connection:
            _assert_connected_database(connection, test_url)
            deleted = _delete_test_accounts(connection, [subject], provider)
            assert deleted == 1
            remaining = connection.execute(
                text(
                    """
                    SELECT count(*) FROM user_account
                    WHERE identity_provider = :provider AND subject_id = :subject
                    """
                ),
                {"provider": provider, "subject": subject},
            ).scalar_one()
            assert remaining == 0
            after_accounts = connection.execute(
                text("SELECT count(*) FROM user_account")
            ).scalar_one()
            assert after_accounts == before_accounts
    finally:
        try:
            with engine.begin() as connection:
                _assert_connected_database(connection, test_url)
                _delete_test_accounts(connection, [subject], provider)
        finally:
            engine.dispose()


def test_group_production_internal_field_disclosure(monkeypatch) -> None:
    test_url = _require_test_database_url(os.environ)
    _assert_app_and_test_database_match(test_url)
    suffix = uuid4()
    names = [
        "owner",
        "owner-viewer",
        "buyer",
        "buyer-viewer",
        "reader",
        "reader-viewer",
        "outsider",
    ]
    tokens = {f"{name}-token": name for name in names}
    subjects = {token: f"g5-{name}-{suffix}" for token, name in tokens.items()}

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
    engine = create_engine(test_url)
    enterprise_ids: list[str] = []
    test_subjects = list(subjects.values())
    factory_id = None
    product_id = None
    group_id = None
    before_accounts = None
    before_enterprises = None

    try:
        with engine.connect() as connection:
            _assert_connected_database(connection, test_url)
            before_accounts = connection.execute(
                text("SELECT count(*) FROM user_account")
            ).scalar_one()
            before_enterprises = connection.execute(
                text("SELECT count(*) FROM enterprise")
            ).scalar_one()
            colliding_subjects = connection.execute(
                text(
                    """
                    SELECT count(*) FROM user_account
                    WHERE identity_provider = :provider
                      AND subject_id = ANY(CAST(:subjects AS text[]))
                    """
                ),
                {
                    "provider": get_settings().oidc_provider_id,
                    "subjects": test_subjects,
                },
            ).scalar_one()
            if colliding_subjects:
                raise RuntimeError("Test subjects already exist; refusing to delete them")

        with TestClient(create_app()) as client:
            accounts = {}
            for token in tokens:
                response = client.get("/api/v1/auth/me", headers=_headers(token))
                assert response.status_code == 200, response.text
                accounts[token] = response.json()

            owner_headers = _headers("owner-token")
            owner_viewer_headers = _headers("owner-viewer-token")
            buyer_headers = _headers("buyer-token")
            buyer_viewer_headers = _headers("buyer-viewer-token")
            reader_headers = _headers("reader-token")
            reader_viewer_headers = _headers("reader-viewer-token")
            outsider_headers = _headers("outsider-token")

            with engine.begin() as connection:
                _assert_connected_database(connection, test_url)
                owner_enterprise = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('G5 Owner Enterprise', 'CN')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                buyer_enterprise = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('G5 Participant Enterprise', 'SG')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                reader_enterprise = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('G5 Platform Reader Enterprise', 'JP')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                enterprise_ids.extend(
                    [str(owner_enterprise), str(buyer_enterprise), str(reader_enterprise)]
                )

                memberships = [
                    ("owner-token", owner_enterprise, "owner"),
                    ("owner-viewer-token", owner_enterprise, "viewer"),
                    ("buyer-token", buyer_enterprise, "owner"),
                    ("buyer-viewer-token", buyer_enterprise, "viewer"),
                    ("reader-token", reader_enterprise, "owner"),
                    ("reader-viewer-token", reader_enterprise, "viewer"),
                ]
                for token, enterprise_id, role in memberships:
                    connection.execute(
                        text(
                            """
                            INSERT INTO enterprise_membership
                                (user_account_id, enterprise_id, membership_role,
                                 membership_status, joined_at)
                            VALUES
                                (CAST(:account_id AS uuid), :enterprise_id, :role,
                                 'active', now())
                            """
                        ),
                        {
                            "account_id": accounts[token]["id"],
                            "enterprise_id": enterprise_id,
                            "role": role,
                        },
                    )

                factory_id = connection.execute(
                    text(
                        """
                        INSERT INTO factory_profile (profile_name)
                        VALUES ('G5 Disclosure Factory')
                        RETURNING id
                        """
                    )
                ).scalar_one()
                connection.execute(
                    text(
                        """
                        INSERT INTO enterprise_factory_relation
                            (enterprise_id, factory_profile_id, relation_type)
                        VALUES (:enterprise_id, :factory_id, 'owner')
                        """
                    ),
                    {"enterprise_id": owner_enterprise, "factory_id": factory_id},
                )
                product_id = connection.execute(
                    text(
                        """
                        INSERT INTO product (enterprise_id, product_name)
                        VALUES (:enterprise_id, 'G5 Disclosure Product')
                        RETURNING id
                        """
                    ),
                    {"enterprise_id": owner_enterprise},
                ).scalar_one()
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
                        "product_id": product_id,
                        "factory_id": factory_id,
                        "enterprise_id": owner_enterprise,
                    },
                )

            created = client.post(
                "/api/v1/workbench/group-productions",
                headers=owner_headers,
                json={
                    "enterprise_id": str(owner_enterprise),
                    "factory_profile_id": str(factory_id),
                    "product_id": str(product_id),
                    "title": "G5 disclosure group production",
                    "target_quantity": 100,
                    "minimum_quantity": 50,
                    "quantity_unit": "pieces",
                    "visibility_scope": "platform",
                    "notes": OWNER_NOTE,
                },
            )
            assert created.status_code == 201, created.text
            group_id = created.json()["group_production_id"]
            assert created.json()["notes"] == OWNER_NOTE
            _assert_no_creator(created.json())

            published = client.post(
                f"/api/v1/workbench/group-productions/{group_id}/publish",
                params={"enterprise_id": str(owner_enterprise)},
                headers=owner_headers,
            )
            assert published.status_code == 200, published.text

            joined = client.post(
                f"/api/v1/workbench/group-productions/{group_id}/participants",
                params={"enterprise_id": str(buyer_enterprise)},
                headers=buyer_headers,
                json={
                    "requested_quantity": 100,
                    "quantity_unit": "pieces",
                    "note": BUYER_NOTE,
                },
            )
            assert joined.status_code == 201, joined.text
            participant_id = joined.json()["participant_id"]

            confirmed_participant = client.post(
                f"/api/v1/workbench/group-productions/{group_id}/participants/{participant_id}/confirm",
                params={"enterprise_id": str(owner_enterprise)},
                headers=owner_headers,
            )
            assert confirmed_participant.status_code == 200, confirmed_participant.text

            confirmed_group = client.post(
                f"/api/v1/workbench/group-productions/{group_id}/confirm",
                params={"enterprise_id": str(owner_enterprise)},
                headers=owner_headers,
            )
            assert confirmed_group.status_code == 200, confirmed_group.text
            assert confirmed_group.json()["status"] == "confirmed"

            order = client.post(
                f"/api/v1/workbench/group-productions/{group_id}/participants/{participant_id}/orders",
                params={"enterprise_id": str(owner_enterprise)},
                headers=owner_headers,
                json={"order_quantity": 80},
            )
            assert order.status_code == 201, order.text
            order_id = order.json()["order_id"]

            progress_created = client.post(
                f"/api/v1/workbench/group-productions/{group_id}/progress",
                params={"enterprise_id": str(owner_enterprise)},
                headers=owner_headers,
                json={
                    "progress_code": "production",
                    "quantity_completed": 20,
                    "quantity_unit": "pieces",
                    "note": PROGRESS_NOTE,
                },
            )
            assert progress_created.status_code == 201, progress_created.text

            # --- List path ---
            owner_list = _list_items(client, owner_enterprise, owner_headers)
            owner_row = _find_group(owner_list, group_id)
            assert owner_row["notes"] == OWNER_NOTE
            _assert_no_creator(owner_row)

            owner_viewer_list = _list_items(client, owner_enterprise, owner_viewer_headers)
            assert _find_group(owner_viewer_list, group_id)["notes"] == OWNER_NOTE

            buyer_list = _list_items(client, buyer_enterprise, buyer_headers)
            buyer_row = _find_group(buyer_list, group_id)
            assert buyer_row["notes"] is None
            _assert_no_creator(buyer_row)
            assert buyer_row["title"] == "G5 disclosure group production"

            buyer_viewer_list = _list_items(client, buyer_enterprise, buyer_viewer_headers)
            assert _find_group(buyer_viewer_list, group_id)["notes"] is None

            reader_list = _list_items(client, reader_enterprise, reader_headers)
            reader_row = _find_group(reader_list, group_id)
            assert reader_row["notes"] is None
            _assert_no_creator(reader_row)
            assert float(reader_row["target_quantity"]) == 100

            reader_viewer_list = _list_items(client, reader_enterprise, reader_viewer_headers)
            assert _find_group(reader_viewer_list, group_id)["notes"] is None

            # --- Detail path ---
            owner_detail = _detail(client, group_id, owner_enterprise, owner_headers)
            assert owner_detail["notes"] == OWNER_NOTE
            assert owner_detail["progress"][0]["note"] == PROGRESS_NOTE
            _assert_no_creator(owner_detail)

            owner_viewer_detail = _detail(
                client, group_id, owner_enterprise, owner_viewer_headers
            )
            assert owner_viewer_detail["notes"] == OWNER_NOTE
            assert owner_viewer_detail["progress"][0]["note"] == PROGRESS_NOTE

            buyer_detail = _detail(client, group_id, buyer_enterprise, buyer_headers)
            assert buyer_detail["notes"] is None
            assert buyer_detail["progress"][0]["note"] is None
            assert buyer_detail["progress"][0]["progress_code"] == "production"
            assert float(buyer_detail["progress"][0]["quantity_completed"]) == 20
            assert buyer_detail["progress"][0]["quantity_unit"] == "pieces"
            assert buyer_detail["my_participation"]["participant_id"] == participant_id
            _assert_no_creator(buyer_detail)

            buyer_viewer_detail = _detail(
                client, group_id, buyer_enterprise, buyer_viewer_headers
            )
            assert buyer_viewer_detail["notes"] is None
            assert buyer_viewer_detail["progress"][0]["note"] is None

            reader_detail = _detail(client, group_id, reader_enterprise, reader_headers)
            assert reader_detail["notes"] is None
            assert reader_detail["progress"][0]["note"] is None
            assert float(reader_detail["target_quantity"]) == 100
            assert reader_detail["my_participation"] is None
            _assert_no_creator(reader_detail)

            reader_viewer_detail = _detail(
                client, group_id, reader_enterprise, reader_viewer_headers
            )
            assert reader_viewer_detail["notes"] is None
            assert reader_viewer_detail["progress"][0]["note"] is None

            # --- Progress path ---
            owner_progress = _progress(client, group_id, owner_enterprise, owner_headers)
            assert owner_progress[0]["note"] == PROGRESS_NOTE

            owner_viewer_progress = _progress(
                client, group_id, owner_enterprise, owner_viewer_headers
            )
            assert owner_viewer_progress[0]["note"] == PROGRESS_NOTE

            buyer_progress = _progress(client, group_id, buyer_enterprise, buyer_headers)
            assert buyer_progress[0]["note"] is None
            assert buyer_progress[0]["progress_code"] == "production"
            assert float(buyer_progress[0]["quantity_completed"]) == 20
            assert buyer_progress[0]["quantity_unit"] == "pieces"
            assert buyer_progress[0]["created_at"]

            buyer_viewer_progress = _progress(
                client, group_id, buyer_enterprise, buyer_viewer_headers
            )
            assert buyer_viewer_progress[0]["note"] is None

            reader_progress = _progress(client, group_id, reader_enterprise, reader_headers)
            assert reader_progress[0]["note"] is None
            reader_viewer_progress = _progress(
                client, group_id, reader_enterprise, reader_viewer_headers
            )
            assert reader_viewer_progress[0]["note"] is None

            # --- Participant notes and orders boundaries ---
            owner_participants = client.get(
                f"/api/v1/workbench/group-productions/{group_id}/participants",
                params={"enterprise_id": str(owner_enterprise)},
                headers=owner_headers,
            )
            assert owner_participants.status_code == 200, owner_participants.text
            assert owner_participants.json()["items"][0]["note"] == BUYER_NOTE

            for headers, enterprise_id in (
                (buyer_headers, buyer_enterprise),
                (reader_headers, reader_enterprise),
            ):
                forbidden_participants = client.get(
                    f"/api/v1/workbench/group-productions/{group_id}/participants",
                    params={"enterprise_id": str(enterprise_id)},
                    headers=headers,
                )
                assert forbidden_participants.status_code == 404

            owner_orders = client.get(
                f"/api/v1/workbench/group-productions/{group_id}/orders",
                params={"enterprise_id": str(owner_enterprise)},
                headers=owner_headers,
            )
            assert owner_orders.status_code == 200
            assert len(owner_orders.json()["items"]) == 1
            assert owner_orders.json()["items"][0]["order_id"] == order_id

            buyer_orders = client.get(
                f"/api/v1/workbench/group-productions/{group_id}/orders",
                params={"enterprise_id": str(buyer_enterprise)},
                headers=buyer_headers,
            )
            assert buyer_orders.status_code == 200
            assert len(buyer_orders.json()["items"]) == 1

            reader_orders = client.get(
                f"/api/v1/workbench/group-productions/{group_id}/orders",
                params={"enterprise_id": str(reader_enterprise)},
                headers=reader_headers,
            )
            assert reader_orders.status_code == 200
            assert reader_orders.json()["items"] == []

            # --- Viewer write denial ---
            viewer_patch = client.patch(
                f"/api/v1/workbench/group-productions/{group_id}",
                params={"enterprise_id": str(owner_enterprise)},
                headers=owner_viewer_headers,
                json={"title": "viewer should not write"},
            )
            assert viewer_patch.status_code == 403

            viewer_progress = client.post(
                f"/api/v1/workbench/group-productions/{group_id}/progress",
                params={"enterprise_id": str(buyer_enterprise)},
                headers=buyer_viewer_headers,
                json={"progress_code": "production", "quantity_completed": 1},
            )
            assert viewer_progress.status_code == 403

            # --- Cross-tenant, no membership and anonymous ---
            reader_cross_tenant = client.get(
                "/api/v1/workbench/group-productions",
                params={"enterprise_id": str(owner_enterprise)},
                headers=reader_headers,
            )
            assert reader_cross_tenant.status_code == 403

            outsider_list = client.get(
                "/api/v1/workbench/group-productions",
                params={"enterprise_id": str(owner_enterprise)},
                headers=outsider_headers,
            )
            assert outsider_list.status_code == 403

            for path in (
                f"/api/v1/workbench/group-productions/{group_id}",
                f"/api/v1/workbench/group-productions/{group_id}/progress",
            ):
                anonymous = client.get(
                    path,
                    params={"enterprise_id": str(owner_enterprise)},
                )
                assert anonymous.status_code == 401

                outsider = client.get(
                    path,
                    params={"enterprise_id": str(owner_enterprise)},
                    headers=outsider_headers,
                )
                assert outsider.status_code == 403
    finally:
        try:
            with engine.begin() as connection:
                _assert_connected_database(connection, test_url)
                if group_id:
                    connection.execute(
                        text(
                            "DELETE FROM group_production_progress "
                            "WHERE group_production_id = CAST(:id AS uuid)"
                        ),
                        {"id": group_id},
                    )
                    connection.execute(
                        text(
                            "DELETE FROM group_production_order "
                            "WHERE group_production_id = CAST(:id AS uuid)"
                        ),
                        {"id": group_id},
                    )
                    connection.execute(
                        text(
                            "DELETE FROM group_production_participant "
                            "WHERE group_production_id = CAST(:id AS uuid)"
                        ),
                        {"id": group_id},
                    )
                    connection.execute(
                        text("DELETE FROM group_production WHERE id = CAST(:id AS uuid)"),
                        {"id": group_id},
                    )
                if product_id:
                    connection.execute(
                        text("DELETE FROM product_factory_relation WHERE product_id = CAST(:id AS uuid)"),
                        {"id": str(product_id)},
                    )
                    connection.execute(
                        text("DELETE FROM product WHERE id = CAST(:id AS uuid)"),
                        {"id": str(product_id)},
                    )
                if factory_id:
                    connection.execute(
                        text(
                            "DELETE FROM enterprise_factory_relation "
                            "WHERE factory_profile_id = CAST(:id AS uuid)"
                        ),
                        {"id": str(factory_id)},
                    )
                    connection.execute(
                        text("DELETE FROM factory_profile WHERE id = CAST(:id AS uuid)"),
                        {"id": str(factory_id)},
                    )
                if enterprise_ids:
                    connection.execute(
                        text(
                            "DELETE FROM enterprise_membership "
                            "WHERE enterprise_id = ANY(CAST(:ids AS uuid[]))"
                        ),
                        {"ids": enterprise_ids},
                    )
                    connection.execute(
                        text("DELETE FROM enterprise WHERE id = ANY(CAST(:ids AS uuid[]))"),
                        {"ids": enterprise_ids},
                    )
                _delete_test_accounts(
                    connection, test_subjects, get_settings().oidc_provider_id
                )
                if before_accounts is not None:
                    after_accounts = connection.execute(
                        text("SELECT count(*) FROM user_account")
                    ).scalar_one()
                    after_enterprises = connection.execute(
                        text("SELECT count(*) FROM enterprise")
                    ).scalar_one()
                    assert after_accounts == before_accounts
                    assert after_enterprises == before_enterprises
        finally:
            engine.dispose()
