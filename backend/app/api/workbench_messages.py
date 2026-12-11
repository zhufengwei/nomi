from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_current_account
from app.db.session import get_db_session

router = APIRouter(prefix="/workbench/messages", tags=["factory-workbench-messages"])

ConversationType = Literal[
    "cooperation_request",
    "purchase_inquiry",
    "sourcing_request",
    "group_production_invitation",
]


class ConversationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    recipient_enterprise_id: UUID
    conversation_type: ConversationType
    subject: str = Field(min_length=1, max_length=240)
    body: str = Field(min_length=1, max_length=10000)

    @field_validator("subject", "body")
    @classmethod
    def reject_whitespace_only(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("This field cannot contain only whitespace")
        return normalized


class MessageReply(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    body: str = Field(min_length=1, max_length=10000)

    @field_validator("body")
    @classmethod
    def reject_whitespace_only(cls, value: str) -> str:
        normalized = value.strip()
        if not normalized:
            raise ValueError("Message body cannot contain only whitespace")
        return normalized


class ConversationDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    decision: Literal["accept", "decline"]


async def _membership_identity(
    session: AsyncSession,
    account_id: str,
    enterprise_id: UUID,
) -> dict[str, Any]:
    result = await session.execute(
        text(
            """
            SELECT id::text AS membership_id, membership_role
            FROM enterprise_membership
            WHERE user_account_id = CAST(:account_id AS uuid)
              AND enterprise_id = :enterprise_id
              AND membership_status = 'active'
            """
        ),
        {"account_id": account_id, "enterprise_id": enterprise_id},
    )
    membership = result.mappings().one_or_none()
    if membership is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Active enterprise membership required",
        )
    return dict(membership)


async def _membership_role(
    session: AsyncSession,
    account_id: str,
    enterprise_id: UUID,
) -> str:
    membership = await _membership_identity(session, account_id, enterprise_id)
    return membership["membership_role"]


async def _require_writer(
    session: AsyncSession,
    account_id: str,
    enterprise_id: UUID,
) -> str:
    membership = await _membership_identity(session, account_id, enterprise_id)
    if membership["membership_role"] not in {"owner", "admin", "editor"}:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Enterprise editor membership required",
        )
    return membership["membership_id"]


async def _get_conversation(
    session: AsyncSession,
    conversation_id: UUID,
    enterprise_id: UUID,
) -> dict[str, Any]:
    result = await session.execute(
        text(
            """
            SELECT
                c.id::text AS id,
                c.conversation_type,
                c.subject,
                c.initiator_enterprise_id::text AS initiator_enterprise_id,
                c.recipient_enterprise_id::text AS recipient_enterprise_id,
                c.status,
                CASE WHEN c.recipient_enterprise_id = :enterprise_id THEN 'inbox' ELSE 'sent' END AS box,
                CASE WHEN c.recipient_enterprise_id = :enterprise_id
                     THEN COALESCE(initiator.legal_name, '诺米平台')
                     ELSE recipient.legal_name END AS counterparty_name,
                c.created_at,
                c.updated_at
            FROM platform_conversation c
            LEFT JOIN enterprise initiator ON initiator.id = c.initiator_enterprise_id
            JOIN enterprise recipient ON recipient.id = c.recipient_enterprise_id
            WHERE c.id = :conversation_id
              AND (
                c.initiator_enterprise_id = :enterprise_id
                OR c.recipient_enterprise_id = :enterprise_id
              )
            """
        ),
        {"conversation_id": conversation_id, "enterprise_id": enterprise_id},
    )
    conversation = result.mappings().one_or_none()
    if conversation is None:
        raise HTTPException(status_code=404, detail="Conversation not found")
    return dict(conversation)


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_conversation(
    payload: ConversationCreate,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    membership_id = await _require_writer(session, account["id"], payload.enterprise_id)
    if payload.enterprise_id == payload.recipient_enterprise_id:
        raise HTTPException(status_code=422, detail="An enterprise cannot message itself")

    target = await session.execute(
        text(
            """
            SELECT 1
            FROM enterprise_directory_profile d
            JOIN enterprise e ON e.id = d.enterprise_id
            WHERE d.enterprise_id = :recipient_enterprise_id
              AND d.visibility_scope = 'platform'
              AND e.record_status = 'active'
            """
        ),
        {"recipient_enterprise_id": payload.recipient_enterprise_id},
    )
    if target.scalar_one_or_none() is None:
        raise HTTPException(status_code=404, detail="Platform-visible enterprise not found")

    await session.commit()
    async with session.begin():
        created = await session.execute(
            text(
                """
                INSERT INTO platform_conversation
                    (conversation_type, subject, initiator_account_id,
                     initiator_enterprise_id, initiator_membership_id,
                     recipient_enterprise_id)
                VALUES
                    (:conversation_type, :subject, CAST(:account_id AS uuid),
                     :enterprise_id, CAST(:membership_id AS uuid),
                     :recipient_enterprise_id)
                RETURNING id::text AS id, status, created_at
                """
            ),
            {
                "conversation_type": payload.conversation_type,
                "subject": payload.subject.strip(),
                "account_id": account["id"],
                "enterprise_id": payload.enterprise_id,
                "membership_id": membership_id,
                "recipient_enterprise_id": payload.recipient_enterprise_id,
            },
        )
        conversation = dict(created.mappings().one())
        await session.execute(
            text(
                """
                INSERT INTO platform_message
                    (conversation_id, sender_kind, sender_account_id,
                     sender_enterprise_id, sender_membership_id, message_type, body)
                VALUES
                    (CAST(:conversation_id AS uuid), 'user', CAST(:account_id AS uuid),
                     :enterprise_id, CAST(:membership_id AS uuid), :message_type, :body)
                """
            ),
            {
                "conversation_id": conversation["id"],
                "account_id": account["id"],
                "enterprise_id": payload.enterprise_id,
                "membership_id": membership_id,
                "message_type": payload.conversation_type,
                "body": payload.body.strip(),
            },
        )
    return {
        "id": conversation["id"],
        "status": conversation["status"],
        "created_at": conversation["created_at"],
    }


@router.get("")
async def list_conversations(
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
    box: Literal["inbox", "sent", "all"] = "inbox",
    unread_only: bool = False,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
    offset: Annotated[int, Query(ge=0, le=10000)] = 0,
) -> dict[str, Any]:
    await _membership_role(session, account["id"], enterprise_id)
    result = await session.execute(
        text(
            """
            WITH conversation_rows AS (
                SELECT
                    c.id::text AS id,
                    c.conversation_type,
                    c.subject,
                    c.status,
                    c.created_at,
                    c.updated_at,
                    CASE
                      WHEN c.initiator_enterprise_id = :enterprise_id THEN 'sent'
                      ELSE 'inbox'
                    END AS box,
                    CASE
                      WHEN c.initiator_enterprise_id = :enterprise_id THEN recipient.legal_name
                      ELSE COALESCE(initiator.legal_name, '诺米平台')
                    END AS counterparty_name,
                    last_message.body AS last_message_body,
                    last_message.created_at AS last_message_at,
                    last_message.sender_enterprise_id::text AS last_sender_enterprise_id,
                    EXISTS (
                        SELECT 1
                        FROM platform_message unread_message
                        LEFT JOIN platform_conversation_read_state read_state
                          ON read_state.conversation_id = c.id
                         AND read_state.account_id = CAST(:account_id AS uuid)
                        WHERE unread_message.conversation_id = c.id
                          AND (
                            unread_message.sender_kind = 'system'
                            OR unread_message.sender_enterprise_id <> :enterprise_id
                          )
                          AND unread_message.created_at >
                              COALESCE(read_state.last_read_at, '-infinity'::timestamptz)
                    ) AS unread
                FROM platform_conversation c
                LEFT JOIN enterprise initiator ON initiator.id = c.initiator_enterprise_id
                JOIN enterprise recipient ON recipient.id = c.recipient_enterprise_id
                LEFT JOIN LATERAL (
                    SELECT m.body, m.created_at, m.sender_enterprise_id
                    FROM platform_message m
                    WHERE m.conversation_id = c.id
                    ORDER BY m.created_at DESC, m.id DESC
                    LIMIT 1
                ) last_message ON TRUE
                WHERE (
                    c.initiator_enterprise_id = :enterprise_id
                    OR c.recipient_enterprise_id = :enterprise_id
                )
                  AND (
                    :box = 'all'
                    OR (:box = 'inbox' AND c.recipient_enterprise_id = :enterprise_id)
                    OR (:box = 'sent' AND c.initiator_enterprise_id = :enterprise_id)
                  )
            )
            SELECT
                id, conversation_type, subject, status, created_at, updated_at,
                box, counterparty_name, last_message_body, last_message_at,
                last_sender_enterprise_id, unread, count(*) OVER() AS total_count
            FROM conversation_rows
            WHERE (NOT :unread_only OR unread)
            ORDER BY updated_at DESC, id
            LIMIT :limit OFFSET :offset
            """
        ),
        {
            "enterprise_id": enterprise_id,
            "account_id": account["id"],
            "box": box,
            "unread_only": unread_only,
            "limit": limit,
            "offset": offset,
        },
    )
    rows = result.mappings().all()
    return {
        "items": [
            {
                "id": row["id"],
                "conversation_type": row["conversation_type"],
                "subject": row["subject"],
                "status": row["status"],
                "created_at": row["created_at"],
                "updated_at": row["updated_at"],
                "box": row["box"],
                "counterparty_name": row["counterparty_name"],
                "last_message_body": row["last_message_body"],
                "last_message_at": row["last_message_at"],
                "last_sender_enterprise_id": row["last_sender_enterprise_id"],
                "unread": row["unread"],
            }
            for row in rows
        ],
        "total": int(rows[0]["total_count"]) if rows else 0,
        "limit": limit,
        "offset": offset,
    }


@router.get("/{conversation_id}")
async def get_conversation(
    conversation_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    await _membership_role(session, account["id"], enterprise_id)
    conversation = await _get_conversation(session, conversation_id, enterprise_id)
    result = await session.execute(
        text(
            """
            SELECT
                m.id::text AS id,
                m.sender_kind,
                m.sender_account_id::text AS sender_account_id,
                m.sender_enterprise_id::text AS sender_enterprise_id,
                CASE
                  WHEN m.sender_kind = 'system' THEN '诺米平台'
                  ELSE COALESCE(a.display_name, e.legal_name, '平台用户')
                END AS sender_name,
                m.message_type,
                m.body,
                m.payload,
                m.created_at
            FROM platform_message m
            LEFT JOIN user_account a ON a.id = m.sender_account_id
            LEFT JOIN enterprise e ON e.id = m.sender_enterprise_id
            WHERE m.conversation_id = :conversation_id
            ORDER BY m.created_at, m.id
            """
        ),
        {"conversation_id": conversation_id},
    )
    conversation["messages"] = [dict(row) for row in result.mappings().all()]
    return conversation


@router.post("/{conversation_id}/read", status_code=status.HTTP_204_NO_CONTENT)
async def mark_conversation_read(
    conversation_id: UUID,
    enterprise_id: UUID,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> None:
    membership = await _membership_identity(session, account["id"], enterprise_id)
    await _get_conversation(session, conversation_id, enterprise_id)
    await session.commit()
    async with session.begin():
        await session.execute(
            text(
                """
                INSERT INTO platform_conversation_read_state
                    (conversation_id, account_id, enterprise_id,
                     membership_id, last_read_at)
                VALUES
                    (:conversation_id, CAST(:account_id AS uuid),
                     :enterprise_id, CAST(:membership_id AS uuid), now())
                ON CONFLICT (conversation_id, account_id) DO UPDATE
                SET enterprise_id = EXCLUDED.enterprise_id,
                    membership_id = EXCLUDED.membership_id,
                    last_read_at = now(), updated_at = now()
                """
            ),
            {
                "conversation_id": conversation_id,
                "account_id": account["id"],
                "enterprise_id": enterprise_id,
                "membership_id": membership["membership_id"],
            },
        )


@router.post("/{conversation_id}/decision")
async def decide_conversation(
    conversation_id: UUID,
    payload: ConversationDecision,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    membership_id = await _require_writer(session, account["id"], payload.enterprise_id)
    conversation = await _get_conversation(session, conversation_id, payload.enterprise_id)
    if conversation["recipient_enterprise_id"] != str(payload.enterprise_id):
        raise HTTPException(status_code=403, detail="Only the recipient enterprise may decide this request")
    if conversation["status"] != "open":
        raise HTTPException(status_code=409, detail="Conversation request has already been decided")
    if conversation["conversation_type"] == "system_notification":
        raise HTTPException(status_code=422, detail="System notifications cannot be accepted or declined")

    new_status = "accepted" if payload.decision == "accept" else "declined"
    await session.commit()
    async with session.begin():
        updated = await session.execute(
            text(
                """
                UPDATE platform_conversation
                SET status = :status, updated_at = now()
                WHERE id = :conversation_id AND status = 'open'
                RETURNING id
                """
            ),
            {"status": new_status, "conversation_id": conversation_id},
        )
        if updated.scalar_one_or_none() is None:
            raise HTTPException(status_code=409, detail="Conversation request has already been decided")
        relationship_id = None
        if payload.decision == "accept":
            created = await session.execute(
                text(
                    """
                    INSERT INTO enterprise_cooperation_relationship
                        (initiator_enterprise_id, recipient_enterprise_id,
                         source_conversation_id, relationship_type,
                         accepted_by_account_id, accepted_by_membership_id)
                    VALUES
                        (CAST(:initiator_enterprise_id AS uuid),
                         CAST(:recipient_enterprise_id AS uuid),
                         :conversation_id, :relationship_type,
                         CAST(:account_id AS uuid), CAST(:membership_id AS uuid))
                    RETURNING id::text AS id
                    """
                ),
                {
                    "initiator_enterprise_id": conversation["initiator_enterprise_id"],
                    "recipient_enterprise_id": conversation["recipient_enterprise_id"],
                    "conversation_id": conversation_id,
                    "relationship_type": conversation["conversation_type"],
                    "account_id": account["id"],
                    "membership_id": membership_id,
                },
            )
            relationship_id = created.scalar_one()
    return {"conversation_id": str(conversation_id), "status": new_status, "relationship_id": relationship_id}


@router.post("/{conversation_id}/replies", status_code=status.HTTP_201_CREATED)
async def reply_to_conversation(
    conversation_id: UUID,
    payload: MessageReply,
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> dict[str, Any]:
    membership_id = await _require_writer(session, account["id"], payload.enterprise_id)
    conversation = await _get_conversation(session, conversation_id, payload.enterprise_id)
    if conversation["status"] == "closed":
        raise HTTPException(status_code=409, detail="Conversation is closed")

    await session.commit()
    async with session.begin():
        result = await session.execute(
            text(
                """
                INSERT INTO platform_message
                    (conversation_id, sender_kind, sender_account_id,
                     sender_enterprise_id, sender_membership_id, message_type, body)
                VALUES
                    (:conversation_id, 'user', CAST(:account_id AS uuid),
                     :enterprise_id, CAST(:membership_id AS uuid), 'text', :body)
                RETURNING id::text AS id, created_at
                """
            ),
            {
                "conversation_id": conversation_id,
                "account_id": account["id"],
                "enterprise_id": payload.enterprise_id,
                "membership_id": membership_id,
                "body": payload.body.strip(),
            },
        )
        message = dict(result.mappings().one())
        await session.execute(
            text(
                """
                UPDATE platform_conversation
                SET updated_at = now()
                WHERE id = :conversation_id
                """
            ),
            {"conversation_id": conversation_id},
        )
    return message
