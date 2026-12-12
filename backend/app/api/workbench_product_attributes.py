import json
from decimal import Decimal, InvalidOperation
from typing import Annotated, Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.workbench_product_configuration import _claim_product_version
from app.api.workbench_products import _membership_role, _require_writer
from app.core.auth import get_current_account
from app.db.session import get_db_session

NOMI_SCHEME_CODE = "NOMI"
NOMI_SCHEME_VERSION = "v1"
MAX_ATTRIBUTE_VALUES = 200

categories_router = APIRouter(
    prefix="/workbench/product-categories",
    tags=["workbench-product-taxonomy"],
)
attributes_router = APIRouter(
    prefix="/workbench/products",
    tags=["workbench-product-taxonomy"],
)


class AttributeValueInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    attribute_code: str = Field(min_length=1, max_length=80)
    value: Any = None
    model_id: UUID | None = None
    variant_id: UUID | None = None

    @field_validator("attribute_code")
    @classmethod
    def normalize_code(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("attribute_code cannot be blank")
        return normalized


class ProductAttributeUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    expected_configuration_version: int = Field(ge=1)
    values: list[AttributeValueInput] = Field(
        default_factory=list, max_length=MAX_ATTRIBUTE_VALUES
    )

    @field_validator("values")
    @classmethod
    def reject_duplicate_codes(
        cls, values: list[AttributeValueInput]
    ) -> list[AttributeValueInput]:
        codes = [item.attribute_code for item in values]
        if len(codes) != len(set(codes)):
            raise ValueError("Duplicate attribute codes are not allowed")
        for item in values:
            if item.model_id is not None or item.variant_id is not None:
                raise ValueError(
                    "Model and variant attribute values are not supported in this release"
                )
        return values


async def _ensure_product(
    session: AsyncSession,
    enterprise_id: UUID,
    product_id: UUID,
) -> None:
    result = await session.execute(
        text("SELECT 1 FROM product WHERE id = :product_id AND enterprise_id = :enterprise_id"),
        {"product_id": product_id, "enterprise_id": enterprise_id},
    )
    if result.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="Product not found for this enterprise")


async def _primary_category_id(session: AsyncSession, product_id: UUID) -> UUID | None:
    result = await session.execute(
        text(
            """
            SELECT category_id
            FROM product_gnb_category
            WHERE product_id = :product_id AND is_primary = TRUE
            """
        ),
        {"product_id": product_id},
    )
    return result.scalar_one_or_none()


async def _resolve_template(
    session: AsyncSession,
    category_id: UUID,
) -> dict[str, Any] | None:
    """Find the nearest published template on the category or its ancestors.

    Returns the template-owning category, its code and the highest valid
    template version. A child category without its own template inherits the
    parent's template (PR #18 §5.2); the response keeps ``inherited`` explicit.
    """
    result = await session.execute(
        text(
            """
            WITH RECURSIVE chain AS (
                SELECT id, parent_id, category_code, 0 AS depth
                FROM gnb_product_category
                WHERE id = :category_id
                  AND scheme_code = :scheme_code
                  AND scheme_version = :scheme_version
                  AND is_active = TRUE
                UNION ALL
                SELECT parent.id, parent.parent_id, parent.category_code, chain.depth + 1
                FROM gnb_product_category parent
                JOIN chain ON chain.parent_id = parent.id
                WHERE parent.scheme_code = :scheme_code
                  AND parent.scheme_version = :scheme_version
                  AND parent.is_active = TRUE
                  AND chain.depth < 20
            )
            SELECT chain.id::text AS template_category_id,
                   chain.category_code AS template_category_code,
                   chain.depth,
                   template.template_version
            FROM chain
            JOIN LATERAL (
                SELECT template_version
                FROM product_category_attribute
                WHERE category_id = chain.id
                  AND (valid_to IS NULL OR valid_to >= CURRENT_DATE)
                  AND (valid_from IS NULL OR valid_from <= CURRENT_DATE)
                ORDER BY template_version DESC
                LIMIT 1
            ) template ON TRUE
            ORDER BY chain.depth
            LIMIT 1
            """
        ),
        {
            "category_id": category_id,
            "scheme_code": NOMI_SCHEME_CODE,
            "scheme_version": NOMI_SCHEME_VERSION,
        },
    )
    row = result.mappings().one_or_none()
    return dict(row) if row is not None else None


async def _load_template_definitions(
    session: AsyncSession,
    template_category_id: UUID,
    template_version: int,
) -> list[dict[str, Any]]:
    result = await session.execute(
        text(
            """
            SELECT definition.id::text AS attribute_definition_id,
                   definition.attribute_code,
                   definition.data_type,
                   definition.default_label,
                   definition.description,
                   definition.unit_dimension,
                   template.template_version,
                   template.is_required,
                   template.is_searchable,
                   template.is_filterable,
                   template.sort_order,
                   template.validation_config,
                   template.default_unit_code
            FROM product_category_attribute template
            JOIN product_attribute_definition definition
              ON definition.id = template.attribute_definition_id
            WHERE template.category_id = :category_id
              AND template.template_version = :template_version
              AND definition.is_active = TRUE
            ORDER BY template.sort_order, definition.attribute_code
            """
        ),
        {
            "category_id": template_category_id,
            "template_version": template_version,
        },
    )
    definitions = [dict(row) for row in result.mappings().all()]
    if not definitions:
        return []
    option_result = await session.execute(
        text(
            """
            SELECT option.attribute_definition_id::text AS attribute_definition_id,
                   option.option_code,
                   option.default_label
            FROM product_attribute_option option
            WHERE option.attribute_definition_id = ANY(
                      CAST(:definition_ids AS uuid[])
                  )
              AND option.is_active = TRUE
            ORDER BY option.sort_order, option.option_code
            """
        ),
        {"definition_ids": [row["attribute_definition_id"] for row in definitions]},
    )
    options: dict[str, list[dict[str, str]]] = {}
    for row in option_result.mappings().all():
        options.setdefault(row["attribute_definition_id"], []).append(
            {"value": row["option_code"], "label": row["default_label"]}
        )
    for definition in definitions:
        definition["options"] = options.get(definition["attribute_definition_id"], [])
    return definitions


def _as_decimal(raw: Any) -> Decimal:
    try:
        value = Decimal(str(raw).strip())
    except (InvalidOperation, ValueError):
        raise HTTPException(
            status_code=422, detail="Attribute value must be a valid number"
        ) from None
    if not value.is_finite():
        raise HTTPException(status_code=422, detail="Attribute value must be finite")
    return value


def _coerce_value(
    definition: dict[str, Any],
    raw: Any,
) -> tuple[str, Any] | None:
    data_type = definition["data_type"]
    label = definition["default_label"]
    if raw is None:
        return None
    if isinstance(raw, str) and not raw.strip():
        return None

    if data_type == "text":
        text_value = str(raw).strip()
        max_length = int(definition["validation_config"].get("max_length", 2000))
        if len(text_value) > max_length:
            raise HTTPException(
                status_code=422,
                detail=f"{label} exceeds the configured maximum length",
            )
        return ("value_text", text_value)

    if data_type == "structured":
        return ("value_json", raw)

    if data_type in {"decimal", "measurement", "integer"}:
        value = _as_decimal(raw)
        if data_type == "integer" and value != value.to_integral_value():
            raise HTTPException(
                status_code=422, detail=f"{label} must be an integer"
            )
        config = definition["validation_config"] or {}
        minimum = config.get("minimum")
        maximum = config.get("maximum")
        if minimum is not None and value < Decimal(str(minimum)):
            raise HTTPException(status_code=422, detail=f"{label} is below the minimum")
        if maximum is not None and value > Decimal(str(maximum)):
            raise HTTPException(status_code=422, detail=f"{label} is above the maximum")
        if data_type == "measurement" and not definition.get("default_unit_code"):
            raise HTTPException(
                status_code=422,
                detail=f"{label} has no configured unit",
            )
        return ("value_numeric", value)

    if data_type == "boolean":
        if isinstance(raw, bool):
            return ("value_boolean", raw)
        normalized = str(raw).strip().lower()
        if normalized in {"true", "false"}:
            return ("value_boolean", normalized == "true")
        raise HTTPException(status_code=422, detail=f"{label} must be true or false")

    if data_type == "single_select":
        code = str(raw).strip()
        allowed = {option["value"] for option in definition["options"]}
        if code not in allowed:
            raise HTTPException(
                status_code=422, detail=f"{label} must be one of the configured options"
            )
        return ("value_text", code)

    if data_type == "multi_select":
        items = (
            [str(item).strip() for item in raw]
            if isinstance(raw, list)
            else [part.strip() for part in str(raw).split(",")]
        )
        items = [item for item in items if item]
        if not items:
            return None
        allowed = {option["value"] for option in definition["options"]}
        if any(item not in allowed for item in items):
            raise HTTPException(
                status_code=422, detail=f"{label} contains an unknown option"
            )
        return ("value_json", items)

    if data_type == "range":
        if isinstance(raw, dict):
            minimum_raw, maximum_raw = raw.get("min"), raw.get("max")
        else:
            parts = str(raw).split("~")
            if len(parts) != 2:
                raise HTTPException(
                    status_code=422, detail=f"{label} must use the min~max format"
                )
            minimum_raw, maximum_raw = parts
        minimum = _as_decimal(minimum_raw)
        maximum = _as_decimal(maximum_raw)
        if maximum < minimum:
            raise HTTPException(
                status_code=422, detail=f"{label} maximum cannot be below its minimum"
            )
        return (
            "value_json",
            {"min": str(minimum), "max": str(maximum)},
        )

    raise HTTPException(status_code=422, detail=f"Unsupported attribute type {data_type}")


def _serialize_value(row: dict[str, Any]) -> Any:
    if row["value_text"] is not None:
        return row["value_text"]
    if row["value_numeric"] is not None:
        return format(Decimal(str(row["value_numeric"])).normalize(), "f")
    if row["value_boolean"] is not None:
        return row["value_boolean"]
    return row["value_json"]


@categories_router.get("/{category_id}/attributes")
async def get_category_attribute_template(
    category_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    template = await _resolve_template(session, category_id)
    if template is None:
        return {
            "category_id": str(category_id),
            "template_from_category_id": None,
            "template_from": None,
            "template_version": None,
            "inherited": False,
            "items": [],
        }
    template_category_id = UUID(template["template_category_id"])
    definitions = await _load_template_definitions(
        session, template_category_id, template["template_version"]
    )
    return {
        "category_id": str(category_id),
        "template_from_category_id": template["template_category_id"],
        "template_from": template["template_category_code"],
        "template_version": template["template_version"],
        "inherited": str(template_category_id) != str(category_id),
        "items": [
            {
                "attribute_code": row["attribute_code"],
                "label": row["default_label"],
                "data_type": row["data_type"],
                "required": row["is_required"],
                "unit": row["default_unit_code"],
                "options": row["options"],
                "description": row["description"],
                "sort_order": row["sort_order"],
            }
            for row in definitions
        ],
    }


@attributes_router.get("/{product_id}/attributes")
async def list_product_attributes(
    product_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _membership_role(session, account["id"], enterprise_id)
    await _ensure_product(session, enterprise_id, product_id)
    result = await session.execute(
        text(
            """
            SELECT value.id::text AS value_id,
                   definition.attribute_code,
                   definition.data_type,
                   definition.default_label,
                   value.template_version,
                   value.value_text,
                   value.value_numeric,
                   value.value_boolean,
                   value.value_json,
                   value.unit_code,
                   value.source_kind,
                   value.created_at,
                   value.updated_at
            FROM product_attribute_value value
            JOIN product_attribute_definition definition
              ON definition.id = value.attribute_definition_id
            WHERE value.product_id = :product_id
              AND value.model_id IS NULL
              AND value.variant_id IS NULL
            ORDER BY definition.attribute_code
            """
        ),
        {"product_id": product_id},
    )
    items = []
    for row in result.mappings().all():
        item = dict(row)
        item["value"] = _serialize_value(item)
        items.append(item)
    return {"items": items}


@attributes_router.put("/{product_id}/attributes")
async def replace_product_attributes(
    product_id: UUID,
    payload: ProductAttributeUpdate,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], payload.enterprise_id)
    await _ensure_product(session, payload.enterprise_id, product_id)
    primary_category_id = await _primary_category_id(session, product_id)
    if primary_category_id is None:
        raise HTTPException(
            status_code=422,
            detail="A confirmed NOMI primary category is required before saving attributes",
        )
    template = await _resolve_template(session, primary_category_id)
    if template is None:
        raise HTTPException(
            status_code=422,
            detail="No published attribute template exists for this product category",
        )
    template_category_id = UUID(template["template_category_id"])
    definitions = await _load_template_definitions(
        session, template_category_id, template["template_version"]
    )
    by_code = {row["attribute_code"]: row for row in definitions}

    await session.commit()
    async with session.begin():
        await _require_writer(session, account["id"], payload.enterprise_id)
        await _ensure_product(session, payload.enterprise_id, product_id)
        claimed = await _claim_product_version(
            session,
            product_id,
            payload.enterprise_id,
            payload.expected_configuration_version,
        )
        await session.execute(
            text(
                """
                DELETE FROM product_attribute_value
                WHERE product_id = :product_id
                  AND model_id IS NULL
                  AND variant_id IS NULL
                """
            ),
            {"product_id": product_id},
        )
        provided = {item.attribute_code: item for item in payload.values}
        unknown = sorted(set(provided) - set(by_code))
        if unknown:
            raise HTTPException(
                status_code=422,
                detail=f"Unknown attribute codes for this template: {', '.join(unknown)}",
            )
        for code, definition in by_code.items():
            item = provided.get(code)
            coerced = _coerce_value(definition, item.value) if item is not None else None
            if definition["is_required"] and coerced is None:
                raise HTTPException(
                    status_code=422,
                    detail=f"{definition['default_label']} is required",
                )
            if coerced is None:
                continue
            column, value = coerced
            if column == "value_json":
                value_sql = "CAST(:value AS jsonb)"
                value_param = json.dumps(value)
            else:
                value_sql = ":value"
                value_param = value
            await session.execute(
                text(
                    f"""
                    INSERT INTO product_attribute_value
                        (product_id, attribute_definition_id, template_version,
                         {column}, unit_code, source_kind)
                    VALUES
                        (:product_id, :attribute_definition_id, :template_version,
                         {value_sql}, :unit_code, 'enterprise_entered')
                    """
                ),
                {
                    "product_id": product_id,
                    "attribute_definition_id": definition["attribute_definition_id"],
                    "template_version": definition["template_version"],
                    "value": value_param,
                    "unit_code": (
                        definition["default_unit_code"]
                        if definition["data_type"] == "measurement"
                        else None
                    ),
                },
            )
    listed = await list_product_attributes(
        product_id, payload.enterprise_id, account, session
    )
    return {
        "items": listed["items"],
        "configuration_version": claimed["configuration_version"],
        "updated_at": claimed["updated_at"],
    }
