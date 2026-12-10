from __future__ import annotations

import pytest

from app.schemas.application_steps import validate_completed_step


@pytest.mark.parametrize(
    ("step_code", "payload"),
    [
        ("enterprise", {}),
        ("enterprise", {"legal_name": "Nomi Manufacturing"}),
        ("factory", {"description": "A factory"}),
        ("products", {"products": []}),
        ("products", {"products": [{"model": "A-1"}]}),
        ("equipment_capacity", {"notes": "We have machines"}),
        ("quality_qualification", {"reviewed": True}),
        ("site_media", {"reviewed": True}),
    ],
)
def test_completed_step_rejects_missing_minimum_declaration(step_code, payload):
    with pytest.raises(ValueError):
        validate_completed_step(step_code, payload)


@pytest.mark.parametrize(
    ("step_code", "payload"),
    [
        ("enterprise", {"legal_name": "Nomi Manufacturing", "country_code": "CN"}),
        ("factory", {"profile_name": "Huzhou Production Site"}),
        ("products", {"products": [{"product_name": "Precision shaft"}]}),
        ("equipment_capacity", {"equipment": [{"equipment_name": "CNC lathe"}]}),
        ("quality_qualification", {"quality_description": "Incoming and final inspection"}),
        ("site_media", {"site_description": "Main workshop and production floor"}),
    ],
)
def test_completed_step_accepts_minimum_meaningful_declaration(step_code, payload):
    validate_completed_step(step_code, payload)
