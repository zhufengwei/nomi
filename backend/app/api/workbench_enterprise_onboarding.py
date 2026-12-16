"""Self-service enterprise onboarding API.

A personal NOMI account (already registered and email-verified by the identity
provider) can create an enterprise without waiting for an invitation. Creating
an enterprise and becoming its initial ``owner`` happen in one transaction.
The enterprise review status is tracked separately so it never blocks personal
account login.

Rules enforced here:
- enterprise creation never attaches the caller to an existing enterprise;
  duplicate names / registration identifiers are rejected and audited;
- ``Idempotency-Key`` makes retries return the original result, while
  concurrent duplicates are serialized with PostgreSQL advisory locks and
  unique indexes;
- self-created enterprises start in ``pending_review``: they can use internal
  workbench features, but they are not labelled reviewed/certified and cannot
  be published in the platform directory until a platform operator approves
  the registration;
- claiming or joining an existing enterprise only creates a pending request
  that a platform operator must review; no membership is granted by the
  request itself.
"""

import hashlib
import json
import re
from datetime import date
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.auth import get_account_with_verified_email, get_current_account
from app.core.enterprise_access import find_active_enterprise_membership_role
from app.db.session import get_db_session

router = APIRouter(prefix="/workbench", tags=["enterprise-onboarding"])

REVIEW_STATUS_LABELS = {
    "pending_review": "待平台审核",
    "approved": "平台资料审核通过（非认证）",
    "rejected": "平台资料审核未通过",
}


class EnterpriseSelfCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    legal_name: str = Field(min_length=2, max_length=300)
    country_code: str = Field(min_length=2, max_length=2)
    registration_authority: str | None = Field(default=None, max_length=200)
    registration_number: str | None = Field(default=None, max_length=160)
    legal_form: str | None = Field(default=None, max_length=120)
    established_on: date | None = None
    registered_country_code: str | None = Field(default=None, min_length=2, max_length=2)
    registered_admin_area_1: str | None = Field(default=None, max_length=160)
    registered_city: str | None = Field(default=None, max_length=160)
    registered_address_line: str | None = None
    registered_postal_code: str | None = Field(default=None, max_length=40)
    profile_description: str | None = None

    @field_validator("legal_name")
    @classmethod
    def normalize_legal_name(cls, value: str) -> str:
        normalized = " ".join(value.strip().split())
        if len(normalized) < 2:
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

    @model_validator(mode="after")
    def require_registration_pair(self) -> "EnterpriseSelfCreate":
        if (self.registration_authority is None) != (self.registration_number is None):
            raise ValueError(
                "registration_authority and registration_number must be provided together"
            )
        return self


class EnterpriseClaimCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enterprise_id: UUID
    requested_role: Literal["owner", "admin", "editor", "viewer"]
    justification: str = Field(min_length=10, max_length=2000)

    @field_validator("justification")
    @classmethod
    def normalize_justification(cls, value: str) -> str:
        normalized = value.strip()
        if len(normalized) < 10:
            raise ValueError("justification must contain at least 10 characters")
        return normalized


class _CreationConflict(Exception):
    def __init__(self, reason: str, detail: str, metadata: dict[str, Any] | None = None):
        super().__init__(detail)
        self.reason = reason
        self.detail = detail
        self.metadata = metadata or {}


def normalize_legal_name(value: str) -> str:
    return " ".join(value.strip().split()).casefold()


def normalize_registration_number(value: str) -> str:
    return re.sub(r"\s+", "", value).upper()


def normalize_registration_authority(value: str) -> str:
    return " ".join(value.strip().split()).casefold()


def _fingerprint(payload: EnterpriseSelfCreate) -> str:
    canonical = {
        "legal_name": payload.legal_name,
        "country_code": payload.country_code,
        "registration_authority": payload.registration_authority,
        "registration_number": (
            normalize_registration_number(payload.registration_number)
            if payload.registration_number
            else None
        ),
        "legal_form": payload.legal_form,
        "established_on": payload.established_on.isoformat() if payload.established_on else None,
        "registered_country_code": payload.registered_country_code,
        "registered_admin_area_1": payload.registered_admin_area_1,
        "registered_city": payload.registered_city,
        "registered_address_line": payload.registered_address_line,
        "registered_postal_code": payload.registered_postal_code,
        "profile_description": payload.profile_description,
    }
    return hashlib.sha256(
        json.dumps(canonical, sort_keys=True, ensure_ascii=False).encode("utf-8")
    ).hexdigest()


async def _audit(
    session: AsyncSession,
    *,
    actor_id: str,
    actor_type: str,
    action: str,
    resource_type: str,
    resource_id: UUID | None,
    request_id: str | None,
    metadata: dict[str, Any] | None = None,
    outcome: str = "success",
) -> None:
    await session.execute(
        text(
            """
            INSERT INTO platform_audit_event
                (actor_account_id, actor_type, action, resource_type, resource_id,
                 outcome, request_id, metadata)
            VALUES
                (CAST(:actor_id AS uuid), :actor_type, :action,
                 :resource_type, :resource_id, :outcome, :request_id,
                 CAST(:metadata AS jsonb))
            """
        ),
        {
            "actor_id": actor_id,
            "actor_type": actor_type,
            "action": action,
            "resource_type": resource_type,
            "resource_id": resource_id,
            "outcome": outcome,
            "request_id": request_id,
            "metadata": json.dumps(metadata or {}, ensure_ascii=False, default=str),
        },
    )


@router.post("/enterprises", status_code=status.HTTP_201_CREATED)
async def create_self_service_enterprise(
    payload: EnterpriseSelfCreate,
    request: Request,
    response: Response,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    account: Annotated[dict[str, Any], Depends(get_account_with_verified_email)],
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
) -> dict[str, Any]:
    """Create a new enterprise and make the caller its initial owner atomically.

    Requires a signed access-token identity claim with ``email_verified=true``
    and a non-empty ``email``. Missing/false claims are rejected with 403
    before any database transaction starts.
    """
    if idempotency_key is not None:
        idempotency_key = idempotency_key.strip()
        if not idempotency_key or len(idempotency_key) > 160 or not re.fullmatch(
            r"[A-Za-z0-9_.:-]+", idempotency_key
        ):
            raise HTTPException(status_code=422, detail="Invalid Idempotency-Key header")
    request_id = request.headers.get("x-request-id")
    normalized_name = normalize_legal_name(payload.legal_name)
    normalized_identity: str | None = None
    if payload.registration_authority and payload.registration_number:
        normalized_identity = (
            f"{payload.country_code}|"
            f"{normalize_registration_authority(payload.registration_authority)}|"
            f"{normalize_registration_number(payload.registration_number)}"
        )
    fingerprint = _fingerprint(payload)
    result: dict[str, Any] | None = None

    try:
        async with session.begin():
            # Serialize creation per account (duplicate submissions / retries)
            # and per normalized identifier (cross-account duplicate creation).
            await session.execute(
                text(
                    "SELECT pg_advisory_xact_lock(hashtextextended(CAST(:lock_key AS text), 0))"
                ),
                {"lock_key": f"enterprise.self_create.account:{account['id']}"},
            )

            if idempotency_key is not None:
                existing_key = await session.execute(
                    text(
                        """
                        SELECT er.id::text AS registration_id, er.enterprise_id::text AS enterprise_id,
                               er.request_fingerprint, er.review_status, er.submitted_at,
                               e.legal_name, e.country_code, e.record_status,
                               em.id::text AS membership_id, em.membership_role
                        FROM enterprise_registration er
                        JOIN enterprise e ON e.id = er.enterprise_id
                        LEFT JOIN enterprise_membership em
                          ON em.enterprise_id = er.enterprise_id
                         AND em.user_account_id = er.created_by_account_id
                         AND em.membership_status = 'active'
                        WHERE er.created_by_account_id = CAST(:account_id AS uuid)
                          AND er.idempotency_key = :idempotency_key
                        FOR UPDATE OF er
                        """
                    ),
                    {"account_id": account["id"], "idempotency_key": idempotency_key},
                )
                prior = existing_key.mappings().one_or_none()
                if prior is not None:
                    if prior["request_fingerprint"] != fingerprint:
                        raise _CreationConflict(
                            "idempotency_key_conflict",
                            "Idempotency-Key was already used for a different enterprise submission",
                            {"idempotency_key": idempotency_key},
                        )
                    response.status_code = status.HTTP_200_OK
                    result = {
                        "enterprise_id": prior["enterprise_id"],
                        "legal_name": prior["legal_name"],
                        "country_code": prior["country_code"],
                        "record_status": prior["record_status"],
                        "registration_status": "unknown",
                        "registration_id": prior["registration_id"],
                        "review_status": prior["review_status"],
                        "review_status_label": REVIEW_STATUS_LABELS.get(
                            prior["review_status"], prior["review_status"]
                        ),
                        "submitted_at": prior["submitted_at"],
                        "membership_id": prior["membership_id"],
                        "membership_role": prior["membership_role"],
                        "idempotent_replay": True,
                    }
                    return result

            await session.execute(
                text(
                    "SELECT pg_advisory_xact_lock(hashtextextended(CAST(:lock_key AS text), 0))"
                ),
                {"lock_key": f"enterprise.self_create.name:{normalized_name}"},
            )
            if normalized_identity is not None:
                await session.execute(
                    text(
                        "SELECT pg_advisory_xact_lock(hashtextextended(CAST(:lock_key AS text), 0))"
                    ),
                    {"lock_key": f"enterprise.self_create.identity:{normalized_identity}"},
                )

            # Never attach to an existing enterprise by name; name collision is
            # a controlled claim/review path, not self-service ownership.
            existing_name = await session.execute(
                text(
                    r"""
                    SELECT id::text AS enterprise_id
                    FROM enterprise
                    WHERE record_status = 'active'
                      AND lower(regexp_replace(btrim(legal_name), '\s+', ' ', 'g'))
                          = :normalized_name
                    LIMIT 1
                    """
                ),
                {"normalized_name": normalized_name},
            )
            matched = existing_name.scalar_one_or_none()
            if matched is not None:
                raise _CreationConflict(
                    "enterprise_name_conflict",
                    "An active enterprise with this name already exists; "
                    "joining or claiming an existing enterprise requires platform review",
                    {"matched_enterprise_id": matched},
                )

            pending_name = await session.execute(
                text(
                    """
                    SELECT enterprise_id::text
                    FROM enterprise_registration
                    WHERE review_status = 'pending_review'
                      AND normalized_legal_name = :normalized_name
                    LIMIT 1
                    """
                ),
                {"normalized_name": normalized_name},
            )
            pending_match = pending_name.scalar_one_or_none()
            if pending_match is not None:
                raise _CreationConflict(
                    "enterprise_name_conflict",
                    "A pending enterprise registration with this name already exists",
                    {"matched_enterprise_id": pending_match},
                )

            if normalized_identity is not None:
                existing_identity = await session.execute(
                    text(
                        r"""
                        SELECT id::text AS enterprise_id
                        FROM enterprise
                        WHERE record_status = 'active'
                          AND registration_authority IS NOT NULL
                          AND registration_number IS NOT NULL
                          AND upper(btrim(country_code)) = :country_code
                          AND lower(regexp_replace(btrim(registration_authority), '\s+', ' ', 'g'))
                              = :authority
                          AND upper(regexp_replace(btrim(registration_number), '\s+', '', 'g'))
                              = :registration_number
                        LIMIT 1
                        """
                    ),
                    {
                        "country_code": payload.country_code,
                        "authority": normalize_registration_authority(
                            payload.registration_authority or ""
                        ),
                        "registration_number": normalize_registration_number(
                            payload.registration_number or ""
                        ),
                    },
                )
                matched_identity = existing_identity.scalar_one_or_none()
                if matched_identity is not None:
                    raise _CreationConflict(
                        "registration_identifier_conflict",
                        "An active enterprise already uses this registration identifier; "
                        "claiming an existing enterprise requires platform review",
                        {"matched_enterprise_id": matched_identity},
                    )
                pending_identity = await session.execute(
                    text(
                        """
                        SELECT enterprise_id::text
                        FROM enterprise_registration
                        WHERE review_status = 'pending_review'
                          AND normalized_registration_identity = :identity
                        LIMIT 1
                        """
                    ),
                    {"identity": normalized_identity},
                )
                pending_identity_match = pending_identity.scalar_one_or_none()
                if pending_identity_match is not None:
                    raise _CreationConflict(
                        "registration_identifier_conflict",
                        "A pending enterprise registration already uses this registration identifier",
                        {"matched_enterprise_id": pending_identity_match},
                    )

            enterprise_row = (
                await session.execute(
                    text(
                        """
                        INSERT INTO enterprise
                            (legal_name, country_code, registration_authority,
                             registration_number, legal_form, established_on,
                             registration_status, registered_country_code,
                             registered_admin_area_1, registered_city,
                             registered_address_line, registered_postal_code,
                             profile_description, record_status)
                        VALUES
                            (:legal_name, :country_code, :registration_authority,
                             :registration_number, :legal_form, :established_on,
                             'unknown', :registered_country_code,
                             :registered_admin_area_1, :registered_city,
                             :registered_address_line, :registered_postal_code,
                             :profile_description, 'active')
                        RETURNING id::text AS enterprise_id, legal_name, country_code,
                                  record_status, registration_status, created_at
                        """
                    ),
                    {
                        "legal_name": payload.legal_name,
                        "country_code": payload.country_code,
                        "registration_authority": payload.registration_authority,
                        "registration_number": payload.registration_number,
                        "legal_form": payload.legal_form,
                        "established_on": payload.established_on,
                        "registered_country_code": payload.registered_country_code,
                        "registered_admin_area_1": payload.registered_admin_area_1,
                        "registered_city": payload.registered_city,
                        "registered_address_line": payload.registered_address_line,
                        "registered_postal_code": payload.registered_postal_code,
                        "profile_description": payload.profile_description,
                    },
                )
            ).mappings().one()
            enterprise_id = UUID(enterprise_row["enterprise_id"])

            registration = (
                await session.execute(
                    text(
                        """
                        INSERT INTO enterprise_registration
                            (enterprise_id, created_by_account_id, review_status,
                             normalized_legal_name, normalized_registration_identity,
                             idempotency_key, request_fingerprint)
                        VALUES
                            (:enterprise_id, CAST(:account_id AS uuid), 'pending_review',
                             :normalized_name, :normalized_identity,
                             :idempotency_key, :fingerprint)
                        RETURNING id::text AS registration_id, review_status, submitted_at
                        """
                    ),
                    {
                        "enterprise_id": enterprise_id,
                        "account_id": account["id"],
                        "normalized_name": normalized_name,
                        "normalized_identity": normalized_identity,
                        "idempotency_key": idempotency_key,
                        "fingerprint": fingerprint,
                    },
                )
            ).mappings().one()

            membership = (
                await session.execute(
                    text(
                        """
                        INSERT INTO enterprise_membership
                            (user_account_id, enterprise_id, membership_role,
                             membership_status, joined_at)
                        VALUES
                            (CAST(:account_id AS uuid), :enterprise_id,
                             'owner', 'active', now())
                        RETURNING id::text AS membership_id, membership_role
                        """
                    ),
                    {"account_id": account["id"], "enterprise_id": enterprise_id},
                )
            ).mappings().one()

            await session.execute(
                text(
                    """
                    INSERT INTO enterprise_membership_event
                        (enterprise_id, membership_id, target_account_id,
                         actor_account_id, action, old_role, new_role,
                         old_status, new_status, reason, request_id)
                    VALUES
                        (:enterprise_id, CAST(:membership_id AS uuid),
                         CAST(:account_id AS uuid), CAST(:account_id AS uuid),
                         'created', NULL, 'owner', NULL, 'active',
                         'self_service_enterprise_creation', :request_id)
                    """
                ),
                {
                    "enterprise_id": enterprise_id,
                    "membership_id": membership["membership_id"],
                    "account_id": account["id"],
                    "request_id": request_id,
                },
            )

            await _audit(
                session,
                actor_id=account["id"],
                actor_type="enterprise_user",
                action="enterprise.self_registration.created",
                resource_type="enterprise",
                resource_id=enterprise_id,
                request_id=request_id,
                metadata={
                    "enterprise_id": str(enterprise_id),
                    "registration_id": registration["registration_id"],
                    "owner_account_id": account["id"],
                    "legal_name": payload.legal_name,
                    "registration_identifier_present": normalized_identity is not None,
                    "review_status": "pending_review",
                    "idempotency_key": idempotency_key,
                },
            )

            result = {
                "enterprise_id": enterprise_row["enterprise_id"],
                "legal_name": enterprise_row["legal_name"],
                "country_code": enterprise_row["country_code"],
                "record_status": enterprise_row["record_status"],
                "registration_status": enterprise_row["registration_status"],
                "registration_id": registration["registration_id"],
                "review_status": registration["review_status"],
                "review_status_label": REVIEW_STATUS_LABELS.get(
                    registration["review_status"], registration["review_status"]
                ),
                "submitted_at": registration["submitted_at"],
                "membership_id": membership["membership_id"],
                "membership_role": membership["membership_role"],
                "idempotent_replay": False,
            }
    except _CreationConflict as exc:
        async with session.begin():
            await _audit(
                session,
                actor_id=account["id"],
                actor_type="enterprise_user",
                action="enterprise.self_registration.rejected",
                resource_type="enterprise",
                resource_id=None,
                request_id=request_id,
                outcome="denied",
                metadata={
                    "reason": exc.reason,
                    "legal_name": payload.legal_name,
                    "registration_authority": payload.registration_authority,
                    "registration_number": payload.registration_number,
                    "idempotency_key": idempotency_key,
                    **exc.metadata,
                },
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": exc.reason, "message": exc.detail},
        ) from exc
    except IntegrityError as exc:
        # Unique-index backstop for a concurrent race that slipped past the
        # advisory locks (for example a direct out-of-band insert).
        if "uq_enterprise_registration_pending_name" in str(exc.orig):
            reason = "enterprise_name_conflict"
            detail = "A pending enterprise registration with this name already exists"
        elif "uq_enterprise_registration_pending_identity" in str(exc.orig):
            reason = "registration_identifier_conflict"
            detail = "A pending enterprise registration already uses this registration identifier"
        elif "uq_enterprise_" in str(exc.orig):
            reason = "registration_identifier_conflict"
            detail = "An active enterprise already uses this registration identifier"
        else:
            reason = "enterprise_creation_conflict"
            detail = "Enterprise creation conflicted with existing data"
        async with session.begin():
            await _audit(
                session,
                actor_id=account["id"],
                actor_type="enterprise_user",
                action="enterprise.self_registration.rejected",
                resource_type="enterprise",
                resource_id=None,
                request_id=request_id,
                outcome="denied",
                metadata={
                    "reason": reason,
                    "legal_name": payload.legal_name,
                    "idempotency_key": idempotency_key,
                },
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": reason, "message": detail},
        ) from exc

    return result or {}


@router.get("/enterprise-registrations/{enterprise_id}")
async def get_enterprise_registration_status(
    enterprise_id: UUID,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    account: Annotated[dict[str, Any], Depends(get_current_account)],
) -> dict[str, Any]:
    role = await find_active_enterprise_membership_role(session, account["id"], enterprise_id)
    if role is None:
        raise HTTPException(status_code=403, detail="Active enterprise membership required")
    result = await session.execute(
        text(
            """
            SELECT id::text AS registration_id, review_status, submitted_at,
                   reviewed_at, review_reason
            FROM enterprise_registration
            WHERE enterprise_id = :enterprise_id
            """
        ),
        {"enterprise_id": enterprise_id},
    )
    row = result.mappings().one_or_none()
    if row is None:
        return {
            "enterprise_id": str(enterprise_id),
            "registration_id": None,
            "review_status": None,
            "review_status_label": None,
            "submitted_at": None,
            "reviewed_at": None,
            "review_reason": None,
        }
    return {
        "enterprise_id": str(enterprise_id),
        "registration_id": row["registration_id"],
        "review_status": row["review_status"],
        "review_status_label": REVIEW_STATUS_LABELS.get(
            row["review_status"], row["review_status"]
        ),
        "submitted_at": row["submitted_at"],
        "reviewed_at": row["reviewed_at"],
        "review_reason": row["review_reason"],
    }


@router.post("/enterprise-claims", status_code=status.HTTP_201_CREATED)
async def create_enterprise_ownership_claim(
    payload: EnterpriseClaimCreate,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    account: Annotated[dict[str, Any], Depends(get_current_account)],
) -> dict[str, Any]:
    """Request membership/ownership of an existing enterprise for platform review."""
    request_id = request.headers.get("x-request-id")
    conflict_reason: str | None = None
    conflict_detail: str | None = None
    created: dict[str, Any] | None = None

    try:
        async with session.begin():
            await session.execute(
                text(
                    "SELECT pg_advisory_xact_lock(hashtextextended(CAST(:lock_key AS text), 0))"
                ),
                {"lock_key": f"enterprise.claim.account:{account['id']}"},
            )
            enterprise_result = await session.execute(
                text(
                    """
                    SELECT id::text AS enterprise_id, legal_name, record_status
                    FROM enterprise
                    WHERE id = :enterprise_id
                    FOR UPDATE
                    """
                ),
                {"enterprise_id": payload.enterprise_id},
            )
            enterprise = enterprise_result.mappings().one_or_none()
            if enterprise is None:
                raise HTTPException(status_code=404, detail="Enterprise not found")
            if enterprise["record_status"] != "active":
                raise HTTPException(
                    status_code=409, detail="Archived enterprise cannot receive claims"
                )

            existing_member = await session.execute(
                text(
                    """
                    SELECT 1 FROM enterprise_membership
                    WHERE user_account_id = CAST(:account_id AS uuid)
                      AND enterprise_id = :enterprise_id
                      AND membership_status = 'active'
                    LIMIT 1
                    """
                ),
                {"account_id": account["id"], "enterprise_id": payload.enterprise_id},
            )
            if existing_member.scalar_one_or_none() is not None:
                raise _CreationConflict(
                    "already_member",
                    "Account is already an active member of this enterprise",
                )

            pending = await session.execute(
                text(
                    """
                    SELECT 1 FROM enterprise_ownership_claim
                    WHERE claimant_account_id = CAST(:account_id AS uuid)
                      AND enterprise_id = :enterprise_id
                      AND status IN ('submitted', 'under_review')
                    LIMIT 1
                    """
                ),
                {"account_id": account["id"], "enterprise_id": payload.enterprise_id},
            )
            if pending.scalar_one_or_none() is not None:
                raise _CreationConflict(
                    "claim_already_pending",
                    "A pending claim for this enterprise already exists",
                )

            row = (
                await session.execute(
                    text(
                        """
                        INSERT INTO enterprise_ownership_claim
                            (claimant_account_id, enterprise_id, requested_role, justification)
                        VALUES
                            (CAST(:account_id AS uuid), :enterprise_id,
                             :requested_role, :justification)
                        RETURNING id::text AS claim_id, status, created_at
                        """
                    ),
                    {
                        "account_id": account["id"],
                        "enterprise_id": payload.enterprise_id,
                        "requested_role": payload.requested_role,
                        "justification": payload.justification,
                    },
                )
            ).mappings().one()

            await _audit(
                session,
                actor_id=account["id"],
                actor_type="enterprise_user",
                action="enterprise.claim.requested",
                resource_type="enterprise_ownership_claim",
                resource_id=UUID(row["claim_id"]),
                request_id=request_id,
                metadata={
                    "claim_id": row["claim_id"],
                    "enterprise_id": str(payload.enterprise_id),
                    "enterprise_name": enterprise["legal_name"],
                    "requested_role": payload.requested_role,
                },
            )
            created = {
                "claim_id": row["claim_id"],
                "enterprise_id": str(payload.enterprise_id),
                "enterprise_name": enterprise["legal_name"],
                "requested_role": payload.requested_role,
                "status": row["status"],
                "created_at": row["created_at"],
            }
    except _CreationConflict as exc:
        conflict_reason = exc.reason
        conflict_detail = exc.detail
    except IntegrityError as exc:
        conflict_reason = "claim_already_pending"
        conflict_detail = "A pending claim for this enterprise already exists"
        _ = exc
    if conflict_reason is not None:
        async with session.begin():
            await _audit(
                session,
                actor_id=account["id"],
                actor_type="enterprise_user",
                action="enterprise.claim.requested",
                resource_type="enterprise",
                resource_id=payload.enterprise_id,
                request_id=request_id,
                outcome="denied",
                metadata={
                    "reason": conflict_reason,
                    "enterprise_id": str(payload.enterprise_id),
                    "requested_role": payload.requested_role,
                },
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={"code": conflict_reason, "message": conflict_detail},
        )
    return created or {}


@router.get("/enterprise-claims/mine")
async def list_my_enterprise_claims(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    account: Annotated[dict[str, Any], Depends(get_current_account)],
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    result = await session.execute(
        text(
            """
            SELECT c.id::text AS claim_id, c.enterprise_id::text AS enterprise_id,
                   e.legal_name AS enterprise_name, c.requested_role, c.status,
                   c.justification, c.created_at, c.decided_at, c.decision_reason
            FROM enterprise_ownership_claim c
            JOIN enterprise e ON e.id = c.enterprise_id
            WHERE c.claimant_account_id = CAST(:account_id AS uuid)
            ORDER BY c.created_at DESC, c.id DESC
            LIMIT :limit OFFSET :offset
            """
        ),
        {"account_id": account["id"], "limit": limit, "offset": offset},
    )
    return {
        "items": [dict(row) for row in result.mappings().all()],
        "limit": limit,
        "offset": offset,
    }
