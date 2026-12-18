"""NOMI public external-site directory and audited operator management."""
from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from typing import Annotated, Any, Literal
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.platform_admin import _audit, require_platform_admin_permission
from app.db.session import get_db_session
from app.services.nomi_site_feed import (
    FeedError,
    default_feed_url,
    fetch_public_feed,
    normalize_site_url,
)

router = APIRouter(tags=["nomi-site-directory"])
admin_router = APIRouter(prefix="/nomi-sites")
public_router = APIRouter(prefix="/public/nomi-sites")


class SiteCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    site_url: str = Field(min_length=8, max_length=2048)
    note: str | None = Field(default=None, max_length=2000)


class SiteReview(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approve", "reject", "withdraw", "archive"]
    reason: str = Field(min_length=3, max_length=2000)


def _slug(site_url: str) -> str:
    host = (urlsplit(site_url).hostname or "site").lower()
    base = re.sub(r"[^a-z0-9]+", "-", host).strip("-")[:64] or "site"
    return f"{base}-{uuid4().hex[:8]}"


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


async def _record_fetch(
    session: AsyncSession, site_id: UUID, site_url: str, feed_url: str,
) -> tuple[bool, str]:
    now = datetime.now(UTC)
    try:
        feed = await fetch_public_feed(feed_url, site_url)
    except FeedError as exc:
        if exc.withdrawn:
            await session.execute(
                text("""
                    UPDATE nomi_site SET status='withdrawn', latest_snapshot_id=NULL,
                        last_fetch_at=:now, last_fetch_status='not_listed', last_fetch_error=:error,
                        updated_at=:now WHERE id=:id
                """), {"id": site_id, "now": now, "error": str(exc)[:500]},
            )
            return False, exc.code
        await session.execute(
            text("""
                UPDATE nomi_site SET last_fetch_at=:now, last_fetch_status='error',
                    last_fetch_error=:error, updated_at=:now WHERE id=:id
            """), {"id": site_id, "now": now, "error": str(exc)[:500]},
        )
        return False, exc.code

    snapshot_id = uuid4()
    await session.execute(
        text("""
            INSERT INTO nomi_site_snapshot
                (id, site_id, ingest_method, schema_version, generated_at,
                 payload, payload_sha256, validation_status, review_status)
            VALUES
                (:id, :site_id, 'pull', '1.0', :generated_at,
                 CAST(:payload AS jsonb), :sha, 'valid', 'pending_review')
        """),
        {
            "id": snapshot_id, "site_id": site_id,
            "generated_at": feed.payload.get("generatedAt"),
            "payload": json.dumps(feed.payload, ensure_ascii=False),
            "sha": feed.payload_sha256,
        },
    )
    await session.execute(
        text("""
            UPDATE nomi_site SET latest_snapshot_id=:snapshot_id,
                last_fetch_at=:now, last_fetch_status='success',
                last_fetch_error=NULL,
                status=CASE WHEN status IN ('draft','rejected') THEN 'pending_review'
                            WHEN status='withdrawn' THEN 'withdrawn'
                            ELSE status END,
                updated_at=:now
            WHERE id=:site_id
        """),
        {"snapshot_id": snapshot_id, "now": now, "site_id": site_id},
    )
    return True, "success"


@admin_router.get("")
async def list_sites(
    session: Annotated[AsyncSession, Depends(get_db_session)],
    _: Annotated[dict[str, Any], Depends(require_platform_admin_permission("platform_admin.read"))],
    q: str | None = Query(default=None, max_length=160),
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0, le=10000),
) -> dict[str, Any]:
    pattern = f"%{_escape_like(q.strip())}%" if q and q.strip() else None
    where = """
        FROM nomi_site s
        WHERE (CAST(:status AS text) IS NULL OR s.status=:status)
          AND (CAST(:pattern AS text) IS NULL OR
               COALESCE(s.name_zh,'') ILIKE :pattern ESCAPE '\\' OR
               COALESCE(s.name_en,'') ILIKE :pattern ESCAPE '\\' OR
               s.site_url ILIKE :pattern ESCAPE '\\')
    """
    params = {"status": status_filter, "pattern": pattern}
    total = int((await session.execute(text(f"SELECT count(*) {where}"), params)).scalar_one())
    result = await session.execute(text(f"""
        SELECT s.id::text AS id, s.slug, s.site_url, s.feed_url, s.status,
               s.name_zh, s.name_en, s.last_fetch_at, s.last_fetch_status,
               s.last_fetch_error, s.reviewed_at, s.created_at,
               (SELECT ss.review_status FROM nomi_site_snapshot ss
                WHERE ss.id=s.latest_snapshot_id) AS latest_snapshot_review_status,
               (SELECT count(*) FROM nomi_site_click c WHERE c.site_id=s.id) AS click_total
        {where}
        ORDER BY s.updated_at DESC, s.id
        LIMIT :limit OFFSET :offset
    """), {**params, "limit": limit, "offset": offset})
    return {"items": [dict(row) for row in result.mappings().all()],
            "total": total, "limit": limit, "offset": offset}


@admin_router.post("", status_code=201)
async def create_site(
    body: SiteCreate,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    actor: Annotated[dict[str, Any], Depends(require_platform_admin_permission("platform_admin.manage"))],
) -> dict[str, Any]:
    try:
        site_url = normalize_site_url(body.site_url)
    except FeedError as exc:
        raise HTTPException(422, str(exc)) from exc
    parsed_site_url = urlsplit(site_url)
    site_origin = f"{parsed_site_url.scheme}://{parsed_site_url.netloc}"
    feed_url = default_feed_url(site_url)
    site_id = uuid4()
    slug = _slug(site_url)
    inserted = await session.execute(text("""
        INSERT INTO nomi_site (id, slug, site_url, site_origin, feed_url, status,
                               review_note, created_by_account_id)
        VALUES (:id, :slug, :site_url, :site_origin, :feed_url, 'draft', :note,
                CAST(:actor AS uuid))
        ON CONFLICT (site_origin) DO NOTHING
        RETURNING id
    """), {"id": site_id, "slug": slug, "site_url": site_url, "site_origin": site_origin,
           "feed_url": feed_url, "note": body.note, "actor": actor["id"]})
    if inserted.scalar_one_or_none() is None:
        raise HTTPException(409, "This canonical site URL is already registered")
    success, fetch_status = await _record_fetch(session, site_id, site_url, feed_url)
    if fetch_status == "not_listed":
        await _audit(session, actor_id=actor["id"], action="nomi_site.withdrawn_by_source",
                     resource_type="nomi_site", resource_id=site_id,
                     request_id=request.headers.get("x-request-id"),
                     metadata={"reason": "source returned not_listed"})
    await _audit(session, actor_id=actor["id"], action="nomi_site.created",
                 resource_type="nomi_site", resource_id=site_id,
                 request_id=request.headers.get("x-request-id"),
                 metadata={"slug": slug, "fetch_status": fetch_status})
    await session.commit()
    return {"id": str(site_id), "slug": slug, "site_url": site_url,
            "feed_url": feed_url, "fetch_success": success, "fetch_status": fetch_status}


@admin_router.get("/{site_id}")
async def get_site(
    site_id: UUID,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    _: Annotated[dict[str, Any], Depends(require_platform_admin_permission("platform_admin.read"))],
) -> dict[str, Any]:
    site = (await session.execute(text("""
        SELECT id::text AS id, slug, site_url, feed_url, status, name_zh, name_en,
               summary_zh, summary_en, location_zh, location_en, categories,
               product_count, logo_url, schema_version, consent_version,
               consent_accepted_at, last_fetch_at, last_fetch_status,
               last_fetch_error, review_note, reviewed_at, created_at, updated_at,
               latest_snapshot_id::text AS latest_snapshot_id,
               approved_snapshot_id::text AS approved_snapshot_id
        FROM nomi_site WHERE id=:id
    """), {"id": site_id})).mappings().one_or_none()
    if site is None:
        raise HTTPException(404, "Site not found")
    snapshot = None
    if site["latest_snapshot_id"]:
        row = (await session.execute(text("""
            SELECT id::text AS id, generated_at, received_at, payload,
                   payload_sha256, validation_status, review_status
            FROM nomi_site_snapshot WHERE id=CAST(:id AS uuid)
        """), {"id": site["latest_snapshot_id"]})).mappings().one_or_none()
        snapshot = dict(row) if row else None
    stats = (await session.execute(text("""
        SELECT count(*) AS total,
               count(*) FILTER (WHERE occurred_at >= now()-interval '7 days') AS last_7_days,
               count(*) FILTER (WHERE occurred_at >= now()-interval '30 days') AS last_30_days,
               max(occurred_at) AS last_click_at
        FROM nomi_site_click WHERE site_id=:id
    """), {"id": site_id})).mappings().one()
    history = await session.execute(text("""
        SELECT action, outcome, metadata, occurred_at, actor_account_id::text AS actor_account_id
        FROM platform_audit_event
        WHERE resource_type='nomi_site' AND resource_id=:id
        ORDER BY occurred_at DESC, id DESC
        LIMIT 20
    """), {"id": site_id})
    return {
        **dict(site),
        "latest_snapshot": snapshot,
        "click_stats": dict(stats),
        "review_history": [dict(row) for row in history.mappings().all()],
    }


@admin_router.post("/{site_id}/refresh")
async def refresh_site(
    site_id: UUID,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    actor: Annotated[dict[str, Any], Depends(require_platform_admin_permission("platform_admin.manage"))],
) -> dict[str, Any]:
    site = (await session.execute(text(
        "SELECT site_url, feed_url FROM nomi_site WHERE id=:id FOR UPDATE"
    ), {"id": site_id})).mappings().one_or_none()
    if site is None:
        raise HTTPException(404, "Site not found")
    success, status_value = await _record_fetch(
        session, site_id, site["site_url"], site["feed_url"]
    )
    if status_value == "not_listed":
        await _audit(session, actor_id=actor["id"], action="nomi_site.withdrawn_by_source",
                     resource_type="nomi_site", resource_id=site_id,
                     request_id=request.headers.get("x-request-id"),
                     metadata={"reason": "source returned not_listed"})
    await _audit(session, actor_id=actor["id"], action="nomi_site.refreshed",
                 resource_type="nomi_site", resource_id=site_id,
                 request_id=request.headers.get("x-request-id"),
                 metadata={"fetch_status": status_value})
    await session.commit()
    return {"success": success, "fetch_status": status_value}


@admin_router.post("/{site_id}/review")
async def review_site(
    site_id: UUID,
    body: SiteReview,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    actor: Annotated[dict[str, Any], Depends(require_platform_admin_permission("platform_admin.manage"))],
) -> dict[str, Any]:
    site = (await session.execute(text("""
        SELECT status, latest_snapshot_id FROM nomi_site WHERE id=:id FOR UPDATE
    """), {"id": site_id})).mappings().one_or_none()
    if site is None:
        raise HTTPException(404, "Site not found")
    now = datetime.now(UTC)
    new_status = {"reject": "rejected", "withdraw": "withdrawn", "archive": "archived"}.get(body.decision)
    if body.decision == "approve":
        if not site["latest_snapshot_id"]:
            raise HTTPException(409, "A valid feed snapshot is required before approval")
        snapshot = (await session.execute(text("""
            SELECT payload, review_status FROM nomi_site_snapshot
            WHERE id=:id AND site_id=:site_id FOR UPDATE
        """), {"id": site["latest_snapshot_id"], "site_id": site_id})).mappings().one_or_none()
        if snapshot is None:
            raise HTTPException(409, "Latest snapshot is unavailable")
        if snapshot["review_status"] != "pending_review":
            raise HTTPException(409, "Latest snapshot is not awaiting review")
        feed = json.loads(snapshot["payload"]) if isinstance(snapshot["payload"], str) else snapshot["payload"]
        try:
            from app.services.nomi_site_feed import validate_feed
            projection = validate_feed(feed, (await session.execute(
                text("SELECT site_url FROM nomi_site WHERE id=:id"), {"id": site_id}
            )).scalar_one()).projection
        except FeedError as exc:
            raise HTTPException(409, str(exc)) from exc
        await session.execute(text("""
            UPDATE nomi_site_snapshot SET review_status='approved'
            WHERE id=:id
        """), {"id": site["latest_snapshot_id"]})
        await session.execute(text("""
            UPDATE nomi_site SET status='published',
                name_zh=:name_zh, name_en=:name_en,
                summary_zh=:summary_zh, summary_en=:summary_en,
                location_zh=:location_zh, location_en=:location_en,
                categories=CAST(:categories AS jsonb), product_count=:product_count,
                logo_url=:logo_url, schema_version=:schema_version,
                consent_version=:consent_version, consent_accepted_at=:consent_accepted_at,
                approved_snapshot_id=:snapshot_id, review_note=:note,
                reviewed_by=CAST(:actor AS uuid), reviewed_at=:now, updated_at=:now
            WHERE id=:id
        """), {**projection, "categories": json.dumps(projection["categories"]),
               "snapshot_id": site["latest_snapshot_id"], "note": body.reason,
               "actor": actor["id"], "now": now, "id": site_id})
    else:
        if new_status is None:
            raise HTTPException(422, "Unsupported review decision")
        await session.execute(text("""
            UPDATE nomi_site SET
                status=CASE WHEN :decision='reject' AND status='published'
                            THEN 'published' ELSE :status END,
                review_note=:note, reviewed_by=CAST(:actor AS uuid),
                reviewed_at=:now, updated_at=:now
            WHERE id=:id
        """), {"status": new_status, "decision": body.decision,
               "note": body.reason, "actor": actor["id"], "now": now, "id": site_id})
        if body.decision == "reject" and site["latest_snapshot_id"]:
            await session.execute(text("""
                UPDATE nomi_site_snapshot SET review_status='rejected'
                WHERE id=:snapshot_id AND review_status='pending_review'
            """), {"snapshot_id": site["latest_snapshot_id"]})
    await _audit(session, actor_id=actor["id"], action=f"nomi_site.review.{body.decision}",
                 resource_type="nomi_site", resource_id=site_id,
                 request_id=request.headers.get("x-request-id"),
                 metadata={"reason": body.reason})
    await session.commit()
    final_status = "published" if body.decision == "approve" else ("published" if body.decision == "reject" and site["status"] == "published" else new_status)
    return {"id": str(site_id), "status": final_status}


@admin_router.get("/{site_id}/stats")
async def site_stats(
    site_id: UUID,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    _: Annotated[dict[str, Any], Depends(require_platform_admin_permission("platform_admin.read"))],
) -> dict[str, Any]:
    exists = await session.execute(text("SELECT 1 FROM nomi_site WHERE id=:id"), {"id": site_id})
    if exists.scalar_one_or_none() is None:
        raise HTTPException(404, "Site not found")
    row = (await session.execute(text("""
        SELECT count(*) AS total,
               count(*) FILTER (WHERE occurred_at >= now()-interval '7 days') AS last_7_days,
               count(*) FILTER (WHERE occurred_at >= now()-interval '30 days') AS last_30_days,
               max(occurred_at) AS last_click_at
        FROM nomi_site_click WHERE site_id=:id
    """), {"id": site_id})).mappings().one()
    return dict(row)


@public_router.get("")
async def public_sites(
    response: Response,
    session: Annotated[AsyncSession, Depends(get_db_session)],
    q: str | None = Query(default=None, min_length=1, max_length=120),
    category: str | None = Query(default=None, max_length=100),
    limit: int = Query(default=20, ge=1, le=50),
    offset: int = Query(default=0, ge=0, le=10000),
) -> dict[str, Any]:
    response.headers["Cache-Control"] = "no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"
    pattern = f"%{_escape_like(q.strip())}%" if q and q.strip() else None
    category_pattern = f"%{_escape_like(category.strip())}%" if category and category.strip() else None
    where = """
        FROM nomi_site s
        WHERE s.status='published'
          AND (CAST(:pattern AS text) IS NULL OR
               COALESCE(s.name_zh,'') ILIKE :pattern ESCAPE '\\' OR
               COALESCE(s.name_en,'') ILIKE :pattern ESCAPE '\\' OR
               COALESCE(s.summary_zh,'') ILIKE :pattern ESCAPE '\\' OR
               COALESCE(s.summary_en,'') ILIKE :pattern ESCAPE '\\' OR
               COALESCE(s.location_zh,'') ILIKE :pattern ESCAPE '\\' OR
               COALESCE(s.location_en,'') ILIKE :pattern ESCAPE '\\' OR
               s.categories::text ILIKE :pattern ESCAPE '\\' OR
               EXISTS (
                   SELECT 1
                   FROM nomi_site_snapshot ss
                   CROSS JOIN LATERAL jsonb_array_elements(
                       CASE WHEN jsonb_typeof(ss.payload->'products')='array'
                            THEN ss.payload->'products' ELSE '[]'::jsonb END
                   ) AS items(product)
                   WHERE ss.id=s.approved_snapshot_id
                     AND (
                       COALESCE(items.product #>> '{name,zh}', '') ILIKE :pattern ESCAPE '\\'
                       OR COALESCE(items.product #>> '{name,en}', '') ILIKE :pattern ESCAPE '\\'
                       OR COALESCE(items.product #>> '{summary,zh}', '') ILIKE :pattern ESCAPE '\\'
                       OR COALESCE(items.product #>> '{summary,en}', '') ILIKE :pattern ESCAPE '\\'
                       OR COALESCE(items.product->>'slug', '') ILIKE :pattern ESCAPE '\\'
                       OR COALESCE(items.product->>'categoryCode', '') ILIKE :pattern ESCAPE '\\'
                     )
               ))
          AND (CAST(:category_pattern AS text) IS NULL OR
               s.categories::text ILIKE :category_pattern ESCAPE '\\')
    """
    params = {"pattern": pattern, "category_pattern": category_pattern}
    total = int((await session.execute(text(f"SELECT count(*) {where}"), params)).scalar_one())
    result = await session.execute(text(f"""
        SELECT s.slug, s.name_zh, s.name_en, s.summary_zh, s.summary_en,
               s.location_zh, s.location_en, s.categories, s.product_count,
               s.logo_url
        {where}
        ORDER BY COALESCE(s.name_en, s.name_zh), s.id
        LIMIT :limit OFFSET :offset
    """), {**params, "limit": limit, "offset": offset})
    return {"items": [dict(row) for row in result.mappings().all()],
            "total": total, "limit": limit, "offset": offset}


@router.get("/go/{slug}")
async def redirect_to_site(
    slug: str,
    session: Annotated[AsyncSession, Depends(get_db_session)],
) -> Response:
    site = (await session.execute(text("""
        SELECT id, site_url FROM nomi_site
        WHERE slug=:slug AND status='published'
    """), {"slug": slug})).mappings().one_or_none()
    if site is None:
        raise HTTPException(404, "Site not found")
    await session.execute(text("""
        INSERT INTO nomi_site_click(site_id, source_page, placement)
        VALUES (:site_id, 'directory', 'site_card')
    """), {"site_id": site["id"]})
    await session.commit()
    parts = urlsplit(site["site_url"])
    query = parse_qsl(parts.query, keep_blank_values=True)
    query.extend([
        ("utm_source", "nomi"), ("utm_medium", "directory"),
        ("utm_campaign", "nomi_site"), ("utm_content", slug),
    ])
    target = urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))
    return RedirectResponse(target, status_code=302, headers={"Cache-Control": "no-store"})


router.include_router(admin_router, prefix="/platform/admin")
router.include_router(public_router)
