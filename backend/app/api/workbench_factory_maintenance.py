from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.workbench_factories import (
    _membership_role,
    _require_factory_access,
    _require_writer,
)
from app.core.auth import get_current_account
from app.db.session import get_db_session

router = APIRouter(prefix="/workbench/factories", tags=["factory-workbench-factories"])

FACILITY_RETURNING = """
    facility.id::text AS facility_id,
    facility.facility_name,
    facility.facility_kind,
    facility.country_code,
    facility.admin_area_1,
    facility.city,
    facility.admin_area_2,
    facility.address_line,
    facility.postal_code,
    facility.production_status,
    facility.record_status,
    facility.archived_at,
    facility.updated_at
"""


class EquipmentArchive(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    expected_updated_at: datetime | None = None


class CapacityArchive(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    expected_updated_at: datetime | None = None


class FacilityCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    facility_name: str | None = Field(default=None, max_length=240)
    facility_kind: Literal[
        "factory", "office", "r_and_d", "warehouse", "mixed", "other"
    ] = "factory"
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

    @field_validator("city", "address_line")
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


async def _equipment_state(
    session: AsyncSession,
    factory_id: UUID,
    equipment_id: UUID,
) -> dict[str, Any] | None:
    result = await session.execute(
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
    row = result.mappings().one_or_none()
    return dict(row) if row is not None else None


async def _capacity_state(
    session: AsyncSession,
    factory_id: UUID,
    capacity_record_id: UUID,
) -> dict[str, Any] | None:
    result = await session.execute(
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
    row = result.mappings().one_or_none()
    return dict(row) if row is not None else None


@router.post("/{factory_id}/equipment/{equipment_id}/archive")
async def archive_equipment(
    factory_id: UUID,
    equipment_id: UUID,
    payload: EquipmentArchive,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], payload.enterprise_id)
    await _require_factory_access(session, payload.enterprise_id, factory_id)
    await session.commit()
    async with session.begin():
        await _require_writer(session, account["id"], payload.enterprise_id)
        await _require_factory_access(session, payload.enterprise_id, factory_id)
        conditions = "id = :equipment_id AND factory_profile_id = :factory_id AND record_status = 'active'"
        params: dict[str, Any] = {
            "equipment_id": equipment_id,
            "factory_id": factory_id,
        }
        if payload.expected_updated_at is not None:
            conditions += " AND updated_at = :expected_updated_at"
            params["expected_updated_at"] = payload.expected_updated_at
        result = await session.execute(
            text(
                f"""
                UPDATE factory_equipment_profile
                SET record_status = 'archived',
                    archived_at = now(),
                    updated_at = now()
                WHERE {conditions}
                RETURNING id::text AS equipment_id, record_status, archived_at, updated_at
                """
            ),
            params,
        )
        row = result.mappings().one_or_none()
        if row is None:
            state = await _equipment_state(session, factory_id, equipment_id)
            if state is None:
                raise HTTPException(status_code=404, detail="Equipment record not found")
            if state["record_status"] == "archived":
                raise HTTPException(status_code=409, detail="Equipment is already archived")
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "equipment_conflict",
                    "message": "Equipment changed; reload before archiving",
                    "current_updated_at": state["updated_at"].isoformat(),
                },
            )
    return dict(row)


@router.post("/{factory_id}/capacity/{capacity_record_id}/archive")
async def archive_capacity(
    factory_id: UUID,
    capacity_record_id: UUID,
    payload: CapacityArchive,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], payload.enterprise_id)
    await _require_factory_access(session, payload.enterprise_id, factory_id)
    await session.commit()
    async with session.begin():
        await _require_writer(session, account["id"], payload.enterprise_id)
        await _require_factory_access(session, payload.enterprise_id, factory_id)
        conditions = (
            "id = :capacity_record_id AND factory_profile_id = :factory_id "
            "AND record_status = 'active'"
        )
        params: dict[str, Any] = {
            "capacity_record_id": capacity_record_id,
            "factory_id": factory_id,
        }
        if payload.expected_updated_at is not None:
            conditions += " AND updated_at = :expected_updated_at"
            params["expected_updated_at"] = payload.expected_updated_at
        result = await session.execute(
            text(
                f"""
                UPDATE factory_capacity_record
                SET record_status = 'archived',
                    archived_at = now(),
                    updated_at = now()
                WHERE {conditions}
                RETURNING id::text AS capacity_record_id, record_status,
                          archived_at, updated_at
                """
            ),
            params,
        )
        row = result.mappings().one_or_none()
        if row is None:
            state = await _capacity_state(session, factory_id, capacity_record_id)
            if state is None:
                raise HTTPException(status_code=404, detail="Capacity record not found")
            if state["record_status"] == "archived":
                raise HTTPException(status_code=409, detail="Capacity record is already archived")
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "capacity_conflict",
                    "message": "Capacity record changed; reload before archiving",
                    "current_updated_at": state["updated_at"].isoformat(),
                },
            )
    return dict(row)


@router.get("/{factory_id}/facilities")
async def list_factory_facilities(
    factory_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    include_archived: bool = False,
) -> dict[str, Any]:
    await _membership_role(session, account["id"], enterprise_id)
    await _require_factory_access(session, enterprise_id, factory_id)
    filters = ["link.factory_profile_id = :factory_id"]
    if not include_archived:
        filters.append("link.relation_status = 'active'")
        filters.append("facility.record_status = 'active'")
    result = await session.execute(
        text(
            f"""
            SELECT {FACILITY_RETURNING},
                   link.relation_type
            FROM factory_profile_facility link
            JOIN facility ON facility.id = link.facility_id
            WHERE {' AND '.join(filters)}
            ORDER BY facility.city, facility.facility_name
            """
        ),
        {"factory_id": factory_id},
    )
    return {"items": [dict(row) for row in result.mappings().all()]}


@router.post("/{factory_id}/facilities", status_code=status.HTTP_201_CREATED)
async def create_factory_facility(
    factory_id: UUID,
    payload: FacilityCreate,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], payload.enterprise_id)
    await _require_factory_access(session, payload.enterprise_id, factory_id)
    await session.commit()
    async with session.begin():
        await _require_writer(session, account["id"], payload.enterprise_id)
        await _require_factory_access(session, payload.enterprise_id, factory_id)
        facility_result = await session.execute(
            text(
                f"""
                INSERT INTO facility
                    (facility_name, facility_kind, country_code, admin_area_1, city,
                     admin_area_2, address_line, postal_code, production_status)
                VALUES
                    (:facility_name, :facility_kind, :country_code, :admin_area_1, :city,
                     :admin_area_2, :address_line, :postal_code, :production_status)
                RETURNING {FACILITY_RETURNING}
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
        facility = dict(facility_result.mappings().one())
        await session.execute(
            text(
                """
                INSERT INTO factory_profile_facility
                    (factory_profile_id, facility_id, relation_type)
                VALUES
                    (:factory_id, CAST(:facility_id AS uuid), :relation_type)
                """
            ),
            {
                "factory_id": factory_id,
                "facility_id": facility["facility_id"],
                "relation_type": payload.facility_relation_type,
            },
        )
        facility["relation_type"] = payload.facility_relation_type
    return facility
