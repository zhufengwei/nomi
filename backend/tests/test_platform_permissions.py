import asyncio

import pytest
from fastapi import HTTPException

from app.core.platform_permissions import require_platform_permission


class FakeResult:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class FakeSession:
    def __init__(self, value):
        self.value = value
        self.statement = None
        self.params = None

    async def execute(self, statement, params):
        self.statement = str(statement)
        self.params = params
        return FakeResult(self.value)

    async def commit(self):
        return None


def test_platform_permission_accepts_current_global_grant():
    dependency = require_platform_permission("supplier_application.read")
    account = {"id": "6f3b65e2-90b1-4a7d-a4c0-c3cfe9d1c9af"}
    session = FakeSession(1)

    result = asyncio.run(dependency(session=session, account=account))

    assert result == account
    assert session.params["permission_code"] == "supplier_application.read"
    assert "upr.assignment_status = 'active'" in session.statement
    assert "upr.expires_at > now()" in session.statement
    assert "upr.scope_type = 'global'" in session.statement
    assert "r.role_status = 'active'" in session.statement


def test_platform_permission_denies_when_no_current_grant():
    dependency = require_platform_permission("supplier_application.decide")
    session = FakeSession(None)

    with pytest.raises(HTTPException) as error:
        asyncio.run(
            dependency(
                session=session,
                account={"id": "6f3b65e2-90b1-4a7d-a4c0-c3cfe9d1c9af"},
            )
        )

    assert error.value.status_code == 403


def test_platform_permission_never_uses_client_role_claims():
    dependency = require_platform_permission("platform_access.manage")
    session = FakeSession(None)
    account = {"id": "6f3b65e2-90b1-4a7d-a4c0-c3cfe9d1c9af", "role": "admin"}

    with pytest.raises(HTTPException):
        asyncio.run(dependency(session=session, account=account))
