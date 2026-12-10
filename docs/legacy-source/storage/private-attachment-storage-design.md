# Private Attachment Storage — Design Gate

Status: design only. This document does not enable uploads, create a storage bucket, or expose files publicly.

## Security invariants
1. Objects and buckets remain private; anonymous reads and public ACLs are prohibited.
2. The browser never receives storage credentials. A verified user receives only a short-lived, single-object upload authorization after application access checks.
3. Authorization is bound to one server-generated object key, application, expected size, declared type, checksum, and expiry.
4. The API verifies the stored object's actual size, checksum, and detected media type before marking it available. Client MIME is advisory only.
5. Downloads re-check application access on every request and use short-lived signed GET URLs. Permanent object URLs are never returned.
6. Original filenames are sanitized display metadata only, never paths or object keys.
7. Upload intent, verification, rejection, view, download, and deletion are auditable. File contents and signed URLs are never logged.
8. Only verified attachments can be referenced by an immutable submitted revision. A revision records attachment IDs and checksums; later draft changes cannot mutate historical evidence.
9. Removal is an auditable lifecycle event. Submitted evidence follows an approved retention policy and is not silently deleted with a draft UI change.

## Proposed API contract
All routes require verified bearer identity. Platform review routes also require the matching platform permission.

- `POST /api/v1/supplier-applications/{application_id}/attachments/upload-intents`: accept sanitized filename, declared type, size, SHA-256, and controlled category; check application ownership or active enterprise editor membership, editable status, type allowlist, size ceiling, and checksum syntax. Return attachment ID, one-time upload URL/headers, and expiry only.
- `POST /api/v1/supplier-applications/{application_id}/attachments/{attachment_id}/complete`: server inspects the object and verifies size, checksum, and detected type; only then set state to available.
- `GET /api/v1/supplier-applications/{application_id}/attachments`: metadata only; never expose raw storage keys or permanent URLs.
- `POST /api/v1/supplier-applications/{application_id}/attachments/{attachment_id}/download-intent`: re-authorize, audit, then issue a short-lived signed GET URL.
- Platform review access uses separately permission-checked endpoints and records reviewer views/downloads.

## Lifecycle
`pending_upload -> verifying -> available`; failure/maintenance states: `rejected`, `expired`, `quarantined`, `deletion_pending`, `deleted`. Verification failure never permits download. Expired pending uploads are cleaned up by a maintenance job. Malware scanning/quarantine is a production gate before accepting PDFs or arbitrary documents. An image-only MVP may narrow the allowlist but still needs content sniffing and safe decoding.

## Data model proposal
Create `supplier_application_attachment` with: UUID ID; application and uploader foreign keys; controlled category; sanitized original filename; declared/detected content type; size_bytes; SHA-256; provider/bucket/object key (server-only); lifecycle status; expires_at, verified_at, created_at, updated_at; optional revision_id when adopted by an immutable submission.

Create append-only `supplier_application_attachment_event` with actor, action, attachment ID, request ID, timestamp, and safe metadata. Never store signed URLs or credentials. Add DDL only through a forward-only Alembic migration and validate against a fresh PostgreSQL 16 database.

## Storage adapter
Keep provider-specific SDK calls behind a provider-neutral adapter: create bounded private upload intent; inspect object metadata; stream/read to verify checksum/type where provider semantics are insufficient; create short-lived private download intent; delete object. Select an S3-compatible adapter only after the owner approves provider, region, retention, egress, and cost. Credentials belong only in deployment secrets.

## Conservative proposed defaults (not yet enforced)
- 20 MiB maximum per file; 20 attachments per application.
- JPEG, PNG, WebP initially; PDF only after malware scanning is available.
- Deny SVG, HTML, executables, archives, and macro-enabled office formats.
- Five-minute upload/download URL lifetime.
- Server-generated object keys; private bucket; TLS in transit and encryption at rest; no public CDN origin.

## Tests and release gates
- Cross-account and unauthorized enterprise-member access denied without leaking application existence.
- Non-editable applications cannot receive attachments.
- Oversize, unsupported type, malformed checksum, expired/reused intent rejected.
- Completion fails for missing object, wrong size/checksum, or detected-type mismatch.
- Unverified, quarantined, and deleted objects cannot be downloaded.
- Every download re-authorizes; expired signed URLs fail.
- Reviewer access requires review permission and emits audit events.
- Submitted revisions reference immutable attachment IDs/checksums.
- No public URL or secret appears in API responses, HTML, logs, or snapshots.
- Fresh Postgres 16 migration, backup/restore, and object lifecycle tests pass.

## Decisions required before implementation/deployment
Owner approval is required for storage provider/region, image-only vs PDF, malware scanning, evidence retention/deletion policy, upload limits, production domain, and OIDC provider. Until then, implement provider-neutral interfaces and local tests only. Do not create paid resources, public buckets, or use a developer's personal storage account.


## 10. Existing schema alignment — mandatory correction

A subsequent audit of the current Alembic baseline found that the following tables already exist in `backend/alembic/sql/0003_003_supplier_enrollment_capability_extension.sql`:

- `supplier_application_attachment` already links an application/revision and currently stores `step_code`, `storage_key`, `file_name`, `mime_type`, `file_size_bytes`, uploader, and timestamp.
- `file_asset` already stores generic asset metadata including storage key, SHA-256, byte size, ownership scope, and visibility.
- `file_asset_version` already stores immutable asset versions and per-version storage keys/checksums.
- `platform_audit_event` already provides actor/action/resource/outcome/request metadata.

Accordingly, the initial “Data model proposal” above is a conceptual field inventory, NOT permission to create duplicate tables. Implementation must extend the existing `supplier_application_attachment` with a forward-only Alembic migration and link it to `file_asset` / `file_asset_version`. Do not create another generic asset table or generic audit table. Add a dedicated attachment event table only if the existing audit model cannot meet append-only evidence requirements.

Before migration, inspect actual constraints and any existing rows. Preserve the current `storage_key` and legacy metadata columns; do not drop or rewrite data. Add nullable foreign-key links first, then decide whether constraints can be tightened after accounting for old rows. Keep raw storage keys server-side and never return them in API responses.

The current supplier application router has no attachment upload/download endpoints. The presence of these schema tables and storage-key columns does not mean binary upload, private object storage, verification, or authorization is implemented.
