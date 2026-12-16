"""Field-level validation for supplier application step payloads.

These checks validate the structure and minimum completeness of a declaration,
not the truth of the submitted information. Evidence review remains a separate
operator workflow.
"""
from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any


def _has_text(value: Any) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _has_items(value: Any) -> bool:
    return isinstance(value, list) and len(value) > 0


def _number(value: Any) -> Decimal | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        parsed = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return parsed if parsed.is_finite() else None


def _required_text(item: dict[str, Any], *keys: str) -> bool:
    return any(_has_text(item.get(key)) for key in keys)


def _validate_date(value: Any, field_name: str) -> date:
    if not isinstance(value, str):
        raise ValueError(f"{field_name} must be an ISO date")  # noqa: TRY004
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{field_name} must be an ISO date") from exc


def validate_completed_step(step_code: str, payload: dict[str, Any]) -> None:
    """Reject a step marked complete when its minimum structured declaration is absent."""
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

    if not any(_has_text(payload.get(key)) or _has_items(payload.get(key)) for key in accepted):
        raise ValueError(
            f"{step_code}: provide at least one meaningful field: " + ", ".join(accepted)
        )

    if step_code == "enterprise":
        name = next((payload.get(key) for key in accepted if _has_text(payload.get(key))), None)
        country = payload.get("country_code")
        if not name or not isinstance(country, str) or len(country.strip()) != 2 or not country.strip().isalpha():
            raise ValueError("enterprise: legal name and two-letter country_code are required")

    if step_code == "factory":
        name = next((payload.get(key) for key in accepted if _has_text(payload.get(key))), None)
        country = payload.get("country_code")
        if not name:
            raise ValueError("factory: profile_name is required")
        if not isinstance(country, str) or len(country.strip()) != 2 or not country.strip().isalpha():
            raise ValueError("factory: two-letter country_code is required")
        if not _has_text(payload.get("city")) or not _has_text(payload.get("address_line")):
            raise ValueError("factory: city and address_line are required")

    if step_code == "products":
        items = payload.get("products", payload.get("product_items"))
        if not isinstance(items, list) or not items:
            raise ValueError("products: add at least one product")
        for index, item in enumerate(items, start=1):
            if not isinstance(item, dict):
                raise ValueError("products: each product must be an object")  # noqa: TRY004
            if not _required_text(item, "product_name", "name", "title"):
                raise ValueError(f"products: item {index} requires a product name")
            if not _required_text(item, "production_factory_name", "actual_factory_name", "factory_name"):
                raise ValueError(f"products: item {index} requires its actual production factory")

    if step_code == "equipment_capacity":
        equipment = payload.get("equipment", payload.get("equipment_items", []))
        capacity_records = payload.get("capacity_records", [])
        processes = payload.get("processes", [])
        if not any(_has_items(value) for value in (equipment, capacity_records, processes)):
            raise ValueError("equipment_capacity: provide at least one equipment or capacity record")

        if _has_items(equipment):
            for index, item in enumerate(equipment, start=1):
                if not isinstance(item, dict):
                    raise ValueError("equipment_capacity: each equipment entry must be an object")  # noqa: TRY004
                if not _required_text(item, "equipment_name", "name"):
                    raise ValueError(f"equipment_capacity: equipment item {index} requires a name")
                if not _has_text(item.get("equipment_category")):
                    raise ValueError(f"equipment_capacity: equipment item {index} requires a category")
                quantity = _number(item.get("quantity"))
                if quantity is None or quantity <= 0:
                    raise ValueError(f"equipment_capacity: equipment item {index} quantity must be greater than zero")
                if item.get("equipment_status", "unknown") not in {"in_use", "idle", "stopped", "unknown"}:
                    raise ValueError(f"equipment_capacity: equipment item {index} has an invalid status")
                if item.get("equipment_source", "unknown") not in {"owned", "leased", "partner_provided", "unknown"}:
                    raise ValueError(f"equipment_capacity: equipment item {index} has an invalid source")

        if _has_items(capacity_records):
            for index, item in enumerate(capacity_records, start=1):
                if not isinstance(item, dict):
                    raise ValueError("equipment_capacity: each capacity record must be an object")  # noqa: TRY004
                quantity = _number(item.get("quantity"))
                if quantity is None or quantity < 0:
                    raise ValueError(f"equipment_capacity: capacity record {index} quantity must be zero or greater")
                if not _has_text(item.get("quantity_unit")):
                    raise ValueError(f"equipment_capacity: capacity record {index} requires a unit")
                if item.get("period_type") not in {"day", "month", "year", "period"}:
                    raise ValueError(f"equipment_capacity: capacity record {index} has an invalid period type")
                _validate_date(item.get("statistic_date"), f"capacity record {index} statistic_date")
                if item.get("capacity_type", "normal") not in {"normal", "actual_output"}:
                    raise ValueError(f"equipment_capacity: capacity record {index} has an invalid type")
                start = item.get("period_start")
                end = item.get("period_end")
                if start and end and _validate_date(end, f"capacity record {index} period_end") < _validate_date(start, f"capacity record {index} period_start"):
                    raise ValueError(f"equipment_capacity: capacity record {index} period_end precedes period_start")
