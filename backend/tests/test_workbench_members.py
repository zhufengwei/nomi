from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import create_engine, text

from app.api.workbench_members import MemberInvitationCreate, MemberUpdate
from app.core.config import get_settings
from app.core.identity import VerifiedIdentity
from app.main import create_app


def test_member_management_routes_are_registered() -> None:
    paths = set(create_app().openapi()["paths"])
    assert "/api/v1/workbench/members" in paths
    assert "/api/v1/workbench/members/invitations" in paths
    assert "/api/v1/workbench/members/invitations/{membership_id}/revoke" in paths
    assert "/api/v1/workbench/member-invitations/{membership_id}/accept" in paths


def test_member_schemas_validate_email_and_update_intent() -> None:
    invite = MemberInvitationCreate(
        enterprise_id=uuid4(),
        email="  USER@Example.com ",
        membership_role="editor",
    )
    assert invite.email == "user@example.com"

    with pytest.raises(ValidationError):
        MemberInvitationCreate(
            enterprise_id=uuid4(),
            email="not-an-email",
        )

    with pytest.raises(ValidationError):
        MemberUpdate.model_validate({})


def test_enterprise_member_invitation_acceptance_and_owner_protection(monkeypatch) -> None:
    suffix = uuid4()
    subjects = {
        "member-owner-token": f"member-owner-{suffix}",
        "member-invitee-token": f"member-invitee-{suffix}",
        "member-outsider-token": f"member-outsider-{suffix}",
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
    engine = create_engine(get_settings().database_url.replace("+asyncpg", "+psycopg"))
    enterprise_id = None

    try:
        with TestClient(create_app()) as client:
            owner = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": "Bearer member-owner-token"},
            )
            invitee = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": "Bearer member-invitee-token"},
            )
            outsider = client.get(
                "/api/v1/auth/me",
                headers={"Authorization": "Bearer member-outsider-token"},
            )
            assert owner.status_code == invitee.status_code == outsider.status_code == 200
            owner_headers = {"Authorization": "Bearer member-owner-token"}
            invitee_headers = {"Authorization": "Bearer member-invitee-token"}
            outsider_headers = {"Authorization": "Bearer member-outsider-token"}

            with engine.begin() as connection:
                enterprise_id = connection.execute(
                    text(
                        """
                        INSERT INTO enterprise (legal_name, country_code)
                        VALUES ('Member Management Test Enterprise', 'CN')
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
                    {"account_id": owner.json()["id"], "enterprise_id": enterprise_id},
                )

            invitation = client.post(
                "/api/v1/workbench/members/invitations",
                headers=owner_headers,
                json={
                    "enterprise_id": str(enterprise_id),
                    "email": invitee.json()["email"],
                    "membership_role": "editor",
                },
            )
            assert invitation.status_code == 201, invitation.text
            membership_id = invitation.json()["membership_id"]
            assert invitation.json()["membership_status"] == "invited"

            my_invitations = client.get(
                "/api/v1/workbench/member-invitations",
                headers=invitee_headers,
            )
            assert my_invitations.status_code == 200
            assert len(my_invitations.json()["items"]) == 1

            wrong_account_accept = client.post(
                f"/api/v1/workbench/member-invitations/{membership_id}/accept",
                headers=outsider_headers,
            )
            assert wrong_account_accept.status_code == 404

            accepted = client.post(
                f"/api/v1/workbench/member-invitations/{membership_id}/accept",
                headers=invitee_headers,
            )
            assert accepted.status_code == 200, accepted.text
            assert accepted.json()["membership_status"] == "active"
            with engine.connect() as connection:
                actions = connection.execute(
                    text(
                        """
                        SELECT action FROM enterprise_membership_event
                        WHERE enterprise_id = :enterprise_id
                        ORDER BY occurred_at, id
                        """
                    ),
                    {"enterprise_id": enterprise_id},
                ).scalars().all()
            assert "invited" in actions
            assert "accepted" in actions

            members = client.get(
                "/api/v1/workbench/members",
                params={"enterprise_id": str(enterprise_id)},
                headers=owner_headers,
            )
            assert members.status_code == 200
            assert len(members.json()["items"]) == 2

            promoted = client.patch(
                f"/api/v1/workbench/members/{membership_id}",
                params={"enterprise_id": str(enterprise_id)},
                headers=owner_headers,
                json={"membership_role": "owner"},
            )
            assert promoted.status_code == 200, promoted.text
            assert promoted.json()["membership_role"] == "owner"

            owner_membership_id = next(
                item["membership_id"]
                for item in members.json()["items"]
                if item["user_account_id"] == owner.json()["id"]
            )
            owner_demoted = client.patch(
                f"/api/v1/workbench/members/{owner_membership_id}",
                params={"enterprise_id": str(enterprise_id)},
                headers=owner_headers,
                json={"membership_role": "admin"},
            )
            assert owner_demoted.status_code == 200, owner_demoted.text
            assert owner_demoted.json()["membership_role"] == "admin"

            last_owner_self_demote = client.patch(
                f"/api/v1/workbench/members/{membership_id}",
                params={"enterprise_id": str(enterprise_id)},
                headers=invitee_headers,
                json={"membership_role": "viewer"},
            )
            assert last_owner_self_demote.status_code == 409

            second_invitation = client.post(
                "/api/v1/workbench/members/invitations",
                headers=invitee_headers,
                json={
                    "enterprise_id": str(enterprise_id),
                    "email": outsider.json()["email"],
                    "membership_role": "viewer",
                },
            )
            assert second_invitation.status_code == 201, second_invitation.text
            revoked = client.post(
                f"/api/v1/workbench/members/invitations/{second_invitation.json()['membership_id']}/revoke",
                params={"enterprise_id": str(enterprise_id)},
                headers=invitee_headers,
            )
            assert revoked.status_code == 200, revoked.text
            assert revoked.json()["membership_status"] == "revoked"

            admin_cannot_manage_owner = client.patch(
                f"/api/v1/workbench/members/{membership_id}",
                params={"enterprise_id": str(enterprise_id)},
                headers=owner_headers,
                json={"membership_role": "viewer"},
            )
            assert admin_cannot_manage_owner.status_code == 403
    finally:
        if enterprise_id is not None:
            with engine.begin() as connection:
                connection.execute(
                    text("SELECT set_config('nomi.allow_owner_removal', 'on', true)")
                )
                connection.execute(
                    text("SELECT set_config('nomi.allow_event_removal', 'on', true)")
                )
                connection.execute(
                    text(
                        "DELETE FROM enterprise_membership_event WHERE enterprise_id = :enterprise_id"
                    ),
                    {"enterprise_id": enterprise_id},
                )
                connection.execute(
                    text("DELETE FROM enterprise_membership WHERE enterprise_id = :enterprise_id"),
                    {"enterprise_id": enterprise_id},
                )
                connection.execute(
                    text("DELETE FROM enterprise WHERE id = :enterprise_id"),
                    {"enterprise_id": enterprise_id},
                )
        engine.dispose()
