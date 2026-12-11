import json
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_account
from app.db.session import get_db_session

router = APIRouter(
    prefix="/workbench/group-productions",
    tags=["factory-workbench-group-productions"],
)

WRITER_ROLES = {"owner", "admin", "editor"}
class GroupProductionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    factory_profile_id: UUID
    product_id: UUID
    model_id: UUID | None = None
    variant_id: UUID | None = None
    title: str = Field(min_length=1, max_length=240)
    target_quantity: Decimal = Field(gt=0)
    minimum_quantity: Decimal = Field(gt=0)
    quantity_unit: str = Field(min_length=1, max_length=48)
    visibility_scope: Literal["private", "platform"] = "platform"
    cutoff_at: datetime | None = None
    expected_delivery_date: date | None = None
    notes: str | None = None

    @field_validator("title", "quantity_unit")
    @classmethod
    def normalize_required_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("This field cannot contain only whitespace")
        return normalized

    @model_validator(mode="after")
    def validate_quantities_and_dates(self):
        if self.minimum_quantity > self.target_quantity:
            raise ValueError("minimum_quantity cannot exceed target_quantity")
        if self.variant_id is not None and self.model_id is None:
            raise ValueError("variant_id requires model_id")
        if self.cutoff_at is not None and self.cutoff_at.tzinfo is None:
            raise ValueError("cutoff_at must include a timezone")
        return self


class GroupProductionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=240)
    target_quantity: Decimal | None = Field(default=None, gt=0)
    minimum_quantity: Decimal | None = Field(default=None, gt=0)
    quantity_unit: str | None = Field(default=None, min_length=1, max_length=48)
    visibility_scope: Literal["private", "platform"] | None = None
    cutoff_at: datetime | None = None
    expected_delivery_date: date | None = None
    notes: str | None = None

    @field_validator("title", "quantity_unit")
    @classmethod
    def normalize_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("This field cannot contain only whitespace")
        return normalized

    @model_validator(mode="after")
    def validate_explicit_nulls_and_cutoff(self):
        for field in (
            "title",
            "target_quantity",
            "minimum_quantity",
            "quantity_unit",
            "visibility_scope",
        ):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        if self.cutoff_at is not None and self.cutoff_at.tzinfo is None:
            raise ValueError("cutoff_at must include a timezone")
        return self


class GroupParticipantCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requested_quantity: Decimal = Field(gt=0)
    quantity_unit: str = Field(min_length=1, max_length=48)
    note: str | None = Field(default=None, max_length=1000)

    @field_validator("quantity_unit")
    @classmethod
    def normalize_unit(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("quantity_unit cannot be blank")
        return normalized


class GroupProgressCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    progress_code: Literal[
        "planning",
        "material_preparation",
        "production",
        "quality_check",
        "ready_to_ship",
        "shipped",
        "completed",
    ]
    quantity_completed: Decimal | None = Field(default=None, ge=0)
    quantity_unit: str | None = Field(default=None, min_length=1, max_length=48)
    note: str | None = Field(default=None, max_length=2000)

    @field_validator("quantity_unit")
    @classmethod
    def normalize_progress_unit(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        if not normalized:
            raise ValueError("quantity_unit cannot be blank")
        return normalized


class GroupOrderCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    order_quantity: Decimal = Field(gt=0)


async def _membership_role(
    session: AsyncSession,
    account_id: str,
    enterprise_id: UUID,
) -> str:
    result = await session.execute(
        text(
            """
            SELECT membership_role
            FROM enterprise_membership
            WHERE user_account_id = CAST(:account_id AS uuid)
              AND enterprise_id = :enterprise_id
              AND membership_status = 'active'
            """
        ),
        {"account_id": account_id, "enterprise_id": enterprise_id},
    )
    role = result.scalar_one_or_none()
    if role is None:
        raise HTTPException(status_code=403, detail="Active enterprise membership required")
    return role


async def _require_writer(
    session: AsyncSession,
    account_id: str,
    enterprise_id: UUID,
) -> None:
    role = await _membership_role(session, account_id, enterprise_id)
    if role not in WRITER_ROLES:
        raise HTTPException(status_code=403, detail="Enterprise editor membership required")


async def _get_visible_group(
    session: AsyncSession,
    group_id: UUID,
    enterprise_id: UUID,
) -> dict[str, Any]:
    result = await session.execute(
        text(
            """
            SELECT gp.id::text AS group_production_id, gp.enterprise_id::text AS enterprise_id,
                   gp.factory_profile_id::text AS factory_profile_id,
                   gp.product_id::text AS product_id, gp.model_id::text AS model_id,
                   gp.variant_id::text AS variant_id, gp.title, gp.product_name_snapshot,
                   gp.model_code_snapshot, gp.variant_name_snapshot, gp.target_quantity,
                   gp.minimum_quantity, gp.quantity_unit, gp.visibility_scope,
                   (SELECT COALESCE(sum(p.requested_quantity), 0)
                    FROM group_production_participant p
                    WHERE p.group_production_id = gp.id AND p.status = 'confirmed')
                    AS confirmed_quantity,
                   gp.cutoff_at, gp.expected_delivery_date, gp.status,
                   CASE WHEN gp.enterprise_id = :enterprise_id
                        THEN gp.notes ELSE NULL END AS notes,
                   gp.created_at, gp.updated_at,
                   EXISTS (
                       SELECT 1 FROM group_production_participant participant
                       WHERE participant.group_production_id = gp.id
                         AND participant.buyer_enterprise_id = :enterprise_id
                   ) AS is_participant
            FROM group_production gp
            WHERE gp.id = :group_id
              AND (
                    gp.enterprise_id = :enterprise_id
                    OR (
                        gp.visibility_scope = 'platform'
                        AND gp.status IN (
                            'open', 'target_reached', 'confirmed', 'in_production', 'completed'
                        )
                    )
                    OR EXISTS (
                        SELECT 1 FROM group_production_participant participant
                        WHERE participant.group_production_id = gp.id
                          AND participant.buyer_enterprise_id = :enterprise_id
                    )
              )
            """
        ),
        {"group_id": group_id, "enterprise_id": enterprise_id},
    )
    row = result.mappings().one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Group production not found")
    return dict(row)


async def _require_owner_writer(
    session: AsyncSession,
    account_id: str,
    group_id: UUID,
    enterprise_id: UUID,
) -> dict[str, Any]:
    await _require_writer(session, account_id, enterprise_id)
    result = await session.execute(
        text(
            """
            SELECT id::text AS group_production_id, enterprise_id::text AS enterprise_id,
                   factory_profile_id::text AS factory_profile_id,
                   product_id::text AS product_id, model_id::text AS model_id,
                   variant_id::text AS variant_id, title, product_name_snapshot,
                   model_code_snapshot, variant_name_snapshot, target_quantity,
                   minimum_quantity, quantity_unit, visibility_scope, cutoff_at,
                   expected_delivery_date, status, notes, created_at, updated_at
            FROM group_production
            WHERE id = :group_id AND enterprise_id = :enterprise_id
            """
        ),
        {"group_id": group_id, "enterprise_id": enterprise_id},
    )
    row = result.mappings().one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Group production not found")
    return dict(row)


async def _validate_product_factory(
    session: AsyncSession,
    enterprise_id: UUID,
    factory_profile_id: UUID,
    product_id: UUID,
    model_id: UUID | None,
    variant_id: UUID | None,
) -> tuple[str, str | None, str | None, str]:
    result = await session.execute(
        text(
            """
            SELECT p.product_name,
                   pm.model_code,
                   pv.variant_name,
                   (pm.id IS NOT NULL) AS model_found,
                   (pv.id IS NOT NULL) AS variant_found
            FROM product p
            LEFT JOIN product_model pm
              ON pm.id = :model_id AND pm.product_id = p.id
            LEFT JOIN product_variant pv
              ON pv.id = :variant_id AND pv.model_id = pm.id
            WHERE p.id = :product_id AND p.enterprise_id = :enterprise_id
            """
        ),
        {
            "enterprise_id": enterprise_id,
            "product_id": product_id,
            "model_id": model_id,
            "variant_id": variant_id,
        },
    )
    product = result.mappings().one_or_none()
    if product is None:
        raise HTTPException(status_code=422, detail="Product does not belong to this enterprise")
    if model_id is not None and not product["model_found"]:
        raise HTTPException(status_code=422, detail="Model does not belong to this product")
    if variant_id is not None and (model_id is None or not product["variant_found"]):
        raise HTTPException(status_code=422, detail="Variant does not belong to this model")

    factory = await session.execute(
        text(
            """
            SELECT pfr.id::text AS product_factory_relation_id
            FROM enterprise_factory_relation efr
            JOIN product_factory_relation pfr
              ON pfr.factory_profile_id = efr.factory_profile_id
             AND pfr.product_id = :product_id
             AND pfr.enterprise_id = efr.enterprise_id
             AND pfr.enterprise_factory_relation_id = efr.id
             AND pfr.relation_status = 'active'
            WHERE efr.enterprise_id = :enterprise_id
              AND efr.factory_profile_id = :factory_profile_id
              AND efr.relation_status = 'active'
            ORDER BY pfr.created_at, pfr.id
            LIMIT 1
            """
        ),
        {
            "enterprise_id": enterprise_id,
            "factory_profile_id": factory_profile_id,
            "product_id": product_id,
        },
    )
    product_factory_relation_id = factory.scalar_one_or_none()
    if product_factory_relation_id is None:
        raise HTTPException(
            status_code=422,
            detail="Factory must be actively linked to this enterprise and product",
        )
    return (
        product["product_name"],
        product["model_code"],
        product["variant_name"],
        product_factory_relation_id,
    )


@router.get("")
async def list_group_productions(
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _membership_role(session, account["id"], enterprise_id)
    result = await session.execute(
        text(
            """
            SELECT gp.id::text AS group_production_id, gp.enterprise_id::text AS enterprise_id,
                   gp.factory_profile_id::text AS factory_profile_id,
                   gp.product_id::text AS product_id, gp.model_id::text AS model_id,
                   gp.variant_id::text AS variant_id, gp.title, gp.product_name_snapshot,
                   gp.model_code_snapshot, gp.variant_name_snapshot, gp.target_quantity,
                   gp.minimum_quantity, gp.quantity_unit, gp.visibility_scope,
                   gp.cutoff_at, gp.expected_delivery_date, gp.status,
                   CASE WHEN gp.enterprise_id = :enterprise_id
                        THEN gp.notes ELSE NULL END AS notes,
                   gp.created_at, gp.updated_at,
                   (SELECT count(*) FROM group_production_participant p
                    WHERE p.group_production_id = gp.id AND p.status = 'confirmed')
                    AS confirmed_participant_count,
                   (SELECT COALESCE(sum(p.requested_quantity), 0)
                    FROM group_production_participant p
                    WHERE p.group_production_id = gp.id AND p.status = 'confirmed')
                    AS confirmed_quantity,
                   (SELECT p.status FROM group_production_participant p
                    WHERE p.group_production_id = gp.id
                      AND p.buyer_enterprise_id = :enterprise_id)
                    AS my_participation_status
            FROM group_production gp
            WHERE gp.enterprise_id = :enterprise_id
               OR (
                    gp.visibility_scope = 'platform'
                    AND gp.status IN (
                        'open', 'target_reached', 'confirmed', 'in_production', 'completed'
                    )
               )
               OR EXISTS (
                    SELECT 1 FROM group_production_participant p
                    WHERE p.group_production_id = gp.id
                      AND p.buyer_enterprise_id = :enterprise_id
               )
            ORDER BY
                CASE WHEN gp.enterprise_id = :enterprise_id THEN 0 ELSE 1 END,
                gp.created_at DESC
            """
        ),
        {"enterprise_id": enterprise_id},
    )
    return {"items": [dict(row) for row in result.mappings().all()]}


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_group_production(
    payload: GroupProductionCreate,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], payload.enterprise_id)
    await session.commit()
    async with session.begin():
        await _require_writer(session, account["id"], payload.enterprise_id)
        product_name, model_code, variant_name, product_factory_relation_id = (
            await _validate_product_factory(
                session,
                payload.enterprise_id,
                payload.factory_profile_id,
                payload.product_id,
                payload.model_id,
                payload.variant_id,
            )
        )
        result = await session.execute(
            text(
                """
                INSERT INTO group_production
                    (enterprise_id, factory_profile_id, product_id, model_id, variant_id,
                     product_factory_relation_id,
                     title, product_name_snapshot, model_code_snapshot, variant_name_snapshot,
                     target_quantity, minimum_quantity, quantity_unit, visibility_scope,
                     cutoff_at, expected_delivery_date, status, notes, created_by_account_id)
                VALUES
                    (:enterprise_id, :factory_profile_id, :product_id, :model_id, :variant_id,
                     CAST(:product_factory_relation_id AS uuid),
                     :title, :product_name, :model_code, :variant_name,
                     :target_quantity, :minimum_quantity, :quantity_unit, :visibility_scope,
                     :cutoff_at, :expected_delivery_date, 'draft', :notes,
                     CAST(:account_id AS uuid))
                RETURNING id::text AS group_production_id, enterprise_id::text AS enterprise_id,
                          factory_profile_id::text AS factory_profile_id,
                          product_id::text AS product_id, model_id::text AS model_id,
                          variant_id::text AS variant_id, title, product_name_snapshot,
                          model_code_snapshot, variant_name_snapshot, target_quantity,
                          minimum_quantity, quantity_unit, visibility_scope, cutoff_at,
                          expected_delivery_date, status, notes, created_at, updated_at
                """
            ),
            {
                "enterprise_id": payload.enterprise_id,
                "factory_profile_id": payload.factory_profile_id,
                "product_id": payload.product_id,
                "model_id": payload.model_id,
                "variant_id": payload.variant_id,
                "product_factory_relation_id": product_factory_relation_id,
                "title": payload.title,
                "product_name": product_name,
                "model_code": model_code,
                "variant_name": variant_name,
                "target_quantity": payload.target_quantity,
                "minimum_quantity": payload.minimum_quantity,
                "quantity_unit": payload.quantity_unit,
                "visibility_scope": payload.visibility_scope,
                "cutoff_at": payload.cutoff_at,
                "expected_delivery_date": payload.expected_delivery_date,
                "notes": payload.notes,
                "account_id": account["id"],
            },
        )
        return dict(result.mappings().one())


@router.get("/{group_id}")
async def get_group_production(
    group_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _membership_role(session, account["id"], enterprise_id)
    group = await _get_visible_group(session, group_id, enterprise_id)
    participants = await session.execute(
        text(
            """
            SELECT id::text AS participant_id, status, requested_quantity, quantity_unit
            FROM group_production_participant
            WHERE group_production_id = :group_id
              AND buyer_enterprise_id = :enterprise_id
            """
        ),
        {"group_id": group_id, "enterprise_id": enterprise_id},
    )
    mine = participants.mappings().one_or_none()
    group["my_participation"] = dict(mine) if mine else None
    progress = await session.execute(
        text(
            """
            SELECT pr.progress_code, pr.quantity_completed, pr.quantity_unit,
                   CASE WHEN gp.enterprise_id = :enterprise_id
                        THEN pr.note ELSE NULL END AS note,
                   pr.created_at
            FROM group_production_progress pr
            JOIN group_production gp ON gp.id = pr.group_production_id
            WHERE pr.group_production_id = :group_id
            ORDER BY pr.created_at
            """
        ),
        {"group_id": group_id, "enterprise_id": enterprise_id},
    )
    group["progress"] = [dict(row) for row in progress.mappings().all()]
    return group


@router.patch("/{group_id}")
async def update_group_production(
    group_id: UUID,
    enterprise_id: UUID,
    payload: GroupProductionUpdate,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], enterprise_id)
    values = payload.model_dump(exclude_unset=True)
    if not values:
        raise HTTPException(status_code=422, detail="At least one field is required")
    await session.commit()
    async with session.begin():
        await _require_writer(session, account["id"], enterprise_id)
        locked = await session.execute(
            text(
                """
                SELECT target_quantity, minimum_quantity, status
                FROM group_production
                WHERE id = :group_id AND enterprise_id = :enterprise_id
                FOR UPDATE
                """
            ),
            {"group_id": group_id, "enterprise_id": enterprise_id},
        )
        current = locked.mappings().one_or_none()
        if current is None:
            raise HTTPException(status_code=404, detail="Group production not found")
        if current["status"] != "draft":
            raise HTTPException(status_code=409, detail="Only draft group productions can be edited")
        target = values.get("target_quantity", current["target_quantity"])
        minimum = values.get("minimum_quantity", current["minimum_quantity"])
        if minimum > target:
            raise HTTPException(status_code=422, detail="minimum_quantity cannot exceed target_quantity")
        if values.get("cutoff_at") is not None and values["cutoff_at"].tzinfo is None:
            raise HTTPException(status_code=422, detail="cutoff_at must include a timezone")
        assignments = []
        params: dict[str, Any] = {"group_id": group_id, "enterprise_id": enterprise_id}
        for field, value in values.items():
            assignments.append(f"{field} = :{field}")
            params[field] = value
        assignments.append("updated_at = now()")
        result = await session.execute(
            text(
                f"""
                UPDATE group_production
                SET {", ".join(assignments)}
                WHERE id = :group_id AND enterprise_id = :enterprise_id
                RETURNING id::text AS group_production_id, title, target_quantity,
                          minimum_quantity, quantity_unit, visibility_scope, cutoff_at,
                          expected_delivery_date, status, notes, updated_at
                """
            ),
            params,
        )
        return dict(result.mappings().one())


@router.post("/{group_id}/publish")
async def publish_group_production(
    group_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], enterprise_id)
    await session.commit()
    async with session.begin():
        await _require_writer(session, account["id"], enterprise_id)
        result = await session.execute(
            text(
                """
                UPDATE group_production
                SET status = 'open', updated_at = now()
                WHERE id = :group_id AND enterprise_id = :enterprise_id
                  AND status = 'draft'
                  AND (cutoff_at IS NULL OR cutoff_at > now())
                RETURNING id::text AS group_production_id, status, updated_at
                """
            ),
            {"group_id": group_id, "enterprise_id": enterprise_id},
        )
        row = result.mappings().one_or_none()
        if row is None:
            raise HTTPException(
                status_code=409,
                detail="Group production is not a publishable draft or its cutoff has passed",
            )
        return dict(row)


@router.post("/{group_id}/cancel")
async def cancel_group_production(
    group_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], enterprise_id)
    await session.commit()
    async with session.begin():
        await _require_writer(session, account["id"], enterprise_id)
        result = await session.execute(
            text(
                """
                UPDATE group_production
                SET status = 'cancelled', updated_at = now()
                WHERE id = :group_id AND enterprise_id = :enterprise_id
                  AND status IN ('draft', 'open', 'target_reached', 'confirmed')
                  AND NOT EXISTS (
                      SELECT 1 FROM group_production_order o
                      WHERE o.group_production_id = group_production.id
                  )
                RETURNING id::text AS group_production_id, status, updated_at
                """
            ),
            {"group_id": group_id, "enterprise_id": enterprise_id},
        )
        row = result.mappings().one_or_none()
        if row is None:
            raise HTTPException(status_code=409, detail="Group production cannot be cancelled")
        return dict(row)


@router.post("/{group_id}/participants", status_code=status.HTTP_201_CREATED)
async def create_participation(
    group_id: UUID,
    enterprise_id: UUID,
    payload: GroupParticipantCreate,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], enterprise_id)
    group = await _get_visible_group(session, group_id, enterprise_id)
    if group["enterprise_id"] == str(enterprise_id):
        raise HTTPException(status_code=422, detail="The initiating enterprise cannot join its own group")
    if group["status"] != "open":
        raise HTTPException(status_code=409, detail="Group production is not accepting participants")
    if group["cutoff_at"] is not None and group["cutoff_at"] <= datetime.now(UTC):
        raise HTTPException(status_code=409, detail="Group production cutoff has passed")
    if payload.quantity_unit != group["quantity_unit"]:
        raise HTTPException(status_code=422, detail="quantity_unit must match the group production unit")
    await session.commit()
    async with session.begin():
        await _require_writer(session, account["id"], enterprise_id)
        locked = await session.execute(
            text(
                """
                SELECT id, status, cutoff_at, quantity_unit, enterprise_id, visibility_scope
                FROM group_production
                WHERE id = :group_id
                FOR UPDATE
                """
            ),
            {"group_id": group_id},
        )
        current = locked.mappings().one_or_none()
        if current is None or current["status"] != "open":
            raise HTTPException(status_code=409, detail="Group production is no longer open")
        if current["enterprise_id"] == enterprise_id:
            raise HTTPException(status_code=422, detail="The initiating enterprise cannot join its own group")
        if current["visibility_scope"] != "platform":
            raise HTTPException(status_code=404, detail="Group production not found")
        if current["cutoff_at"] is not None and current["cutoff_at"] <= datetime.now(UTC):
            raise HTTPException(status_code=409, detail="Group production cutoff has passed")
        if payload.quantity_unit != current["quantity_unit"]:
            raise HTTPException(status_code=422, detail="quantity_unit must match the group production unit")
        existing = await session.execute(
            text(
                """
                SELECT 1 FROM group_production_participant
                WHERE group_production_id = :group_id
                  AND buyer_enterprise_id = :enterprise_id
                """
            ),
            {"group_id": group_id, "enterprise_id": enterprise_id},
        )
        if existing.scalar_one_or_none() is not None:
            raise HTTPException(status_code=409, detail="Enterprise has already joined this group")
        result = await session.execute(
            text(
                """
                INSERT INTO group_production_participant
                    (group_production_id, buyer_enterprise_id, requested_quantity,
                     quantity_unit, status, note, created_by_account_id)
                VALUES
                    (:group_id, :enterprise_id, :requested_quantity,
                     :quantity_unit, 'pending', :note, CAST(:account_id AS uuid))
                RETURNING id::text AS participant_id, group_production_id::text AS group_production_id,
                          buyer_enterprise_id::text AS buyer_enterprise_id,
                          requested_quantity, quantity_unit, status, note, created_at
                """
            ),
            {
                "group_id": group_id,
                "enterprise_id": enterprise_id,
                "requested_quantity": payload.requested_quantity,
                "quantity_unit": payload.quantity_unit,
                "note": payload.note,
                "account_id": account["id"],
            },
        )
        return dict(result.mappings().one())


async def _decide_participant(
    group_id: UUID,
    participant_id: UUID,
    enterprise_id: UUID,
    account: dict[str, Any],
    session: AsyncSession,
    target_status: Literal["confirmed", "rejected"],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], enterprise_id)
    await session.commit()
    async with session.begin():
        await _require_writer(session, account["id"], enterprise_id)
        group_result = await session.execute(
            text(
                """
                SELECT id, status, target_quantity
                FROM group_production
                WHERE id = :group_id AND enterprise_id = :enterprise_id
                FOR UPDATE
                """
            ),
            {"group_id": group_id, "enterprise_id": enterprise_id},
        )
        group = group_result.mappings().one_or_none()
        if group is None:
            raise HTTPException(status_code=404, detail="Group production not found")
        if group["status"] not in {"open", "target_reached"}:
            raise HTTPException(status_code=409, detail="Group production cannot accept decisions")
        participant_result = await session.execute(
            text(
                """
                SELECT id, requested_quantity, status
                FROM group_production_participant
                WHERE id = :participant_id AND group_production_id = :group_id
                FOR UPDATE
                """
            ),
            {"participant_id": participant_id, "group_id": group_id},
        )
        participant = participant_result.mappings().one_or_none()
        if participant is None:
            raise HTTPException(status_code=404, detail="Participant not found")
        if participant["status"] != "pending":
            raise HTTPException(status_code=409, detail="Only pending participation can be decided")
        if target_status == "confirmed":
            total_result = await session.execute(
                text(
                    """
                    SELECT COALESCE(sum(requested_quantity), 0)
                    FROM group_production_participant
                    WHERE group_production_id = :group_id AND status = 'confirmed'
                    """
                ),
                {"group_id": group_id},
            )
            confirmed_total = total_result.scalar_one()
            if confirmed_total + participant["requested_quantity"] > group["target_quantity"]:
                raise HTTPException(status_code=409, detail="Confirmation would exceed target quantity")
        updated = await session.execute(
            text(
                """
                UPDATE group_production_participant
                SET status = :target_status, updated_at = now()
                WHERE id = :participant_id
                RETURNING id::text AS participant_id, status, requested_quantity, quantity_unit
                """
            ),
            {
                "target_status": target_status,
                "participant_id": participant_id,
            },
        )
        row = dict(updated.mappings().one())
        if target_status == "confirmed":
            total_result = await session.execute(
                text(
                    """
                    SELECT COALESCE(sum(requested_quantity), 0)
                    FROM group_production_participant
                    WHERE group_production_id = :group_id AND status = 'confirmed'
                    """
                ),
                {"group_id": group_id},
            )
            if total_result.scalar_one() >= group["target_quantity"]:
                await session.execute(
                    text(
                        """
                        UPDATE group_production
                        SET status = 'target_reached', updated_at = now()
                        WHERE id = :group_id AND status = 'open'
                        """
                    ),
                    {"group_id": group_id},
                )
        return row


@router.post("/{group_id}/participants/{participant_id}/confirm")
async def confirm_participation(
    group_id: UUID,
    participant_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    return await _decide_participant(
        group_id, participant_id, enterprise_id, account, session, "confirmed"
    )


@router.post("/{group_id}/participants/{participant_id}/reject")
async def reject_participation(
    group_id: UUID,
    participant_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    return await _decide_participant(
        group_id, participant_id, enterprise_id, account, session, "rejected"
    )


@router.post("/{group_id}/participants/{participant_id}/withdraw")
async def withdraw_participation(
    group_id: UUID,
    participant_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], enterprise_id)
    await session.commit()
    async with session.begin():
        await _require_writer(session, account["id"], enterprise_id)
        result = await session.execute(
            text(
                """
                UPDATE group_production_participant participant
                SET status = 'withdrawn', updated_at = now()
                FROM group_production group_row
                WHERE participant.id = :participant_id
                  AND participant.group_production_id = :group_id
                  AND participant.buyer_enterprise_id = :enterprise_id
                  AND participant.status = 'pending'
                  AND group_row.id = participant.group_production_id
                  AND group_row.status = 'open'
                RETURNING participant.id::text AS participant_id, participant.status,
                          participant.requested_quantity, participant.quantity_unit
                """
            ),
            {
                "participant_id": participant_id,
                "group_id": group_id,
                "enterprise_id": enterprise_id,
            },
        )
        row = result.mappings().one_or_none()
        if row is None:
            raise HTTPException(status_code=409, detail="Participation cannot be withdrawn")
        return dict(row)


@router.get("/{group_id}/participants")
async def list_group_participants(
    group_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_owner_writer(session, account["id"], group_id, enterprise_id)
    result = await session.execute(
        text(
            """
            SELECT p.id::text AS participant_id, p.buyer_enterprise_id::text AS buyer_enterprise_id,
                   e.legal_name AS buyer_enterprise_name, p.requested_quantity,
                   p.quantity_unit, p.status, p.note, p.created_at, p.updated_at
            FROM group_production_participant p
            JOIN enterprise e ON e.id = p.buyer_enterprise_id
            WHERE p.group_production_id = :group_id
            ORDER BY p.created_at
            """
        ),
        {"group_id": group_id},
    )
    return {"items": [dict(row) for row in result.mappings().all()]}


@router.post(
    "/{group_id}/participants/{participant_id}/orders",
    status_code=status.HTTP_201_CREATED,
)
async def create_group_order(
    group_id: UUID,
    participant_id: UUID,
    enterprise_id: UUID,
    payload: GroupOrderCreate,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_owner_writer(session, account["id"], group_id, enterprise_id)
    await session.commit()
    async with session.begin():
        await _require_writer(session, account["id"], enterprise_id)
        participant_result = await session.execute(
            text(
                """
                SELECT p.id, p.buyer_enterprise_id, p.requested_quantity,
                       p.quantity_unit, p.status, gp.title, gp.product_name_snapshot,
                       gp.model_code_snapshot, gp.variant_name_snapshot, gp.expected_delivery_date,
                       gp.target_quantity, gp.minimum_quantity, gp.visibility_scope,
                       gp.status AS group_status
                FROM group_production_participant p
                JOIN group_production gp ON gp.id = p.group_production_id
                WHERE p.id = :participant_id
                  AND p.group_production_id = :group_id
                  AND gp.enterprise_id = :enterprise_id
                FOR UPDATE OF gp, p
                """
            ),
            {
                "participant_id": participant_id,
                "group_id": group_id,
                "enterprise_id": enterprise_id,
            },
        )
        participant = participant_result.mappings().one_or_none()
        if participant is None:
            raise HTTPException(status_code=404, detail="Participant not found")
        if participant["status"] != "confirmed":
            raise HTTPException(status_code=409, detail="Only confirmed participation can become an order")
        if participant["group_status"] not in {"target_reached", "confirmed"}:
            raise HTTPException(status_code=409, detail="Group must reach its target before order creation")
        existing_order = await session.execute(
            text("SELECT 1 FROM group_production_order WHERE participant_id = :participant_id"),
            {"participant_id": participant_id},
        )
        if existing_order.scalar_one_or_none() is not None:
            raise HTTPException(status_code=409, detail="An order already exists for this participation")
        if payload.order_quantity > participant["requested_quantity"]:
            raise HTTPException(status_code=422, detail="order_quantity cannot exceed confirmed intent")
        snapshot = {
            "group_title": participant["title"],
            "product_name": participant["product_name_snapshot"],
            "model_code": participant["model_code_snapshot"],
            "variant_name": participant["variant_name_snapshot"],
            "expected_delivery_date": (
                participant["expected_delivery_date"].isoformat()
                if participant["expected_delivery_date"] else None
            ),
            "target_quantity": str(participant["target_quantity"]),
            "minimum_quantity": str(participant["minimum_quantity"]),
            "quantity_unit": participant["quantity_unit"],
            "visibility_scope": participant["visibility_scope"],
            "buyer_enterprise_id": str(participant["buyer_enterprise_id"]),
            "quantity": str(payload.order_quantity),
        }
        result = await session.execute(
            text(
                """
                INSERT INTO group_production_order
                    (group_production_id, participant_id, buyer_enterprise_id,
                     order_quantity, quantity_unit, order_status, terms_snapshot)
                VALUES
                    (:group_id, :participant_id, :buyer_enterprise_id,
                     :order_quantity, :quantity_unit, 'pending_confirmation',
                     CAST(:terms_snapshot AS jsonb))
                RETURNING id::text AS order_id, group_production_id::text AS group_production_id,
                          participant_id::text AS participant_id,
                          buyer_enterprise_id::text AS buyer_enterprise_id,
                          order_quantity, quantity_unit, order_status, terms_snapshot, created_at
                """
            ),
            {
                "group_id": group_id,
                "participant_id": participant_id,
                "buyer_enterprise_id": participant["buyer_enterprise_id"],
                "order_quantity": payload.order_quantity,
                "quantity_unit": participant["quantity_unit"],
                "terms_snapshot": json.dumps(snapshot),
            },
        )
        return dict(result.mappings().one())




@router.post("/{group_id}/orders/{order_id}/confirm")
async def confirm_group_order(
    group_id: UUID,
    order_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], enterprise_id)
    await session.commit()
    async with session.begin():
        await _require_writer(session, account["id"], enterprise_id)
        result = await session.execute(
            text(
                """
                SELECT o.id, o.buyer_enterprise_id, o.order_status, gp.status AS group_status
                FROM group_production_order o
                JOIN group_production gp ON gp.id = o.group_production_id
                WHERE o.id = :order_id AND o.group_production_id = :group_id
                FOR UPDATE OF gp, o
                """
            ),
            {"order_id": order_id, "group_id": group_id},
        )
        order = result.mappings().one_or_none()
        if order is None or str(order["buyer_enterprise_id"]) != str(enterprise_id):
            raise HTTPException(status_code=404, detail="Order not found")
        if order["order_status"] != "pending_confirmation":
            raise HTTPException(status_code=409, detail="Only pending orders can be confirmed")
        if order["group_status"] not in {"target_reached", "confirmed", "in_production"}:
            raise HTTPException(status_code=409, detail="Group production is not in an order-confirmable state")
        updated = await session.execute(
            text(
                """
                UPDATE group_production_order
                SET order_status = 'confirmed', updated_at = now()
                WHERE id = :order_id
                RETURNING id::text AS order_id, order_status, updated_at
                """
            ),
            {"order_id": order_id},
        )
        return dict(updated.mappings().one())


@router.post("/{group_id}/orders/{order_id}/cancel")
async def cancel_pending_group_order(
    group_id: UUID,
    order_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], enterprise_id)
    await session.commit()
    async with session.begin():
        await _require_writer(session, account["id"], enterprise_id)
        result = await session.execute(
            text(
                """
                SELECT o.id, o.buyer_enterprise_id, o.order_status, gp.enterprise_id
                FROM group_production_order o
                JOIN group_production gp ON gp.id = o.group_production_id
                WHERE o.id = :order_id AND o.group_production_id = :group_id
                FOR UPDATE OF gp, o
                """
            ),
            {"order_id": order_id, "group_id": group_id},
        )
        order = result.mappings().one_or_none()
        if order is None or str(enterprise_id) not in {
            str(order["buyer_enterprise_id"]), str(order["enterprise_id"])
        }:
            raise HTTPException(status_code=404, detail="Order not found")
        if order["order_status"] != "pending_confirmation":
            raise HTTPException(status_code=409, detail="Only pending orders can be cancelled")
        updated = await session.execute(
            text(
                """
                UPDATE group_production_order
                SET order_status = 'cancelled', updated_at = now()
                WHERE id = :order_id
                RETURNING id::text AS order_id, order_status, updated_at
                """
            ),
            {"order_id": order_id},
        )
        return dict(updated.mappings().one())


@router.post("/{group_id}/orders/{order_id}/complete")
async def complete_group_order(
    group_id: UUID,
    order_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_owner_writer(session, account["id"], group_id, enterprise_id)
    await session.commit()
    async with session.begin():
        await _require_writer(session, account["id"], enterprise_id)
        result = await session.execute(
            text(
                """
                SELECT o.id, o.order_status, gp.status AS group_status
                FROM group_production_order o
                JOIN group_production gp ON gp.id = o.group_production_id
                WHERE o.id = :order_id
                  AND o.group_production_id = :group_id
                  AND gp.enterprise_id = :enterprise_id
                FOR UPDATE OF gp, o
                """
            ),
            {"order_id": order_id, "group_id": group_id, "enterprise_id": enterprise_id},
        )
        order = result.mappings().one_or_none()
        if order is None:
            raise HTTPException(status_code=404, detail="Order not found")
        if order["order_status"] != "confirmed":
            raise HTTPException(status_code=409, detail="Only confirmed orders can be completed")
        if order["group_status"] not in {"in_production", "completed"}:
            raise HTTPException(status_code=409, detail="Group production must be in production or completed")
        updated = await session.execute(
            text(
                """
                UPDATE group_production_order
                SET order_status = 'completed', updated_at = now()
                WHERE id = :order_id
                RETURNING id::text AS order_id, order_status, updated_at
                """
            ),
            {"order_id": order_id},
        )
        return dict(updated.mappings().one())


async def _transition_group_status(
    group_id: UUID,
    enterprise_id: UUID,
    account: dict[str, Any],
    session: AsyncSession,
    from_status: str,
    to_status: str,
) -> dict[str, Any]:
    await _require_writer(session, account["id"], enterprise_id)
    await session.commit()
    async with session.begin():
        await _require_writer(session, account["id"], enterprise_id)
        result = await session.execute(
            text(
                """
                UPDATE group_production
                SET status = :to_status, updated_at = now()
                WHERE id = :group_id AND enterprise_id = :enterprise_id
                  AND status = :from_status
                RETURNING id::text AS group_production_id, status, updated_at
                """
            ),
            {
                "group_id": group_id,
                "enterprise_id": enterprise_id,
                "from_status": from_status,
                "to_status": to_status,
            },
        )
        row = result.mappings().one_or_none()
        if row is None:
            raise HTTPException(
                status_code=409,
                detail=f"Group production cannot transition from {from_status} to {to_status}",
            )
        return dict(row)


@router.post("/{group_id}/confirm")
async def confirm_group_production(
    group_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    return await _transition_group_status(
        group_id, enterprise_id, account, session, "target_reached", "confirmed"
    )


@router.post("/{group_id}/start-production")
async def start_group_production(
    group_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    return await _transition_group_status(
        group_id, enterprise_id, account, session, "confirmed", "in_production"
    )


@router.post("/{group_id}/complete")
async def complete_group_production(
    group_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    return await _transition_group_status(
        group_id, enterprise_id, account, session, "in_production", "completed"
    )




@router.get("/{group_id}/orders")
async def list_group_orders(
    group_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _membership_role(session, account["id"], enterprise_id)
    await _get_visible_group(session, group_id, enterprise_id)
    result = await session.execute(
        text(
            """
            SELECT o.id::text AS order_id, o.participant_id::text AS participant_id,
                   o.buyer_enterprise_id::text AS buyer_enterprise_id,
                   o.order_quantity, o.quantity_unit, o.order_status,
                   o.terms_snapshot, o.created_at, o.updated_at
            FROM group_production_order o
            JOIN group_production gp ON gp.id = o.group_production_id
            WHERE o.group_production_id = :group_id
              AND (
                    gp.enterprise_id = :enterprise_id
                    OR o.buyer_enterprise_id = :enterprise_id
              )
            ORDER BY o.created_at DESC
            """
        ),
        {"group_id": group_id, "enterprise_id": enterprise_id},
    )
    return {"items": [dict(row) for row in result.mappings().all()]}


@router.post("/{group_id}/progress", status_code=status.HTTP_201_CREATED)
async def create_group_progress(
    group_id: UUID,
    enterprise_id: UUID,
    payload: GroupProgressCreate,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    group = await _require_owner_writer(session, account["id"], group_id, enterprise_id)
    if group["status"] not in {"confirmed", "in_production", "completed"}:
        raise HTTPException(status_code=409, detail="Production progress is not available in this group state")
    if payload.quantity_unit is not None and payload.quantity_unit != group["quantity_unit"]:
        raise HTTPException(status_code=422, detail="quantity_unit must match the group production unit")
    await session.commit()
    async with session.begin():
        await _require_writer(session, account["id"], enterprise_id)
        locked_group = await session.execute(
            text(
                """
                SELECT status, quantity_unit
                FROM group_production
                WHERE id = :group_id AND enterprise_id = :enterprise_id
                FOR UPDATE
                """
            ),
            {"group_id": group_id, "enterprise_id": enterprise_id},
        )
        current_group = locked_group.mappings().one_or_none()
        if current_group is None:
            raise HTTPException(status_code=404, detail="Group production not found")
        if current_group["status"] not in {"confirmed", "in_production", "completed"}:
            raise HTTPException(status_code=409, detail="Production progress is not available in this group state")
        if payload.quantity_unit is not None and payload.quantity_unit != current_group["quantity_unit"]:
            raise HTTPException(status_code=422, detail="quantity_unit must match the group production unit")
        result = await session.execute(
            text(
                """
                INSERT INTO group_production_progress
                    (group_production_id, progress_code, quantity_completed,
                     quantity_unit, note, recorded_by_account_id)
                SELECT id, :progress_code, :quantity_completed,
                       :quantity_unit, :note, CAST(:account_id AS uuid)
                FROM group_production
                WHERE id = :group_id AND enterprise_id = :enterprise_id
                RETURNING id::text AS progress_id, group_production_id::text AS group_production_id,
                          progress_code, quantity_completed, quantity_unit, note, created_at
                """
            ),
            {
                "progress_code": payload.progress_code,
                "quantity_completed": payload.quantity_completed,
                "quantity_unit": payload.quantity_unit,
                "note": payload.note,
                "account_id": account["id"],
                "group_id": group_id,
                "enterprise_id": enterprise_id,
            },
        )
        row = result.mappings().one_or_none()
        if row is None:
            raise HTTPException(status_code=404, detail="Group production not found")
        return dict(row)


@router.get("/{group_id}/progress")
async def list_group_progress(
    group_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _membership_role(session, account["id"], enterprise_id)
    await _get_visible_group(session, group_id, enterprise_id)
    result = await session.execute(
        text(
            """
            SELECT pr.progress_code, pr.quantity_completed, pr.quantity_unit,
                   CASE WHEN gp.enterprise_id = :enterprise_id
                        THEN pr.note ELSE NULL END AS note,
                   pr.created_at
            FROM group_production_progress pr
            JOIN group_production gp ON gp.id = pr.group_production_id
            WHERE pr.group_production_id = :group_id
            ORDER BY pr.created_at
            """
        ),
        {"group_id": group_id, "enterprise_id": enterprise_id},
    )
    return {"items": [dict(row) for row in result.mappings().all()]}
