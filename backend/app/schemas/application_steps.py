"""Field-level validation for supplier application step payloads.

These checks validate a minimum meaningful declaration, not the truth of the
submitted information. Evidence review remains a separate operator workflow.
"""
from __future__ import annotations

from typing import Any


def _has_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _has_items(value: Any) -> bool:
    return isinstance(value, list) and len(value) > 0


def validate_completed_step(step_code: str, payload: dict[str, Any]) -> None:
    """Reject a step marked complete when its minimum declaration is absent."""
    if not isinstance(payload, dict) or not payload:
        raise ValueError(f"{step_code}: completed step requires a non-empty object")

    checks: dict[str, tuple[str, ...]] = {
        "enterprise": ("legal_name", "company_name", "enterprise_name"),
        "factory": ("profile_name", "factory_name", "name"),
        "products": ("products", "product_items"),
        "equipment_capacity": (
            "equipment", "equipment_items", "processes", "capacity_records",
        ),
        "quality_qualification": (
            "quality_description", "quality_management", "quality_systems",
            "qualifications", "certifications", "certificates",
        ),
        "site_media": (
            "site_description", "site_photos", "photos", "media", "attachments",
        ),
    }
    accepted = checks.get(step_code)
    if accepted is None:
        raise ValueError(f"Unsupported completed step: {step_code}")

    found = False
    for key in accepted:
        value = payload.get(key)
        if _has_text(value) or _has_items(value):
            found = True
            break
    if not found:
        raise ValueError(
            f"{step_code}: provide at least one meaningful field: "
            + ", ".join(accepted)
        )

    if step_code == "enterprise":
        name = next((payload.get(k) for k in accepted if _has_text(payload.get(k))), None)
        country = payload.get("country_code")
        if not name or not isinstance(country, str) or len(country.strip()) != 2:
            raise ValueError("enterprise: legal name and two-letter country_code are required")

    if step_code == "products":
        items = payload.get("products", payload.get("product_items"))
        if isinstance(items, list) and not items:
            raise ValueError("products: add at least one product")
        if isinstance(items, list) and any(not isinstance(item, dict) for item in items):
            raise ValueError("products: each product must be an object")
        if isinstance(items, list) and any(
            not any(_has_text(item.get(k)) for k in ("product_name", "name", "title"))
            for item in items
        ):
            raise ValueError("products: each product requires a product_name, name, or title")

    if step_code == "equipment_capacity":
        items = next(
            (payload.get(k) for k in ("equipment", "equipment_items", "processes", "capacity_records")
             if isinstance(payload.get(k), list)),
            None,
        )
        if items is not None and any(not isinstance(item, dict) for item in items):
            raise ValueError("equipment_capacity: each item must be an object")
