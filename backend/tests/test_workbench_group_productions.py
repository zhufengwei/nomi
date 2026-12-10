from datetime import datetime
from decimal import Decimal
from uuid import uuid4

import pytest
from pydantic import ValidationError

from app.api.workbench_group_productions import (
    GroupParticipantCreate,
    GroupProductionCreate,
    GroupProgressCreate,
    GroupProductionUpdate,
)
from app.main import create_app


def valid_group_payload() -> dict:
    return {
        "enterprise_id": uuid4(),
        "factory_profile_id": uuid4(),
        "product_id": uuid4(),
        "title": "Joint production run",
        "target_quantity": Decimal("1000"),
        "minimum_quantity": Decimal("200"),
        "quantity_unit": "pieces",
        "visibility_scope": "platform",
    }


def test_group_production_create_normalizes_required_text() -> None:
    payload = valid_group_payload()
    payload["title"] = "  Joint production run  "
    payload["quantity_unit"] = " pieces "
    parsed = GroupProductionCreate.model_validate(payload)

    assert parsed.title == "Joint production run"
    assert parsed.quantity_unit == "pieces"
    assert parsed.minimum_quantity == Decimal("200")


def test_group_production_create_rejects_invalid_quantity_range() -> None:
    payload = valid_group_payload()
    payload["minimum_quantity"] = Decimal("1200")

    with pytest.raises(ValidationError):
        GroupProductionCreate.model_validate(payload)


def test_group_production_variant_requires_model() -> None:
    payload = valid_group_payload()
    payload["variant_id"] = uuid4()

    with pytest.raises(ValidationError):
        GroupProductionCreate.model_validate(payload)


def test_group_production_create_requires_timezone_aware_cutoff() -> None:
    payload = valid_group_payload()
    payload["cutoff_at"] = datetime(2027, 1, 1, 10, 0)

    with pytest.raises(ValidationError):
        GroupProductionCreate.model_validate(payload)


def test_group_participant_rejects_client_supplied_tenant_identity() -> None:
    with pytest.raises(ValidationError):
        GroupParticipantCreate.model_validate(
            {
                "buyer_enterprise_id": str(uuid4()),
                "requested_quantity": 20,
                "quantity_unit": "pieces",
            }
        )


def test_group_update_rejects_explicit_null_for_required_fields() -> None:
    with pytest.raises(ValidationError):
        GroupProductionUpdate.model_validate({"title": None})

    with pytest.raises(ValidationError):
        GroupProductionUpdate.model_validate({"visibility_scope": None})


def test_group_progress_only_accepts_database_codes() -> None:
    parsed = GroupProgressCreate.model_validate(
        {"progress_code": "quality_check", "quantity_completed": 50}
    )
    assert parsed.progress_code == "quality_check"

    with pytest.raises(ValidationError):
        GroupProgressCreate.model_validate({"progress_code": "inspection_passed"})


def test_group_production_routes_are_registered() -> None:
    app = create_app()
    paths = {route.path for route in app.routes}

    assert "/api/v1/workbench/group-productions" in paths
    assert "/api/v1/workbench/group-productions/{group_id}/participants" in paths
    assert "/api/v1/workbench/group-productions/{group_id}/progress" in paths
    assert "/api/v1/workbench/group-productions/{group_id}/orders" in paths
    assert "/api/v1/workbench/group-productions/{group_id}/confirm" in paths
    assert "/api/v1/workbench/group-productions/{group_id}/start-production" in paths
    assert "/api/v1/workbench/group-productions/{group_id}/complete" in paths
