import hashlib
import json
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_account
from app.db.session import get_db_session
from app.schemas.application_steps import validate_completed_step

router = APIRouter(prefix="/supplier-applications", tags=["supplier-applications"])

StepCode = Literal[
    "enterprise",
    "factory",
    "products",
    "equipment_capacity",
    "quality_qualification",
    "site_media",
    "submit",
]
ApplicationKind = Literal["new_supplier", "existing_factory"]


class ApplicationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    application_kind: ApplicationKind = "new_supplier"
    enterprise_id: UUID | None = None
    target_factory_profile_id: UUID | None = None


class StepDraftUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    payload: dict[str, Any] = Field(default_factory=dict)
    step_status: Literal["in_progress", "complete"] = "in_progress"


async def _require_enterprise_editor(
    session: AsyncSession,
    account_id: str,
    enterprise_id: UUID,
) -> None:
    result = await session.execute(
        text(
            """
            SELECT 1
            FROM enterprise_membership em
            JOIN enterprise e ON e.id = em.enterprise_id
            WHERE em.user_account_id = CAST(:account_id AS uuid)
              AND em.enterprise_id = :enterprise_id
              AND em.membership_status = 'active'
              AND em.membership_role IN ('owner', 'admin', 'editor')
              AND e.record_status = 'active'
            """
        ),
        {"account_id": account_id, "enterprise_id": enterprise_id},
    )
    if result.scalar_one_or_none() is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Active enterprise editor membership required",
        )


async def _get_owned_application(
    session: AsyncSession,
    account_id: str,
    application_id: UUID,
    *,
    for_update: bool = False,
    require_write: bool = False,
) -> dict[str, Any]:
    lock_clause = "FOR UPDATE" if for_update else ""
    result = await session.execute(
        text(
            f"""
            SELECT id::text AS id, applicant_account_id::text AS applicant_account_id,
                   application_kind, enterprise_id::text AS enterprise_id,
                   target_factory_profile_id::text AS target_factory_profile_id,
                   status, current_revision_no, submitted_at, decided_at,
                   created_at, updated_at
            FROM supplier_application
            WHERE id = :application_id
            {lock_clause}
            """
        ),
        {"application_id": application_id},
    )
    application = result.mappings().one_or_none()
    if application is None:
        raise HTTPException(status_code=404, detail="Supplier application not found")

    enterprise_id = application["enterprise_id"]
    if enterprise_id is None:
        if application["applicant_account_id"] != account_id:
            raise HTTPException(status_code=404, detail="Supplier application not found")
        return dict(application)

    membership = await session.execute(
        text(
            """
            SELECT em.membership_role
            FROM enterprise_membership em
            JOIN enterprise e ON e.id = em.enterprise_id
            WHERE em.user_account_id = CAST(:account_id AS uuid)
              AND em.enterprise_id = CAST(:enterprise_id AS uuid)
              AND em.membership_status = 'active'
              AND em.membership_role IN ('owner', 'admin', 'editor', 'viewer')
              AND e.record_status = 'active'
            """
        ),
        {"account_id": account_id, "enterprise_id": enterprise_id},
    )
    role = membership.scalar_one_or_none()
    if role is None:
        raise HTTPException(status_code=404, detail="Supplier application not found")
    if require_write and role == "viewer":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Viewer membership is read-only",
        )
    return dict(application)

@router.post("", status_code=status.HTTP_201_CREATED)
async def create_supplier_application(
    body: ApplicationCreate,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    account: Annotated[dict[str, Any], Depends(get_current_account)],
) -> dict[str, Any]:
    if body.application_kind == "new_supplier" and body.target_factory_profile_id is not None:
        raise HTTPException(
            status_code=422,
            detail="New supplier applications cannot target an existing factory profile",
        )
    if (
        body.application_kind == "existing_factory"
        and (body.enterprise_id is None or body.target_factory_profile_id is None)
    ):
        raise HTTPException(
            status_code=422,
            detail="Existing factory applications require enterprise_id and target_factory_profile_id",
        )

    async with session.begin():
        if body.enterprise_id is not None:
            await _require_enterprise_editor(session, account["id"], body.enterprise_id)

        if body.application_kind == "existing_factory":
            relation = await session.execute(
                text(
                    """
                    SELECT 1
                    FROM enterprise_factory_relation
                    WHERE enterprise_id = :enterprise_id
                      AND factory_profile_id = :factory_id
                      AND relation_status = 'active'
                    """
                ),
                {
                    "enterprise_id": body.enterprise_id,
                    "factory_id": body.target_factory_profile_id,
                },
            )
            if relation.scalar_one_or_none() is None:
                raise HTTPException(
                    status_code=404,
                    detail="Active enterprise-factory relation not found",
                )

        result = await session.execute(
            text(
                """
                INSERT INTO supplier_application
                    (applicant_account_id, application_kind, enterprise_id, target_factory_profile_id)
                VALUES
                    (CAST(:account_id AS uuid), :application_kind, :enterprise_id, :factory_id)
                RETURNING id::text AS id, application_kind, enterprise_id::text AS enterprise_id,
                          target_factory_profile_id::text AS target_factory_profile_id,
                          status, current_revision_no, created_at, updated_at
                """
            ),
            {
                "account_id": account["id"],
                "application_kind": body.application_kind,
                "enterprise_id": body.enterprise_id,
                "factory_id": body.target_factory_profile_id,
            },
        )
        application = dict(result.mappings().one())
        await session.execute(
            text(
                """
                INSERT INTO supplier_application_step
                    (application_id, step_code, step_status, draft_payload)
                SELECT :application_id, step_code, 'empty', '{}'::jsonb
                FROM unnest(ARRAY[
                    'enterprise', 'factory', 'products', 'equipment_capacity',
                    'quality_qualification', 'site_media', 'submit'
                ]::varchar[]) AS steps(step_code)
                """
            ),
            {"application_id": UUID(application["id"])},
        )

    return application


@router.get("")
async def list_supplier_applications(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    account: Annotated[dict[str, Any], Depends(get_current_account)],
) -> dict[str, Any]:
    result = await session.execute(
        text(
            """
            SELECT id::text AS id, application_kind, enterprise_id::text AS enterprise_id,
                   target_factory_profile_id::text AS target_factory_profile_id,
                   status, current_revision_no, submitted_at, decided_at,
                   created_at, updated_at
            FROM supplier_application
            WHERE (
                enterprise_id IS NULL
                AND applicant_account_id = CAST(:account_id AS uuid)
            ) OR (
                enterprise_id IS NOT NULL
                AND EXISTS (
                    SELECT 1
                    FROM enterprise_membership em
                    JOIN enterprise e ON e.id = em.enterprise_id
                    WHERE em.enterprise_id = supplier_application.enterprise_id
                      AND em.user_account_id = CAST(:account_id AS uuid)
                      AND em.membership_status = 'active'
                      AND em.membership_role IN ('owner', 'admin', 'editor', 'viewer')
                      AND e.record_status = 'active'
                )
            )
            ORDER BY updated_at DESC, id
            """
        ),
        {"account_id": account["id"]},
    )
    return {"items": [dict(row) for row in result.mappings().all()]}


@router.get("/{application_id}")
async def get_supplier_application(
    application_id: UUID,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    account: Annotated[dict[str, Any], Depends(get_current_account)],
) -> dict[str, Any]:
    application = await _get_owned_application(session, account["id"], application_id)
    result = await session.execute(
        text(
            """
            SELECT step_code, step_status, draft_payload, updated_at
            FROM supplier_application_step
            WHERE application_id = :application_id
            ORDER BY CASE step_code
                WHEN 'enterprise' THEN 1 WHEN 'factory' THEN 2 WHEN 'products' THEN 3
                WHEN 'equipment_capacity' THEN 4 WHEN 'quality_qualification' THEN 5
                WHEN 'site_media' THEN 6 ELSE 7 END
            """
        ),
        {"application_id": application_id},
    )
    application["steps"] = [dict(row) for row in result.mappings().all()]
    return application


@router.put("/{application_id}/steps/{step_code}")
async def save_supplier_application_step(
    application_id: UUID,
    step_code: StepCode,
    body: StepDraftUpdate,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    account: Annotated[dict[str, Any], Depends(get_current_account)],
) -> dict[str, Any]:
    if len(json.dumps(body.payload, ensure_ascii=False).encode("utf-8")) > 200_000:
        raise HTTPException(status_code=413, detail="Step payload exceeds 200 KB")
    if step_code == "submit":
        raise HTTPException(
            status_code=422,
            detail="The submit step is completed only by the submission command",
        )
    if body.step_status == "complete":
        try:
            validate_completed_step(step_code, body.payload)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc

    async with session.begin():
        application = await _get_owned_application(
            session,
            account["id"],
            application_id,
            for_update=True,
            require_write=True,
        )
        if application["status"] not in ("draft", "supplement_required"):
            raise HTTPException(
                status_code=409,
                detail="Only draft or supplement-required applications can be edited",
            )

        result = await session.execute(
            text(
                """
                INSERT INTO supplier_application_step
                    (application_id, step_code, step_status, draft_payload, updated_at)
                VALUES
                    (:application_id, :step_code, :step_status, CAST(:payload AS jsonb), now())
                ON CONFLICT (application_id, step_code)
                DO UPDATE SET
                    step_status = EXCLUDED.step_status,
                    draft_payload = EXCLUDED.draft_payload,
                    updated_at = now()
                RETURNING step_code, step_status, draft_payload, updated_at
                """
            ),
            {
                "application_id": application_id,
                "step_code": step_code,
                "step_status": body.step_status,
                "payload": json.dumps(body.payload, ensure_ascii=False),
            },
        )
        await session.execute(
            text("UPDATE supplier_application SET updated_at = now() WHERE id = :id"),
            {"id": application_id},
        )
        step = dict(result.mappings().one())

    return {"application_id": str(application_id), **step}


@router.post("/{application_id}/submit")
async def submit_supplier_application(
    application_id: UUID,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    account: Annotated[dict[str, Any], Depends(get_current_account)],
) -> dict[str, Any]:
    required_steps = (
        "enterprise",
        "factory",
        "products",
        "equipment_capacity",
        "quality_qualification",
        "site_media",
    )

    async with session.begin():
        application = await _get_owned_application(
            session,
            account["id"],
            application_id,
            for_update=True,
            require_write=True,
        )
        if application["status"] not in ("draft", "supplement_required"):
            raise HTTPException(
                status_code=409,
                detail="Only draft or supplement-required applications can be submitted",
            )

        result = await session.execute(
            text(
                """
                SELECT step_code, step_status, draft_payload
                FROM supplier_application_step
                WHERE application_id = :application_id
                FOR UPDATE
                """
            ),
            {"application_id": application_id},
        )
        steps = {row["step_code"]: dict(row) for row in result.mappings().all()}
        missing = [
            step_code
            for step_code in required_steps
            if step_code not in steps or steps[step_code]["step_status"] != "complete"
        ]
        invalid_steps: dict[str, str] = {}
        for step_code in required_steps:
            if step_code in steps and steps[step_code]["step_status"] == "complete":
                try:
                    validate_completed_step(step_code, steps[step_code]["draft_payload"])
                except ValueError as exc:
                    invalid_steps[step_code] = str(exc)
        if missing or invalid_steps:
            raise HTTPException(
                status_code=409,
                detail={
                    "message": "Required application steps are incomplete or invalid",
                    "missing_steps": missing,
                    "invalid_steps": invalid_steps,
                },
            )

        attachment_result = await session.execute(
            text(
                """
                SELECT id::text AS id, step_code, file_asset_id::text AS file_asset_id,
                       file_asset_version_id::text AS file_asset_version_id,
                       sha256, file_name, detected_mime_type, file_size_bytes,
                       attachment_status, scan_status
                FROM supplier_application_attachment
                WHERE application_id = :application_id
                  AND deleted_at IS NULL
                ORDER BY created_at, id
                """
            ),
            {"application_id": application_id},
        )
        attachment_snapshot = [
            dict(row) for row in attachment_result.mappings().all()
        ]

        revision_no = application["current_revision_no"] + 1
        snapshot = {
            "application_id": str(application_id),
            "application_kind": application["application_kind"],
            "enterprise_id": application["enterprise_id"],
            "target_factory_profile_id": application["target_factory_profile_id"],
            "steps": {
                step_code: steps[step_code]["draft_payload"]
                for step_code in required_steps
            },
            "attachments": attachment_snapshot,
        }
        serialized = json.dumps(
            snapshot,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()

        revision_result = await session.execute(
            text(
                """
                INSERT INTO supplier_application_revision
                    (application_id, revision_no, payload, submitted_by_account_id, content_sha256)
                VALUES
                    (:application_id, :revision_no, CAST(:payload AS jsonb),
                     CAST(:account_id AS uuid), :content_sha256)
                RETURNING id::text AS id, revision_no, content_sha256, submitted_at
                """
            ),
            {
                "application_id": application_id,
                "revision_no": revision_no,
                "payload": serialized,
                "account_id": account["id"],
                "content_sha256": digest,
            },
        )
        revision = dict(revision_result.mappings().one())

        # Newly uploaded attachments are bound to this immutable submitted revision.
        # Existing attachment references remain in older revisions and are copied into
        # the new revision payload without mutating their original revision association.
        await session.execute(
            text(
                """
                UPDATE supplier_application_attachment
                SET revision_id = CAST(:revision_id AS uuid)
                WHERE application_id = :application_id
                  AND revision_id IS NULL
                  AND deleted_at IS NULL
                """
            ),
            {"revision_id": revision["id"], "application_id": application_id},
        )

        await session.execute(
            text(
                """
                UPDATE supplier_application
                SET status = 'submitted',
                    current_revision_no = :revision_no,
                    submitted_at = now(),
                    updated_at = now()
                WHERE id = :application_id
                """
            ),
            {"revision_no": revision_no, "application_id": application_id},
        )
        await session.execute(
            text(
                """
                INSERT INTO supplier_application_step
                    (application_id, step_code, step_status, draft_payload, updated_at)
                VALUES (:application_id, 'submit', 'complete', '{}'::jsonb, now())
                ON CONFLICT (application_id, step_code)
                DO UPDATE SET step_status = 'complete', updated_at = now()
                """
            ),
            {"application_id": application_id},
        )

    return {
        "application_id": str(application_id),
        "status": "submitted",
        "revision": revision,
    }


@router.get("/{application_id}/revisions")
async def list_supplier_application_revisions(
    application_id: UUID,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    account: Annotated[dict[str, Any], Depends(get_current_account)],
) -> dict[str, Any]:
    await _get_owned_application(session, account["id"], application_id)
    result = await session.execute(
        text(
            """
            SELECT id::text AS id, revision_no, payload, content_sha256, submitted_at
            FROM supplier_application_revision
            WHERE application_id = :application_id
            ORDER BY revision_no DESC
            """
        ),
        {"application_id": application_id},
    )
    return {"items": [dict(row) for row in result.mappings().all()]}
