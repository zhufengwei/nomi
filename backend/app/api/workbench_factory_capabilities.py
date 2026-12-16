"""Factory-level OEM/ODM capability declarations.

These labels are what a factory declares about itself. They are deliberately
separate from an enterprise's business roles and from per-product production
relations, and they are not a NOMI certification.
"""

from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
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

WRITER_RELATION_TYPES = {"owner", "operator", "authorized_manager"}

CAPABILITY_RETURNING = """
    d.capability_code,
    d.source_kind,
    d.note,
    d.updated_at,
    e.id::text AS declaring_enterprise_id,
    e.legal_name AS declaring_enterprise_name
"""


class CapabilityItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: Literal["oem", "odm"]
    note: str | None = Field(default=None, max_length=500)


class CapabilityReplace(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    capabilities: list[CapabilityItem] = Field(default_factory=list)


async def _writing_relation(
    session: AsyncSession,
    enterprise_id: UUID,
    factory_id: UUID,
) -> dict[str, Any]:
    result = await session.execute(
        text(
            """
            SELECT r.id::text AS relation_id, r.relation_type
            FROM enterprise_factory_relation r
            JOIN factory_profile fp ON fp.id = r.factory_profile_id
            WHERE r.enterprise_id = :enterprise_id
              AND r.factory_profile_id = :factory_id
              AND r.relation_status = 'active'
              AND fp.profile_status <> 'archived'
            """
        ),
        {"enterprise_id": enterprise_id, "factory_id": factory_id},
    )
    relation = result.mappings().one_or_none()
    if relation is None:
        raise HTTPException(status_code=404, detail="Factory not found for this enterprise")
    if relation["relation_type"] not in WRITER_RELATION_TYPES:
        raise HTTPException(
            status_code=403,
            detail="Only an owning or operating enterprise may declare factory capabilities",
        )
    return dict(relation)


async def _visible_capabilities(
    session: AsyncSession,
    factory_id: UUID,
) -> list[dict[str, Any]]:
    result = await session.execute(
        text(
            f"""
            SELECT {CAPABILITY_RETURNING}
            FROM factory_capability_declaration d
            JOIN enterprise e ON e.id = d.declaring_enterprise_id
            JOIN enterprise_factory_relation r
              ON r.id = d.enterprise_factory_relation_id
            JOIN factory_profile fp ON fp.id = d.factory_profile_id
            WHERE d.factory_profile_id = :factory_id
              AND d.declaration_status = 'active'
              AND r.relation_status = 'active'
              AND fp.profile_status <> 'archived'
            ORDER BY d.capability_code, e.legal_name
            """
        ),
        {"factory_id": factory_id},
    )
    return [dict(row) for row in result.mappings().all()]


@router.get("/{factory_id}/capabilities")
async def list_factory_capabilities(
    factory_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _membership_role(session, account["id"], enterprise_id)
    await _require_factory_access(session, enterprise_id, factory_id)
    items = await _visible_capabilities(session, factory_id)
    return {"items": items}


@router.put("/{factory_id}/capabilities")
async def replace_factory_capabilities(
    factory_id: UUID,
    payload: CapabilityReplace,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _require_writer(session, account["id"], payload.enterprise_id)
    await _require_factory_access(session, payload.enterprise_id, factory_id)
    codes = [item.code for item in payload.capabilities]
    if len(set(codes)) != len(codes):
        raise HTTPException(status_code=422, detail="Duplicate capability codes are not allowed")

    await session.commit()
    async with session.begin():
        await _require_writer(session, account["id"], payload.enterprise_id)
        await _require_factory_access(session, payload.enterprise_id, factory_id)
        relation = await _writing_relation(session, payload.enterprise_id, factory_id)
        for item in payload.capabilities:
            await session.execute(
                text(
                    """
                    INSERT INTO factory_capability_declaration
                        (factory_profile_id, capability_code, declaring_enterprise_id,
                         enterprise_factory_relation_id, declaration_status,
                         source_kind, note, declared_by_account_id)
                    VALUES
                        (:factory_id, :capability_code, :enterprise_id,
                         CAST(:relation_id AS uuid), 'active',
                         'self_declared', :note, CAST(:account_id AS uuid))
                    ON CONFLICT
                        (factory_profile_id, capability_code, declaring_enterprise_id)
                    DO UPDATE SET
                        enterprise_factory_relation_id =
                            EXCLUDED.enterprise_factory_relation_id,
                        declaration_status = 'active',
                        source_kind = 'self_declared',
                        note = EXCLUDED.note,
                        declared_by_account_id = EXCLUDED.declared_by_account_id,
                        updated_at = now(),
                        withdrawn_at = NULL
                    """
                ),
                {
                    "factory_id": factory_id,
                    "capability_code": item.code,
                    "enterprise_id": payload.enterprise_id,
                    "relation_id": relation["relation_id"],
                    "note": item.note,
                    "account_id": account["id"],
                },
            )
        await session.execute(
            text(
                """
                UPDATE factory_capability_declaration
                SET declaration_status = 'withdrawn',
                    withdrawn_at = now(),
                    updated_at = now()
                WHERE factory_profile_id = :factory_id
                  AND declaring_enterprise_id = :enterprise_id
                  AND declaration_status = 'active'
                  AND NOT (capability_code = ANY(CAST(:codes AS text[])))
                """
            ),
            {
                "factory_id": factory_id,
                "enterprise_id": payload.enterprise_id,
                "codes": codes,
            },
        )
    items = await _visible_capabilities(session, factory_id)
    return {"items": items}
