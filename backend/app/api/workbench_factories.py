from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_account
from app.db.session import get_db_session

router = APIRouter(prefix="/workbench/factories", tags=["factory-workbench-factories"])


class FactoryCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    profile_name: str = Field(min_length=1, max_length=240)
    profile_description: str | None = None
    relation_type: Literal["owner", "operator", "authorized_manager", "partner", "other"] = "owner"
    facility_name: str | None = Field(default=None, max_length=240)
    facility_kind: Literal["factory", "office", "r_and_d", "warehouse", "mixed", "other"] = "factory"
    country_code: str = Field(min_length=2, max_length=2)
    admin_area_1: str | None = Field(default=None, max_length=160)
    city: str = Field(min_length=1, max_length=160)
    admin_area_2: str | None = Field(default=None, max_length=160)
    address_line: str = Field(min_length=1)
    postal_code: str | None = Field(default=None, max_length=40)
    production_status: Literal[
        "operating", "temporarily_stopped", "under_construction", "closed", "unknown"
    ] = "unknown"
    facility_relation_type: Literal[
        "production_site", "branch", "workshop", "shared_site", "other"
    ] = "production_site"

    @field_validator("profile_name", "city", "address_line")
    @classmethod
    def reject_blank_required_text(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("This field cannot contain only whitespace")
        return normalized

    @field_validator("country_code")
    @classmethod
    def normalize_country_code(cls, value: str) -> str:
        normalized = value.strip().upper()
        if len(normalized) != 2 or not normalized.isalpha():
            raise ValueError("Country code must be a two-letter ISO code")
        return normalized


class EquipmentCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    equipment_category: str = Field(min_length=1, max_length=120)
    equipment_name: str = Field(min_length=1, max_length=200)
    brand: str | None = Field(default=None, max_length=160)
    model: str | None = Field(default=None, max_length=160)
    quantity: Decimal = Field(gt=0)
    equipment_source: Literal["owned", "leased", "partner_provided", "unknown"] = "unknown"
    equipment_status: Literal["in_use", "idle", "stopped", "unknown"] = "unknown"
    facility_id: UUID | None = None
    notes: str | None = None


class EquipmentUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    equipment_category: str = Field(min_length=1, max_length=120)
    equipment_name: str = Field(min_length=1, max_length=200)
    brand: str | None = Field(default=None, max_length=160)
    model: str | None = Field(default=None, max_length=160)
    quantity: Decimal = Field(gt=0)
    equipment_source: Literal["owned", "leased", "partner_provided", "unknown"] = "unknown"
    equipment_status: Literal["in_use", "idle", "stopped", "unknown"] = "unknown"
    facility_id: UUID | None = None
    notes: str | None = None
    expected_updated_at: datetime | None = None


class CapacityUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    product_id: UUID | None = None
    capacity_type: Literal["normal", "actual_output"] = "normal"
    quantity: Decimal = Field(ge=0)
    quantity_unit: str = Field(min_length=1, max_length=40)
    period_type: Literal["day", "month", "year", "period"]
    period_start: date | None = None
    period_end: date | None = None
    statistic_date: date
    expected_updated_at: datetime | None = None


class CapacityCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    product_id: UUID | None = None
    capacity_type: Literal["normal", "actual_output"] = "normal"
    quantity: Decimal = Field(ge=0)
    quantity_unit: str = Field(min_length=1, max_length=40)
    period_type: Literal["day", "month", "year", "period"]
    period_start: date | None = None
    period_end: date | None = None
    statistic_date: date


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
    if role not in {"owner", "admin", "editor"}:
        raise HTTPException(status_code=403, detail="Enterprise editor membership required")


async def _require_factory_access(
    session: AsyncSession,
    enterprise_id: UUID,
    factory_id: UUID,
    *,
    allow_archived: bool = False,
) -> None:
    """Require an active enterprise relation to a live (non-archived) factory.

    Ordinary maintenance read/write paths use the default, so an archived
    factory is invisible to them. Only the factory archive/edit lifecycle
    endpoints opt out, which keeps their explicit 409 semantics and leaves
    room for a future restore flow.
    """
    result = await session.execute(
        text(
            """
            SELECT 1
            FROM enterprise_factory_relation relation
            JOIN factory_profile factory
              ON factory.id = relation.factory_profile_id
            WHERE relation.enterprise_id = :enterprise_id
              AND relation.factory_profile_id = :factory_id
              AND relation.relation_status = 'active'
              AND (:allow_archived OR factory.profile_status <> 'archived')
            """
        ),
        {
            "enterprise_id": enterprise_id,
            "factory_id": factory_id,
            "allow_archived": allow_archived,
        },
    )
    if result.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="Factory not found for this enterprise")


async def _require_factory_owner(
    session: AsyncSession,
    enterprise_id: UUID,
    factory_id: UUID,
    *,
    allow_archived: bool = False,
) -> None:
    """Require the enterprise to hold the owner relation for a shared factory.

    ``factory_profile`` and ``facility`` rows are global objects shared by every
    related enterprise. Membership writing rights are not enough to change
    them: only the owner relation may edit or archive the global record.
    Operator/authorized_manager access stays read-only until a field-level
    maintenance policy is defined explicitly.

    Like ``_require_factory_access``, an archived factory is invisible unless
    the factory edit/archive lifecycle endpoint opts out to keep its explicit
    409 semantics.
    """
    result = await session.execute(
        text(
            """
            SELECT relation.relation_type
            FROM enterprise_factory_relation relation
            JOIN factory_profile factory
              ON factory.id = relation.factory_profile_id
            WHERE relation.enterprise_id = :enterprise_id
              AND relation.factory_profile_id = :factory_id
              AND relation.relation_status = 'active'
              AND (:allow_archived OR factory.profile_status <> 'archived')
            """
        ),
        {
            "enterprise_id": enterprise_id,
            "factory_id": factory_id,
            "allow_archived": allow_archived,
        },
    )
    relation_type = result.scalar_one_or_none()
    if relation_type is None:
        raise HTTPException(
            status_code=404, detail="Factory not found for this enterprise"
        )
    if relation_type != "owner":
        raise HTTPException(
            status_code=403,
            detail=(
                "Only the owner enterprise relation may edit or archive the shared "
                "factory profile or facility"
            ),
        )



@router.get("")
async def list_factories(
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _membership_role(session, account["id"], enterprise_id)
    result = await session.execute(
        text(
            """
            SELECT
                fp.id::text AS factory_id,
                fp.profile_name,
                fp.profile_description,
                fp.profile_status,
                efr.relation_type,
                COALESCE(facilities.items, '[]'::jsonb) AS facilities,
                (
                    SELECT count(*)
                    FROM factory_equipment_profile equipment
                    WHERE equipment.factory_profile_id = fp.id
                      AND equipment.record_status = 'active'
                ) AS equipment_count,
                (
                    SELECT count(*)
                    FROM factory_capacity_record capacity
                    WHERE capacity.factory_profile_id = fp.id
                      AND capacity.record_status = 'active'
                ) AS capacity_record_count
            FROM enterprise_factory_relation efr
            JOIN factory_profile fp ON fp.id = efr.factory_profile_id
            LEFT JOIN LATERAL (
                SELECT jsonb_agg(
                    jsonb_build_object(
                        'facility_id', f.id::text,
                        'facility_name', f.facility_name,
                        'facility_kind', f.facility_kind,
                        'country_code', f.country_code,
                        'admin_area_1', f.admin_area_1,
                        'city', f.city,
                        'address_line', f.address_line,
                        'production_status', f.production_status
                    ) ORDER BY f.city, f.facility_name
                ) AS items
                FROM factory_profile_facility fpf
                JOIN facility f ON f.id = fpf.facility_id
                WHERE fpf.factory_profile_id = fp.id
                  AND fpf.relation_status = 'active'
                  AND f.record_status = 'active'
            ) facilities ON TRUE
            WHERE efr.enterprise_id = :enterprise_id
              AND efr.relation_status = 'active'
              AND fp.profile_status <> 'archived'
            ORDER BY fp.profile_name
            """
        ),
        {"enterprise_id": enterprise_id},
    )
    return {"items": [dict(row) for row in result.mappings().all()]}


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_factory(
    payload: FactoryCreate,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], payload.enterprise_id)
    await session.commit()
    async with session.begin():
        factory_result = await session.execute(
            text(
                """
                INSERT INTO factory_profile (profile_name, profile_description)
                VALUES (:profile_name, :profile_description)
                RETURNING id::text AS factory_id, profile_name, profile_description
                """
            ),
            {
                "profile_name": payload.profile_name,
                "profile_description": payload.profile_description,
            },
        )
        factory = dict(factory_result.mappings().one())
        facility_result = await session.execute(
            text(
                """
                INSERT INTO facility
                    (facility_name, facility_kind, country_code, admin_area_1, city,
                     admin_area_2, address_line, postal_code, production_status)
                VALUES
                    (:facility_name, :facility_kind, :country_code, :admin_area_1, :city,
                     :admin_area_2, :address_line, :postal_code, :production_status)
                RETURNING id::text AS facility_id
                """
            ),
            {
                "facility_name": payload.facility_name,
                "facility_kind": payload.facility_kind,
                "country_code": payload.country_code,
                "admin_area_1": payload.admin_area_1,
                "city": payload.city,
                "admin_area_2": payload.admin_area_2,
                "address_line": payload.address_line,
                "postal_code": payload.postal_code,
                "production_status": payload.production_status,
            },
        )
        facility_id = facility_result.scalar_one()
        await session.execute(
            text(
                """
                INSERT INTO enterprise_factory_relation
                    (enterprise_id, factory_profile_id, relation_type)
                VALUES (:enterprise_id, CAST(:factory_id AS uuid), :relation_type)
                """
            ),
            {
                "enterprise_id": payload.enterprise_id,
                "factory_id": factory["factory_id"],
                "relation_type": payload.relation_type,
            },
        )
        await session.execute(
            text(
                """
                INSERT INTO factory_profile_facility
                    (factory_profile_id, facility_id, relation_type)
                VALUES
                    (CAST(:factory_id AS uuid), CAST(:facility_id AS uuid), :relation_type)
                """
            ),
            {
                "factory_id": factory["factory_id"],
                "facility_id": facility_id,
                "relation_type": payload.facility_relation_type,
            },
        )
    return {**factory, "facility_id": facility_id}


@router.get("/{factory_id}")
async def get_factory(
    factory_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _membership_role(session, account["id"], enterprise_id)
    await _require_factory_access(session, enterprise_id, factory_id)
    factory_result = await session.execute(
        text(
            """
            SELECT fp.id::text AS factory_id, fp.profile_name, fp.profile_description,
                   fp.profile_status, efr.relation_type, efr.relation_status
            FROM factory_profile fp
            JOIN enterprise_factory_relation efr ON efr.factory_profile_id = fp.id
            WHERE fp.id = :factory_id
              AND efr.enterprise_id = :enterprise_id
              AND efr.relation_status = 'active'
            """
        ),
        {"factory_id": factory_id, "enterprise_id": enterprise_id},
    )
    factory = dict(factory_result.mappings().one())
    facilities = await session.execute(
        text(
            """
            SELECT f.id::text AS facility_id, f.facility_name, f.facility_kind,
                   f.country_code, f.admin_area_1, f.city, f.admin_area_2,
                   f.address_line, f.postal_code, f.production_status,
                   fpf.relation_type
            FROM factory_profile_facility fpf
            JOIN facility f ON f.id = fpf.facility_id
            WHERE fpf.factory_profile_id = :factory_id
              AND fpf.relation_status = 'active'
              AND f.record_status = 'active'
            ORDER BY f.city, f.facility_name
            """
        ),
        {"factory_id": factory_id},
    )
    factory["facilities"] = [dict(row) for row in facilities.mappings().all()]
    return factory


@router.get("/{factory_id}/equipment")
async def list_equipment(
    factory_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    include_archived: bool = False,
) -> dict[str, Any]:
    await _membership_role(session, account["id"], enterprise_id)
    await _require_factory_access(session, enterprise_id, factory_id)
    result = await session.execute(
        text(
            """
            SELECT id::text AS equipment_id, facility_id::text AS facility_id,
                   equipment_category, equipment_name, brand, model, quantity,
                   equipment_source, equipment_status, notes,
                   record_status, archived_at, created_at, updated_at
            FROM factory_equipment_profile
            WHERE factory_profile_id = :factory_id
              AND (:include_archived OR record_status = 'active')
            ORDER BY equipment_category, equipment_name
            """
        ),
        {"factory_id": factory_id, "include_archived": include_archived},
    )
    return {"items": [dict(row) for row in result.mappings().all()]}


@router.post("/{factory_id}/equipment", status_code=status.HTTP_201_CREATED)
async def create_equipment(
    factory_id: UUID,
    payload: EquipmentCreate,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], payload.enterprise_id)
    await _require_factory_access(session, payload.enterprise_id, factory_id)
    if payload.facility_id is not None:
        facility = await session.execute(
            text(
                """
                SELECT 1 FROM factory_profile_facility
                WHERE factory_profile_id = :factory_id
                  AND facility_id = :facility_id
                  AND relation_status = 'active'
                """
            ),
            {"factory_id": factory_id, "facility_id": payload.facility_id},
        )
        if facility.scalar_one_or_none() is None:
            raise HTTPException(status_code=422, detail="Facility does not belong to this factory")

    await session.commit()
    async with session.begin():
        result = await session.execute(
            text(
                """
                INSERT INTO factory_equipment_profile
                    (factory_profile_id, facility_id, equipment_category, equipment_name,
                     brand, model, quantity, equipment_source, equipment_status, notes)
                VALUES
                    (:factory_id, :facility_id, :equipment_category, :equipment_name,
                     :brand, :model, :quantity, :equipment_source, :equipment_status, :notes)
                RETURNING id::text AS equipment_id, facility_id::text AS facility_id,
                          equipment_category, equipment_name,
                          brand, model, quantity, equipment_source, equipment_status,
                          notes, record_status, created_at
                """
            ),
            {
                "factory_id": factory_id,
                "facility_id": payload.facility_id,
                "equipment_category": payload.equipment_category.strip(),
                "equipment_name": payload.equipment_name.strip(),
                "brand": payload.brand,
                "model": payload.model,
                "quantity": payload.quantity,
                "equipment_source": payload.equipment_source,
                "equipment_status": payload.equipment_status,
                "notes": payload.notes,
            },
        )
        equipment = dict(result.mappings().one())
    return equipment


@router.put("/{factory_id}/equipment/{equipment_id}")
async def update_equipment(
    factory_id: UUID,
    equipment_id: UUID,
    payload: EquipmentUpdate,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], payload.enterprise_id)
    await _require_factory_access(session, payload.enterprise_id, factory_id)
    if payload.facility_id is not None:
        facility = await session.execute(
            text(
                """
                SELECT 1 FROM factory_profile_facility
                WHERE factory_profile_id = :factory_id
                  AND facility_id = :facility_id
                  AND relation_status = 'active'
                """
            ),
            {"factory_id": factory_id, "facility_id": payload.facility_id},
        )
        if facility.scalar_one_or_none() is None:
            raise HTTPException(status_code=422, detail="Facility does not belong to this factory")

    await session.commit()
    async with session.begin():
        conditions = (
            "id = :equipment_id AND factory_profile_id = :factory_id "
            "AND record_status = 'active'"
        )
        params: dict[str, Any] = {
            "equipment_id": equipment_id,
            "factory_id": factory_id,
            "facility_id": payload.facility_id,
            "equipment_category": payload.equipment_category.strip(),
            "equipment_name": payload.equipment_name.strip(),
            "brand": payload.brand,
            "model": payload.model,
            "quantity": payload.quantity,
            "equipment_source": payload.equipment_source,
            "equipment_status": payload.equipment_status,
            "notes": payload.notes,
        }
        if payload.expected_updated_at is not None:
            conditions += " AND updated_at = :expected_updated_at"
            params["expected_updated_at"] = payload.expected_updated_at
        result = await session.execute(
            text(
                f"""
                UPDATE factory_equipment_profile
                SET facility_id = :facility_id,
                    equipment_category = :equipment_category,
                    equipment_name = :equipment_name,
                    brand = :brand,
                    model = :model,
                    quantity = :quantity,
                    equipment_source = :equipment_source,
                    equipment_status = :equipment_status,
                    notes = :notes,
                    updated_at = now()
                WHERE {conditions}
                RETURNING id::text AS equipment_id, facility_id::text AS facility_id,
                          equipment_category, equipment_name, brand, model, quantity,
                          equipment_source, equipment_status, notes, record_status,
                          created_at, updated_at
                """
            ),
            params,
        )
        equipment = result.mappings().one_or_none()
        if equipment is None:
            state = await session.execute(
                text(
                    """
                    SELECT record_status, updated_at
                    FROM factory_equipment_profile
                    WHERE id = :equipment_id
                      AND factory_profile_id = :factory_id
                    """
                ),
                {"equipment_id": equipment_id, "factory_id": factory_id},
            )
            current = state.mappings().one_or_none()
            if current is None:
                raise HTTPException(status_code=404, detail="Equipment record not found")
            if current["record_status"] == "archived":
                raise HTTPException(status_code=409, detail="Equipment is archived")
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "equipment_conflict",
                    "message": "Equipment changed; reload before saving",
                    "current_updated_at": current["updated_at"].isoformat(),
                },
            )
    return dict(equipment)


@router.get("/{factory_id}/capacity")
async def list_capacity(
    factory_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    include_archived: bool = False,
) -> dict[str, Any]:
    await _membership_role(session, account["id"], enterprise_id)
    await _require_factory_access(session, enterprise_id, factory_id)
    result = await session.execute(
        text(
            """
            SELECT c.id::text AS capacity_record_id, c.product_id::text AS product_id,
                   p.product_name, c.capacity_type, c.quantity, c.quantity_unit,
                   c.period_type, c.period_start, c.period_end, c.statistic_date,
                   c.record_status, c.archived_at, c.created_at, c.updated_at
            FROM factory_capacity_record c
            LEFT JOIN product p ON p.id = c.product_id
            WHERE c.factory_profile_id = :factory_id
              AND (:include_archived OR c.record_status = 'active')
            ORDER BY c.statistic_date DESC, c.created_at DESC
            """
        ),
        {"factory_id": factory_id, "include_archived": include_archived},
    )
    return {"items": [dict(row) for row in result.mappings().all()]}


@router.put("/{factory_id}/capacity/{capacity_record_id}")
async def update_capacity(
    factory_id: UUID,
    capacity_record_id: UUID,
    payload: CapacityUpdate,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], payload.enterprise_id)
    await _require_factory_access(session, payload.enterprise_id, factory_id)
    if payload.period_start and payload.period_end and payload.period_end < payload.period_start:
        raise HTTPException(status_code=422, detail="period_end cannot precede period_start")
    product_factory_relation_id = None
    if payload.product_id is not None:
        product = await session.execute(
            text(
                """
                SELECT pfr.id::text AS product_factory_relation_id
                FROM product_factory_relation pfr
                JOIN product p ON p.id = pfr.product_id
                WHERE pfr.factory_profile_id = :factory_id
                  AND pfr.product_id = :product_id
                  AND pfr.relation_status = 'active'
                  AND p.enterprise_id = :enterprise_id
                ORDER BY pfr.created_at, pfr.id
                LIMIT 1
                """
            ),
            {
                "factory_id": factory_id,
                "product_id": payload.product_id,
                "enterprise_id": payload.enterprise_id,
            },
        )
        product_factory_relation_id = product.scalar_one_or_none()
        if product_factory_relation_id is None:
            raise HTTPException(
                status_code=422,
                detail="Product must belong to this enterprise and be linked to this factory",
            )

    await session.commit()
    async with session.begin():
        conditions = (
            "id = :capacity_record_id AND factory_profile_id = :factory_id "
            "AND record_status = 'active'"
        )
        params: dict[str, Any] = {
            "capacity_record_id": capacity_record_id,
            "factory_id": factory_id,
            "product_id": payload.product_id,
            "product_factory_relation_id": product_factory_relation_id,
            "capacity_type": payload.capacity_type,
            "quantity": payload.quantity,
            "quantity_unit": payload.quantity_unit.strip(),
            "period_type": payload.period_type,
            "period_start": payload.period_start,
            "period_end": payload.period_end,
            "statistic_date": payload.statistic_date,
        }
        if payload.expected_updated_at is not None:
            conditions += " AND updated_at = :expected_updated_at"
            params["expected_updated_at"] = payload.expected_updated_at
        result = await session.execute(
            text(
                f"""
                UPDATE factory_capacity_record
                SET product_id = :product_id,
                    product_factory_relation_id = CAST(:product_factory_relation_id AS uuid),
                    capacity_type = :capacity_type,
                    quantity = :quantity,
                    quantity_unit = :quantity_unit,
                    period_type = :period_type,
                    period_start = :period_start,
                    period_end = :period_end,
                    statistic_date = :statistic_date,
                    updated_at = now()
                WHERE {conditions}
                RETURNING id::text AS capacity_record_id, product_id::text AS product_id,
                          capacity_type, quantity, quantity_unit, period_type,
                          period_start, period_end, statistic_date, record_status,
                          created_at, updated_at
                """
            ),
            params,
        )
        capacity = result.mappings().one_or_none()
        if capacity is None:
            state = await session.execute(
                text(
                    """
                    SELECT record_status, updated_at
                    FROM factory_capacity_record
                    WHERE id = :capacity_record_id
                      AND factory_profile_id = :factory_id
                    """
                ),
                {"capacity_record_id": capacity_record_id, "factory_id": factory_id},
            )
            current = state.mappings().one_or_none()
            if current is None:
                raise HTTPException(status_code=404, detail="Capacity record not found")
            if current["record_status"] == "archived":
                raise HTTPException(status_code=409, detail="Capacity record is archived")
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "capacity_conflict",
                    "message": "Capacity record changed; reload before saving",
                    "current_updated_at": current["updated_at"].isoformat(),
                },
            )
    return dict(capacity)


@router.post("/{factory_id}/capacity", status_code=status.HTTP_201_CREATED)
async def create_capacity(
    factory_id: UUID,
    payload: CapacityCreate,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], payload.enterprise_id)
    await _require_factory_access(session, payload.enterprise_id, factory_id)
    product_factory_relation_id = None
    if payload.product_id is not None:
        product = await session.execute(
            text(
                """
                SELECT pfr.id::text AS product_factory_relation_id
                FROM product_factory_relation pfr
                JOIN product p ON p.id = pfr.product_id
                WHERE pfr.factory_profile_id = :factory_id
                  AND pfr.product_id = :product_id
                  AND pfr.relation_status = 'active'
                  AND p.enterprise_id = :enterprise_id
                ORDER BY pfr.created_at, pfr.id
                LIMIT 1
                """
            ),
            {
                "factory_id": factory_id,
                "product_id": payload.product_id,
                "enterprise_id": payload.enterprise_id,
            },
        )
        product_factory_relation_id = product.scalar_one_or_none()
        if product_factory_relation_id is None:
            raise HTTPException(
                status_code=422,
                detail="Product must belong to this enterprise and be linked to this factory",
            )

    await session.commit()
    async with session.begin():
        result = await session.execute(
            text(
                """
                INSERT INTO factory_capacity_record
                    (factory_profile_id, product_id, product_factory_relation_id,
                     capacity_type, quantity, quantity_unit, period_type,
                     period_start, period_end, statistic_date)
                VALUES
                    (:factory_id, :product_id,
                     CAST(:product_factory_relation_id AS uuid),
                     :capacity_type, :quantity, :quantity_unit, :period_type,
                     :period_start, :period_end, :statistic_date)
                RETURNING id::text AS capacity_record_id, product_id::text AS product_id,
                          capacity_type, quantity, quantity_unit, period_type,
                          period_start, period_end, statistic_date, created_at
                """
            ),
            {
                "factory_id": factory_id,
                "product_id": payload.product_id,
                "product_factory_relation_id": product_factory_relation_id,
                "capacity_type": payload.capacity_type,
                "quantity": payload.quantity,
                "quantity_unit": payload.quantity_unit,
                "period_type": payload.period_type,
                "period_start": payload.period_start,
                "period_end": payload.period_end,
                "statistic_date": payload.statistic_date,
            },
        )
        capacity = dict(result.mappings().one())
    return capacity
