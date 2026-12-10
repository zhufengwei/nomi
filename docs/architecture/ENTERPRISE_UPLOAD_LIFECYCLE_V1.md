# Enterprise Upload Lifecycle — Architecture Proposal v1

> Status: proposed design; not implementation approval.
> Revision 2 adds the canonical owner, version scan-state ownership, relation uniqueness, caller matrix, migration reconciliation and test plan required by PR #8 review comments #7587910583 and #7587921453.
> Branch baseline: rebased onto `design/page-inventory-v1` at `9dc1aba` (includes PR #2 migrations 0015–0021, role separation and the compose CI fix). The previous divergence (ahead 4 / behind 11 at `9057a78`) is resolved; implementation must still not start from the old `622c9d1` base.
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

### 9.5 Caller matrix

Every file-center, product-media, scanner and legacy-attachment caller must be audited. Target state:

| Caller | Owner decision | Scan / availability decision | Attachment dependency |
|---|---|---|---|
| `POST /workbench/files/upload-intents` (current) | writer membership for request enterprise; completion persists `owner_enterprise_id` | none at intent time | current: application required; target: legacy compatibility path only |
| new enterprise upload-session create/consume | writer membership; creator account; session enterprise is authorization context only | upload starts `pending`; no read before clean | none |
| `GET /workbench/files` (list) | `owner_enterprise_id = enterprise` OR explicit relation | latest version's canonical scan state; `not_scanned/pending/error/infected` shown as unavailable without content | none required |
| `GET /workbench/files/{asset_id}` (detail) | same as list | each version joins canonical scan state; no attachment subquery | none required |
| `GET /workbench/files/{asset_id}/content` | same as list, plus visibility | latest canonical clean/available version only | none required |
| `POST /workbench/files/{asset_id}/relations` | writer + owner/visibility; target must belong to enterprise | latest canonical clean/available version | none required |
| `DELETE /workbench/files/{asset_id}/relations/{id}` | writer + owner/visibility + relation target authorization | none | none |
| `PATCH /workbench/files/{asset_id}/visibility` | owner/admin of owner enterprise | none | none |
| `POST /workbench/products/{id}/images/upload-intents` | writer + product enterprise | starts pending | target: session path; legacy compatibility adapter |
| `POST /workbench/products/{id}/images` (bind) | product enterprise = asset owner; product/model/variant same enterprise | canonical version state clean/available; PR #2's asset/version identity constraints | none required |
| `GET /workbench/products/{id}/images` and product detail images | product enterprise | canonical state per bound version | none required |
| `GET /workbench/products/{id}/images/{image_id}/content` | product enterprise + visibility | canonical state per bound version | none required |
| scan enqueue | n/a | version subject; attachment optional | session jobs have no attachment |
| scan callback | n/a | job/version/object/lease plus `job = attachment = version = callback` digest equality; writes canonical state and optional projection | optional |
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

- Exact session table name/columns and token format.
- Whether `file_asset_version_scan_state` is written by the scanner service or by the API callback transaction (one writer must be chosen).
- Whether multiple concurrent scan policies are needed in the first release; if yes, the key changes before implementation.
- Idempotent duplicate-relation response: always `409`, or `200` with the existing row under a documented idempotency key.
- Retention/orphan reconciliation remains a separate design (item 12); this revision does not add object deletion.
