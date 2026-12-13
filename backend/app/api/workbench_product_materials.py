from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.workbench_product_configuration import _claim_product_version
from app.api.workbench_products import _membership_role, _require_writer
from app.core.auth import get_current_account
from app.db.session import get_db_session

MAX_MATERIALS = 50

router = APIRouter(prefix="/workbench/products", tags=["workbench-products"])


class MaterialInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    material_name: str = Field(min_length=1, max_length=160)
    material_role: Literal["main", "auxiliary"]
    note: str | None = Field(default=None, max_length=500)

    @field_validator("material_name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("material_name cannot be blank")
        return normalized

    @field_validator("note")
    @classmethod
    def normalize_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None


class ProductMaterialsUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    expected_configuration_version: int = Field(ge=1)
    materials: list[MaterialInput] = Field(
        default_factory=list, max_length=MAX_MATERIALS
    )

    @field_validator("materials")
    @classmethod
    def reject_exact_duplicates(
        cls, materials: list[MaterialInput]
    ) -> list[MaterialInput]:
        seen: set[tuple[str, str, str | None]] = set()
        for item in materials:
            key = (item.material_name, item.material_role, item.note)
            if key in seen:
                raise ValueError("Duplicate material entries are not allowed")
            seen.add(key)
        return materials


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


async def _load_materials(
    session: AsyncSession,
    product_id: UUID,
) -> list[dict[str, Any]]:
    result = await session.execute(
        text(
            """
            SELECT id::text AS material_id,
                   material_name,
                   material_role,
                   note,
                   sort_order,
                   source_kind,
                   disclosure_scope,
                   created_at,
                   updated_at
            FROM product_material
            WHERE product_id = :product_id
            ORDER BY sort_order, lower(material_name), id
            """
        ),
        {"product_id": product_id},
    )
    return [dict(row) for row in result.mappings().all()]


@router.get("/{product_id}/materials")
async def list_product_materials(
    product_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _membership_role(session, account["id"], enterprise_id)
    await _ensure_product(session, enterprise_id, product_id)
    return {"items": await _load_materials(session, product_id)}


@router.put("/{product_id}/materials")
async def replace_product_materials(
    product_id: UUID,
    payload: ProductMaterialsUpdate,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], payload.enterprise_id)
    await _ensure_product(session, payload.enterprise_id, product_id)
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
            text("DELETE FROM product_material WHERE product_id = :product_id"),
            {"product_id": product_id},
        )
        for index, material in enumerate(payload.materials):
            await session.execute(
                text(
                    """
                    INSERT INTO product_material
                        (product_id, material_name, material_role, note, sort_order)
                    VALUES
                        (:product_id, :material_name, :material_role, :note, :sort_order)
                    """
                ),
                {
                    "product_id": product_id,
                    "material_name": material.material_name,
                    "material_role": material.material_role,
                    "note": material.note,
                    "sort_order": index,
                },
            )
    return {
        "items": await _load_materials(session, product_id),
        "configuration_version": claimed["configuration_version"],
        "updated_at": claimed["updated_at"],
    }
