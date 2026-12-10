from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.platform_permissions import require_platform_permission
from app.db.session import get_db_session

router = APIRouter(prefix="/platform/supplier-applications", tags=["platform-supplier-review"])


class ReviewComment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    comment: str | None = Field(default=None, max_length=5000)


async def _transition_application(
    *,
    application_id: UUID,
    account: dict[str, Any],
    session: AsyncSession,
    request: Request,
    action: Literal["start_review", "request_supplement", "approve", "reject"],
    expected_status: str,
    next_status: str,
    comment: str | None,
    require_comment: bool = False,
) -> dict[str, Any]:
    if require_comment and not (comment and comment.strip()):
        raise HTTPException(status_code=422, detail="A reason is required for this action")

    async with session.begin():
        result = await session.execute(
            text(
                """
                SELECT id, status, current_revision_no
                FROM supplier_application
                WHERE id = :application_id
                FOR UPDATE
                """
            ),
            {"application_id": application_id},
        )
        application = result.mappings().one_or_none()
        if application is None:
            raise HTTPException(status_code=404, detail="Supplier application not found")
        if application["status"] != expected_status:
            raise HTTPException(
                status_code=409,
                detail=f"Action {action} requires status {expected_status}",
            )
        if application["current_revision_no"] < 1:
            raise HTTPException(status_code=409, detail="Application has no submitted revision")

        revision_result = await session.execute(
            text(
                """
                SELECT id, revision_no
                FROM supplier_application_revision
                WHERE application_id = :application_id
                  AND revision_no = :revision_no
                """
            ),
            {
                "application_id": application_id,
                "revision_no": application["current_revision_no"],
            },
        )
        revision = revision_result.mappings().one_or_none()
        if revision is None:
            raise HTTPException(status_code=409, detail="Current immutable application revision is missing")

        event_result = await session.execute(
            text(
                """
                INSERT INTO supplier_application_review_event
                    (application_id, revision_id, reviewer_account_id, action, comment)
                VALUES
                    (:application_id, :revision_id, CAST(:reviewer_id AS uuid), :action, :comment)
                RETURNING id::text AS id, created_at
                """
            ),
            {
                "application_id": application_id,
                "revision_id": revision["id"],
                "reviewer_id": account["id"],
                "action": action,
                "comment": comment.strip() if comment else None,
            },
        )
        event = dict(event_result.mappings().one())

        await session.execute(
            text(
                """
                UPDATE supplier_application
                SET status = :next_status,
                    decided_at = CASE WHEN :is_decision THEN now() ELSE decided_at END,
                    updated_at = now()
                WHERE id = :application_id
                """
            ),
            {
                "next_status": next_status,
                "is_decision": action in ("approve", "reject"),
                "application_id": application_id,
            },
        )
        await session.execute(
            text(
                """
                INSERT INTO platform_audit_event
                    (actor_account_id, actor_type, action, resource_type, resource_id,
                     outcome, request_id, metadata)
                VALUES
                    (CAST(:actor_id AS uuid), 'platform_operator', :action,
                     'supplier_application', :resource_id, 'success', :request_id,
                     CAST(:metadata AS jsonb))
                """
            ),
            {
                "actor_id": account["id"],
                "action": f"supplier_application.{action}",
                "resource_id": application_id,
                "request_id": request.headers.get("x-request-id"),
                "metadata": (
                    '{"revision_no":'
                    + str(revision["revision_no"])
                    + ',"review_event_id":"'
                    + event["id"]
                    + '"}'
                ),
            },
        )

    return {
        "application_id": str(application_id),
        "status": next_status,
        "revision_no": revision["revision_no"],
        "review_event": event,
    }


@router.get("")
async def list_platform_supplier_applications(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    _: Annotated[dict[str, Any], Depends(require_platform_permission("supplier_application.read"))],
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    result = await session.execute(
        text(
            """
            SELECT id::text AS id, application_kind, enterprise_id::text AS enterprise_id,
                   target_factory_profile_id::text AS target_factory_profile_id,
                   status, current_revision_no, submitted_at, updated_at
            FROM supplier_application
            WHERE status IN ('submitted','under_review')
            ORDER BY submitted_at ASC NULLS LAST, id
            LIMIT :limit OFFSET :offset
            """
        ),
        {"limit": limit, "offset": offset},
    )
    return {"items": [dict(row) for row in result.mappings().all()], "limit": limit, "offset": offset}


@router.get("/{application_id}")
async def get_platform_supplier_application(
    application_id: UUID,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    _: Annotated[dict[str, Any], Depends(require_platform_permission("supplier_application.read"))],
) -> dict[str, Any]:
    result = await session.execute(
        text(
            """
            SELECT a.id::text AS id, a.application_kind, a.enterprise_id::text AS enterprise_id,
                   a.target_factory_profile_id::text AS target_factory_profile_id,
                   a.status, a.current_revision_no, a.submitted_at, a.updated_at,
                   r.id::text AS revision_id, r.revision_no, r.payload, r.content_sha256,
                   r.submitted_at AS revision_submitted_at
            FROM supplier_application a
            LEFT JOIN supplier_application_revision r
              ON r.application_id = a.id AND r.revision_no = a.current_revision_no
            WHERE a.id = :application_id
            """
        ),
        {"application_id": application_id},
    )
    application = result.mappings().one_or_none()
    if application is None:
        raise HTTPException(status_code=404, detail="Supplier application not found")

    events = await session.execute(
        text(
            """
            SELECT id::text AS id, revision_id::text AS revision_id, action,
                   comment, created_at
            FROM supplier_application_review_event
            WHERE application_id = :application_id
            ORDER BY created_at, id
            """
        ),
        {"application_id": application_id},
    )
    return {**dict(application), "review_events": [dict(row) for row in events.mappings().all()]}


@router.post("/{application_id}/start-review")
async def start_supplier_application_review(
    application_id: UUID,
    body: ReviewComment,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    account: Annotated[dict[str, Any], Depends(require_platform_permission("supplier_application.review"))],
) -> dict[str, Any]:
    return await _transition_application(
        application_id=application_id,
        account=account,
        session=session,
        request=request,
        action="start_review",
        expected_status="submitted",
        next_status="under_review",
        comment=body.comment,
    )


@router.post("/{application_id}/request-supplement")
async def request_supplier_application_supplement(
    application_id: UUID,
    body: ReviewComment,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    account: Annotated[dict[str, Any], Depends(require_platform_permission("supplier_application.request_supplement"))],
) -> dict[str, Any]:
    return await _transition_application(
        application_id=application_id,
        account=account,
        session=session,
        request=request,
        action="request_supplement",
        expected_status="under_review",
        next_status="supplement_required",
        comment=body.comment,
        require_comment=True,
    )


@router.post("/{application_id}/approve")
async def approve_supplier_application(
    application_id: UUID,
    body: ReviewComment,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    account: Annotated[dict[str, Any], Depends(require_platform_permission("supplier_application.decide"))],
) -> dict[str, Any]:
    return await _transition_application(
        application_id=application_id,
        account=account,
        session=session,
        request=request,
        action="approve",
        expected_status="under_review",
        next_status="approved",
        comment=body.comment,
    )


@router.post("/{application_id}/reject")
async def reject_supplier_application(
    application_id: UUID,
    body: ReviewComment,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    account: Annotated[dict[str, Any], Depends(require_platform_permission("supplier_application.decide"))],
) -> dict[str, Any]:
    return await _transition_application(
        application_id=application_id,
        account=account,
        session=session,
        request=request,
        action="reject",
        expected_status="under_review",
        next_status="rejected",
        comment=body.comment,
        require_comment=True,
    )
