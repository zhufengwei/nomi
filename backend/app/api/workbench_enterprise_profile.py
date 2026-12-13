from datetime import date, datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.workbench_products import _membership_role, _require_writer
from app.core.auth import get_current_account
from app.db.session import get_db_session

router = APIRouter(prefix="/workbench/enterprise-profile", tags=["workbench-enterprise"])

RegistrationStatus = Literal["active", "inactive", "deregistered", "suspended", "unknown"]
BusinessType = Literal[
    "manufacturer",
    "trader",
    "brand_owner",
    "distributor",
    "service_provider",
    "other",
]

PROFILE_COLUMNS = """
    id::text AS enterprise_id,
    legal_name,
    country_code,
    registration_authority,
    registration_number,
    legal_form,
    established_on,
    registration_status,
    registered_country_code,
    registered_admin_area_1,
    registered_city,
    registered_address_line,
    registered_postal_code,
    profile_description,
    record_status,
    created_at,
    updated_at
"""


class EnterpriseProfileUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    legal_name: str = Field(min_length=1, max_length=300)
    country_code: str = Field(min_length=2, max_length=2)
    registration_authority: str | None = Field(default=None, max_length=200)
    registration_number: str | None = Field(default=None, max_length=160)
    legal_form: str | None = Field(default=None, max_length=120)
    established_on: date | None = None
    registration_status: RegistrationStatus = "unknown"
    registered_country_code: str | None = Field(default=None, min_length=2, max_length=2)
    registered_admin_area_1: str | None = Field(default=None, max_length=160)
    registered_city: str | None = Field(default=None, max_length=160)
    registered_address_line: str | None = None
    registered_postal_code: str | None = Field(default=None, max_length=40)
    profile_description: str | None = None
    business_types: list[BusinessType] = Field(default_factory=list)
    expected_updated_at: datetime | None = None

    @field_validator("legal_name")
    @classmethod
    def normalize_legal_name(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("legal_name cannot be blank")
        return normalized

    @field_validator("country_code", "registered_country_code")
    @classmethod
    def normalize_country(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip().upper()
        if len(normalized) != 2 or not normalized.isalpha():
            raise ValueError("Country code must be a two-letter ISO code")
        return normalized

    @field_validator(
        "registration_authority",
        "registration_number",
        "legal_form",
        "registered_admin_area_1",
        "registered_city",
        "registered_address_line",
        "registered_postal_code",
        "profile_description",
    )
    @classmethod
    def normalize_optional_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        normalized = value.strip()
        return normalized or None

    @field_validator("business_types")
    @classmethod
    def reject_duplicate_business_types(
        cls, values: list[BusinessType]
    ) -> list[BusinessType]:
        if len(values) != len(set(values)):
            raise ValueError("Duplicate business types are not allowed")
        return values

    @model_validator(mode="after")
    def require_registration_pair(self) -> "EnterpriseProfileUpdate":
        if (self.registration_authority is None) != (self.registration_number is None):
            raise ValueError(
                "registration_authority and registration_number must be provided together"
            )
        return self


async def _load_profile(session: AsyncSession, enterprise_id: UUID) -> dict[str, Any]:
    result = await session.execute(
        text(f"SELECT {PROFILE_COLUMNS} FROM enterprise WHERE id = :enterprise_id"),
        {"enterprise_id": enterprise_id},
    )
    row = result.mappings().one_or_none()
    if row is None:
        raise HTTPException(status_code=404, detail="Enterprise not found")
    profile = dict(row)
    types = await session.execute(
        text(
            """
            SELECT business_type
            FROM enterprise_business_type
            WHERE enterprise_id = :enterprise_id
            ORDER BY business_type
            """
        ),
        {"enterprise_id": enterprise_id},
    )
    profile["business_types"] = [item for item in types.scalars().all()]
    return profile


@router.get("")
async def get_enterprise_profile(
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _membership_role(session, account["id"], enterprise_id)
    return await _load_profile(session, enterprise_id)


@router.put("")
async def update_enterprise_profile(
    payload: EnterpriseProfileUpdate,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], payload.enterprise_id)
    await session.commit()
    async with session.begin():
        await _require_writer(session, account["id"], payload.enterprise_id)
        conditions = "id = :enterprise_id"
        params: dict[str, Any] = {
            "enterprise_id": payload.enterprise_id,
            "legal_name": payload.legal_name,
            "country_code": payload.country_code,
            "registration_authority": payload.registration_authority,
            "registration_number": payload.registration_number,
            "legal_form": payload.legal_form,
            "established_on": payload.established_on,
            "registration_status": payload.registration_status,
            "registered_country_code": payload.registered_country_code,
            "registered_admin_area_1": payload.registered_admin_area_1,
            "registered_city": payload.registered_city,
            "registered_address_line": payload.registered_address_line,
            "registered_postal_code": payload.registered_postal_code,
            "profile_description": payload.profile_description,
        }
        if payload.expected_updated_at is not None:
            conditions += " AND updated_at = :expected_updated_at"
            params["expected_updated_at"] = payload.expected_updated_at
        updated = await session.execute(
            text(
                f"""
                UPDATE enterprise
                SET legal_name = :legal_name,
                    country_code = :country_code,
                    registration_authority = :registration_authority,
                    registration_number = :registration_number,
                    legal_form = :legal_form,
                    established_on = :established_on,
                    registration_status = :registration_status,
                    registered_country_code = :registered_country_code,
                    registered_admin_area_1 = :registered_admin_area_1,
                    registered_city = :registered_city,
                    registered_address_line = :registered_address_line,
                    registered_postal_code = :registered_postal_code,
                    profile_description = :profile_description,
                    updated_at = now()
                WHERE {conditions}
                RETURNING id::text AS enterprise_id
                """
            ),
            params,
        )
        if updated.scalar_one_or_none() is None:
            exists = await session.execute(
                text("SELECT updated_at FROM enterprise WHERE id = :enterprise_id"),
                {"enterprise_id": payload.enterprise_id},
            )
            current = exists.scalar_one_or_none()
            if current is None:
                raise HTTPException(status_code=404, detail="Enterprise not found")
            raise HTTPException(
                status_code=409,
                detail={
                    "code": "enterprise_profile_conflict",
                    "message": "Enterprise profile changed; reload before saving",
                    "current_updated_at": current.isoformat(),
                },
            )
        await session.execute(
            text("DELETE FROM enterprise_business_type WHERE enterprise_id = :enterprise_id"),
            {"enterprise_id": payload.enterprise_id},
        )
        for business_type in payload.business_types:
            await session.execute(
                text(
                    """
                    INSERT INTO enterprise_business_type (enterprise_id, business_type)
                    VALUES (:enterprise_id, :business_type)
                    """
                ),
                {
                    "enterprise_id": payload.enterprise_id,
                    "business_type": business_type,
                },
            )
    return await _load_profile(session, payload.enterprise_id)
