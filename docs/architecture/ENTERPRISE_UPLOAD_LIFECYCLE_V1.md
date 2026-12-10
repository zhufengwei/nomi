# Enterprise Upload Lifecycle — Architecture Proposal v1

> Status: proposed design; not implementation approval.
> Branch baseline: `design/page-inventory-v1` at `622c9d1185d9fdf7a1bfebaa2e41bdbb9d362e97`.
> Related: Issue #7, PR #2, PR #6.
> Scope: enterprise-owned uploads for product media and future enterprise file use cases.

## 1. Executive decision

Do not relax supplier-application status checks and do not create a second malware-scanning pipeline.

Introduce an **enterprise-scoped upload session** that is independent of `supplier_application`. Make the scanned object version—not a supplier-application attachment—the durable security subject. Preserve the existing supplier-application API and data model as a compatibility adapter during migration.

The target flow is:

`enterprise member → upload session → private object + file_asset/version → scan job → clean version → product_image binding`

The supplier-application flow remains:

`supplier application → legacy attachment → same version-level scan lifecycle → legacy attachment status projection`

The attachment row becomes a legacy business association/projection, not the only way to prove that a file version was scanned.

This proposal is intentionally conditional on a complete schema and worker audit before implementation. In particular, do not assume the current `file_asset_version` table already has sufficient scan-state columns.

## 2. Repository evidence (read-only)

The current implementation on the branch above shows:

1. `backend/app/api/workbench_product_media.py`
   - `ProductImageUploadIntent` requires both `enterprise_id` and `application_id`.
   - The route verifies the application belongs to the enterprise, then delegates to `create_supplier_upload_intent()`.
   - Product image eligibility is queried through `supplier_application_attachment` joined to `supplier_application`; it requires `attachment_status='available'` and `scan_status='clean'`.
   - Product image listing also requires an attachment row for the matching asset version.
2. `backend/app/api/supplier_attachments.py`
   - Upload intent rows are stored in `supplier_attachment_upload_intent` and reference an application.
   - Intent creation permits only `draft` and `supplement_required` application states.
   - Upload consumption creates a `supplier_application_attachment`, `file_asset`, and `file_asset_version` association and enqueues scanning.
3. `backend/app/api/scanner_callbacks.py`
   - Callback payload requires `attachment_id` and `file_asset_version_id`.
   - The callback locks `supplier_attachment_scan_job`, then verifies and updates `supplier_application_attachment`.
   - A successful scan changes the attachment projection to `available/clean`; error and malicious outcomes have distinct states.

These code paths explain why a product upload is coupled to an editable application and why a clean version currently needs an attachment association. This document does not claim a live database was inspected.

### 2.1 Database and worker audit findings (static source inspection)

The following findings were verified against the Alembic revisions and SQL/API code on `design/page-inventory-v1`. They are repository-source facts, not live-database observations.

4. **The current version row is object metadata, not a scan-state owner.** The bootstrap definition of `file_asset_version` contains `id`, `file_asset_id`, `version_no`, `storage_key`, `sha256`, `byte_size`, and `created_at`; it has no scan verdict, availability, provider, or verification timestamp.
5. **The attachment is structurally embedded in the scan queue.** Revision `0006_attachment_scan_jobs` makes `supplier_attachment_scan_job` reference the composite `(attachment_id, file_asset_version_id)` on `supplier_application_attachment`. `enqueue_scan_job()` inserts by selecting an eligible attachment row and checks its pending status. A session-only upload cannot enter this queue without creating an attachment.
6. **Callback state transitions are attachment-first.** `ScannerCallback` requires `attachment_id`; the callback locks the job, checks a live dispatch lease, then locks and updates the matching attachment. Clean becomes `available/clean`, malicious becomes `quarantined/infected`, and error remains unavailable. Event ID, body hash, timestamp, provider, version, checksum and live lease are checked.
7. **Dispatch/retry state is already durable and bounded.** Revisions `0006`–`0008` add idempotency keys, callback evidence, dispatch attempts and expiring leases. The same attempt retains its idempotency key on delivery retry; expired leases can be reclaimed. The new design must reuse these semantics, not introduce a parallel worker.
8. **File-center reads are also attachment-dependent.** In `workbench_files.py`, clean-version selection, version status projections and content download join `supplier_application_attachment`; the asset ownership query can also infer direct enterprise ownership from an application attachment. Removing the attachment dependency only from product media would leave the file center inconsistent.
9. **Product-image referential integrity is indirect.** The bootstrap `product_image` table stores a unique `storage_key` and product/model/variant IDs, but no `file_asset_id` or `file_asset_version_id` FK. The API resolves versions by matching storage keys and separately inserts a `file_asset_relation`. The migration must preserve this legacy contract while designing a durable asset/version relation; do not assume the current table already enforces it.
10. **Asset relations are asset-scoped, not version-scoped.** `file_asset_relation` has a file asset FK and one nullable target among enterprise/factory/product, but no version FK. The relation target's ownership is checked in API code. New product media binding must explicitly preserve target ownership and version identity.
11. **Upload sessions must retain the current content-validation controls.** The existing upload path streams with a configured byte cap, detects PDF/JPEG/PNG from file signatures, checks actual size/MIME/optional SHA-256 against the intent, and supports exact-content replay without duplicating an attachment. A new session path must preserve equivalent controls and storage cleanup behavior.
12. **Current maintenance does not reconcile orphaned objects.** `storage/maintenance.py` only revokes expired, unused upload intents and explicitly never deletes filesystem objects. The upload handler removes a published object on a caught exception, but a process crash after object publication and before the database transaction commits can leave an unreferenced object. The new lifecycle needs a separately designed, conservative orphan-reconciliation job with a grace period and DB reference checks; do not add eager deletion to intent expiry.
13. **Asset relation idempotency is not database-enforced.** The current API checks for a duplicate `file_asset_relation` before insert, but the bootstrap table has no matching unique constraint. Concurrent relation creation can race. The additive design should include a unique key for the intended relation identity (or a reviewed equivalent) and concurrency tests; this must not be conflated with physical-object deletion.

### 2.2 Consequence for the target design

The audit rules out a direct refactor that merely removes `application_id` from the HTTP request. Three attachment dependencies must be migrated together: (a) scan-job subject/enqueue, (b) callback state transition and legacy projection, and (c) file-center/product-media clean-version and ownership queries.

The current source does **not** support treating `file_asset_version` as the scan-state source of truth without a schema change. The preferred design candidate is a dedicated, uniquely version-scoped scan-state record (one authoritative state per immutable version under the configured scan policy), while `supplier_attachment_scan_job` becomes version-bound and retains delivery/retry/callback evidence. Existing attachment status remains a transactional compatibility projection for legacy supplier-application screens. The exact table shape, handling of multiple scanner providers, and retry/terminal-state policy remain design decisions for a separate schema review; no DDL is approved by this document.

The file-center visibility model must also remain distinct from scan approval. The current PR #6 branch introduces explicit `private`, `restricted`, and `shared` visibility behavior; shared reads require the explicit shared state plus active factory/cooperation relationships. A clean scan never grants sharing. New version-level authorization must combine asset owner scope, explicit relation, active membership/cooperation, and the asset owner's visibility policy.

## 3. Target domain model

### 3.1 Enterprise upload session

Add a dedicated upload-session record (final table/column names to follow repository naming conventions) with at least:

- immutable session ID;
- `enterprise_id`, `created_by_account_id`;
- `purpose` (initially `product_image`; extensible without granting extra access);
- optional target context (`product_id`, and optionally `model_id` / `variant_id`) validated against the same enterprise;
- storage key generated server-side;
- token hash only (never persist the raw token);
- declared filename, MIME, byte size and optional expected SHA-256;
- expiry, revoked, consumed timestamps and resulting asset/version IDs;
- idempotency evidence sufficient to return the same result for an exact retry without creating a second object.

The session is not itself proof that the file is safe or readable.

### 3.2 Version-level scan lifecycle

A scan job must be addressable by the immutable `file_asset_version_id` and bind to the exact object checksum and storage object. It must not require a supplier application attachment ID to exist.

Before implementation, decide one canonical state owner for scan verdict and availability. Preferred rule:

- a dedicated version-scan result row should own the authoritative scan state (the existing `file_asset_version` row has no scan columns);
- scan job owns dispatch/lease/retry/callback delivery state;
- `supplier_application_attachment` keeps legacy attachment/business status for existing application screens, updated transactionally as a compatibility projection;
- product media and file-center reads query the canonical version state plus enterprise ownership/visibility, never infer clean status from the mere existence of an attachment.

Do not store contradictory independent clean flags in multiple tables without a single transactional projection rule.

### 3.3 Supplier application compatibility

Existing supplier attachment endpoints remain supported. They may continue to create legacy attachment records, but scanning must ultimately target the same file version lifecycle. Existing records and in-flight scan jobs must continue to work through migration.

Do not rewrite historical attachment rows destructively. Any backfill must be restartable, idempotent, count-reconciled, and separately reported.

## 4. Security and state rules

1. Every session is scoped to exactly one enterprise and creator. Active membership is rechecked at session creation and upload consumption; writer roles follow the existing server-side role policy.
2. Target product/model/variant ownership is validated server-side. Client-supplied enterprise IDs never establish ownership.
3. Token is high entropy, stored only as a cryptographic hash, short-lived, single-use, revocable, and bound to creator + enterprise + session. Exact-content retry may return the same result; changed-content replay is rejected.
4. Enforce configured byte limits while streaming. Detect actual file type from content; do not trust extension or declared MIME. Compare actual MIME, size, and optional digest with the intent.
5. Object storage remains private. Never expose a permanent public object URL.
6. New object versions begin pending scan. Only a successful, authenticated callback for the live job lease, exact version ID, exact storage object and checksum can mark a version clean/available.
7. Malicious, scanner error, timeout, revoked, expired, archived, deleted, or unavailable versions cannot be bound or read. Scanner errors are retryable but are not clean.
8. Callback event IDs are idempotent. Reuse of an event ID with different job/version/checksum/body is a conflict. A stale lease cannot change state.
9. Bind and read paths independently re-check enterprise ownership, active membership/visibility, product relationship, version identity, and clean/available state.
10. Removing a product image removes only the product-image relation. It does not delete the file asset or physical object. Physical deletion is a separate retention/garbage-collection workflow.
11. A file being clean does not make it public. Restricted visibility remains enforced for every reader, including members of a cooperating enterprise.
12. Audit session creation, upload completion, scan verdict, binding, unbinding, revocation, and denied cross-tenant access.

## 5. Migration and rollout sequence

### Phase A — schema and worker inventory (read-only gate)

Before choosing DDL, complete and attach the already-started inventory, including:
- all Alembic revisions and exact definitions/FKs/indexes for upload intents, attachments, scan jobs, file assets, versions, relations, and product images (the source inspection above is a baseline, not a live catalog audit);
- every scan enqueue, claim/lease, retry, callback, timeout/recovery, and cleanup path (including every caller of `enqueue_scan_job()` and orphan-object cleanup);
- every file read/list/download route and its ownership/visibility checks, including shared factory/cooperation paths and product-image content;
- storage adapter behavior and orphan-object cleanup;
- existing tests and CI jobs.

Produce a source-to-target state matrix and row-count/backfill plan. No production DB access or migration execution in this phase.

### Phase B — additive schema

Add enterprise upload sessions and a dedicated version-level scan-state record additively. Refactor scan jobs to bind directly to immutable file versions while preserving provider, attempt, lease, idempotency and callback evidence. Keep legacy tables and routes operational. Use explicit constraints and indexes for tenant scope, token hash uniqueness, session expiry/revocation, version identity, one canonical scan state per version/policy, and callback event idempotency. The exact schema must be reviewed against PostgreSQL 16 before implementation.

Avoid a polymorphic foreign key that cannot enforce referential integrity. If scan subjects need multiple business associations, model those associations in explicit relation tables while the scan job remains attached to the file version.

### Phase C — dual-compatible worker and callback

Deploy code that can process both legacy jobs and new version-level jobs. Callback validation must bind provider, job, version, checksum, storage object and live lease. Update legacy attachment projection in the same transaction where possible; otherwise use a durable outbox/reconciliation mechanism.

### Phase D — product media cutover

Remove `application_id` from the new product image upload contract. Resolve enterprise scope from authenticated membership and product ownership; do not accept an arbitrary enterprise as authority. Product bind/list/content operations use canonical version scan state and the existing visibility rules.

Keep a compatibility window for the old request shape only if clients currently depend on it; do not let the compatibility path bypass the new session and scan checks.

### Phase E — reconcile and retire coupling

Backfill/verify legacy scan state, compare counts and checksums, and prove all existing product images remain readable under the same permissions. Retire attachment-dependent scan lookup only after reconciliation and a rollback window. Do not drop legacy columns/tables in the first rollout.

## 6. Required tests

### Upload session
- writer allowed; viewer, inactive member, non-member, and other-tenant member denied;
- expired/revoked/consumed token denied;
- token cannot be used by another account or enterprise;
- exact retry returns the original asset/version; changed bytes, checksum, size, MIME or filename policy violation rejected;
- streaming limit enforced before storage commit; content sniffing rejects spoofed MIME.

### Scanner lifecycle
- callback signature/provider/job/version/object/checksum mismatch rejected;
- duplicate exact callback is idempotent; reused event ID with changed payload conflicts;
- expired lease and stale callback cannot update state;
- clean → available; malicious → quarantined; error/timeout remains unavailable and retryable;
- worker crash/retry/reconciliation cannot create duplicate scan jobs or duplicate attachments.

### Product media and file center
- approved/submitted application is not required for product image upload;
- product/model/variant cross-tenant binding rejected;
- pending, error, malicious, archived, deleted or unavailable versions cannot bind or read;
- restricted files remain unreadable to unauthorized cooperating-enterprise members;
- image list, detail, content/download and version endpoints enforce the same rules;
- unbinding does not delete the underlying asset;
- existing legacy attachments and product images continue to work after migration.

### Migration/CI
- PostgreSQL 16 empty-database migration to Alembic head;
- upgrade from the current supported head with legacy rows;
- deterministic backfill rerun and row-count/checksum reconciliation;
- backend tests plus frontend lint/typecheck/build in CI.

## 7. Acceptance gate

No implementation is accepted until:
- schema/worker inventory is attached to Issue #7;
- canonical scan-state ownership is documented;
- additive migration and legacy compatibility are reviewed;
- tenant/visibility negative tests pass;
- old supplier attachment flow and existing product media regression tests pass;
- CI evidence is linked to the exact commit.

## 8. Explicit non-goals

- No third-party certification, factory inspection, or platform claim that a factory has been verified.
- No public object storage URLs.
- No bypass or weakening of malware scanning.
- No changes to PR #6 while its acceptance fixes are in progress.
- No direct commit to `main`, merge, production deployment, or real database migration as part of this design task.
