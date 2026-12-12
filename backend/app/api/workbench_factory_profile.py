from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.workbench_factories import _require_factory_access, _require_writer
from app.core.auth import get_current_account
from app.db.session import get_db_session

router = APIRouter(prefix="/workbench/factories", tags=["factory-workbench-factories"])

FACTORY_RETURNING = """
    id::text AS factory_id,
    profile_name,
    profile_description,
    profile_status,
    updated_at
"""

FACILITY_RETURNING = """
    id::text AS facility_id,
    facility_name,
    facility_kind,
    country_code,
    admin_area_1,
    city,
    admin_area_2,
    address_line,
    postal_code,
    production_status,
    record_status,
    updated_at
"""


class FactoryProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    profile_name: str = Field(min_length=1, max_length=240)
    profile_description: str | None = None
    profile_status: Literal["active", "inactive", "under_review", "disputed"] = "active"
    expected_updated_at: datetime | None = None

    @field_validator("profile_name")
    @classmethod
    def reject_blank_profile_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("profile_name cannot contain only whitespace")
        return normalized


class FactoryArchive(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    expected_updated_at: datetime | None = None


class FacilityUpdate(BaseModel):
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
    notes: str | None = None
    expected_updated_at: datetime | None = None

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


class FacilityArchive(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID


async def _factory_state(session: AsyncSession, factory_id: UUID) -> dict[str, Any] | None:
    result = await session.execute(
        text(
            """
            SELECT profile_status, updated_at
            FROM factory_profile
            WHERE id = :factory_id
            """
        ),
        {"factory_id": factory_id},
    )
    row = result.mappings().one_or_none()
    return dict(row) if row is not None else None


async def _require_linked_facility(
    session: AsyncSession,
    factory_id: UUID,
    facility_id: UUID,
) -> dict[str, Any]:
    result = await session.execute(
        text(
            """
            SELECT facility.record_status, facility.updated_at
            FROM facility
            JOIN factory_profile_facility link
              ON link.facility_id = facility.id
             AND link.factory_profile_id = :factory_id
             AND link.relation_status = 'active'
            WHERE facility.id = :facility_id
            """
        ),
        {"factory_id": factory_id, "facility_id": facility_id},
    )
    row = result.mappings().one_or_none()
    if row is None:
        raise HTTPException(
            status_code=404, detail="Facility not found for this factory"
        )
    if row["record_status"] == "archived":
        raise HTTPException(status_code=409, detail="Facility is archived")
    return dict(row)


@router.put("/{factory_id}")
async def update_factory_profile(
    factory_id: UUID,
    payload: FactoryProfileUpdate,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], payload.enterprise_id)
    await _require_factory_access(
        session, payload.enterprise_id, factory_id, allow_archived=True
    )
    await session.commit()
    async with session.begin():
        await _require_writer(session, account["id"], payload.enterprise_id)
        await _require_factory_access(
            session, payload.enterprise_id, factory_id, allow_archived=True
        )
        conditions = "id = :factory_id AND profile_status <> 'archived'"
        params: dict[str, Any] = {
            "factory_id": factory_id,
            "profile_name": payload.profile_name,
            "profile_description": payload.profile_description,
            "profile_status": payload.profile_status,
        }
        if payload.expected_updated_at is not None:
            conditions += " AND updated_at = :expected_updated_at"
            params["expected_updated_at"] = payload.expected_updated_at
        result = await session.execute(
            text(
                f"""
                UPDATE factory_profile
                SET profile_name = :profile_name,
                    profile_description = :profile_description,
                    profile_status = :profile_status,
                    updated_at = now()
                WHERE {conditions}
                RETURNING {FACTORY_RETURNING}
                """
            ),
            params,
        )
        row = result.mappings().one_or_none()
        if row is None:
            state = await _factory_state(session, factory_id)
            if state is None:
                raise HTTPException(status_code=404, detail="Factory not found")
            if state["profile_status"] == "archived":
                raise HTTPException(status_code=409, detail="Factory is archived")
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "factory_profile_conflict",
                    "message": "Factory profile changed; reload before saving",
                    "current_updated_at": state["updated_at"].isoformat(),
                },
            )
    return dict(row)


@router.post("/{factory_id}/archive")
async def archive_factory_profile(
    factory_id: UUID,
    payload: FactoryArchive,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], payload.enterprise_id)
    await _require_factory_access(
        session, payload.enterprise_id, factory_id, allow_archived=True
    )
    active_products = await session.execute(
        text(
            """
            SELECT 1
            FROM product_factory_relation
            WHERE factory_profile_id = :factory_id
              AND relation_status = 'active'
            LIMIT 1
            """
        ),
        {"factory_id": factory_id},
    )
    if active_products.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=409,
            detail="Detach active product relations before archiving this factory",
        )
    await session.commit()
    async with session.begin():
        await _require_writer(session, account["id"], payload.enterprise_id)
        await _require_factory_access(
            session, payload.enterprise_id, factory_id, allow_archived=True
        )
        conditions = "id = :factory_id AND profile_status <> 'archived'"
        params: dict[str, Any] = {"factory_id": factory_id}
        if payload.expected_updated_at is not None:
            conditions += " AND updated_at = :expected_updated_at"
            params["expected_updated_at"] = payload.expected_updated_at
        result = await session.execute(
            text(
                f"""
                UPDATE factory_profile
                SET profile_status = 'archived',
                    archived_at = now(),
                    updated_at = now()
                WHERE {conditions}
                RETURNING {FACTORY_RETURNING}
                """
            ),
            params,
        )
        row = result.mappings().one_or_none()
        if row is None:
            state = await _factory_state(session, factory_id)
            if state is None:
                raise HTTPException(status_code=404, detail="Factory not found")
            if state["profile_status"] == "archived":
                raise HTTPException(status_code=409, detail="Factory is already archived")
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "factory_profile_conflict",
                    "message": "Factory profile changed; reload before saving",
                    "current_updated_at": state["updated_at"].isoformat(),
                },
            )
    return dict(row)


@router.put("/{factory_id}/facilities/{facility_id}")
async def update_factory_facility(
    factory_id: UUID,
    facility_id: UUID,
    payload: FacilityUpdate,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], payload.enterprise_id)
    await _require_factory_access(session, payload.enterprise_id, factory_id)
    await _require_linked_facility(session, factory_id, facility_id)
    await session.commit()
    async with session.begin():
        await _require_writer(session, account["id"], payload.enterprise_id)
        await _require_factory_access(session, payload.enterprise_id, factory_id)
        await _require_linked_facility(session, factory_id, facility_id)
        conditions = "id = :facility_id AND record_status = 'active'"
        params: dict[str, Any] = {
            "facility_id": facility_id,
            "facility_name": payload.facility_name,
            "facility_kind": payload.facility_kind,
            "country_code": payload.country_code,
            "admin_area_1": payload.admin_area_1,
            "city": payload.city,
            "admin_area_2": payload.admin_area_2,
            "address_line": payload.address_line,
            "postal_code": payload.postal_code,
            "production_status": payload.production_status,
            "notes": payload.notes,
        }
        if payload.expected_updated_at is not None:
            conditions += " AND updated_at = :expected_updated_at"
            params["expected_updated_at"] = payload.expected_updated_at
        result = await session.execute(
            text(
                f"""
                UPDATE facility
                SET facility_name = :facility_name,
                    facility_kind = :facility_kind,
                    country_code = :country_code,
                    admin_area_1 = :admin_area_1,
                    city = :city,
                    admin_area_2 = :admin_area_2,
                    address_line = :address_line,
                    postal_code = :postal_code,
                    production_status = :production_status,
                    notes = :notes,
                    updated_at = now()
                WHERE {conditions}
                RETURNING {FACILITY_RETURNING}
                """
            ),
            params,
        )
        row = result.mappings().one_or_none()
        if row is None:
            state = await session.execute(
                text("SELECT updated_at FROM facility WHERE id = :facility_id"),
                {"facility_id": facility_id},
            )
            current = state.scalar_one_or_none()
            if current is None:
                raise HTTPException(status_code=404, detail="Facility not found")
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "facility_conflict",
                    "message": "Facility changed; reload before saving",
                    "current_updated_at": current.isoformat(),
                },
            )
    return dict(row)


@router.post("/{factory_id}/facilities/{facility_id}/archive")
async def archive_factory_facility(
    factory_id: UUID,
    facility_id: UUID,
    payload: FacilityArchive,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], payload.enterprise_id)
    await _require_factory_access(session, payload.enterprise_id, factory_id)
    await _require_linked_facility(session, factory_id, facility_id)
    await session.commit()
    async with session.begin():
        await _require_writer(session, account["id"], payload.enterprise_id)
        await _require_factory_access(session, payload.enterprise_id, factory_id)
        await _require_linked_facility(session, factory_id, facility_id)
        result = await session.execute(
            text(
                """
                UPDATE facility
                SET record_status = 'archived',
                    archived_at = now(),
                    updated_at = now()
                WHERE id = :facility_id
                  AND record_status = 'active'
                RETURNING id::text AS facility_id, record_status, archived_at
                """
            ),
            {"facility_id": facility_id},
        )
        row = result.mappings().one_or_none()
        if row is None:
            raise HTTPException(status_code=409, detail="Facility is already archived")
        await session.execute(
            text(
                """
                UPDATE factory_profile_facility
                SET relation_status = 'ended'
                WHERE factory_profile_id = :factory_id
                  AND facility_id = :facility_id
                  AND relation_status = 'active'
                """
            ),
            {"factory_id": factory_id, "facility_id": facility_id},
        )
    return dict(row)
