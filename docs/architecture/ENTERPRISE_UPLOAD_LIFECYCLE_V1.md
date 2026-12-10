# Enterprise Upload Lifecycle — Architecture Proposal v1

> Status: proposed design; not implementation approval.
> Revision 4 (2026-12-11) closes the CHATGPT-PR8-REV3-REVIEW-001 P1-A…P1-D / P2-E/F blockers and the DB-REVIEW-002 M2/M4/N3 findings. Section 11 supersedes conflicting statements in §2–§10. The companion DDL draft was rewritten as one ordered, self-consistent document (revision 4). Revision 4 was rebased onto PR #6 HEAD `569ea27a267a26bc0af42a4d52124cdba8fc2c9a`; evidence line numbers below refer to that SHA.
> Revision 3 rebases this design onto PR #6 HEAD `8fcb02e9f3d392f3f47344421dda32b779ca540e` (base PR #2 `2e40d6261fa408ab2f6070c1145cb94410404a4b`, migrations `0022_group_order_integrity` → `0023_product_config_version` → `0024_file_visibility_shared`) and resolves the PR #6 integration review findings: application-coupled file center, shared historical version access, canonical version metadata, content immutability, and the scanner-worker boundary. Section 10 supersedes conflicting statements in earlier sections.
> Revision 2 adds the canonical owner, version scan-state ownership, relation uniqueness, caller matrix, migration reconciliation and test plan required by PR #8 review comments #7587910583 and #7587921453.
> Branch baseline: rebased onto PR #6 `fix/nomi-core-acceptance-v1` at `8fcb02e`; PR #8 base branch changed to `fix/nomi-core-acceptance-v1`. Backup ref: `backup/pr8-before-design-rebase-cc69336` → `cc69336`.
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

Update after PR #2 review: PR #2 now adds `0021_product_image_asset`, which persists `enterprise_id`, `file_asset_id` and `file_asset_version_id` on `product_image`, adds composite FKs and validates a clean available enterprise attachment on write. This design assumes that binding exists and focuses on the owner and version scan-state gaps that PR #2 does not close. PR #2's product image rows provide one more deterministic owner candidate during backfill; they are not treated as a replacement for `file_asset.owner_enterprise_id`.

### 2.2 Consequence for the target design

The audit rules out a direct refactor that merely removes `application_id` from the HTTP request. Three attachment dependencies must be migrated together: (a) scan-job subject/enqueue, (b) callback state transition and legacy projection, and (c) file-center/product-media clean-version and ownership queries.

The current source does **not** support treating `file_asset_version` as the scan-state source of truth without a schema change. The preferred design candidate is a dedicated, uniquely version-scoped scan-state record (one authoritative state per immutable version under the configured scan policy), while `supplier_attachment_scan_job` becomes version-bound and retains delivery/retry/callback evidence. Existing attachment status remains a transactional compatibility projection for legacy supplier-application screens. The exact table shape, handling of multiple scanner providers, and retry/terminal-state policy remain design decisions for a separate schema review; no DDL is approved by this document.

The file-center visibility model must also remain distinct from scan approval. The current PR #6 branch introduces explicit `private`, `restricted`, and `shared` visibility behavior; shared reads require the explicit shared state plus active factory/cooperation relationships. A clean scan never grants sharing. New version-level authorization must combine asset owner scope, explicit relation, active membership/cooperation, and the asset owner's visibility policy.

## 3. Target domain model

### 3.1 Enterprise upload session

Add a dedicated upload-session record (final table/column names to follow repository naming conventions) with at least:

- immutable session ID;
- `enterprise_id`, `created_by_account_id`, `created_by_membership_id`;
- `purpose` (phase 1: exactly `product_image`; a new purpose needs a forward migration);
- target context: `product_id` NOT NULL, optional `model_id`/`variant_id`; composite FKs prove product→enterprise, model→product and variant→model ownership/hierarchy;
- a creation guard (`nomi_guard_upload_session`) that rejects a session whose creator has no active writer membership or whose product is not owned by the session enterprise, makes the intent/target immutable after insert, and enforces one-way revocation (NULL → timestamp once; no clear/rewrite by runtime);
- storage key generated server-side;
- token hash only (never persist the raw token);
- declared filename, MIME, byte size and optional expected SHA-256;
- expiry, revoked, consumed timestamps and resulting asset/version IDs;
- idempotency evidence sufficient to return the same result for an exact retry without creating a second object.

Consumption re-validates purpose, image MIME, enterprise ownership and model/variant hierarchy and returns the validated target ids, so binding cannot silently use a different target. The session is not itself proof that the file is safe or readable.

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

## 9. Revision 2 — canonical owner, version scan state, relation identity

This section is the concrete answer to review comments #7587910583 and #7587921453. It is still a design: no DDL here has been executed and no production database has been inspected. The illustrative DDL lives in `docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1_DDL_DRAFT.sql` and is explicitly marked as not executable through the migration pipeline.

### 9.1 Canonical asset owner

`file_asset.owner_enterprise_id` becomes the only persisted owner identity for enterprise-owned assets.

- New nullable column `file_asset.owner_enterprise_id UUID` with FK to `enterprise(id) ON DELETE RESTRICT`.
- Constraint: `ownership_scope = 'enterprise_owned'` requires `owner_enterprise_id IS NOT NULL`. `applicant_owned`, `operator_private`, `platform_managed` and `sourced_external` keep `owner_enterprise_id IS NULL` unless a future reviewed scope explicitly owns enterprise assets.
- `enterprise_id` supplied in a session intent or legacy request is an **authorization context** checked against active membership at creation and consumption. It is persisted as the owner only when the upload completes and creates the asset/version; it is never inferred later from a request.
- Owner is written once, on INSERT, by the verified upload-completion path. Any later change—including assigning an owner to a row whose owner is still NULL—requires the NOLOGIN `nomi_maintenance` role; there is no session-settable GUC bypass. The runtime role is not a member of that role and cannot `SET ROLE` to it. This prevents a member of enterprise A from silently re-homing an asset by reusing an upload token or relation call.
- The database-level enforcement for first assignment is privilege separation, not a trigger heuristic: the runtime role has no direct INSERT privilege on `file_asset` / `file_asset_version`. Upload completion calls a SECURITY DEFINER function owned by the migration role, with a fixed `search_path`, that validates the session token hash, enterprise context, object/checksum and clean-scan prerequisites before inserting the asset with its owner. The trigger above blocks every UPDATE owner change, including NULL → enterprise.
- Applicant-owned assets keep `owner_enterprise_id IS NULL`; no session may later promote them to enterprise-owned outside the same controlled completion path.
- Owner reads (list/detail/version/content/download/mutation) use `fa.owner_enterprise_id = :enterprise_id` as the primary owner path. `supplier_application_attachment`, `file_asset_relation`, factory cooperation and product relations remain **additional shared-access paths**, never substitutes for the owner identity. A missing attachment therefore cannot hide an owner's own asset.
- `file_asset` creation must set the owner in the same transaction as the version and any attachment projection. If a completion path cannot resolve exactly one owner, it fails instead of writing a null owner.

Backfill rules (details in §9.6):

1. Candidate enterprise set is built from all sources: attachment → application enterprise, direct enterprise relation, factory relation → active enterprise, product relation → product enterprise, and (when PR #2's `0021_product_image_asset` is present) product image enterprise.
2. Exactly one distinct candidate → set it.
3. More than one distinct candidate → blocker, report row and counts; no silent choice.
4. Zero candidates for an `enterprise_owned` asset → blocker.
5. Assets already used by product images/media are reconciled across all sources before setting the owner.

### 9.2 Version-level scan state

Add a dedicated, version-scoped canonical scan record:

`file_asset_version_scan_state`

- PK `file_asset_version_id` (one authoritative state per immutable version under the active policy). `policy_code` is recorded for audit; if multiple concurrent policies are ever required, a forward migration promotes the key to `(file_asset_version_id, policy_code)`.
- `scan_status`: `not_scanned` | `pending` | `clean` | `infected` | `error` | `unknown`.
- `availability_status`: `unavailable` | `available` | `quarantined`.
- CHECK enforces the mapping: `clean → available`, `infected → quarantined`, all other scan states → `unavailable`.
- Stores `provider_code`, `policy_code`, `verdict_at`, `verified_at`, `last_scan_job_id`, `updated_at`.
- `file_asset_version.sha256` is the **single canonical content identity**. `supplier_application_attachment.sha256` and `supplier_attachment_scan_job.object_sha256` are projections of that value, not independent identities. Upload completion computes the SHA-256 server-side for every new version and stores it there; a client-supplied digest is only an expected-value check. A version whose `sha256` is NULL is legacy and cannot be marked clean/available.
- Only an authenticated callback holding the live job lease for the exact version/object/checksum may transition a row to `clean`/`available` or `infected`/`quarantined`. The callback must prove `job.object_sha256 = attachment.sha256 = file_asset_version.sha256 = callback.object_sha256`; matching only job and attachment is insufficient because both could disagree with the immutable version record.
- `supplier_application_attachment.status/scan_status` becomes a **legacy business projection**. When the callback's job still has an `attachment_id`, the canonical state and the attachment projection are updated in the same transaction. If a durable outbox is needed for cross-service updates, it is added explicitly; the canonical row is the source of truth.
- Reader queries no longer require a `supplier_application_attachment` row. They join `file_asset_version_scan_state` and require `scan_status='clean' AND availability_status='available'`; attachment joins remain only where a business purpose or legacy response needs attachment metadata.
- Clean scan never grants sharing: visibility, owner identity and cooperation/factory relations remain separate authorization inputs.

### 9.3 Scan job and callback evolution

- `supplier_attachment_scan_job.file_asset_version_id` already exists and is NOT NULL. Add a single-column FK to `file_asset_version(id)` so a job can exist without an attachment (the current composite FK is skipped when `attachment_id` is NULL because of MATCH SIMPLE).
- Make `attachment_id` nullable. Check: `attachment_id IS NULL OR file_asset_version_id = (the attachment's version)`; the existing composite FK continues to enforce the pair when both are present.
- Add a partial unique index on `(file_asset_version_id, attempt_number) WHERE attachment_id IS NULL` so session jobs cannot be duplicated by retries. The existing unique key remains for attachment-bound jobs.
- `enqueue_scan_job()` accepts a version subject; attachment-bound callers pass both. The expected digest is read from `file_asset_version.sha256` in the same transaction, never from the caller or attachment row alone. A version with NULL `sha256`, or one whose attachment/job digest disagrees with it, is not enqueued. A version with an active (queued/submitted) job is not enqueued again; a terminal clean/infected state is not re-enqueued without an explicit policy decision.
- `ScannerCallback` no longer requires `attachment_id`. It must JOIN `file_asset_version` and validate job ID, provider, version ID, storage object, event ID, body hash and live lease, plus all four digest values: `job.object_sha256 = attachment.sha256 = file_asset_version.sha256 = callback.object_sha256`. When the job has no attachment, the attachment leg is omitted but the other three must still match. Attachment projection update happens only when the job carries an attachment.
- DB-level guard: triggers on `supplier_application_attachment` and `supplier_attachment_scan_job` reject a non-NULL version link whose digest differs from `file_asset_version.sha256` (or whose version digest is NULL). The controlled enqueue/callback entry points must still perform the same checks; the trigger is an invariant, not the only validation.

### 9.4 Relation identity uniqueness

`file_asset_relation` identity is defined as:

`(file_asset_id, relation_type, exactly one of enterprise_id / factory_profile_id / product_id)`

The existing CHECK already enforces exactly one target; the duplicate guard is added with three partial unique indexes instead of a single composite unique key, because PostgreSQL treats NULLs as distinct and the unused target columns are NULL:

- `UNIQUE (file_asset_id, relation_type, enterprise_id) WHERE enterprise_id IS NOT NULL`
- `UNIQUE (file_asset_id, relation_type, factory_profile_id) WHERE factory_profile_id IS NOT NULL`
- `UNIQUE (file_asset_id, relation_type, product_id) WHERE product_id IS NOT NULL`

Every row matches exactly one partial index because exactly one target is non-null.

- Pre-migration query groups by `(file_asset_id, relation_type, enterprise_id, factory_profile_id, product_id)` and reports duplicates. Duplicates block the migration until reconciled (merge to the earliest row after manual review); no automatic deletion.
- API duplicate handling catches the unique violation and returns `409` (or the existing relation for a documented idempotent retry). The SELECT-then-INSERT check remains as a fast path, not as the correctness guarantee.
- Direct SQL duplicate inserts and two concurrent API calls are required tests.

### 9.5 Legacy/current caller compatibility matrix

Every file-center, product-media, scanner and legacy-attachment caller must be audited. Target state:

| Caller | Owner decision | Scan / availability decision | Attachment dependency |
|---|---|---|---|
| `POST /workbench/files/upload-intents` (current) | writer membership for request enterprise; completion persists `owner_enterprise_id` | none at intent time | current: application required; target: legacy compatibility path only |
| new enterprise upload-session create/consume | writer membership; creator account; session enterprise is authorization context; purpose `product_image` + product/model/variant target validated at creation and again at completion | upload starts `pending`; no read before clean | none |
| `GET /workbench/files` (list) | `owner_enterprise_id = enterprise` OR explicit relation | latest version's canonical scan state; `not_scanned/pending/error/infected` shown as unavailable without content | none required |
| `GET /workbench/files/{asset_id}` (detail) | same as list | each version joins canonical scan state; no attachment subquery | none required |
| `GET /workbench/files/{asset_id}/content` | same as list, plus visibility | latest canonical clean/available version only | none required |
| `POST /workbench/files/{asset_id}/relations` | writer + owner/visibility; target must belong to enterprise | latest canonical clean/available version | none required |
| `DELETE /workbench/files/{asset_id}/relations/{id}` | writer + owner/visibility + relation target authorization | none | none |
| `PATCH /workbench/files/{asset_id}/visibility` | owner/admin of owner enterprise | none | none |
| `POST /workbench/products/{id}/images/upload-intents` | writer + product enterprise; session carries product_id + optional model_id/variant_id | starts pending | target: session path with explicit target; legacy adapter only during rollout |
| `POST /workbench/products/{id}/images` (bind) | product enterprise = asset owner = image enterprise; model/variant hierarchy rechecked | canonical version state clean/available; PR #2's asset/version identity constraints | none required |
| `GET /workbench/products/{id}/images` and product detail images | product enterprise | canonical state per bound version | none required |
| `GET /workbench/products/{id}/images/{image_id}/content` | product enterprise + visibility | canonical state per bound version | none required |
| scan enqueue | n/a | version subject; attachment optional; key excludes attachment | session jobs have no attachment |
| scan callback | n/a | job/version/object/lease plus `job = version = callback` digest equality; `attachment_id` optional and must match the job when present; writes canonical state and legacy projection | optional |
| supplier application attachment list/detail | application enterprise (legacy behavior) | legacy attachment projection for compatibility screens | required by design |

Owner mutation (visibility, relations, unbind) must never require a clean version unless the operation exposes content; binding and download always do.

### 9.6 Migration, backfill, reconciliation, rollback

Phase 0 — read-only prechecks (attach counts to Issue #7 before any DDL):

1. `enterprise_owned` assets with zero or more than one candidate owner enterprise.
2. `file_asset_relation` duplicate groups.
3. Attachments for the same version with conflicting `scan_status` / `attachment_status`.
4. Assets with no `file_asset_version` at all (cannot have a canonical scan state).
5. Product images (when PR #2 is present) whose asset/enterprise disagrees with the resolved owner.
6. Attachments with `file_asset_version_id` set whose `sha256` differs from `file_asset_version.sha256`, including versions whose `sha256` is NULL. Output attachment_id, version_id and both hashes; fail closed.
7. Scan jobs whose `object_sha256` differs from the referenced version's `sha256`, including NULL version hashes. Output job_id, version_id and both hashes; fail closed.
8. Legacy versions referenced by any attachment/job but carrying NULL `sha256`: these cannot participate in the canonical scan lifecycle until a verified digest is recorded through a reviewed repair.

Phase 1 — owner column, nullable, no constraint change; deterministic backfill per §9.1; repeat until counts are zero. Then add the owner-required CHECK and the immutability trigger.

Phase 2 — create `file_asset_version_scan_state`; first reconcile prechecks 6–8, then backfill one row per version from its attachments. A version with no attachment gets `not_scanned/unavailable` (or `pending` if a live job exists). Conflicting attachments or checksum mismatches block. Then switch readers to canonical state; keep attachment projection writes.

Phase 3 — scan job: add version FK, make `attachment_id` nullable, add the partial unique index, add the digest-equality triggers on attachment/job, deploy dual-compatible enqueue/callback, then enable session jobs. The enqueue transaction reads the digest from `file_asset_version.sha256`; the callback joins the version and requires all four digests to match before any clean/available transition.

Phase 4 — relation partial unique indexes after dedupe.

Phase 5 — reconciliation: compare counts and checksums (assets, versions, canonical states, relation duplicates), verify every existing product image resolves to a clean version under the new path, and run the full negative/API suites before retiring attachment-dependent reads. Do not drop legacy columns or tables in the first release.

Rollback: migrations are forward-only. Application rollback keeps the additive schema; readers fall back to the attachment projection while canonical state continues to be written. Relation indexes can be dropped in a reviewed forward repair only if they cause an unforeseen conflict; rows are not deleted.

### 9.7 Test plan additions

SQL-level:

- owner required for `enterprise_owned`; null owner rejected; owner immutable;
- ordinary runtime role executes `SET LOCAL nomi.allow_asset_owner_change = 'on'` (or `set_config`) and still cannot change a non-null owner;
- ordinary runtime role cannot assign an owner to a row whose owner is NULL;
- ordinary runtime role has no direct INSERT on `file_asset` / `file_asset_version`; the SECURITY DEFINER completion function rejects a missing/expired/foreign session token;
- the NOLOGIN `nomi_maintenance` role can perform the reviewed owner repair, and the positive path succeeds;
- canonical scan state mapping CHECK; clean/infected/unavailable transitions; one row per version;
- attachment insert/update with a version link whose `sha256` differs from `file_asset_version.sha256` is rejected; NULL version digest is rejected;
- scan job insert/update whose `object_sha256` differs from the version digest is rejected; NULL version digest is rejected;
- callback with `job.object_sha256 = attachment.sha256` but both different from `file_asset_version.sha256` cannot set clean/available;
- callback with callback digest different from the version digest cannot set clean/available; the fully matching positive path succeeds;
- session job enqueue reads the expected digest from `file_asset_version.sha256`; a caller-supplied conflicting digest is rejected;
- session job with NULL attachment accepted; duplicate `(version, attempt)` rejected; composite attachment job still enforced;
- direct duplicate `file_asset_relation` insert rejected by each partial unique index;
- migration/backfill: zero/multi-owner fixtures block; conflicting scan fixtures block; deterministic rerun is idempotent.

API-level:

- session-only asset with no attachment: owner list/detail/version/content/download succeed after clean, fail before clean, and non-owner/non-member get 404/403;
- attachment-bound legacy asset still works through the same routes and reads canonical state;
- product media bind/list/content works with canonical state and PR #2 asset identity;
- two concurrent relation creations: exactly one row, one success and one 409 (or documented idempotent success);
- restricted visibility still blocks cooperating-enterprise members even when clean;
- archived/expired/infected/error versions cannot be bound or downloaded;
- migration from the current supported head with legacy rows, plus empty-database upgrade to head, on PostgreSQL 16.

### 9.8 Remaining decisions

These were the open decisions at revision 2. Revision 4 resolves them in §11.3 (single canonical writer and one policy) and §11.2 (idempotency/active-job dimension); the notes below are retained as history.

- Exact session table name/columns and token format. *(Revision 4: DDL draft C.1/E.4.)*
- Whether `file_asset_version_scan_state` is written by the scanner service or by the API callback transaction (one writer must be chosen). *(Resolved: `nomi_apply_scan_verdict()` is the only writer; §11.3.)*
- Whether multiple concurrent scan policies are needed in the first release; if yes, the key changes before implementation. *(Resolved: one policy `default_v1` in phase 1; §11.5.)*
- Idempotent duplicate-relation response: always `409`, or `200` with the existing row under a documented idempotency key. *(Unchanged; API decision, see §11.6.)*
- Retention/orphan reconciliation remains a separate design (item 12); this revision does not add object deletion.

## 10. Revision 3 — PR #6 integration baseline (2026-12-11, DESIGN ONLY)

This section supersedes conflicting statements in §2–§9. It is design evidence only: no code, DDL, migration or database was changed or executed for this revision.

### 10.1 Baseline and evidence matrix

- PR #8 branch rebased onto PR #6 `fix/nomi-core-acceptance-v1` HEAD `569ea27a267a26bc0af42a4d52124cdba8fc2c9a` (previous revision-3 baseline was `8fcb02e9f3d392f3f47344421dda32b779ca540e`); PR #8 base remains `fix/nomi-core-acceptance-v1`.
- PR #6 base / PR #2 HEAD: `2e40d6261fa408ab2f6070c1145cb94410404a4b`.
- Backup refs: `backup/pr8-before-design-rebase-cc69336` → `cc69336002283d1c1485b298a8ed7da22f61a463` (revision 3); `backup/pr8-before-rev4-rebase-23d32a1` → `23d32a12bc4cb7434020db4bbfe4183c81034753` (revision 4 before this rebase).
- Current migration chain at this baseline: `0021_product_image_asset → 0022_group_order_integrity → 0023_product_config_version → 0024_file_visibility_shared` (single head). Future design revisions must start after `0024` and must not rename or rewrite these.
- PR #6 `569ea27` implements the partner latest-only / no-fallback / explicit-old-version-404 policy at the attachment layer (`SHARED_READER_LATEST_VERSION_SQL`). Revision 4's canonical scan-state migration replaces only the state source; the caller policy is unchanged.

| Evidence | Fixed-SHA location | Fact used by this design |
|---|---|---|
| product-image DB trigger | `backend/alembic/versions/0021_product_image_asset.py:195-238` | `nomi_validate_product_image_asset()` requires a clean/available `supplier_application_attachment` joined to `supplier_application`; session-only assets fail. |
| product-image binding | `backend/app/api/workbench_product_media.py:130-166` | `_get_clean_image_asset()` joins attachment/application; no attachment means 409. |
| product-image list/content | `workbench_product_media.py:383-401`, `:508-541` | list and content re-check attachment clean/available; canonical state alone is insufficient today. |
| file upload intent | `backend/app/api/workbench_files.py:23-32`, `:320-337` | `application_id` is required and an application from the enterprise must exist. |
| owner resolution | `workbench_files.py:70-84` | owner is inferred from attachment→application or an explicit enterprise relation. |
| shared reader | `workbench_files.py:91-122` | shared access derives the owner enterprise from attachment→application. |
| clean-version checks | `workbench_files.py:249-281`, `:286-316` | clean/available and latest-clean both JOIN `supplier_application_attachment`. |
| file detail | `workbench_files.py:398-516` | returns all versions to a caller with access, with attachment-derived status; shared readers now receive only the latest version via `SHARED_READER_LATEST_VERSION_SQL` (`:206-247`). |
| file download | `workbench_files.py:721-772` | owner may pass an arbitrary clean `version_id`; shared readers are restricted to the latest clean/available version and old ids return 404. |
| legacy upload intent | `backend/app/api/supplier_attachments.py:173-193` | supplier upload intents require `draft`/`supplement_required` applications. |
| callback | `backend/app/api/scanner_callbacks.py:21-33`, `:34-199` | callback requires `attachment_id`; state writes are attachment-first. |
| job queue | `backend/app/storage/scan_jobs.py:16-206` | idempotency key, attempt, lease expiry and bounded retry already exist and must be reused. |
| scanner implementation | `backend/app/storage/scanning.py:31-39` | default `UnavailableMalwareScanner` returns `UNAVAILABLE`; no real provider is wired. |
| worker deployment | `docker-compose.yml:4-62` | only `postgres`, `db-roles`, `migrate`, `api`; no scanner worker service. |

### 10.2 Why an API-only change is insufficient

Removing `application_id` or relaxing one JOIN would leave four independent attachment dependencies: upload-intent creation, clean-state resolution, owner resolution/shared-reader authorization, and product-image write validation. The file center and product media would disagree about which versions are clean and who owns an asset. The design therefore introduces one canonical owner, one canonical version metadata row, and one canonical scan state, then switches every reader and writer to that contract.

### 10.3 Canonical owner and privilege enforcement

`file_asset.owner_enterprise_id` is the only persisted enterprise owner for `ownership_scope='enterprise_owned'`.

- `CHECK (ownership_scope <> 'enterprise_owned' OR owner_enterprise_id IS NOT NULL)`.
- Owner is written once at upload completion in the same transaction that creates `file_asset` and `file_asset_version`.
- Runtime enforcement is privilege separation, not a trigger heuristic:
  - `nomi_runtime` has no direct `INSERT` on `file_asset` or `file_asset_version`;
  - upload completion calls `nomi_complete_upload_session(...)`, a `SECURITY DEFINER` function owned by the migration role with a fixed `search_path`;
  - the function validates the session token hash, active writer membership, enterprise context, object checksum, scan prerequisites and target ownership before inserting;
  - `nomi_maintenance` is `NOLOGIN`, is not granted to `nomi_runtime`, and runtime cannot `SET ROLE` to it;
  - the owner-immutability trigger checks only `current_user = 'nomi_maintenance'`. It must **not** accept `current_setting('is_superuser') = 'on'` as a runtime bypass.
- Existing PR #2 triggers `0018`/`0019`/`0020` currently include a `current_setting('is_superuser') = 'on'` branch. A future forward migration replaces that branch with the exact maintenance role; superuser repairs use `SET ROLE nomi_maintenance` or an audited maintenance procedure. This is a design requirement, not implemented in PR #6.
- Owner reads use `fa.owner_enterprise_id`; attachments, `file_asset_relation`, factory relations and cooperation are additional shared-access paths only.
- Backfill: exactly one distinct candidate owner is required. Zero or multiple candidates block the migration with row-level output; the migration never picks one silently. Candidate sources: attachment→application, explicit enterprise relation, factory relation→active enterprise, product relation→product enterprise, and `product_image.enterprise_id` when present.
- Rollout ordering: deploy `nomi_complete_upload_session()` and switch every upload writer to it **before** revoking direct runtime `INSERT`/`UPDATE` privileges. The revoke and the code cutover ship in the same release (or a short dual-compatible window where runtime keeps only the function grant). A migration that revokes first would break the current upload API; this ordering is a hard gate.

**Revision 4 addition:** the owner guard now has a `BEFORE INSERT` branch (INSERT is accepted only from the migration/maintenance roles, i.e. through the SECURITY DEFINER function), and the completion function has a complete PL/pgSQL body with session lock, token/expiry/revocation/consumed checks, membership and intent validation, owner/version/state/job inserts and atomic session consumption. See §11.1 and DDL draft PART E.4.

### 10.4 Canonical version metadata and immutability

`file_asset_version` becomes the immutable content identity and metadata carrier:

- Existing immutable identity fields: `file_asset_id`, `version_no`, `storage_key`, `sha256`, `byte_size`, `created_at`.
- Add `original_name` and `detected_mime_type` (or an equivalent immutable version metadata table) written by upload completion. Today these values live only on `supplier_application_attachment` (`workbench_files.py:212`, product media `:136`), so session-only assets currently have no canonical filename/MIME.
- A `BEFORE UPDATE OR DELETE` trigger on `file_asset_version` rejects changes to immutable columns and rejects deletes outside `nomi_maintenance`. New content creates a new version; old versions are never overwritten.
- `file_asset.storage_key` / `file_asset.sha256` are legacy summary columns and are not authoritative for a version. The version row is authoritative.
- Attachment columns `file_name`, `detected_mime_type`, `sha256` become legacy projections of the version metadata.
- Backfill precheck: for a version with multiple attachment rows, differing `file_name` or `detected_mime_type` values block the migration and are listed; no arbitrary pick.

### 10.5 Canonical scan state, deterministic backfill and state machine

`file_asset_version_scan_state` is the single authoritative scan/availability record:

- PK `file_asset_version_id`; phase 1 is frozen to a single `policy_code = 'default_v1'` with a CHECK, so the primary key cannot imply multi-policy support. A future multi-policy release must migrate the key to `(file_asset_version_id, policy_code)` before adding a second policy (§11.5).
- `scan_status IN ('not_scanned','pending','clean','infected','error','unknown')`.
- `availability_status IN ('unavailable','available','quarantined')`.
- CHECK mapping: `clean→available`, `infected→quarantined`, all other scan states→`unavailable`.
- Only an authenticated callback holding the live lease for the exact version/object/checksum may write `clean`/`infected`.
- Readers never infer clean from an attachment, a relation, or the existence of a job.

Backfill rules (deterministic, conservative, rerunnable):

1. Precheck: for each version, collect all `(scan_status, attachment_status)` pairs from its attachment rows. If more than one distinct `scan_status` or more than one distinct `attachment_status` exists, the migration **fails closed** and prints version_id, attachment_id, both statuses, and counts. No `min()`, `max()`, `DISTINCT ON` or arbitrary aggregation may choose a winner.
2. For a version with exactly one distinct pair, map only these recognized pairs:

| Attachment pair | Canonical state |
|---|---|
| `clean` + `available` | `clean` / `available` |
| `infected` + `quarantined` | `infected` / `quarantined` |
| `pending` + `unavailable` | `pending` / `unavailable` |
| `error` + `unavailable` | `error` / `unavailable` |
| `not_scanned` + `unavailable` | `not_scanned` / `unavailable` |

3. Any other single pair maps to `unknown` / `unavailable` and is written to a reconciliation report; it is never clean.
4. A version with no attachment starts `not_scanned` / `unavailable`; if a `queued`/`submitted` job with a live lease exists, `pending` / `unavailable`.
5. A version with `sha256 IS NULL` starts `not_scanned` / `unavailable` and cannot transition to clean until a reviewed repair writes a verified digest.
6. `INSERT ... ON CONFLICT (file_asset_version_id) DO NOTHING` plus before/after counts makes reruns idempotent. A rerun must report the same counts and conflicts.

State machine:

```text
not_scanned --upload completion--> pending --clean callback--> clean / available
                                        |--infected callback--> infected / quarantined
                                        |--error/retry limit--> error / unavailable
clean --revoked policy / new reviewed verdict--> unavailable (forward repair only)
```

A clean verdict is never inferred from a job or attachment; a clean version never grants sharing.

Relationship and constraint sketch:

```text
enterprise 1 --- * file_asset (owner_enterprise_id, visibility, ownership_scope)
file_asset 1 --- * file_asset_version (immutable identity + metadata)
file_asset_version 1 --- 1 file_asset_version_scan_state (canonical verdict)
file_asset_version 1 --- * supplier_attachment_scan_job (version subject; attachment optional)
supplier_attachment_scan_job 1 --- * scan_callback_evidence (unique event id, body hash)
file_asset 1 --- * file_asset_relation (exactly one target: enterprise/factory/product)
product_image * --- 1 file_asset_version (composite asset/version identity)
supplier_application_attachment * --- 1 file_asset_version (legacy business projection)
```

Key constraints: one canonical scan row per version (`policy_code='default_v1'`); `(file_asset_id, version_no)` unique; **one active job per `(file_asset_version_id, provider_id)`** where status is `queued`/`submitted`; callback event id unique; immutable version identity; owner required for `enterprise_owned`; relation exactly-one-target CHECK plus partial unique indexes. (Revision 4 replaces the revision-3 `(version, attempt)` session-job index; see §11.3.)

### 10.6 Scan job, claim, lease, callback and idempotency

- `supplier_attachment_scan_job.file_asset_version_id` becomes the primary subject. Add a single-column FK to `file_asset_version(id)`; make `attachment_id` nullable. The version id is mandatory; the attachment is optional and never part of the job identity.
- Keep the existing composite attachment FK for legacy jobs. **Revision 4 replaces** the `(file_asset_version_id, attempt_number) WHERE attachment_id IS NULL` index with one active-job partial unique index `(file_asset_version_id, provider_id) WHERE status IN ('queued','submitted')`. Retries create a new attempt only after the previous attempt is terminal, so the active set is at most one (§11.3).
- The idempotency key becomes provider + version + policy + attempt: `sha256(provider:version:default_v1:attempt)`. It no longer contains `attachment_id`; the legacy attachment is recorded on the row but is not part of the delivery identity. Existing rows keep their old keys; new enqueues converge on the version-based key.
- `enqueue_scan_job` reads `file_asset_version.sha256` in the same transaction; a NULL digest or a caller digest that differs from the version digest is rejected.
- Claim uses `FOR UPDATE SKIP LOCKED` with a bounded lease (existing 15–900 second range); a crashed worker's lease expires and another worker can reclaim it; attempts are bounded and exhausted leases become `error`.
- Callback must validate job id, provider, version id, storage object, event id, body hash, live lease, and digest equality:
  `job.object_sha256 = attachment.sha256 = file_asset_version.sha256 = callback.object_sha256` (attachment leg omitted only when the job has no attachment; the other three still apply).
- Callback writes canonical state and, when an attachment exists, the legacy projection in the same transaction. If the scanner is a separate service, a durable outbox plus reconciliation is required; the canonical row is the source of truth and the projection is idempotent.
- Event IDs are unique; reuse with a different body/job/version/digest is a 409 conflict. A stale lease cannot write state.
- Direct SQL negative tests must prove duplicate session jobs, duplicate callbacks, stale leases and digest mismatches are rejected by the database/controlled functions, not only by the API.

### 10.7 Canonical file-center and product-media reader contract

All readers and writers use one contract:

- **Owner:** `file_asset.owner_enterprise_id = :enterprise_id`.
- **Shared reader:** `fa.visibility='shared'` + active reader factory relation + active owner factory relation + active enterprise-pair cooperation. The owner enterprise is read from `fa.owner_enterprise_id`, never from an attachment.
- **Clean state:** `file_asset_version_scan_state.scan_status='clean' AND availability_status='available'`.
- **Version metadata:** `file_asset_version` (`id`, `version_no`, `storage_key`, `sha256`, `byte_size`, `original_name`, `detected_mime_type`).
- A read-only view `v_file_asset_version_access` (design name) combines asset owner/visibility/archive, version metadata and canonical scan state. API queries must use this view or an equivalent single contract; no route may join attachment tables for ownership or clean-state decisions.
- `workbench_files.py` rewrites:
  - upload intent: enterprise-scoped session; `application_id` optional only on the legacy adapter;
  - owner/shared/clean/latest/detail/download: owner + canonical state + version metadata;
  - detail and download apply the historical-version policy in §10.8.
- `workbench_product_media.py` rewrites `_get_clean_image_asset`, list and content to use the canonical contract. The `0021` trigger `nomi_validate_product_image_asset()` is replaced by an additive migration that validates: asset `ownership_scope='enterprise_owned'`, `owner_enterprise_id=NEW.enterprise_id`, asset/version composite identity, `storage_key` equality, canonical `clean/available`, image MIME, and non-archived asset. **No attachment is required.**
- Legacy supplier-application attachment upload remains a compatibility caller: it still creates the attachment association and uses the same version/scan lifecycle. Platform review attachment reads keep attachment business scope but read scan verdict from canonical state.
- Product media bind/list/content and file center download all use the same authorization and state checks; fixing one route is not sufficient.

### 10.8 Shared historical version policy (Addendum-01)

| Caller | Version metadata | Download |
|---|---|---|
| Owner enterprise member (role policy) | all versions, including pending/error/infected status | any `clean/available` version; historical versions allowed; failed/pending versions no content |
| Same-enterprise member without owner role | all versions allowed by membership role | same as owner role; no extra grant from being merely a member |
| Partner / shared reader | latest version metadata only; no historical version IDs | **latest clean/available version only**; explicit `version_id` different from the latest clean version returns 404 (not 403, to avoid existence leaks) |
| Platform reviewer | per platform review scope | per platform review scope; this design does not broaden it |

Explicit policy choices:

1. **No fallback for partners.** If the latest version is `pending`, `error`, `infected` or unavailable, the partner sees status metadata but no downloadable content. Older clean versions are **not** served to partners. Trade-off: temporary loss of partner download availability while a newer version is scanning; benefit: a newer risky version cannot be hidden behind an older clean one. The owner still sees all versions and can download historical clean versions.
2. **Server-side enforcement only.** Hiding links in the frontend is not a security control. `get_enterprise_file()` must not return historical version IDs to partners; `download_enterprise_file()` must resolve and compare the latest clean version server-side.
3. **Revocation is immediate for new requests.** Visibility, relation, cooperation and membership are evaluated per request; no cached authorization. Revoking sharing invalidates all versions on the next request. An already-streaming response may finish; the design does not claim mid-stream cancellation.
4. **TOCTOU semantics.** Authorization + version resolution occur in one transaction/snapshot; the object stream starts after commit. A concurrent new version does not change the resolved version for the in-flight request. A scan-state change after authorization may allow that one in-flight stream to complete; the next request is blocked. If strict pre-stream cancellation is required, the download handler must re-read canonical state immediately before opening the object and abort on change; this is an implementation choice to review.
5. **Concurrency.** Two concurrent new-version appends must each get a unique `(file_asset_id, version_no)`; download resolves latest inside a transaction. A pending new version blocks partner fallback by design.

**Implementation status at PR #6 `569ea27`:** the partner latest-only / no-fallback / explicit-old-version-404 policy is implemented against attachment-derived state (`workbench_files.py:206-247`, `:731-772`) with PG16 API tests. This satisfies the caller behavior but not the canonical-state requirement: the source of truth is still `supplier_application_attachment`, which is the part revision 4 replaces. The design must not be read as claiming canonical state is implemented.

### 10.9 Scanner worker boundary (honest status)

Current repository fact: there is no runnable scanner worker.

- `storage/scanning.py:31-39` — `UnavailableMalwareScanner` returns `UNAVAILABLE`; this is a fail-closed stub, not a scanner.
- `docker-compose.yml:4-62` — services are `postgres`, `db-roles`, `migrate`, `api`; no worker service.
- `scan_jobs.py` provides queue/claim/lease/retry primitives; an HTTP callback endpoint exists. These are contracts, not execution.

Design requirement before any claim of end-to-end scanning:

1. A worker runs in a named deployment/repository with a service identity (mTLS or HMAC), least-privilege storage read credentials and a scoped callback credential.
2. It atomically claims a job, downloads the exact storage object, verifies `sha256` against the version digest, scans with the configured provider, and submits a signed callback with event id, body hash, job/version/object digest and lease.
3. Timeouts, retries, lease expiry, poison-job termination, secret rotation and audit logging are specified and tested.
4. If the provider or worker is unavailable/unconfigured, versions remain `pending` or `error`/`unavailable`; nothing becomes clean and no reader sees content.
5. E2E acceptance requires a known-clean fixture, a known-infected fixture (e.g., EICAR), a provider verdict, callback verification, state transitions, retry/replay and revocation tests. Passing API/queue tests alone is not E2E.

Until a worker and provider are deployed and this gate passes, the status is **WORKER NOT IMPLEMENTED / SCAN E2E NOT RUN**.

### 10.10 Complete caller matrix

| Caller | Legacy path | Target path | Owner decision | Scan/state source | Compatibility window |
|---|---|---|---|---|---|
| Supplier application attachment upload | `POST /supplier-applications/{id}/attachments` via `supplier_attachments.py:173-193` | same route, creates attachment association + version through shared completion service | application enterprise | canonical version state; attachment projection retained | keep until legacy screens retire |
| Enterprise generic file upload | `POST /workbench/files/upload-intents` (`workbench_files.py:272-288`) | enterprise upload session; `application_id` optional legacy adapter | membership writer + session enterprise; owner persisted at completion | canonical `pending` | old shape accepted only through adapter |
| Product image upload intent | `POST /workbench/products/{id}/images/upload-intents` | session path, product ownership | product enterprise writer | pending | legacy adapter optional |
| Product image bind | `POST /workbench/products/{id}/images` | same route, canonical state | product/asset owner equality | canonical clean/available; no attachment | permanent |
| Product image list/detail/content | `GET .../images`, `GET .../images/{id}/content` | same routes, canonical contract | product enterprise | canonical state + version metadata | permanent |
| File center list | `GET /workbench/files` | same | owner or shared reader | latest/version canonical state | permanent |
| File center detail | `GET /workbench/files/{asset_id}` | same; historical policy | owner vs partner | canonical state; version metadata filtered by caller | permanent |
| File center download | `GET /workbench/files/{asset_id}/content` | same; latest-only for partner | owner or shared reader | canonical clean/available; explicit version policy | permanent |
| File relation create/delete | `POST/DELETE .../relations` | same | owner/writer + target authorization | clean required only when exposing content | permanent |
| File visibility update | `PATCH .../visibility` | same | owner/admin | none | permanent |
| Shared reader | `SHARED_FILE_READER_SQL` (`workbench_files.py:91-122`) | owner from `fa.owner_enterprise_id` + active factory/cooperation | owner enterprise + reader relation | canonical state for content | permanent |
| Platform review attachment read | platform application/review endpoints | same; scan verdict via canonical join | platform review scope | canonical state + legacy projection | keep |
| Scan enqueue | `enqueue_scan_job` | version subject; attachment optional | n/a | version digest | dual-compatible |
| Scan claim/lease | `claim_scan_jobs` | same, version jobs included | n/a | job/lease | dual-compatible |
| Scan callback | `scanner_callbacks.py` | attachment optional; version mandatory | n/a | canonical state + projection | dual-compatible |
| Retry/reconcile | `scan_jobs.py`, maintenance | bounded retry + orphan reconciliation | n/a | canonical state | new |
| Product-image DB validation | `0021` trigger | replacement trigger on canonical state | asset owner equality | canonical clean/available | replace additively |

### 10.11 Migration sequence after `0024` (illustrative numbers; design only)

All migrations are additive and forward-only; no existing migration is rewritten. Final numbering is assigned after schema review.

1. `0025_enterprise_upload_session` — session table with token hash, expiry, revocation, consumed fields, idempotency evidence.
2. `0026_file_asset_version_metadata` — immutable `original_name` / `detected_mime_type`; backfill with conflict precheck.
3. `0027_file_asset_owner_identity` — nullable owner column, deterministic backfill, then CHECK; INSERT/UPDATE owner guards; privilege revokes and SECURITY DEFINER completion function. The revokes ship only after the writer cutover (§11.1); the function and session table land before the API switch.
4. `0028_file_asset_version_scan_state` — table, deterministic backfill per §10.5, conflict precheck, mapping CHECK.
5. `0029_scan_job_version_binding` — version FK, nullable attachment, partial unique index, digest-equality triggers.
6. `0030_file_asset_version_immutability` — immutable-field trigger and delete guard.
7. `0031_file_asset_relation_uniques` — three partial unique indexes after duplicate precheck.
8. `0032_product_image_canonical_access` — replace `nomi_validate_product_image_asset()` with canonical owner/state validation; keep `0021` columns/FKs.
9. `0033_legacy_trigger_role_cleanup` — remove `current_setting('is_superuser')` bypass from `0018`–`0020` triggers; exact `nomi_maintenance` check.
10. `0034_file_asset_access_contract` — read-only view/function used by all readers; no data deletion.

Per-phase gates: precheck counts, fail-closed conflicts, batch/lock strategy, before/after reconciliation counts, rerun idempotency, and a reviewed forward repair for anomalies. No downgrade; no production execution in this design.

Backfill execution rules (design):

- Run prechecks first and attach counts; any conflict blocks the phase.
- Add nullable columns/tables without rewriting rows; backfill in primary-key batches (for example 5,000 rows) with `lock_timeout` and `statement_timeout`; record `before`, `updated`, `remaining`, `conflict` counts per batch.
- Use `CREATE INDEX CONCURRENTLY` for new non-constraint indexes outside a transaction; add constraints with a validated `NOT VALID` step where appropriate, then `VALIDATE CONSTRAINT` after the backfill.
- Every batch is rerunnable and keyed by immutable ids; `INSERT ... ON CONFLICT DO NOTHING` is the default for projection/state rows.
- On failure, stop the phase, leave additive columns in place, and report the failing batch. Recovery is a reviewed forward repair; never delete rows or run a destructive downgrade.
- Before enabling readers, run before/after counts per table and a checksum reconciliation for every product image and legacy attachment.

### 10.12 Closure table for prior findings

| Finding | Status in Revision 3 |
|---|---|
| DB-ARCH-001 — canonical owner | **DESIGN ADDRESSED** (§10.3); implementation not started |
| DB-ARCH-001 — version scan state | **DESIGN ADDRESSED** (§10.5); implementation not started |
| DB-ARCH-001 — job/callback/lease/idempotency | **DESIGN ADDRESSED** (§10.6); reuse existing primitives |
| DB-ARCH-001 — relation uniqueness | **DESIGN ADDRESSED** (§9.4/§10.11); implementation not started |
| DB-ARCH-001 — migration/backfill/rollback | **DESIGN ADDRESSED** (§10.5/§10.11); no execution |
| DB-REVIEW-001 — owner first assignment privilege | **DESIGN ADDRESSED** (§10.3); exact DDL review pending |
| DB-REVIEW-001 — superuser exemption | **DESIGN ADDRESSED** (§10.3); requires forward trigger cleanup `0033` |
| DB-REVIEW-001 — scan-state backfill conflicts | **DESIGN ADDRESSED** (§10.5); fail-closed, no `min()` |
| DB-REVIEW-001 — tenant isolation | **DESIGN ADDRESSED** (§10.7/§10.8); tests NOT RUN |
| INT-1 — session-only product image | **DESIGN ADDRESSED** (§10.7); trigger replacement `0032` not implemented |
| INT-2 — scanner worker absent | **DESIGN ADDRESSED AS BOUNDARY** (§10.9); worker/provider NOT IMPLEMENTED |
| P1 — file center application coupling | **DESIGN ADDRESSED** (§10.2/§10.7); implementation not started |
| Addendum-01 — shared historical versions | **DESIGN ADDRESSED** (§10.8); implementation not started |
| Legacy supplier attachment compatibility | **DESIGN ADDRESSED** (§10.10); implementation not started |

### 10.13 PostgreSQL 16 design test matrix (all NOT RUN)

This task is design-only. Every row below is a planned test, not an executed result.

| Area | Planned test | Expected |
|---|---|---|
| Owner | runtime INSERT into `file_asset`/`file_asset_version` | permission denied |
| Owner | runtime UPDATE owner non-null or NULL→enterprise | trigger exception |
| Owner | runtime attempts `SET ROLE nomi_maintenance` / sets `is_superuser` | fails or cannot satisfy exact-role trigger |
| Owner | SECURITY DEFINER completion with missing/expired/foreign token | rejected |
| Owner | legacy row with zero/multiple candidate owners | migration fail closed, row list |
| Scan state | same version with conflicting attachment statuses (direct SQL) | migration fail closed; no clean chosen |
| Scan state | mapping table pairs, unknown pair, NULL sha256 | deterministic mapping; never clean |
| Scan state | rerun backfill | idempotent; counts stable |
| Scan job | session-only job with NULL attachment | accepted |
| Scan job | duplicate `(version, attempt)` session job | unique violation |
| Scan job | two workers claim concurrently | one claim |
| Scan job | expired lease reclaim; retry limit | reclaim then `error` |
| Callback | duplicate exact event | idempotent |
| Callback | same event id changed body/digest | 409 |
| Callback | stale lease | rejected |
| Callback | `job=attachment` digest but differs from version | rejected |
| Callback | callback digest differs from version | rejected |
| Content | UPDATE immutable version columns / DELETE version | rejected (except maintenance) |
| Product image | session-only clean version binds/lists/downloads | succeeds |
| Product image | pending/infected/error session version | rejected |
| Product image | asset/version/enterprise/storage_key mismatch | rejected |
| Historical | partner v1/v2 with v2 latest | sees/downloads v2 only; v1 → 404 |
| Historical | partner when latest is pending/infected | no download; no fallback to old clean |
| Historical | owner historical clean version | download succeeds |
| Historical | revoke shared relation/cooperation/visibility | next request denied |
| TOCTOU | new version appended during download resolution | resolved version stable for that request |
| Tenant | cross-enterprise asset id / relation id / version id | 404/403; no existence leak |
| Legacy | supplier attachment upload/list/detail/download | still works through canonical state |
| Migration | empty DB `alembic upgrade head` | single head |
| Migration | current head with legacy rows + conflicts | prechecks fail closed |
| CI | backend/frontend/schema workflows | to be defined at implementation |

### 10.14 Remaining risks and decisions

- Scanner worker/provider identity, deployment repository, secrets and E2E fixtures remain external and unimplemented.
- Session table/columns and token format are now specified in revision 4 but remain subject to schema review.
- Phase 1 supports exactly one scan policy (`default_v1`); a second policy requires a forward key migration (§11.5).
- In-flight download versus immediate revocation: this design guarantees next-request revocation, not mid-stream interruption; a pre-stream recheck can tighten it.
- Retention/orphan-object reconciliation remains a separate, conservative design; no eager deletion is introduced.
- All DDL in the companion draft is illustrative and **NOT EXECUTED**; final DDL requires schema review and a forward-only migration plan.
- The `0018`–`0020` superuser branch cleanup and the legacy `supplier_attachment_scan_job` table name remain tracked implementation items (§11.1, §11.10).

**Status:** Revision 3 is ready for independent design review. Implementation status remains **BLOCKED**: no owner/scan-state migration, no product-image trigger replacement, no scanner worker/provider, and no PG16/HTTP/E2E test has been executed for this design. Design completion is not implementation or acceptance.

## 11. Revision 4 — closing the Revision 3 review blockers (2026-12-11, DESIGN ONLY)

This section responds to `CHATGPT-PR8-REV3-REVIEW-001` (P1-A…P1-D, P2-E/F) and `DB-REVIEW-002` (B2-1, M1-1, M2-1, M3-1, M4-1, N1, N3, P2-E/F). It supersedes §9.8, §10.5, §10.6 and §10.14 wherever they conflict. The companion DDL draft was rewritten from scratch as one ordered, self-consistent document (revision 4); the old §0–§11 draft is gone, so there is exactly one definition of each object.

Design evidence only: no application code, DDL, migration or database was created, executed or connected; no tests were run; no merge or deployment.

### 11.1 P1-A — owner privilege is now an executable closure

**Role topology (DDL PART A).** The bootstrap script creates `nomi_migration` (LOGIN), `nomi_runtime` (LOGIN) and `nomi_maintenance` (NOLOGIN), and never grants maintenance to runtime. Revision 4 keeps a fail-closed assertion block that aborts if a role is missing, if runtime is a member of maintenance, if maintenance can log in, or if runtime is superuser. **P1-2 repair:** the previous `REVOKE nomi_maintenance FROM nomi_runtime` could not run as `nomi_migration` (NOCREATEROLE, no ADMIN OPTION; Workbuddy measured `permission denied to revoke role` with and without the membership), so it would abort before any DDL. The statement is removed. Role membership is configured by an authorized bootstrap/admin role before the migration; the migration only asserts and never grants/revokes membership. The executable bootstrap SQL, privilege matrix and deployment order are in §11.12 and §11.13. The design treats the deployed migration role name as a template constant: trigger and `OWNER TO` statements use the configured `NOMI_MIGRATION_USER` (compose default `nomi_migration`).

**Two-sided owner guard (DDL E.1).**

- `BEFORE INSERT`: an `enterprise_owned` row must carry `owner_enterprise_id`; and `current_user` must be the migration or maintenance role. A runtime session — and any superuser session — cannot insert through the table even if a future grant accidentally restores `INSERT`. Only the SECURITY DEFINER completion function (owned by the migration role, therefore `current_user = nomi_migration` inside it) and an audited migration can insert.
- `BEFORE UPDATE`: owner changes are rejected outside `nomi_maintenance`, and an `enterprise_owned` asset cannot lose its owner.

**Completion function (DDL E.4).** `nomi_complete_upload_session(...)` now has a real body, not comments:

1. `SELECT ... FROM enterprise_upload_session WHERE token_hash = ... FOR UPDATE` — one session, one consumption.
2. Reject missing, consumed, revoked and expired sessions.
3. Compare the caller's `object_sha256`, `storage_key`, `byte_size`, `detected_mime_type` and `original_name` against the session intent; a mismatch aborts.
4. Require an active `owner`/`admin`/`editor` membership for the session enterprise.
5. Re-validate the immutable target at consumption: purpose `product_image`, image MIME, product belongs to the session enterprise, model belongs to the product, variant belongs to the model (the session FKs already prove this at insertion; the re-read gives a stable error if a target changed).
6. Lock an existing asset (`FOR UPDATE`) when appending a version, or insert `file_asset` with the session enterprise as canonical owner.
7. Insert the immutable `file_asset_version` with the version sequence, `pending/unavailable` canonical state, and one queued job whose idempotency key is version-based.
8. Mark the session consumed with the produced asset/version ids and return asset, version, job, purpose, `product_id`, `model_id`, `variant_id`, so the caller binds the exact target that was validated.

The function runs in the caller's transaction, so a failure rolls back every insert and the session consumption. It is `SECURITY DEFINER`, `SET search_path = pg_catalog, public`, `OWNER TO` the migration role, `REVOKE ALL ... FROM PUBLIC`, `GRANT EXECUTE ... TO nomi_runtime`. Runtime receives no direct `INSERT` on `file_asset`/`file_asset_version`; its `file_asset` update grant is narrowed to `visibility` only (DDL PART F).

**Why this closes the "revoked but cannot write" gap.** The revoke and the writer cutover remain ordered (DDL PART F): functions and session table first, API cutover second, revokes last, same release or dual-compatible window. After the revoke, the function is the only insert path and it is complete.

**Residual, explicitly out of scope:** the existing `0018`–`0020` triggers still contain a `current_setting('is_superuser')` branch. A later forward migration replaces that branch with the exact maintenance role; it is tracked, not implemented here.

### 11.2 P1-B — scan-state precheck and backfill are executable, not prose

PART B contains runnable `DO` blocks that raise with counts and samples and abort the migration:

- B.1 owner candidates must be exactly one per `enterprise_owned` asset;
- B.2 at most one distinct `(file_name, detected_mime_type)` per version;
- B.3 at most one distinct `(scan_status, attachment_status)` pair per version;
- B.4 digest policy: any version referenced by a scan job, or by an attachment whose `scan_status` is not `not_scanned`, needs a non-NULL digest equal to every reference; a `not_scanned`/`legacy_unverified` attachment may start with a NULL version digest (§9.6), but a non-NULL digest must still agree everywhere;
- B.5/B.6 relation duplicates and invalid targets;
- B.7 duplicate `(file_asset_id, version_no)` (the bootstrap schema already has the unique constraint; B.7 is defensive);
- B.8 more than one active job per `(version, provider)`;
- B.9 the actual `CHECK` value domains must equal the domains the backfill assumes, compared as exact sorted sets parsed from `pg_get_constraintdef`;
- B.10 no projected attachment may carry a NULL status;
- B.11 `attachment_status = 'deleted'` with `deleted_at IS NULL` is an inconsistent projection and aborts.

The backfills in PART D are real `INSERT`/`UPDATE` statements, executed only after the prechecks in the same migration:

- D.1 owner backfill uses a window count over distinct candidates and writes only when exactly one exists; then `CHECK` is added `NOT VALID` and `VALIDATE` fails the migration if any row was missed.
- D.2 metadata backfill writes only the single distinct pair.
- D.3 scan-state backfill maps only the recognized pairs (see §11.2.1); unknown pairs become `unknown/unavailable`; no attachment and no live job becomes `not_scanned/unavailable`; a live queued/submitted job becomes `pending/unavailable`; `sha256 IS NULL` can never become clean; `ON CONFLICT DO NOTHING` makes reruns idempotent with stable counts.

No `min()`, `max()`, `DISTINCT ON` or arbitrary `LIMIT 1` chooses a status. Version rows with conflicting pairs cannot reach the mapping because B.3 aborts first; the `pair_count = 1` join in D.3 additionally prevents duplicate writes and forces any conflicted version to `unknown`/`unavailable` if the gate were ever bypassed.

#### 11.2.1 P1-B repair — real 0003 value domains (CLAUDE-PR8-REV4-BACKFILL-REPAIR-001)

Evidence (PR #6 `569ea27`, `backend/alembic/versions/0003_attachment_metadata.py:119-131`):

- `ck_supplier_attachment_status`: `pending_validation`, `available`, `quarantined`, `rejected`, `deleted`, `legacy_unverified`;
- `ck_supplier_attachment_scan_status`: `not_scanned`, `pending`, `clean`, `infected`, `error`, `unknown`.

There is **no** `attachment_status = 'unavailable'`. Revision 3/4 incorrectly used it as the input for `pending`, `error` and `not_scanned`; those branches could never match real rows, so the affected versions would have fallen through to `unknown`. Revision 4 as repaired maps the real pairs explicitly:

| `scan_status` | `attachment_status` | canonical scan | canonical availability |
|---|---|---|---|
| `clean` | `available` | `clean` | `available` |
| `infected` | `quarantined` | `infected` | `quarantined` |
| `infected` | `pending_validation` / `available` / `rejected` / `legacy_unverified` / `deleted` | `infected` | `quarantined` |
| `pending` | `pending_validation` | `pending` | `unavailable` |
| `error` | `pending_validation` | `error` | `unavailable` |
| `not_scanned` | `pending_validation` | `not_scanned` | `unavailable` |
| `unknown` | `pending_validation` | `unknown` | `unavailable` |
| `not_scanned` | `legacy_unverified` | `not_scanned` | `unavailable` |
| `unknown` | `legacy_unverified` | `unknown` | `unavailable` |
| `not_scanned` / `error` / `unknown` | `rejected` | `unknown` | `unavailable` |
| `not_scanned` / `error` / `unknown` | `deleted` | `unknown` | `unavailable` |
| anything else | anything else | `unknown` | `unavailable` |

Rules that keep the repair fail-closed:

1. `available` is written only when `sha256 IS NOT NULL` **and** the pair is exactly `(clean, available)`. `infected` is always `quarantined`, even when the attachment projection says `available` or another non-quarantined status. Every other combination is `unavailable`, including `rejected` and `legacy_unverified` carrying `clean`.
2. A version with more than one distinct pair maps to `unknown`/`unavailable`; B.3 already aborts the migration on such rows.
3. `scan_status` NULL is rejected by B.10 rather than mapped. A version with no attachment is `not_scanned` (or `pending` when a queued/submitted job exists), never `clean`.
4. The mapping table is literal SQL. Adding a status value without extending it and B.9 fails closed instead of silently degrading.
5. Unrecognized pairs and conflicts are visible to PART G.1 reconciliation (canonical state vs attachment projection); they are not repaired automatically.

PG16 acceptance design for this repair (all **NOT RUN**; see §11.10 rows "Backfill repair"):

| Fixture | Expected |
|---|---|
| `(clean, available)` + digest | `clean`/`available` |
| `(infected, quarantined)` | `infected`/`quarantined` |
| `(infected, pending_validation)` / `(infected, available)` / `(infected, rejected)` / `(infected, legacy_unverified)` | `infected`/`quarantined` (never `available`) |
| `(pending, pending_validation)`, `(error, pending_validation)`, `(not_scanned, pending_validation)`, `(unknown, pending_validation)` | matching scan, `unavailable` |
| `(not_scanned, legacy_unverified)`, `(unknown, legacy_unverified)` | matching scan, `unavailable` |
| `(clean, rejected)`, `(clean, legacy_unverified)` | `unknown`/`unavailable` (never `available`) |
| `(clean, available)` with `sha256 IS NULL` | `not_scanned`/`unavailable` |
| no attachment, no live job | `not_scanned`/`unavailable` |
| no attachment, `queued`/`submitted` job | `pending`/`unavailable` |
| more than one distinct pair | B.3 raises; migration aborts |
| B.9 against a domain with `unavailable` added or a value removed | B.9 raises with the actual value array |
| rerun D.3 twice | no new rows; counts stable |

### 11.3 P1-C — one active job per version, version-based idempotency, single callback writer

**Active-job uniqueness.** The revision-3 `(version, attempt) WHERE attachment_id IS NULL` index only prevented the same attempt twice. Revision 4 adds:

```sql
CREATE UNIQUE INDEX uq_supplier_scan_job_active_version_provider
    ON supplier_attachment_scan_job (file_asset_version_id, provider_id)
    WHERE status IN ('queued', 'submitted');
```

`queued` and `submitted` are the only non-terminal statuses in `0006`; `clean`/`infected`/`error`/`cancelled` are terminal. A retry creates a new attempt only after the previous attempt became terminal, so the invariant is "at most one live delivery per version and provider" rather than "one row per attempt". Precheck B.8 aborts the migration if existing data violates it.

**Idempotency key.** New jobs use `sha256(provider:version:default_v1:attempt)`; `attachment_id` is no longer part of the key. Legacy rows keep their historical keys (the `uq_supplier_scan_job_idempotency` constraint is unchanged), and new enqueues from both the session path and the legacy attachment adapter converge on the version-based key. The legacy attachment id remains recorded on the job for business traceability but not for identity.

**Two job types.** Session-only jobs have `attachment_id IS NULL`; legacy jobs still carry the attachment and the composite FK. Both share the same version FK, digest-equality trigger and active-job index. The design does not add a second queue or a parallel worker. **Callback contract:** `ScannerCallback.attachment_id` is optional — NULL for a session-only job, and equal to the job value when present; it is not part of job identity or the idempotency key. The legacy handler must stop requiring it. The projection is derived from `file_asset_version_id`, not from the callback attachment.

**Claim/lease.** Existing `FOR UPDATE SKIP LOCKED` claim, 15–900 s lease, bounded dispatch attempts and expired-lease reclaim are reused unchanged; the active-job index guarantees two workers cannot create two live jobs for one version.

**Single canonical writer (closes M2-1 and Doubao R2).** `nomi_apply_scan_verdict(...)` is the only writer of `file_asset_version_scan_state` and of the legacy attachment projection. It is `SECURITY DEFINER`, owned by the migration role, `PUBLIC` revoked, `EXECUTE` granted to runtime. It:

1. locks the job and validates provider, `submitted` status and a live lease;
2. treats an exact `(event_id, body_sha256)` replay as idempotent and raises on the same event with different evidence or on a second terminal event; an event id already used by another job raises SQLSTATE `23505`, which the API maps to `409` (the unique constraint is the concurrency arbiter), never an unhandled 500;
3. requires `job.object_sha256 = version.sha256 = callback.object_sha256`;
4. makes `infected` terminal for the automated lifecycle (a later non-malicious verdict raises unless maintenance repairs it);
5. updates the job, the canonical state and the legacy projection in one transaction. Projection rules: `malicious` quarantines every non-deleted attachment of the version; `clean`/`error` updates only `pending_validation` and `legacy_unverified` rows; `available`/`rejected`/`deleted` history is not rewritten by the function and needs a reviewed repair.

The scanner service is external and holds no database write role; it only submits signed verdicts. Because the callback transaction is the durable write, no outbox is required for the canonical row; a failed callback is retried with the same event id and is rejected as a conflicting replay only if its evidence changed. Runtime loses direct `UPDATE` on `file_asset_version_scan_state`. Its job-table column grant remains for claim/lease/dispatch, but E.5a (`trg_guard_scan_job_terminal_state`) rejects any runtime write of `clean`/`infected` status, `clean`/`malicious` verdict, or callback evidence, and rejects any update to a job whose OLD row is already terminal clean/infected (no downgrade to error/queued/submitted). Only the SECURITY DEFINER function (current_user = migration role) may write those. Dispatch recovery may still set `queued`/`submitted`/`error` without a verdict. **Residual:** a compromised runtime can still mark a live job `error` (delivery DoS) but cannot approve or downgrade content; moving claim/lease into a separate worker role or controlled function is a future hardening step.

### 11.4 P1-D — the DDL is a single ordered document

The DDL draft was rewritten end-to-end. It has one header, ten parts (A–H plus prechecks/backfills), and exactly one definition of: `enterprise_upload_session`, `owner_enterprise_id`, `ck_file_asset_owner_required`, `file_asset_version_scan_state`, the job alterations and indexes, the relation indexes, each trigger function and each trigger. The old §0–§4 sketches, the duplicate `ADD COLUMN`, the duplicate `CREATE TABLE`, the old `min()` backfill and the old job index are deleted rather than annotated. Copying any fragment cannot hit a duplicate-object error from this file.

### 11.5 P2-E — one scan policy in phase 1

`file_asset_version_scan_state` keeps `PRIMARY KEY (file_asset_version_id)` and adds `CHECK (policy_code = 'default_v1')`. Phase 1 supports exactly one policy per version; the column is not a promise of multi-policy support. Enabling a second policy requires a forward migration that first changes the key to `(file_asset_version_id, policy_code)` and rewrites every reader; that work is explicitly out of scope for this design.

### 11.6 P2-F — relation identity and target rules

- `CHECK ck_file_asset_relation_exactly_one_target` encodes the business rule per relation type: `enterprise_document` sets only `enterprise_id`; `factory_document` sets only `factory_profile_id`; `product_document` sets only `product_id`. Any other combination — including two targets or a target that does not match the type — is rejected by the database, not only by the API validator.
- Unique business key: one row per `(file_asset_id, relation_type, target)`, enforced by three partial unique indexes. The same asset may link to multiple factories or multiple products, and may carry one relation per type per target; duplicates are rejected.
- Precheck B.5/B.6 lists existing duplicates and invalid targets before the constraints are added; the migration aborts instead of deleting rows.
- API behavior for a duplicate create remains a separate decision (§9.8): `409` is the default; an idempotent `200` requires an explicit idempotency contract.

### 11.7 M4-1 — reconciliation SQL

PART G contains read-only queries for: canonical state versus attachment projection, product images whose canonical binding no longer validates, and terminal jobs whose verdict disagrees with the canonical row. G.1 lists every version with attachments but an `unknown` canonical scan state, more than one distinct projection pair, a NULL attachment status, or an `unknown`/conflicting pair; it also flags a version with no attachment that does not match its live-job (`pending`) or no-job (`not_scanned`) expectation. They return row ids (no automatic repair); the migration/operations runbook must attach their output before enabling readers.

### 11.8 N3 — version sequence uniqueness

The bootstrap schema already has `UNIQUE (file_asset_id, version_no)` on `file_asset_version` (`sql/0003_003_supplier_enrollment_capability_extension.sql:135`). Revision 4 does **not** create a duplicate unique index; B.7 remains as a defensive precheck. The completion function computes the next sequence while holding the asset row lock, so two concurrent appends cannot produce the same `version_no`; the existing unique constraint is the database backstop.

### 11.9 Mapping of review findings to revision 4

| Finding | Revision 4 evidence | Status |
|---|---|---|
| P1-A owner privilege / role topology / function body | DDL A, E.1, E.4, F; §11.1 | **DESIGN CLOSED**; NOT RUN |
| P1-B executable scan-state gate/backfill | DDL B.1–B.4, D.1–D.3; §11.2 | **DESIGN CLOSED**; NOT RUN |
| P1-B repair: D.3 mapped a non-existent `attachment_status='unavailable'` | DDL B.9–B.11, D.3 mapping table; §11.2.1 | **DESIGN CLOSED** (static + evidence); NOT RUN |
| P1-2 migration role cannot REVOKE role membership | DDL PART A A.2; §11.12–11.13 | **DESIGN CLOSED**; NOT RUN |
| P1-3 session lacks purpose/target binding | DDL C.1, E.3a, E.4, E.6; §11.14 | **DESIGN CLOSED**; NOT RUN |
| P2 compatibility batch (trigger order, enqueue/callback contract, legacy projection, B.4 NULL, E.6 nullable MIME, duplicate index, G.1 coverage, event replay) | DDL E.1/E.3a/E.4/E.5/E.5a/E.6/C.3/B.4/G.1; §11.3, §11.7, §11.13 | **DESIGN CLOSED**; NOT RUN |
| Doubao R2: runtime can write terminal job verdict | DDL E.5a, PART F; §11.3 | **DESIGN CLOSED**; NOT RUN |
| ChatGPT REV5 P2: maintenance authorization path undefined | DDL PART A A.2, PART F; §11.16 | **DESIGN CLOSED**; NOT RUN |
| ChatGPT REV5-002 P1: maintenance membership without object/audit privileges | DDL F.2, E.8; §11.16 | **DESIGN CLOSED**; NOT RUN |
| ChatGPT REV5-002 P2: terminal downgrade / `revoked_at` reversibility | DDL E.5a, E.3a; §11.15 | **DESIGN CLOSED**; NOT RUN |
| P1-C active job uniqueness / idempotency / callback | DDL C.5, E.5; §11.3 | **DESIGN CLOSED**; NOT RUN |
| P1-D duplicate/deprecated DDL | DDL rewrite; §11.4 | **CLOSED** (static) |
| P2-E policy key | DDL C.4; §11.5 | **DESIGN CLOSED**; NOT RUN |
| P2-F relation target/uniques | DDL B.5–B.6, C.6; §11.6 | **DESIGN CLOSED**; NOT RUN |
| M2-1 single canonical writer | DDL E.5; §11.3 | **DESIGN CLOSED**; NOT RUN |
| M4-1 reconciliation SQL | DDL PART G; §11.7 | **CLOSED** (query draft) |
| N3 version sequence unique | existing bootstrap constraint `UNIQUE (file_asset_id, version_no)`, B.7; §11.8 | **CLOSED** (no duplicate index); NOT RUN |
| L1/L2/L3 legacy naming/trigger cleanup | Tracked in §11.1 residual and §11.10; not renamed here | **OPEN (tracked)** |

### 11.10 Additional PostgreSQL 16 tests (all NOT RUN)

These rows extend §10.13; none has been executed.

| Area | Planned test | Expected |
|---|---|---|
| Owner | runtime direct INSERT, then a re-granted INSERT | trigger rejects (`current_user` is not migration/maintenance) |
| Owner | completion function with missing/expired/revoked/consumed token | exception; no rows inserted |
| Owner | completion function with a foreign membership / intent mismatch | exception; session not consumed |
| Owner | function `OWNER TO`, `search_path`, `PUBLIC` revoke, runtime `SET ROLE nomi_maintenance` | owner is migration role; SET ROLE fails |
| Precheck | B.1–B.8 each with one violating fixture | migration raises with count/sample and aborts |
| Precheck | B.9 with the real 0003 domains / with `unavailable` added / with a value removed | passes / raises / raises, message shows actual array |
| Precheck | B.10 NULL `scan_status` or `attachment_status` fixture | raises |
| Precheck | B.11 `deleted` without `deleted_at` fixture | raises |
| Backfill | rerun D.1–D.3 twice | second run inserts/updates nothing; counts stable |
| Backfill | version with NULL sha256, unknown pair, live job | not_scanned / unknown / pending; never clean |
| Backfill repair | each real pair in §11.2.1 (`clean/available`, `infected/quarantined`, `pending`/`error`/`not_scanned`/`unknown` + `pending_validation`, `not_scanned`/`unknown` + `legacy_unverified`) | canonical scan matches table; only `clean/available` yields `available` |
| Backfill repair | `clean` + `rejected` / `clean` + `legacy_unverified` / unrecognized pair | `unknown`/`unavailable` |
| Backfill repair | no attachment, no job / no attachment with live job | `not_scanned`/`unavailable` / `pending`/`unavailable` |
| Job | two `queued` jobs for one (version, provider) | unique violation |
| Job | retry after terminal state | new attempt accepted |
| Job | session job and legacy attachment job for the same version/provider | only one active job |
| Role | PART A run as `nomi_migration` (NOCREATEROLE, no ADMIN OPTION) with correct/incorrect topology | correct: assertions pass, no REVOKE attempted; incorrect: raises |
| Role | runtime member of maintenance / maintenance LOGIN / runtime superuser | PART A raises before DDL |
| Role | operator without membership / with time-bound grant / after revoke | direct access denied / `SET ROLE` works and audit row written / denied again |
| Role | runtime executes `SET ROLE nomi_maintenance` | denied |
| Role | maintenance owner update, version delete, scan-state repair | allowed only on granted tables/columns; other DML denied |
| Role | maintenance audit via E.8 / direct INSERT / UPDATE / DELETE on `platform_audit_event` | function succeeds / denied / denied / denied |
| Session | runtime sets `revoked_at` NULL→timestamp / timestamp→NULL / timestamp→different timestamp | first succeeds; last two raise |
| Session | create with foreign membership, foreign product, model of another product, variant of another model | trigger / composite FK rejects |
| Session | update purpose/product/model/variant/token/intent after insert | trigger rejects; only revoked_at/consumed fields move |
| Session | complete after the product/model/variant no longer matches the session | function raises; session not consumed |
| Callback | event id already used by another job, visible and concurrent | 409 / SQLSTATE 23505; no state change, no 500 |
| Callback | exact replay (same event id and body) | idempotent, state unchanged |
| Callback | same event id, different body | exception / 409 |
| Callback | second terminal event for a finished job | exception |
| Callback | infected state then clean verdict from another attempt | exception unless maintenance |
| Callback | stale lease, provider mismatch, digest mismatch | rejected |
| Callback | runtime downgrades an existing clean/infected job to error/queued/submitted | E.5a raises; job unchanged |
| Projection | malicious verdict on `available`/`rejected` attachment | quarantined |
| Projection | clean/error on `legacy_unverified`; `rejected` untouched | follows verdict / unchanged |
| Legacy | `not_scanned` + NULL digest + no job / with a job | B.4 passes / B.4 raises |
| Product image | legacy version with NULL `detected_mime_type`, image snapshot / non-image snapshot | re-bind succeeds / trigger raises |
| Reconciliation | G.1 conflicting pair, NULL status, no attachment with/without live job | rows returned; no automatic repair |
| Relation | two targets, wrong target for type, duplicate (asset, type, target) | CHECK / unique violation |
| Version | two appends with the same version_no | unique violation (existing bootstrap constraint; no duplicate index created) |
| Reconciliation | G.1–G.3 against seeded drift | rows returned; no automatic repair |

### 11.11 Revision 4 status

Revision 4 closes the listed blockers at the design and DDL level only. `CLAUDE-PR8-REV4-BACKFILL-REPAIR-001` replaced the invalid `unavailable` mapping in D.3 and added B.9–B.11. `CLAUDE-PR8-REV4-P1-REPAIR-002` removed the migration role's unexecutable REVOKE, added the session purpose/target binding with three validation points, closed the P2 compatibility set, and defined the maintenance operator authorization path. The REV5-002 follow-up adds the maintenance object privileges and audit writer (F.2/E.8) and blocks terminal-job downgrade and reversible session revocation. Both changed design documents only. Implementation remains **BLOCKED**: no DDL or migration has been executed, no scanner worker/provider exists, and every test in §10.13 and §11.10 — including the repair rows — is **NOT RUN**. Passing static review is not implementation or acceptance.

**Status:** DESIGN REVIEW READY — implementation BLOCKED; all tests NOT RUN.

### 11.12 P1-2 repair — role topology, bootstrap and privilege matrix

**Finding (Workbuddy P1-2).** The previous PART A ended with `REVOKE nomi_maintenance FROM nomi_runtime`. Workbuddy executed it as `nomi_migration` (NOCREATEROLE, no ADMIN OPTION) with the membership both present and absent; both returned `permission denied to revoke role`. The migration would abort at its first statement.

**Repair.** The role mutation is deleted from the migration. PART A now only asserts the topology and aborts if it is wrong. Role creation and membership belong to the bootstrap/role-administrator, which runs before Alembic. The migration never grants or revokes a role, so the migration role does not need CREATEROLE or ADMIN OPTION.

Required bootstrap effect (run once by a superuser or authorized role administrator; `CREATE ROLE` is not idempotent, so use the existing `backend/scripts/postgres-init-roles.sh` or guard each statement in the deployment runbook):

```sql
CREATE ROLE nomi_migration   LOGIN NOCREATEROLE;
CREATE ROLE nomi_runtime     LOGIN NOCREATEROLE;
CREATE ROLE nomi_maintenance NOLOGIN;
CREATE ROLE nomi_operator    LOGIN NOCREATEROLE NOSUPERUSER;
-- Only when a prior grant exists; an administrator, never the migration:
REVOKE nomi_maintenance FROM nomi_runtime;
-- Time-bound, administrator-issued break-glass grant (never by the migration):
-- GRANT nomi_maintenance TO nomi_operator;
```

Privilege matrix:

| Role | LOGIN | CREATEROLE | Member of maintenance | Owns | Used by |
|---|---|---|---|---|---|
| `nomi_migration` | yes | no | no | schema objects, SECURITY DEFINER functions | Alembic / DDL |
| `nomi_runtime` | yes | no | no | nothing | FastAPI |
| `nomi_maintenance` | no | no | n/a | nothing | audited `SET ROLE` only |
| `nomi_operator` | yes | no | time-bound, admin-granted | nothing | human break-glass |

PART A assertions (all fail-closed, before any DDL): all three roles exist; runtime is not a member of maintenance; maintenance is NOLOGIN; runtime is not superuser. If a role is missing or the membership is wrong, the migration stops and the runbook directs the administrator to fix the bootstrap; it does not self-repair.

**Residual:** role bootstrap is an external prerequisite; this design provides the required effect and assertion, not a production credential process. The migration role name remains a template constant (`NOMI_MIGRATION_USER`).

### 11.13 P2-1 repair — deployment order and legacy compatibility

A single migration cannot both install the guards/revokes and keep the legacy runtime path alive. Three ordered stages are mandatory:

| Stage | Objects enabled | Code state | Failure if applied early |
|---|---|---|---|
| 1 | session table, canonical state, completion/verdict functions, additive columns, PART F grants for new objects | legacy upload and callback still run as `nomi_runtime` | none |
| 2 | API creates sessions, calls `nomi_complete_upload_session`; product image binds the returned target; callback handler calls `nomi_apply_scan_verdict` | new writers live; legacy rows still readable | session path unused |
| 3 | `trg_guard_file_asset_owner`, `trg_guard_scan_job_terminal_state`, PART F revokes | legacy inserts/callback no longer used | E.1/E.5a make legacy path 500; revokes make it 42501 |

Legacy compatibility rules (caller-by-caller matrix: §9.5):

- Stage 1 and 2 keep `nomi_runtime` INSERT on `file_asset`/`file_asset_version` and the legacy callback writes. The E.1 trigger and E.5a trigger are created only in stage 3.
- The legacy attachment adapter continues to create attachment rows and jobs; its job key remains the historical attachment-based key for existing rows. New session jobs use the version-based key. Both share `file_asset_version_id` and the active-job index.
- The callback handler must be deployed to call `nomi_apply_scan_verdict` before stage 3; otherwise the terminal guard rejects the legacy direct write.
- Emergency handling after stage 3 is forward-only: a reviewed maintenance operation may disable a trigger for a bounded window, but it must be audited and followed by a forward repair; this design does not add a downgrade.

### 11.14 P1-3 repair — upload-session purpose and target binding

**Finding (Workbuddy P1-3).** C.1 had no `purpose`/`product_id`/`model_id`/`variant_id`, and `nomi_complete_upload_session` had no target parameter or check. The design prose promised target ownership validation, but the schema could not bind or enforce it; checking only at E.6 binding is too late because the object is already stored and scanned.

**Repair.** The session row is the authoritative intent:

| Column | Rule |
|---|---|
| `purpose` | NOT NULL; phase 1 CHECK `purpose = 'product_image'` |
| `product_id` | NOT NULL; composite FK `(product_id, enterprise_id) → product(id, enterprise_id)` proves enterprise ownership |
| `model_id` | optional; composite FK `(model_id, product_id) → product_model(id, product_id)` |
| `variant_id` | optional; `variant_id` requires `model_id`; composite FK `(variant_id, model_id) → product_variant(id, model_id)` |

Validation points:

1. **Creation (E.3a):** `nomi_guard_upload_session` requires an active enterprise and an active `owner`/`admin`/`editor` membership for the creator and session enterprise; rejects a product that does not belong to that enterprise; the composite FKs reject a foreign model/variant and a broken hierarchy. The trigger also makes purpose/target/token/intent columns immutable after insert, so a session cannot be retargeted between validation and consumption.
2. **Completion (E.4):** re-reads the enterprise, product, model and variant, re-checks active status, enterprise ownership and hierarchy, requires purpose `product_image` and image MIME, and returns `purpose`, `product_id`, `model_id`, `variant_id` to the caller so the bind uses exactly the validated target.
3. **Binding (E.6):** re-checks that the product belongs to the image enterprise, the model belongs to the product, the variant belongs to the model, the asset/version identity and storage key match, and the canonical version is clean/available. It is therefore a third check, not the first.

Target ownership matrix:

| Purpose | product_id | model_id | variant_id | Allowed |
|---|---|---|---|---|
| `product_image` | required | optional | requires model_id | yes |
| any other purpose | — | — | — | rejected by CHECK until a forward migration adds its rules |

**Residual:** the session table stores `asset_id` for version replacement; a replacement session keeps the same product/model/variant target and appends a new version to the owned asset. The independent file-center session (non-product purpose) is not part of phase 1 and remains on the legacy application adapter until a later product decision.

### 11.15 P2 item-by-item mapping

| P2 item | Old problem | Fix (DDL) | PR #6 evidence |
|---|---|---|---|
| 1. Trigger/revoke deployment order | E.1 INSERT guard and F revokes would break the live legacy upload path | E.1 and F staged rollout; E.1 trigger created only in stage 3 (§11.13) | `workbench_files.py:319-337` (runtime legacy insert path); `scanner_callbacks.py:21-199` |
| 2. Enqueue key / callback attachment | `enqueue_scan_job` key still contained `attachment_id`; callback required it | E.4 version-scoped key with `attachment_id = NULL`; E.5 callback contract (optional, must match when present) | `storage/scan_jobs.py:23-51`; `scanner_callbacks.py:21-27` |
| 3. Legacy projection | Only `pending_validation` rows were updated; `legacy_unverified` drifted | E.5 projection: malicious quarantines all non-deleted; clean/error updates `pending_validation` + `legacy_unverified` | `0003_attachment_metadata.py:119-131` (real statuses) |
| 4. B.4 NULL digest | B.4 aborted every `not_scanned` legacy row with NULL digest | B.4 digest policy split by job/non-`not_scanned`; §9.6 unified | `0003` legacy rows; `0006` job digest |
| 5. E.6 nullable MIME | Historical `product_image` rows with NULL version MIME could not re-bind | E.6 `COALESCE(version.detected_mime_type, NEW.mime_type)` legacy fallback | `0021_product_image_asset.py:45-140` (backfill; column nullable) |
| 6. Duplicate version index | C.3 created a second unique index | C.3 reuses the bootstrap `UNIQUE (file_asset_id, version_no)` | `sql/0003_003_...sql:135` |
| 7. G.1 coverage | Unknown/conflicting/NULL/no-attachment cases were not all listed | G.1 adds conflicting-pair, NULL-status, live-job/no-job expectation branches | `0013`/`0003` status domains; D.3 mapping |
| 8. Cross-job event replay | Unique event id could surface as an unhandled 500 | E.5 raises SQLSTATE `23505` for a visible cross-job event; the unique constraint arbitrates concurrency; API maps to 409 | `0006_attachment_scan_jobs.py:101`; `scanner_callbacks.py:74-90,199-202` |
| R2. Terminal verdict bypass | Runtime column grant could write clean/infected and callback evidence | E.5a guard; runtime may only write dispatch state | `scan_jobs.py:claim/release`; `platform_supplier_applications` not involved |
| 9. Terminal downgrade | E.5a checked only NEW; runtime could downgrade an existing clean/infected job to error/queued/submitted | E.5a also rejects any runtime update when OLD is terminal clean/infected | `0006` status domain; `0007` allows `error` + `error`/NULL |
| 10. Session revocation reversibility | Runtime `UPDATE(revoked_at)` could clear or rewrite an existing revocation | E.3a allows only NULL → timestamp once; rejects NULL-ward or rewritten timestamps | new session table; PART F grant |

### 11.16 Maintenance role authorization path

**Finding (ChatGPT REV5 spot-check P2).** The design lets E.1/E.2 use `current_user = 'nomi_maintenance'` for owner repair and version deletion, but the bootstrap only creates a NOLOGIN role. NOLOGIN alone is not an authorization design; the path by which an operator acquires that identity, and the audit around it, was undefined.

**Finding (ChatGPT REV5-002 P1).** Membership alone is not object privilege. The DDL had no `GRANT ... TO nomi_maintenance`, so `SET ROLE` succeeded but every repair DML failed with permission denied. F.2 and E.8 now grant the minimum surface explicitly.

**Design:**

- Add a human-only `nomi_operator` LOGIN role (`NOCREATEROLE`, `NOSUPERUSER`, no table privileges of its own). It is **not** the API role and is never used by application code.
- An administrator grants `nomi_operator` membership in `nomi_maintenance` only for a bounded repair window, and revokes it afterwards. No migration or application code grants this membership; `nomi_runtime` is never a member and cannot `SET ROLE nomi_maintenance` (PART A asserts this).
- Operator procedure: connect as `nomi_operator` with a named `application_name`, `SET ROLE nomi_maintenance`, run the reviewed repair under a statement timeout, write an audit row, `RESET ROLE`, disconnect. Repair scripts are reviewed and stored with the incident/ticket, not improvised in the API.
- **Object privileges (DDL F.2), minimum surface only:** `USAGE` on schema `public`; `SELECT` on `file_asset`, `file_asset_version`, `file_asset_version_scan_state`; `UPDATE (owner_enterprise_id)` on `file_asset`; `DELETE` on `file_asset_version`; `UPDATE (scan_status, availability_status, verdict_at, verified_at, last_scan_job_id, updated_at)` on `file_asset_version_scan_state`. No DDL, role management, blanket `ALL`, attachment/job tables, or direct audit-table write.
- **Audit (DDL E.8):** maintenance has no direct `INSERT` on `platform_audit_event`; it calls `nomi_record_maintenance_audit(action, resource_type, resource_id, outcome, request_id, metadata)`, a `SECURITY DEFINER` function owned by the migration role that fixes `actor_type='maintenance_operator'` and validates the payload. `UPDATE`/`DELETE` on the audit table are revoked from runtime and maintenance, so it is append-only for application roles. `metadata` must carry ticket/reason and affected ids; PostgreSQL connection/statement logging is the independent record.
- Revocation and restore drill: after the window, the administrator verifies `pg_auth_members` no longer contains the operator membership; a test asserts runtime cannot `SET ROLE nomi_maintenance`, the operator has no direct table access without the role, and the repair DML succeeds only with the granted columns. The drill is repeated before production use.

**Residual:** the operator role itself is a deployment/runbook artifact; this design defines the authorization, object privileges and audit contract, not production identity issuance. The audit table owner can still alter rows; database-level append-only enforcement against the owner would require a separate immutable audit store.
