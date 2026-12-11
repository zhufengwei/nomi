# Enterprise Upload Lifecycle — Architecture Proposal v1

> Status: proposed design; not implementation approval.
> Revision 5 (2026-12-11) — REV7 cross-module repair (tasks `CLAUDE-PR8-REV6-P1-P2-REPAIR-004`, `CLAUDE-PR8-REV7-F5-ACL-GATE-FIX-001`, `CLAUDE-PR8-UPLOAD-TOKEN-CAPABILITY-FIX-001`, `CLAUDE-PR8-UPLOAD-MEMBERSHIP-REVOCATION-RACE-FIX-001`, `CLAUDE-PR8-REPLAY-AND-MEMBERSHIP-ACL-HARDENING-001`): closes OWN-014 P1-1/P1-2/P2, OWN-013 INT-3, OWN-017, OWN-018, OWN-019, OWN-022 and OWN-024. The relation type set now includes the shipped `product_image`, a database relation-target/owner guard was added, and the upload session was generalized so the generic supplier application attachment path has a controlled completion function (enterprise-owned and applicant-owned). F.5 gained the upload_session post-grant gate and F.4b now covers column SELECT/INSERT/UPDATE/REFERENCES and PUBLIC table/column ACLs. The completion function takes the raw client token (hashed in-function), so the stored `token_hash` is no longer a bearer; exact replay returns the original `scan_job_id`. Completion and replay now lock the session's membership and enterprise rows `FOR SHARE` in a documented order, so revocation/downgrade/suspension and completion are linearizable, and replay is not a capability that survives revocation (§11.26). Reviewed design baseline (the PR #8 tip reviewed in OWN-034): PR #8 HEAD `3c0de0f383ff086d44c847c3895161687ff0a09e` on PR #6 HEAD `f5d6c639ae3c8fc5b66541636314ee72bde6ea8a`; the documentation-only OWN-034 commits advanced the pre-rebase tip to `7db897f687b78efb75870aa50031f89231002009`. This rebase replays the design history onto PR #6 HEAD `9de9b201d3a9c046060f8c5f0fad9e09fd2dbedb`; PR #6 base / PR #2 HEAD `4610327fa8f9c47b57696e0370f18be96603bfa2`; migration chain ends at `0024_file_visibility_shared`. The pre-rebase PR #8 SHAs and PR #2 `a58d424` are kept as history; the exact post-rebase tip is reported in the PR comment rather than fixed here. Historical pre-rebase baseline (kept only as history): PR #6 `21554b08aa5b84b33dc4cfa6bd01d0fc3456f0d4` (`67a7c51` + `21554b0`), PR #8 `d94573335ef9ca946016a63237f92c6f81f312c5`, E.11 change head `44cd17b2375cca6fa64c7987708cd274a3b77a51`. `backend/app`, `backend/alembic` and `backend/tests` are byte-identical between `569ea27` and `9de9b20`, so the evidence line numbers below remain valid; only the role scripts, CI and deployment docs changed. See §11.24, §11.25, §11.26 and §11.27.
> Revision 5 addendum (2026-12-11) — OWN-029 complete-set gate and rebase: PR #8 was rebased onto PR #6 HEAD `f5d6c639ae3c8fc5b66541636314ee72bde6ea8a` (PR #2 `a58d424637d867a5e0cc77ff6b8e08c51d610390`); that base is historical after the later rebase onto `9de9b20`. F.4b/F.5b now require the four E.11 writers with exact signatures, runtime EXECUTE, no PUBLIC EXECUTE, SECURITY DEFINER, `nomi_migration` ownership and the fixed `search_path=pg_catalog, public`, and reject any extra overload; the submitter-run PG16 matrix (Claude; not independently reproduced by ChatGPT) covers each missing writer plus signature drift, runtime/PUBLIC EXECUTE changes, SECURITY INVOKER, wrong owner and search_path reset. PR #6 `f5d6c63` supplied the matching four-function switch and the upload_session fixture drift gate (§11.27); both remain present at `9de9b20`.
> Revision 4 (2026-12-11) closes the CHATGPT-PR8-REV3-REVIEW-001 P1-A…P1-D / P2-E/F blockers and the DB-REVIEW-002 M2/M4/N3 findings. Section 11 supersedes conflicting statements in §2–§10. The companion DDL draft was rewritten as one ordered, self-consistent document (revision 4). Revision 4 was rebased onto PR #6 HEAD `569ea27a267a26bc0af42a4d52124cdba8fc2c9a`; evidence line numbers below refer to that SHA.
> Revision 3 rebases this design onto PR #6 HEAD `8fcb02e9f3d392f3f47344421dda32b779ca540e` (base PR #2 `2e40d6261fa408ab2f6070c1145cb94410404a4b`, migrations `0022_group_order_integrity` → `0023_product_config_version` → `0024_file_visibility_shared`) and resolves the PR #6 integration review findings: application-coupled file center, shared historical version access, canonical version metadata, content immutability, and the scanner-worker boundary. Section 10 supersedes conflicting statements in earlier sections.
> Revision 2 adds the canonical owner, version scan-state ownership, relation uniqueness, caller matrix, migration reconciliation and test plan required by PR #8 review comments #7587910583 and #7587921453.
> Historical branch baseline (Revision 3 era, superseded by the Revision 5 addendum): rebased onto PR #6 `fix/nomi-core-acceptance-v1` at `8fcb02e`; PR #8 base branch changed to `fix/nomi-core-acceptance-v1`. Backup ref: `backup/pr8-before-design-rebase-cc69336` → `cc69336`.
> Related: Issue #7, PR #2, PR #6.
> Scope: enterprise-owned uploads for product media and future enterprise file use cases.

## 1. Executive decision

Do not relax supplier-application status checks and do not create a second malware-scanning pipeline.

Introduce an **owner-scoped upload session** (`upload_session`) that is not itself a supplier-application record. Its owner is either an enterprise (enterprise-owned uploads, product images) or an applicant account (enterprise-less `new_supplier` application evidence). Make the scanned object version—not a supplier-application attachment—the durable security subject. Preserve the existing supplier-application API and data model as a compatibility adapter during migration.

The target flows are:

`enterprise member → upload session (product_image) → private object + file_asset/version → scan job → clean version → product_image binding`

`applicant or enterprise writer → upload session (supplier_application_attachment) → private object + file_asset/version → canonical pending state → scan job → clean version → legacy attachment projection`

Both purposes complete through the same controlled function (`nomi_complete_upload_session`); the second also creates the legacy attachment projection atomically, so the generic supplier attachment upload no longer writes `file_asset`, `file_asset_version`, the attachment row or the scan job directly.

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
10. **Asset relations are asset-scoped, not version-scoped.** `file_asset_relation` has a file asset FK and one nullable target among enterprise/factory/product, but no version FK. The relation target's ownership is checked only in API code today; revision 5 adds a database target/owner guard (§11.24). New product media binding must explicitly preserve target ownership and version identity.
11. **Upload sessions must retain the current content-validation controls.** The existing upload path streams with a configured byte cap, detects PDF/JPEG/PNG from file signatures, checks actual size/MIME/optional SHA-256 against the intent, and supports exact-content replay without duplicating an attachment. A new session path must preserve equivalent controls and storage cleanup behavior.
12. **Current maintenance does not reconcile orphaned objects.** `storage/maintenance.py` only revokes expired, unused upload intents and explicitly never deletes filesystem objects. The upload handler removes a published object on a caught exception, but a process crash after object publication and before the database transaction commits can leave an unreferenced object. The new lifecycle needs a separately designed, conservative orphan-reconciliation job with a grace period and DB reference checks; do not add eager deletion to intent expiry.
13. **Asset relation idempotency is not database-enforced.** The current API checks for a duplicate `file_asset_relation` before insert, but the bootstrap table has no matching unique constraint. Concurrent relation creation can race. The additive design should include a unique key for the intended relation identity (or a reviewed equivalent) and concurrency tests; this must not be conflated with physical-object deletion.

Update after PR #2 review: PR #2 now adds `0021_product_image_asset`, which persists `enterprise_id`, `file_asset_id` and `file_asset_version_id` on `product_image`, adds composite FKs and validates a clean available enterprise attachment on write. This design assumes that binding exists and focuses on the owner and version scan-state gaps that PR #2 does not close. PR #2's product image rows provide one more deterministic owner candidate during backfill; they are not treated as a replacement for `file_asset.owner_enterprise_id`.

### 2.2 Consequence for the target design

The audit rules out a direct refactor that merely removes `application_id` from the HTTP request. Three attachment dependencies must be migrated together: (a) scan-job subject/enqueue, (b) callback state transition and legacy projection, and (c) file-center/product-media clean-version and ownership queries.

The current source does **not** support treating `file_asset_version` as the scan-state source of truth without a schema change. The preferred design candidate is a dedicated, uniquely version-scoped scan-state record (one authoritative state per immutable version under the configured scan policy), while `supplier_attachment_scan_job` becomes version-bound and retains delivery/retry/callback evidence. Existing attachment status remains a transactional compatibility projection for legacy supplier-application screens. The exact table shape, handling of multiple scanner providers, and retry/terminal-state policy remain design decisions for a separate schema review; no DDL is approved by this document.

The file-center visibility model must also remain distinct from scan approval. The current PR #6 branch introduces explicit `private`, `restricted`, and `shared` visibility behavior; shared reads require the explicit shared state plus active factory/cooperation relationships. A clean scan never grants sharing. New version-level authorization must combine asset owner scope, explicit relation, active membership/cooperation, and the asset owner's visibility policy.

## 3. Target domain model

### 3.1 Upload session

Add a dedicated upload-session record (`upload_session`; final names to follow repository naming conventions) with at least:

- immutable session ID;
- `owner_kind` (`enterprise` | `applicant`), `owner_enterprise_id` (enterprise only), `created_by_account_id` (the uploader, which must equal the token presenter), `created_by_membership_id` (enterprise only);
- `purpose` (`product_image` | `supplier_application_attachment`); a new purpose needs a forward migration and its own guard branch;
- product-image target context: `product_id` NOT NULL for that purpose, optional `model_id`/`variant_id`; composite FKs prove product→enterprise, model→product and variant→model ownership/hierarchy;
- application target context for `supplier_application_attachment`: `application_id`, `step_code` and `attachment_category` NOT NULL; no product/model/variant;
- a creation guard (`nomi_guard_upload_session`) that:
  - for product images rejects a creator without an active writer membership or a product outside the owner enterprise;
  - for application attachments requires the applicant account for an enterprise-less application, or an active writer of the application enterprise for an existing application, and requires the application to still be `draft`/`supplement_required`;
  - makes the owner/purpose/target/intent immutable after insert and enforces one-way revocation (NULL → timestamp once; no clear/rewrite by runtime);
- storage key generated server-side;
- token digest only (`token_hash`, never the raw token). The completion function takes the raw client token, computes SHA-256 inside the database and compares it with the digest; the stored digest is **not** a bearer value. Reading the table (runtime has SELECT) does not let the reader consume a session. The raw token is never persisted, returned or logged; a deployment must not enable logging that captures bind values (see §11.25);
- declared filename, MIME, byte size and optional expected SHA-256;
- expiry, revoked, consumed timestamps and the resulting asset/version/attachment/scan-job IDs;
- idempotency evidence sufficient to return the same result for an exact retry without creating a second object.

Consumption (`nomi_complete_upload_session`) re-validates the purpose, MIME, owner, enterprise/product/model/variant or application/step, and returns the validated target ids plus `attachment_id` and `scan_job_id`, so binding cannot silently use a different target. The membership and enterprise rows are locked `FOR SHARE` so revocation/downgrade/suspension and completion are linearizable. Replay of a consumed session with the same account, raw token and content returns the original ids (including the original job id) only while the session is not revoked/expired and the uploader still passes the same authorization gate; anything else is rejected. The session is not itself proof that the file is safe or readable.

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

Add shared owner-scoped upload sessions (enterprise or applicant) and a dedicated version-level scan-state record additively. Refactor scan jobs to bind directly to immutable file versions while preserving provider, attempt, lease, idempotency and callback evidence. Keep legacy tables and routes operational. Use explicit constraints and indexes for tenant scope, token hash uniqueness, session expiry/revocation, version identity, one canonical scan state per version/policy, and callback event idempotency. The exact schema must be reviewed against PostgreSQL 16 before implementation.

Avoid a polymorphic foreign key that cannot enforce referential integrity. If scan subjects need multiple business associations, model those associations in explicit relation tables while the scan job remains attached to the file version.

### Phase C — dual-compatible worker and callback

Deploy code that can process both legacy jobs and new version-level jobs. Callback validation must bind provider, job, version, checksum, storage object and live lease. Update legacy attachment projection in the same transaction where possible; otherwise use a durable outbox/reconciliation mechanism.

### Phase D — product media cutover

Remove `application_id` from the new product image upload contract. Resolve enterprise scope from authenticated membership and product ownership; do not accept an arbitrary enterprise as authority. Product bind/list/content operations use canonical version scan state and the existing visibility rules.

Keep a compatibility window for the old request shape only if clients currently depend on it; do not let the compatibility path bypass the new session and scan checks.

### Phase D2 — supplier application attachment cutover

Switch `POST /supplier-applications/{id}/attachments` (and its intent creation) to the shared session table and `nomi_complete_upload_session` with purpose `supplier_application_attachment`. The function creates the asset (enterprise-owned or applicant-owned), version, canonical `pending` state, attachment projection and scan job in one transaction. The route must compare the URL `application_id` with the returned `application_id` and reject a session presented under another application path. The submit path keeps binding `revision_id`; E.4b makes it one-way and 0019's composite FK keeps it same-application. Readers that still need attachment metadata may join the projection, but scan eligibility comes from the canonical state.

Only after this API release and the callback cutover may the stage-3 migration revoke runtime INSERT on `supplier_application_attachment` and restrict UPDATE to `revision_id` (F.1a). Deploy the two in the same release; there must be no window in which the old upload path is denied and the new completion path does not exist for either owner kind.

### Phase E — reconcile and retire coupling

Backfill/verify legacy scan state, compare counts and checksums, and prove all existing product images remain readable under the same permissions. Retire attachment-dependent scan lookup only after reconciliation and a rollback window. Do not drop legacy columns/tables in the first rollout.

Reconcile storage objects published without a committed DB row (crash between object publication and completion). The database cannot see storage-only orphans; a conservative job checks unreferenced storage keys after a grace period against `file_asset_version.storage_key`. It must not delete an object referenced by any version, attachment, product image or relation, and must report before deleting.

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
- The database-level enforcement for first assignment is privilege separation, not a trigger heuristic: the runtime role has no direct INSERT privilege on `file_asset` / `file_asset_version`. Upload completion calls a SECURITY DEFINER function owned by the migration role, with a fixed `search_path`, that hashes the raw session token, then validates it with the enterprise context, object/checksum and clean-scan prerequisites before inserting the asset with its owner. The trigger above blocks every UPDATE owner change, including NULL → enterprise.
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
| new upload-session create/consume (both purposes) | enterprise owner: writer membership; applicant owner: applicant account; purpose + product/model/variant or application/step target validated at creation and again at completion | upload starts `pending`; no read before clean | none |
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
| supplier attachment upload-intent create (target) | application owner: applicant account when `enterprise_id IS NULL`, otherwise active writer of the application enterprise; application must be editable | none at intent time | none |
| supplier application attachment upload (target) | same as intent; the token presenter must be the intent creator | `nomi_complete_upload_session` creates canonical `pending` + attachment projection + job atomically | projection required only for legacy metadata |
| supplier application submit / revision bind | application owner | no state change; revision snapshot reads canonical status | projection metadata only; E.4b bounds `revision_id` |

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
- ordinary runtime role has no direct INSERT on `file_asset` / `file_asset_version`; the SECURITY DEFINER completion function hashes the raw session token and rejects a missing/expired/foreign one;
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
  - the function hashes the raw session token and validates it with active writer membership, enterprise context, object checksum, scan prerequisites and target ownership before inserting;
  - `nomi_maintenance` is `NOLOGIN`, is not granted to `nomi_runtime`, and runtime cannot `SET ROLE` to it;
  - the owner-immutability trigger accepts a write only when `current_user = 'nomi_migration'` (the SECURITY DEFINER completion/repair owner). It must **not** accept `current_setting('is_superuser') = 'on'` as a runtime bypass, and `nomi_maintenance` is no longer accepted as a direct writer.
- Existing PR #2 triggers `0018`/`0019`/`0020` currently include a `current_setting('is_superuser') = 'on'` branch. A future forward migration replaces that branch with the exact migration owner; superuser repairs go through the audited repair functions (E.9), not direct DML. This is a design requirement, not implemented in PR #6.
- Owner reads use `fa.owner_enterprise_id`; attachments, `file_asset_relation`, factory relations and cooperation are additional shared-access paths only.
- Backfill: exactly one distinct candidate owner is required. Zero or multiple candidates block the migration with row-level output; the migration never picks one silently. Candidate sources: attachment→application, explicit enterprise relation, factory relation→active enterprise, product relation→product enterprise, and `product_image.enterprise_id` when present.
- Rollout ordering: deploy `nomi_complete_upload_session()` and switch every upload writer to it **before** revoking direct runtime `INSERT`/`UPDATE` privileges. The revoke and the code cutover ship in the same release (or a short dual-compatible window where runtime keeps only the function grant). A migration that revokes first would break the current upload API; this ordering is a hard gate.

**Revision 4 addition:** the owner guard now has a `BEFORE INSERT` branch (INSERT is accepted only from the SECURITY DEFINER owner `nomi_migration`, i.e. through the completion or repair function), and the completion function has a complete PL/pgSQL body with session lock, token/expiry/revocation/consumed checks, membership and intent validation, owner/version/state/job inserts and atomic session consumption. See §11.1 and DDL draft PART E.4.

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
| Supplier attachment upload intent | `POST /supplier-applications/{id}/attachments/upload-intents` (`supplier_attachments.py:173-239`) | insert `upload_session` with purpose `supplier_application_attachment`; owner_kind/applicant vs enterprise selected from the application; no asset/job writes | application owner; applicant account when `enterprise_id IS NULL`, otherwise active writer | none yet; completion starts `pending` | old intent table read-only adapter until screens retire |
| Supplier application attachment upload | `POST /supplier-applications/{id}/attachments` (`supplier_attachments.py:252-472`) | `nomi_complete_upload_session(purpose=supplier_application_attachment)` creates asset (enterprise_owned or applicant_owned), version, canonical state, attachment projection and scan job in one transaction | same owner decision as the session; the uploader must be the intent creator | canonical version state; attachment projection retained | keep until Phase D2 cutover |
| Supplier application submit / revision binding | `supplier_applications.py:406-472`, attachment snapshot read at `:406`, `UPDATE ... SET revision_id` at `:465-472` | same runtime column UPDATE(`revision_id`); 0019 composite FK proves same application, E.4b proves one-way binding | application owner | no state change; revision snapshot includes scan status from the canonical state | permanent; the only attachment UPDATE runtime keeps after stage 3 |
| Enterprise generic file upload | `POST /workbench/files/upload-intents` (`workbench_files.py:272-288`) | shared upload session; `application_id` optional legacy adapter | membership writer + session enterprise; owner persisted at completion | canonical `pending` | old shape accepted only through adapter |
| Product image upload intent | `POST /workbench/products/{id}/images/upload-intents` (`workbench_product_media.py:205-245`, currently requires a supplier application) | create `upload_session` purpose `product_image` with product/model/variant and enterprise owner; no application required | product enterprise writer | pending | legacy application-bound intent stays until Phase D |
| Product image content upload | current shape reuses `POST /supplier-applications/{id}/attachments` with the application-derived intent | dedicated product-image upload route presenting the raw session token → `nomi_complete_upload_session(purpose=product_image)` returns asset/version (no attachment) | session creator + live writer membership | canonical pending | new route; legacy adapter until Phase D |
| Product image bind | `POST /workbench/products/{id}/images`; relation insert at `workbench_product_media.py:337-358` | same route, canonical state; relation_type stays `product_image` (C.6) and the target/owner guard (E.10) proves product enterprise = asset owner | product/asset owner equality | canonical clean/available; no attachment | permanent |
| Product image list/detail/content | `GET .../images`, `GET .../images/{id}/content` | same routes, canonical contract | product enterprise | canonical state + version metadata | permanent |
| Product detail aggregation (images section) | `workbench_products.py:632-667` joins `product_image` → `file_asset`/`file_asset_version` and an `EXISTS` on `supplier_application_attachment` with `scan_status='clean'` | same product aggregate; join `file_asset_version_scan_state` for canonical clean/available; attachment join only for legacy metadata during the compatibility window | product enterprise | canonical state for visibility; no attachment required after cutover | canonical after Phase D; projection fallback in the same release only |
| File center list | `GET /workbench/files` | same | owner or shared reader | latest/version canonical state | permanent |
| File center detail | `GET /workbench/files/{asset_id}` | same; historical policy | owner vs partner | canonical state; version metadata filtered by caller | permanent |
| File center download | `GET /workbench/files/{asset_id}/content` | same; latest-only for partner | owner or shared reader | canonical clean/available; explicit version policy | permanent |
| File relation create/delete | `POST/DELETE .../relations` (`workbench_files.py:515-628`) | same; E.10 proves the target enterprise equals the asset owner at the database layer | owner/writer + target authorization | clean required only when exposing content | permanent |
| File visibility update | `PATCH .../visibility` | same | owner/admin | none | permanent |
| Shared reader | `SHARED_FILE_READER_SQL` (`workbench_files.py:91-122`) | owner from `fa.owner_enterprise_id` + active factory/cooperation | owner enterprise + reader relation | canonical state for content | permanent |
| Platform review attachment read | `platform_supplier_attachments.py:98-148` (list/detail by application and step) | same endpoints; scan verdict via canonical join, attachment projection only for business metadata | platform review scope over the application | canonical state + legacy projection during compatibility | keep; projection cannot become the clean source |
| Scan enqueue | `enqueue_scan_job` (direct runtime INSERT today) | `nomi_enqueue_scan_job(uuid, uuid, text, integer)`; runtime has EXECUTE only | n/a | version digest + version-scoped idempotency | dual-compatible |
| Scan claim/lease | `claim_scan_jobs` as runtime UPDATE | `nomi_claim_scan_jobs(integer)` as `nomi_scanner`; returns one-time nonce | n/a | job/lease + dispatch proof | new service identity required |
| Scan callback | `scanner_callbacks.py` writes as runtime | trusted callback service as `nomi_scanner`; `nomi_apply_scan_verdict(..., nonce)` | n/a | proof nonce + canonical state + projection | dual-compatible until stage 3 |
| Scan dispatch failure | runtime UPDATE to `error` | `nomi_fail_scan_dispatch(job, nonce, code)` as `nomi_scanner` | n/a | proof nonce | new |
| Retry/reconcile | `scan_jobs.py`, maintenance | bounded retry; G.4 proof/lease drift review; audited repair functions | n/a | canonical state + proof table | new |
| Product-image DB validation | `0021` trigger | replacement trigger on canonical state | asset owner equality | canonical clean/available | replace additively |

### 10.11 Migration sequence after `0024` (illustrative numbers; design only)

All migrations are additive and forward-only; no existing migration is rewritten. Final numbering is assigned after schema review.

1. `0025_upload_session` — shared session table with `owner_kind` enterprise/applicant, purpose product_image/supplier_application_attachment, token hash, expiry, revocation, consumed asset/version/attachment fields, idempotency evidence; creation guard E.3a.
2. `0026_file_asset_version_metadata` — immutable `original_name` / `detected_mime_type`; backfill with conflict precheck.
3. `0027_file_asset_owner_identity` — nullable owner column, deterministic backfill, then CHECK; INSERT/UPDATE owner guards; privilege revokes and SECURITY DEFINER completion function covering both session purposes. The revokes ship only after the writer cutover (§11.1); the function and session table land before the API switch.
4. `0028_file_asset_version_scan_state` — table, deterministic backfill per §10.5, conflict precheck, mapping CHECK.
5. `0029_scan_job_version_binding` — version FK, nullable attachment, partial unique index, digest-equality triggers.
6. `0030_file_asset_version_immutability` — immutable-field trigger and delete guard.
7. `0031_file_asset_relation_uniques` — C.6 target CHECK (including `product_image`), three partial unique indexes after duplicate precheck, and the E.10 target/owner guard.
8. `0032_product_image_canonical_access` — replace `nomi_validate_product_image_asset()` with canonical owner/state validation; keep `0021` columns/FKs.
9. `0033_legacy_trigger_role_cleanup` — remove `current_setting('is_superuser')` bypass from `0018`–`0020` triggers; exact `nomi_maintenance` check.
10. `0034_file_asset_access_contract` — read-only view/function used by all readers; no data deletion.
11. `0035_application_attachment_completion` — stage-2 API release: intent creation writes `upload_session`; the upload route calls `nomi_complete_upload_session` for `supplier_application_attachment`; the submit path keeps the `revision_id` UPDATE. No permission revoke in this step.
12. `0036_attachment_projection_cutover` — stage 3, same release as `0035`: create E.4b revision-binding trigger, revoke runtime INSERT/DELETE on `supplier_application_attachment`, replace UPDATE with column UPDATE(`revision_id`) (F.1a), then F.5.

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
| OWN-013 INT-3 — caller matrix gaps (revision bind, product detail aggregation) | **DESIGN ADDRESSED** (§10.10, §11.24); implementation not started |
| OWN-014 P1-1 — relation type `product_image` incompatible with the shipped API | **DESIGN ADDRESSED** (§11.24: C.6, §11.6); PostgreSQL test NOT RUN |
| OWN-014 P1-2 — no controlled completion path for generic supplier attachments | **DESIGN ADDRESSED** (§11.24: C.1, E.3a, E.4, F.1a, Phase D2); tests NOT RUN |
| OWN-014 P2 — relation target/owner consistency enforced only in API code | **DESIGN ADDRESSED** (§11.24: E.10); PostgreSQL test NOT RUN |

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

1. Validate the raw token format, compute `sha256(raw_token)` inside the function, and `SELECT ... FROM upload_session WHERE token_hash = <digest> FOR UPDATE` — one session, one consumption. The stored digest is never accepted as the token.
2. Reject missing, revoked and expired sessions. A consumed session returns the original ids only for the exact same account, raw token and content fingerprint (replay), **and only while the session is not revoked/expired and the uploader still passes the authorization gate**; anything else aborts. Replay is not a capability that survives revocation (§11.26).
3. Compare the caller's `object_sha256`, `storage_key`, `byte_size`, `detected_mime_type` and `original_name` against the session intent; a mismatch aborts. The presenter must be the intent creator; `p_account_id` is an application-layer assertion, not DB-authenticated identity (§11.18/§11.25).
4. For an enterprise owner, lock the enterprise row (`FOR SHARE`) and then the session's exact membership row (`created_by_membership_id`, `FOR SHARE`), then require an active `owner`/`admin`/`editor` membership and an active enterprise under those locks. A revocation/downgrade/suspension committed first is visible and rejects the call; one that arrives while completion holds the share lock waits for it. An applicant owner is proven by account equality (E.3a already checked it at creation). Lock order is documented in E.3a and §11.26/§11.27.
5. Re-validate the immutable target at consumption: purpose-specific MIME; product belongs to the owner enterprise, model belongs to the product, variant belongs to the model; or the application still exists, matches the owner and is still editable (the session FKs and E.3a already prove this at insertion; the re-read gives a stable error if a target changed).
6. Lock an existing asset (`FOR UPDATE`) when appending a version for `product_image`; otherwise insert `file_asset` with the enterprise as canonical owner, or with `owner_enterprise_id = NULL` and `ownership_scope='applicant_owned'`.
7. Insert the immutable `file_asset_version`, `pending/unavailable` canonical state and one queued job whose idempotency key is version-based. For `supplier_application_attachment`, also insert the attachment projection (revision unbound, `pending_validation/pending`) before the job so the job carries the attachment id.
8. Mark the session consumed with the produced asset/version/attachment/scan-job ids and return asset, version, job, attachment, purpose and target ids, so the caller binds the exact target that was validated. Exact replay returns the same `scan_job_id` from `consumed_scan_job_id`, never NULL.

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

- D.1 owner backfill uses a window count over distinct candidates and writes only when exactly one exists. It runs in stage 1 and does **not** add the CHECK (the legacy adapter still creates NULL-owner enterprise assets); D.1a re-runs the same deterministic update in stage 3 over the interim rows, fails closed if any enterprise-owned row is still unresolved, and only then adds `CHECK ... NOT VALID` and `VALIDATE` (see §11.13).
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

**Claim/lease.** Claim is a controlled `SECURITY DEFINER` function, not a runtime `UPDATE`: `nomi_claim_scan_jobs` (EXECUTE only `nomi_scanner`) uses `FOR UPDATE SKIP LOCKED`, a 15-minute lease, bounded dispatch attempts, expired-lease reclaim and a fresh one-time nonce per claim (see §11.18). The active-job index guarantees two workers cannot create two live jobs for one version.

**Single canonical writer (closes M2-1 and Doubao R2).** `nomi_apply_scan_verdict(...)` is the only writer of `file_asset_version_scan_state` and of the legacy attachment projection. It is `SECURITY DEFINER`, owned by the migration role, `PUBLIC` and runtime revoked, `EXECUTE` granted only to `nomi_scanner`, and it requires the one-time dispatch nonce. It:

1. requires `session_user='nomi_scanner'`, locks the job, validates provider, `submitted` status, a live lease, an active unexpired dispatch proof and the nonce hash;
2. treats an exact `(event_id, body_sha256)` replay as idempotent and raises on the same event with different evidence or on a second terminal event; an event id already used by another job raises SQLSTATE `23505`, which the API maps to `409` (the unique constraint is the concurrency arbiter), never an unhandled 500;
3. requires `job.object_sha256 = version.sha256 = callback.object_sha256`;
4. makes `infected` terminal for the automated lifecycle (a later non-malicious verdict raises unless a reviewed repair clears it);
5. updates the job, the canonical state and the legacy projection in one transaction. Projection rules: `malicious` quarantines every non-deleted attachment of the version; `clean`/`error` updates only `pending_validation` and `legacy_unverified` rows; `available`/`rejected`/`deleted` history is not rewritten by the function and needs a reviewed repair.

The external provider holds no database credential. A separate trusted callback service holds the `nomi_scanner` credential, verifies the provider signature/MAC, and calls the verdict function with the nonce from its claim; the API runtime never receives that credential. Because the callback transaction is the durable write, no outbox is required for the canonical row; a failed callback is retried with a new claim after the proof is consumed or the lease expires. Runtime has **no** INSERT/UPDATE/DELETE on the job table: enqueue is a controlled function, claim/lease/verdict/failure are scanner-only functions, and E.5a/E.5b repeat the denial. **Residual:** a holder of the scanner credential is the scanner at the DB layer; containment is secret management, not SQL (§11.18).

### 11.4 P1-D — the DDL is a single ordered document

The DDL draft was rewritten end-to-end. It has one header, ten parts (A–H plus prechecks/backfills), and exactly one definition of: `upload_session`, `owner_enterprise_id`, `ck_file_asset_owner_required`, `file_asset_version_scan_state`, the job alterations and indexes, the relation indexes, each trigger function and each trigger. The old §0–§4 sketches, the duplicate `ADD COLUMN`, the duplicate `CREATE TABLE`, the old `min()` backfill and the old job index are deleted rather than annotated. Copying any fragment cannot hit a duplicate-object error from this file.

### 11.5 P2-E — one scan policy in phase 1

`file_asset_version_scan_state` keeps `PRIMARY KEY (file_asset_version_id)` and adds `CHECK (policy_code = 'default_v1')`. Phase 1 supports exactly one policy per version; the column is not a promise of multi-policy support. Enabling a second policy requires a forward migration that first changes the key to `(file_asset_version_id, policy_code)` and rewrites every reader; that work is explicitly out of scope for this design.

### 11.6 P2-F — relation identity and target rules

- `CHECK ck_file_asset_relation_exactly_one_target` encodes the business rule per relation type: `enterprise_document` sets only `enterprise_id`; `factory_document` sets only `factory_profile_id`; `product_document` sets only `product_id`; `product_image` sets only `product_id`. `product_image` is a first-class type because the shipped bind path (`workbench_product_media.py:337-358`) already writes it; omitting it would make every product-image bind fail after the constraint is added. Any other type or target combination is rejected by the database, not only by the API validator.
- Unique business key: one row per `(file_asset_id, relation_type, target)`, enforced by three partial unique indexes. The same asset may link to multiple factories or multiple products, and may carry one relation per type per target; duplicates are rejected.
- Precheck B.5/B.6 lists existing duplicates and invalid targets before the constraints are added; the migration aborts instead of deleting rows.
- Tenant consistency is a database invariant, not only an API check. E.10 (`nomi_validate_file_asset_relation_target`) rejects an insert/update whose target enterprise differs from `file_asset.owner_enterprise_id`: enterprise relation → `enterprise_id`; factory relation → an active `enterprise_factory_relation` for the owner; product document/image → `product.enterprise_id`. Sharing remains an explicit relation/cooperation path and is never granted by inserting a relation row.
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
| REV5-003 S1: runtime could INSERT/UPDATE/DELETE scan jobs | DDL E.5c–E.5e, E.5b, F.1, F.4; §11.17–§11.19 | **DESIGN CLOSED**; NOT RUN |
| REV5-003 S2: runtime could forge submitted/lease/verdict | DDL C.5a–C.5b, E.5/E.5d/E.5e, PART A, F.3/F.4; §11.18 | **DESIGN CLOSED**; NOT RUN |
| REV5-003 S3: maintenance direct DML bypassed audit | DDL E.8, E.9a–E.9d, F.2/F.4; §11.16 | **DESIGN CLOSED**; NOT RUN |
| REV5-003 S4: audit lacked operator identity/window/ticket | DDL C.5c–C.5d, E.8/E.9; §11.16 | **DESIGN CLOSED**; NOT RUN |
| REV6 P1: scanner/operator roles absent from current bootstrap script | DDL PART A, A.2; §11.12–§11.13 | **DESIGN CLOSED** (gap documented; script update is implementation follow-up, NOT RUN) |
| REV6 P2: enqueue actor parameter treated as authenticated identity | DDL E.5c; §11.18–§11.19 | **DESIGN CLOSED** (reclassified as app-layer assertion; residual documented) |
| REV6-2 P1-1/P2-2: C.5a duplicates 0008 columns/constraints | DDL C.5a; §11.21 | **DESIGN CLOSED** (only policy_code/claimed_by added; 0008 constraints reused) |
| REV6-2 P1-2: claim uses pgcrypto `gen_random_bytes` | DDL E.5d; §11.21 | **DESIGN CLOSED** (core UUIDv4 nonce; no extension) |
| REV6-2 P2: owner repair allowed unrelated enterprises | DDL C.5c2, E.9b; §11.16, §11.21 | **DESIGN CLOSED** (relation gate + two-person exception) |
| REV6-2 P2-1: grant script/default ACL flow-back | DDL F.3b, F.5; §11.21 | **DESIGN CLOSED** (defaults tightened; deployment re-check; script update is implementation follow-up) |
| REV6-2 P2-3: authorization row not bound to membership | DDL E.9a; §11.16, §11.21 | **DESIGN CLOSED** (`pg_has_role ... 'SET'`) |
| REV6-3: F.4 spot-checks not a full matrix | DDL F.4b; §11.23 | **DESIGN CLOSED** (tables×roles×privileges, columns, functions, PUBLIC) |
| REV6-3: membership/window lifecycle not atomic | §11.12, §11.22 | **DESIGN CLOSED** (same-transaction + fail-closed fallback) |
| REV6-3: approver strings not tied to trusted identity | DDL C.5c2, E.9b; §11.22 | **DESIGN CLOSED with external boundary** (subjects/source/reference; human auth is the approval system's proof) |
| P1-C active job uniqueness / idempotency / callback | DDL C.5, E.5; §11.3 | **DESIGN CLOSED**; NOT RUN |
| P1-D duplicate/deprecated DDL | DDL rewrite; §11.4 | **CLOSED** (static) |
| P2-E policy key | DDL C.4; §11.5 | **DESIGN CLOSED**; NOT RUN |
| P2-F relation target/uniques | DDL B.5–B.6, C.6; §11.6 | **DESIGN CLOSED**; NOT RUN |
| M2-1 single canonical writer | DDL E.5; §11.3 | **DESIGN CLOSED**; NOT RUN |
| M4-1 reconciliation SQL | DDL PART G; §11.7 | **CLOSED** (query draft) |
| N3 version sequence unique | existing bootstrap constraint `UNIQUE (file_asset_id, version_no)`, B.7; §11.8 | **CLOSED** (no duplicate index); NOT RUN |
| L1/L2/L3 legacy naming/trigger cleanup | Tracked in §11.1 residual and §11.10; not renamed here | **OPEN (tracked)** |
| CLAUDE-PR8-STAGE-COMPATIBILITY-REPAIR-001 P1: `ck_file_asset_owner_required` added in PART D together with the stage-1 backfill, while the legacy adapter inserts `enterprise_owned` assets without an owner; §11.13's stage table never placed the CHECK and did not cover stage 1–2 interim rows | DDL D.1/D.1a; §11.13 (stage matrix, owner-CHECK timing, no-write-window proof, migration-order test matrix) | **DESIGN CLOSED**; NOT RUN |
| CLAUDE-PR8-STAGE-COMPATIBILITY-REPAIR-001 P2: F.4b/F.5 skipped absent objects with `CONTINUE WHEN to_regclass(...) IS NULL` / `IF to_regclass(...) IS NOT NULL` | DDL F.4b/F.5 required-object preflight; §11.13 | **DESIGN CLOSED**; NOT RUN |
| DB-ARCH-001 Revision 10 P2: D.1a candidate UPDATE/preflight ran before `ADD CONSTRAINT` acquired ACCESS EXCLUSIVE, so the documented lock window did not cover them | DDL D.1a `LOCK TABLE ... ACCESS EXCLUSIVE` before the UPDATE; §11.13 proof, lock impact and MO-11 | **DESIGN CLOSED**; NOT RUN |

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
| Role | maintenance direct owner update / version delete / scan-state update | **denied** (no table or column grant; trigger allows only `nomi_migration`) |
| Role | maintenance repair function without authorization window / revoked window / wrong ticket | 42501; no row changed |
| Role | maintenance repair with a valid window and a stale expected owner/state | succeeds and writes audit / raises, no change |
| Role | audit insert forced to fail (revoke helper from owner? trigger on audit) | repair DML rolls back with it |
| Role | maintenance calls `nomi_write_maintenance_audit` directly | denied (EXECUTE revoked from every role) |
| Job | runtime direct INSERT / UPDATE / DELETE / TRUNCATE on `supplier_attachment_scan_job` | **denied**; F.4 aborts migration if any grant returns |
| Job | runtime INSERT after the grant is deliberately restored | E.5b raises 42501; no row |
| Job | runtime DELETE after the grant is deliberately restored | E.5b raises 42501; row remains |
| Job | runtime UPDATE to submitted/lease/verdict after the grant is restored | E.5a/E.5b/E.5d design: only owner functions write; terminal/callback guarded |
| Job | scanner claim → verdict with the returned nonce | succeeds once |
| Job | verdict without nonce / wrong nonce / after proof consumed or invalidated | 42501; job unchanged |
| Job | claim twice: second claim invalidates the first proof | first nonce fails; second works |
| Job | failed dispatch (`nomi_fail_scan_dispatch`) | job error, nonce consumed, next claim works |
| Job | runtime EXECUTE on claim/verdict/fail | denied |
| Role | maintenance audit via E.8 helper / direct INSERT / UPDATE / DELETE on `platform_audit_event` | function not callable / denied / denied / denied |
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

Revision 4 closes the listed blockers at the design and DDL level only. `CLAUDE-PR8-REV4-BACKFILL-REPAIR-001` replaced the invalid `unavailable` mapping in D.3 and added B.9–B.11. `CLAUDE-PR8-REV4-P1-REPAIR-002` removed the migration role's unexecutable REVOKE, added the session purpose/target binding with three validation points, closed the P2 compatibility set, and defined the maintenance operator authorization path. The REV5-002 follow-up added maintenance object privileges and an audit writer (F.2/E.8) and blocked terminal-job downgrade and reversible session revocation. `CLAUDE-PR8-REV5-SECURITY-REPAIR-003` then removed all runtime job DML (E.5c–E.5e, F.1, F.4), introduced the independent `nomi_scanner` principal with a one-time dispatch proof and nonce-bound verdict (C.5a–C.5b, E.5, §11.18), replaced the maintenance direct DML and free audit writer with three audited repair functions (E.8–E.9d, §11.16), and added the full privilege/ownership matrix and negative tests (§11.17, §11.19). The REV6 follow-up corrected the bootstrap claim (the current script does not create `nomi_scanner`/`nomi_operator`; stage 0 is now explicit) and reclassified the enqueue actor UUID as an application-layer assertion rather than DB-authenticated identity (§11.12, §11.18, §11.20). The REV6-2 round then removed the 0008 duplicate columns/CHECKs from C.5a, replaced the pgcrypto nonce with core UUIDv4 values, gated owner transfer on a real business relation with a two-person exception path, tightened the default ACL and added the F.5 deployment re-check, and bound the authorization row to live `nomi_maintenance` membership (§11.16, §11.21). All changes are design documents only. Implementation remains **BLOCKED**: no DDL or migration has been executed, no scanner worker/provider exists, and every test in §10.13, §11.10, §11.19 — including the repair, duplicate-column and fresh-install rows — is **NOT RUN**. Passing static review is not implementation or acceptance.

**Status:** DESIGN REVIEW READY — implementation BLOCKED; all tests NOT RUN.

### 11.12 P1-2 repair — role topology, bootstrap and privilege matrix

**Finding (Workbuddy P1-2).** The previous PART A ended with `REVOKE nomi_maintenance FROM nomi_runtime`. Workbuddy executed it as `nomi_migration` (NOCREATEROLE, no ADMIN OPTION) with the membership both present and absent; both returned `permission denied to revoke role`. The migration would abort at its first statement.

**Repair.** The role mutation is deleted from the migration. PART A now only asserts the topology and aborts if it is wrong. Role creation and membership belong to the bootstrap/role-administrator, which runs before Alembic. The migration never grants or revokes a role, so the migration role does not need CREATEROLE or ADMIN OPTION.

**Bootstrap gap found by REV6 (P1).** The design previously claimed all five roles are created by `backend/scripts/postgres-init-roles.sh`. That is not true for the base: the script (`PR #6 @ 4795a90`, L18–L58) creates `nomi_migration`, `nomi_runtime` and `nomi_maintenance` only. It has no `nomi_scanner` or `nomi_operator` and no credential provisioning for them. A fresh install that runs only the current script would therefore stop at PART A with `required roles missing` — fail-closed, but a deployment gap.

**Required bootstrap effect (run once by a superuser or authorized role administrator before Alembic; `CREATE ROLE` is not idempotent, so the implementation must extend the script or use equivalent guarded statements):**

```sql
-- Already created by the current backend/scripts/postgres-init-roles.sh:
--   nomi_migration, nomi_runtime (LOGIN, password from secret manager)
--   nomi_maintenance (NOLOGIN)
-- NOT created by the current script; must be added by the controlled
-- bootstrap change before this migration:
CREATE ROLE nomi_scanner   LOGIN NOCREATEROLE NOSUPERUSER;  -- secret manager password
CREATE ROLE nomi_operator  LOGIN NOCREATEROLE NOSUPERUSER;  -- secret manager password
-- Only when a prior grant exists; an administrator, never the migration:
REVOKE nomi_maintenance FROM nomi_runtime;
-- Time-bound, administrator-issued break-glass grant (never by the migration):
-- GRANT nomi_maintenance TO nomi_operator;
```

Provisioning ownership and rotation:

| Item | Created by | Credential source / rotation | Revoked by |
|---|---|---|---|
| `nomi_scanner` | DB/role administrator (bootstrap change) | deployment secret manager; rotated by the scanner service owner | administrator, on service retirement or suspicion |
| `nomi_operator` | DB/role administrator (bootstrap change) | human break-glass secret store; rotated after each use window | administrator revokes `nomi_maintenance` membership and `maintenance_authorization.revoked_at` is set |
| `nomi_maintenance` | current script | NOLOGIN, no credential | not revoked; only membership is time-bound |

No password or connection string is written into this document, the repository, migration SQL, or logs. The migration never creates a role, sets a password, or grants/revokes membership; PART A only asserts. The implementation follow-up — extending `postgres-init-roles.sh` or adding a reviewed bootstrap script, plus a fresh-install PG16 test that runs bootstrap → precheck — is **out of scope for this design-only PR and NOT RUN**. Until it ships, a fresh install fails closed at PART A by design.

Privilege matrix:

| Role | LOGIN | CREATEROLE | Member of maintenance | Owns | Used by |
|---|---|---|---|---|---|
| `nomi_migration` | yes | no | no | schema objects, SECURITY DEFINER functions | Alembic / DDL |
| `nomi_runtime` | yes | no | no | nothing | FastAPI |
| `nomi_maintenance` | no | no | n/a | nothing | audited `SET ROLE` only |
| `nomi_scanner` | yes | no | no | nothing | trusted scanner dispatcher/callback service |
| `nomi_operator` | yes | no | time-bound, admin-granted | nothing | human break-glass |

PART A assertions (all fail-closed, before any DDL): all five roles exist; runtime is not a member of maintenance or scanner; scanner is not a member of runtime/maintenance; maintenance is NOLOGIN and scanner is LOGIN; runtime/scanner/operator are not superuser and have no CREATEROLE. If a role is missing or the topology is wrong, the migration stops and the runbook directs the administrator to fix the bootstrap; it does not self-repair.

**Who grants/revokes membership and the window.** Only a database administrator or role administrator with CREATEROLE/ADMIN OPTION (the deployment runbook identity, never `nomi_migration`, never the API, never a repair function) does all of the following:

1. `GRANT nomi_maintenance TO nomi_operator;` for the incident window;
2. `INSERT INTO maintenance_authorization (operator_role, ticket_ref, reason, window_start, window_end, granted_by_role) VALUES ('nomi_operator', :ticket, :reason, now(), now() + interval '2 hours', session_user);`
3. if the repair is an owner transfer with no verifiable business relation, also insert a `maintenance_exception_approval` naming two distinct approvers (neither the operator), the asset, old/new enterprise, ticket and expiry; the repair consumes it once;
4. after the window, `UPDATE maintenance_authorization SET revoked_at = now()` and `REVOKE nomi_maintenance FROM nomi_operator;`
5. verify in `pg_auth_members` that the membership is gone and that an expired/revoked window makes the repair functions raise 42501.

The window row is the database record the repair functions check; membership without an active window fails, and a window without membership fails at `SET ROLE` or at E.9a's `pg_has_role` check. Neither the API nor the scanner can create either row.

**Atomicity (REV6-3).** In PostgreSQL, role membership changes and table writes are transactional, so the administrator MUST perform the grant and the window insert in one transaction, and the revocation and window close in one transaction:

```sql
BEGIN;
GRANT nomi_maintenance TO nomi_operator;
INSERT INTO maintenance_authorization
    (operator_role, ticket_ref, reason, window_start, window_end, granted_by_role)
VALUES ('nomi_operator', :ticket, :reason, now(), now() + interval '2 hours', session_user);
COMMIT;

BEGIN;
UPDATE maintenance_authorization SET revoked_at = now()
WHERE operator_role = 'nomi_operator' AND ticket_ref = :ticket AND revoked_at IS NULL;
REVOKE nomi_maintenance FROM nomi_operator;
COMMIT;
```

If the deployment identity cannot do both in one transaction (e.g., a managed platform separates role administration from SQL), the only permitted fallback is fail-closed ordering: grant membership first, then insert the window; if the insert fails, immediately revoke membership. On revocation, close the window first, then revoke membership; if the revoke fails, leave the window closed and repeat the revoke. E.9a checks both membership and window, so any intermediate state denies repair; a membership without a window cannot be used.

The same transaction rule applies to `maintenance_exception_approval`: the administrator inserts it only from an authenticated approval system, in the same transaction as the corresponding authorization window, and the repair consumes it in the repair transaction. The DB stores the approval binding; it does not authenticate the two humans (see §11.22).

**Residual:** role bootstrap is an external prerequisite. The current repository script creates only three of the five roles; the implementation PR must extend it or add a reviewed bootstrap script, then prove fresh install → PART A passes on PG16. This design provides the required effect, assertions and credential-handling rules only; it does not ship a production credential process. The migration role name remains a template constant (`NOMI_MIGRATION_USER`).

### 11.13 P2-1 repair — deployment order and legacy compatibility

A single migration cannot both install the guards/revokes and keep the legacy runtime path alive. Three ordered stages are mandatory, after a prerequisite stage 0:

- **Stage 0 (prerequisite, outside this design PR):** the controlled bootstrap creates `nomi_scanner` and `nomi_operator` (the current script creates only migration/runtime/maintenance), injects credentials from the secret manager, and runs a fresh-install test that PART A passes. Without stage 0, the migration fails closed with `required roles missing`.

Stage 1 is schema, functions and new-object ACL only. Stage 2 is a DDL-free application/scanner release. Stage 3 is the guard/revoke/cutover migration. Every PART C/D/E/F object belongs to exactly one stage:

| Stage | What is enabled | Code state | Failure if applied early |
|---|---|---|---|
| 1 | every PART C additive object (C.1–C.6), the D.1–D.3 deterministic backfills over pre-existing rows, the PART E objects that do not replace an existing trigger body (E.3a, E.4, E.5, E.5c–E.5e, E.7, E.8, E.9a–E.9d, E.10 function, E.11), and the PART F grants for new objects (F.2, F.3, F.3a, F.3b) | legacy upload and callback still run as `nomi_runtime`; no application code calls the new functions | none — every object is additive or lives on a new table |
| 2 | no DDL (deploy order only) | API creates sessions and calls `nomi_complete_upload_session`/`nomi_enqueue_scan_job`; the trusted scanner service connects as `nomi_scanner`, claims and applies verdicts; product media binds the returned target. The legacy adapter remains the fallback for paths not yet migrated | — |
| 3 | E.1, E.2, the E.3 digest triggers, E.4b, the E.6 function replacement, the E.10 trigger, D.1a interim owner re-backfill, `ck_file_asset_owner_required`, all PART F revokes on pre-existing tables (F.1a/F.1/F.1b), F.4/F.4b, F.5 | the legacy adapter and direct callback writes are removed in the same release | E.1/E.2/E.5a/E.5b/E.6 reject the legacy path (500/42501); the revokes raise 42501 |

Object-level mapping (the active writer at each stage is why the object belongs there):

| Object | Stage | Active caller at that stage | Column / state | Failure if enabled early |
|---|---|---|---|---|
| C.1 `upload_session` (+ indexes) | 1 | none; API from stage 2 | empty table | none |
| C.2 `file_asset.owner_enterprise_id`, FK, index | 1 | D.1 backfill; E.4/E.9b | nullable; populated only where provenance proves one owner | none |
| C.3 version `original_name`/`detected_mime_type` | 1 | D.2; E.4 | nullable | none |
| C.4 `file_asset_version_scan_state` | 1 | D.3; E.4/E.5 | seeded from attachment history | none |
| C.5/C.5a job version binding and lease columns | 1 | legacy adapter + new functions | additive | none |
| C.5b `scan_job_dispatch_proof` | 1 | none; scanner from stage 2 | empty | none |
| C.5c/C.5c2 authorization tables | 1 | E.9 repairs only | empty | none |
| C.5d audit columns | 1 | E.8 | nullable | none |
| C.6 relation target CHECK + 3 unique indexes | 1 | legacy relation inserts (`workbench_files.py:606`, `workbench_product_media.py:354`) | existing rows pass B.5/B.6; both writers insert exactly one target (§9.5) | B.5/B.6 abort before the CHECK |
| D.1 owner backfill | 1 | migration | pre-existing provable rows only | none |
| D.2 version metadata backfill | 1 | migration | one distinct pair per version | B.2 aborts |
| D.3 canonical scan-state backfill | 1 | migration | one distinct status pair per version | B.3 aborts |
| D.1a interim owner re-backfill + preflight | 3 | migration; `LOCK TABLE file_asset IN ACCESS EXCLUSIVE MODE`, then re-backfill + preflight | covers assets created in stages 1–2; lock held to COMMIT | none; it is the repair for them |
| E.1 function + `trg_guard_file_asset_owner` | 3 | SECURITY DEFINER writers | owner always set by E.4/E.9b | legacy INSERT without owner rejected |
| E.2 function + `trg_file_asset_version_immutable` | 3 | E.4/E.9c | versions immutable outside controlled paths | legacy UPDATE/DELETE rejected |
| E.3 digest triggers | 3 | legacy + new writes | legacy writes `sha256`; B.4 proves no NULL gap | legacy INSERT without digest rejected |
| E.3a session guard | 1 | E.4 from stage 2 | intent columns frozen after insert | none |
| E.4 completion | 1 | none; API from stage 2 | asset, version, state, attachment and job in one transaction; owner set | none |
| E.4b revision binding | 3 | legacy callback (does not touch `revision_id`) | NULL → one revision, one-way | legacy UPDATE unaffected |
| E.5 verdict writer | 1 | none; scanner from stage 2 | canonical verdict only | none |
| E.5a/E.5b job guards | 3 | legacy callback inserts/updates jobs | terminal/insert/delete guards | legacy callback rejected |
| E.5c/E.5d/E.5e enqueue/claim/fail | 1 | none; stage 2 | version-scoped key, nonce lease | none |
| E.6 function replacement | 3 | legacy product-image bind until cutover | requires canonical owner and clean/available canonical state | rejects a valid legacy bind: legacy rows have NULL owner and no canonical row in stages 1–2 |
| E.7 reader view | 1 | readers | reads owner/state (NULL before backfill) | none |
| E.8 + E.9a–E.9d | 1 | maintenance | audit + owner/version/state repair | none |
| E.10 function + trigger | 3 | relation writers | shared-target guard | legacy writers verified in §9.5 |
| E.11 membership writers | 1 | none until the membership cutover | writer-function-only ACL | none |
| F.2 maintenance grants | 1 | operators (E.9) | SELECT + repair EXECUTE + membership DELETE | none; required for the stage-3 repair path |
| F.3/F.3a/F.3b scanner/PUBLIC/default ACL | 1 | scanner from stage 2 | scanner has no table privileges; PUBLIC none; default ACL hardened | none |
| F.1a/F.1/F.1b revokes | 3 | — | runtime loses asset/version/job/attachment/membership writes | legacy path 42501 |
| F.4/F.4b/F.5 | 3 | deployment gate | final ACL asserted; every required object must exist | mismatch/false failure |

F.4b and F.5 assert the complete stage-3 state; they are not run against stages 1–2. During stages 1–2 the deployment gate is the new-object subset only (upload_session, dispatch proof, maintenance tables, E.11 writers, function EXECUTE grants, PUBLIC revokes), which is also what F.5b checks.

**Owner CHECK timing (P1 repair).** `ck_file_asset_owner_required` is deliberately not part of stage 1. The legacy adapter (`supplier_attachments.py:405`) inserts `ownership_scope='enterprise_owned'` without `owner_enterprise_id`, so adding the CHECK with the column would make every legacy enterprise upload fail in stages 1–2. The chosen repair is deferred backfill plus constraint, with the interim rows handled explicitly:

1. **Stage 1, D.1:** backfill only pre-existing provable rows; no CHECK. B.1 already aborted the migration if any pre-existing `enterprise_owned` asset did not have exactly one distinct candidate owner.
2. **Stages 1–2:** the legacy adapter may continue to create `enterprise_owned` assets with a NULL owner. These are not ignored: every legacy enterprise upload also writes one projection that carries the enterprise (`supplier_application_attachment` → `supplier_application.enterprise_id`, a relation row → enterprise/factory/product, or `product_image.enterprise_id`), so each interim asset has exactly one candidate in the D.1 candidate set.
3. **Stage 3 preflight (D.1a):** the transaction first takes `LOCK TABLE public.file_asset IN ACCESS EXCLUSIVE MODE`, then re-runs the D.1 deterministic query over all `enterprise_owned` rows, including assets created during stages 1–2. Then assert `count(*) = 0` for `ownership_scope='enterprise_owned' AND owner_enterprise_id IS NULL`. If any row has zero candidates or more than one distinct candidate, the transaction aborts with the count; the operator resolves the row with `nomi_repair_file_asset_owner` (E.9b, a human decision with audit) and retries. No default owner is ever chosen. The lock is taken **before** the UPDATE and held until COMMIT, so no writer can insert between the preflight and the constraint.
4. **Stage 3 constraint:** under the same held lock, `ALTER TABLE file_asset ADD CONSTRAINT ck_file_asset_owner_required ... NOT VALID` followed by `VALIDATE CONSTRAINT`, in the same transaction. The `NOT VALID` + `VALIDATE` split avoids a full-table scan under the ADD lock while still validating every existing row before commit.
5. **Applicant-owned rows** keep `owner_enterprise_id = NULL` at every stage; the CHECK predicate only constrains `ownership_scope='enterprise_owned'`.

**No-write-window proof.** Before stage 3 starts, the deployment gate requires the legacy adapter that inserts `file_asset`/`file_asset_version` directly to be gone. D.1a then takes `ACCESS EXCLUSIVE` on `file_asset` explicitly, before its candidate UPDATE, and holds it through the UPDATE, the unresolved preflight, `ADD CONSTRAINT`, `VALIDATE` and COMMIT. Therefore: (a) a writer that committed before the lock is covered by the D.1a UPDATE and preflight; (b) a writer that arrives after the lock blocks until commit and is then evaluated against the active CHECK; (c) every insert after COMMIT is checked. The only writer that could create a violating `enterprise_owned` row is the legacy adapter, which the gate has removed; if a deployment violates the gate, `VALIDATE` fails closed and the migration rolls back. Because the lock is explicit and precedes the UPDATE, the argument does not rely on the implicit lock taken by `ADD CONSTRAINT` (DB-ARCH-001 Revision 10 P2). A compatibility dual-write (teaching the legacy adapter to set the owner) was rejected for this design because it requires changing the legacy business code outside the migration; if the implementation PR chooses dual-write instead, D.1a and the preflight are still mandatory for rows written by old processes that were in flight or deployed late during stage 3.

Legacy compatibility rules (caller-by-caller matrix: §9.5):

- Stage 1 and 2 keep `nomi_runtime` INSERT on `file_asset`/`file_asset_version` and the legacy application adapter. The E.1/E.2/E.3/E.4b/E.5a/E.5b/E.6/E.10 guards are created or replaced only in stage 3.
- The legacy attachment adapter no longer inserts a job row directly in stage 3; it calls `nomi_enqueue_scan_job`, which computes the same version-scoped idempotency key and validates the version/attachment pair as migration. Existing rows keep their historical attachment-based key; the partial unique index still arbitrates.
- The legacy callback handler must stop writing the job directly. The provider callback terminates at the trusted callback service, which holds the `nomi_scanner` credential; the API runtime must not receive that credential. The service verifies the provider signature/MAC and calls `nomi_apply_scan_verdict` with the nonce from its claim. If the deployment cannot separate the callback service from the API, the design is not satisfied: a runtime credential holder could act as the scanner.
- Emergency handling after stage 3 is forward-only: the reviewed repair functions in E.9 are the only manual write path; this design does not add a trigger-disable or downgrade path.

**Lock impact and deployment preconditions.** `LOCK TABLE file_asset IN ACCESS EXCLUSIVE MODE` is the only table-level lock this step takes, and it is held until COMMIT. It conflicts with every concurrent read and write on `file_asset` (E.4 completion, E.9b repair and legacy readers included), so those statements wait until the migration commits; they do not hold a conflicting lock before the migration acquires its own, and the migration takes no other table lock in this transaction, so a single-table acquisition cannot form a deadlock cycle with application transactions. The cost is the lock duration: candidate UPDATE + unresolved preflight + `ADD CONSTRAINT` + `VALIDATE`, where `VALIDATE` scans the table and therefore grows with table size. Deployment preconditions: (1) the stage-3 application version is live and the legacy adapter is gone; (2) no long-running write transaction on `file_asset` remains (inspect `pg_stat_activity`); (3) run in a controlled migration window, and consider a bounded `lock_timeout` so the migration fails fast instead of queueing behind a stuck writer, then retry. A bounded timeout must not be replaced by a weaker lock, and none of these operational settings relax the backfill, preflight or CHECK.

**Migration-order test matrix (DESIGN ONLY — NOT RUN).** Each row is a required implementation test. None has been executed, and none may run against a production or pre-existing database; only a disposable isolated PostgreSQL 16 instance is permitted, and the test database must carry the `_test` suffix plus the explicit disposable opt-in used by PR #13.

| ID | Stage | Scenario | Expected result |
|---|---|---|---|
| MO-1 | 1 | Legacy enterprise and applicant attachment upload walk the unmodified `supplier_attachments.py` path | both succeed; no trigger/constraint rejection; enterprise asset keeps NULL owner; applicant asset keeps NULL owner |
| MO-2 | 1 | Legacy product-image chain (`workbench_product_media.py` insert + relation) | succeeds; C.6 CHECK passes; the pre-E.6 trigger body still governs (canonical state not required yet) |
| MO-3 | 1 | D.2/D.3 re-run over unchanged data | idempotent: zero rows changed |
| MO-4 | 2 | New session upload: E.4 completion + E.5c enqueue + scanner claim + E.5 verdict, both purposes | asset owner set atomically; canonical state ends clean/available; session consumed exactly once; product-image bind succeeds against canonical state |
| MO-5 | 2 | D.1a candidate query over the MO-1 interim rows | every enterprise-owned interim asset resolves to exactly one candidate; applicant-owned rows are untouched |
| MO-6 | 3 | Fail-closed preflight with an interim `enterprise_owned` asset that has no candidate (or two) | Stage 3 transaction aborts with the count; E.9b repair with authorization+audit resolves it; retry passes |
| MO-7 | 3 | Legacy-style `INSERT INTO file_asset` with `ownership_scope='enterprise_owned'` and NULL owner after cutover | rejected by E.1 and by the CHECK if the trigger is bypassed; no row commits |
| MO-8 | 3 | Applicant-owned asset with NULL owner before and after the CHECK | allowed at every stage; `VALIDATE` succeeds on it |
| MO-9 | 3 | Legacy direct job insert/update and legacy attachment insert after the revokes | 42501 from the grant layer, or the E.5a/E.5b guard error if a grant is restored; F.4b and F.5 pass only with the controlled writers in place |
| MO-10 | 3 | F.4b/F.5 run with one required table or function renamed/dropped | the gate raises the missing-object exception; it must not pass by skipping the object |
| MO-11 | 3 | Two sessions: A runs Stage 3 and pauses after acquiring `LOCK TABLE ... ACCESS EXCLUSIVE`; B attempts a legacy `enterprise_owned` + NULL-owner insert | B blocks while A holds the lock; after A commits, B is rejected by the CHECK / revokes; a NULL-owner row committed before A took the lock is backfilled by D.1a or makes the preflight abort (fail closed). DESIGN ONLY — NOT RUN |

### 11.14 P1-3 repair — upload-session purpose and target binding

**Finding (Workbuddy P1-3).** C.1 had no `purpose`/`product_id`/`model_id`/`variant_id`, and `nomi_complete_upload_session` had no target parameter or check. The design prose promised target ownership validation, but the schema could not bind or enforce it; checking only at E.6 binding is too late because the object is already stored and scanned.

**Repair.** The session row is the authoritative intent:

| Column | Rule |
|---|---|
| `owner_kind` | NOT NULL; `enterprise` requires `owner_enterprise_id` and `created_by_membership_id`; `applicant` requires both NULL |
| `purpose` | NOT NULL; `product_image` or `supplier_application_attachment` |
| `product_id` | required for `product_image`, NULL otherwise; composite FK `(product_id, owner_enterprise_id) → product(id, enterprise_id)` proves enterprise ownership |
| `model_id` | optional for `product_image`; composite FK `(model_id, product_id) → product_model(id, product_id)` |
| `variant_id` | optional; `variant_id` requires `model_id`; composite FK `(variant_id, model_id) → product_variant(id, model_id)` |
| `application_id` | required for `supplier_application_attachment`, NULL otherwise |
| `step_code` / `attachment_category` | required for `supplier_application_attachment`; category `evidence` in phase 1; step in the existing application step domain |

Validation points:

1. **Creation (E.3a):** `nomi_guard_upload_session` branches by purpose. `product_image` requires an active enterprise and an active `owner`/`admin`/`editor` membership for the creator and session enterprise; rejects a product that does not belong to that enterprise; the composite FKs reject a foreign model/variant and a broken hierarchy. `supplier_application_attachment` requires the application to exist and be `draft`/`supplement_required`; for `enterprise_id IS NULL` it requires `owner_kind='applicant'` and the creator to be `applicant_account_id`; otherwise it requires `owner_kind='enterprise'`, the application enterprise, and an active writer membership. The trigger also makes owner/purpose/target/token/intent columns immutable after insert, so a session cannot be retargeted between validation and consumption.
2. **Completion (E.4):** hashes the raw client token inside the function (the stored digest is not a bearer), then re-reads the owner enterprise, product/model/variant or application; re-checks active/editable status, ownership and hierarchy; requires the purpose MIME set; requires the uploader to be the intent creator; holds `FOR SHARE` on the session's membership and enterprise rows so a concurrent revocation cannot interleave; and returns `purpose`, `product_id`, `model_id`, `variant_id`, `application_id`, `attachment_id` and `scan_job_id` to the caller so the bind uses exactly the validated target. For application sessions it inserts the asset (enterprise-owned or applicant-owned), version, canonical `pending` state, attachment projection and scan job atomically; consumption and exact replay are idempotent for the same raw token/account/content while the session is unrevoked and the uploader remains authorized, and replay returns the original job id.
3. **Binding (E.6):** re-checks that the product belongs to the image enterprise, the model belongs to the product, the variant belongs to the model, the asset/version identity and storage key match, and the canonical version is clean/available. It is therefore a third check, not the first. E.10 separately prevents a `product_image` relation from targeting a product outside the asset owner enterprise.
4. **Revision binding (E.4b):** after submit, `revision_id` moves from NULL to exactly one revision of the same application and can never be cleared or rebound; 0019's composite FK provides the same-application proof.

Target ownership matrix:

| Purpose | product_id | model_id | variant_id | application_id | step/category | Allowed |
|---|---|---|---|---|---|---|
| `product_image` | required | optional | requires model_id | must be NULL | must be NULL | yes (enterprise owner) |
| `supplier_application_attachment` | must be NULL | must be NULL | must be NULL | required | required | yes (enterprise or applicant owner) |
| any other purpose | — | — | — | — | — | rejected by CHECK until a forward migration adds its rules |

**Residual:** the session table stores `asset_id` for version replacement; a replacement session keeps the same purpose/target and appends a new version to the owned asset. Replacement is only defined for `product_image`; application sessions always create a new asset/attachment (matching the current API) and E.3a rejects `asset_id` for that purpose.

### 11.15 P2 item-by-item mapping

| P2 item | Old problem | Fix (DDL) | PR #6 evidence |
|---|---|---|---|
| 1. Trigger/revoke deployment order | E.1 INSERT guard and F revokes would break the live legacy upload path | E.1 and F staged rollout; E.1 trigger and `ck_file_asset_owner_required` created only in stage 3, after D.1a re-backfill and preflight (§11.13) | `workbench_files.py:319-337` (runtime legacy insert path); `scanner_callbacks.py:21-199` |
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

**Finding (ChatGPT REV5 spot-check P2).** The design let E.1/E.2 use `current_user = 'nomi_maintenance'` for owner repair and version deletion, but the bootstrap only creates a NOLOGIN role. NOLOGIN alone is not an authorization design; the path by which an operator acquires that identity, and the audit around it, was undefined.

**Finding (ChatGPT REV5-002 P1).** Membership alone is not object privilege. The DDL had no `GRANT ... TO nomi_maintenance`, so `SET ROLE` succeeded but every repair DML failed with permission denied. F.2/E.8 added minimum grants and an audit writer.

**Finding (CLAUDE-PR8-REV5-SECURITY-REPAIR-003 S3/S4).** The REV5-002 repair still gave `nomi_maintenance` direct `UPDATE (owner_enterprise_id)`, `DELETE` on versions and `UPDATE` on scan state, and exposed a freely callable audit writer. An operator could therefore change a row without a corresponding audit row (or write an audit row for something that never happened), the trigger allowlist still accepted `nomi_maintenance` as a writer, and the audit row had no real operator identity, window or ticket. Also, "maintenance" was the actor in the trigger checks even though the human login is `nomi_operator`.

**Design (DDL E.8–E.9d, F.2, F.4):**

- `nomi_maintenance` has **no direct DML** on `file_asset`, `file_asset_version`, `file_asset_version_scan_state` or the audit table. F.2 grants only `USAGE` + `SELECT` (inspection) and `EXECUTE` on three repair functions. F.4 aborts the migration if any table/column write privilege or inherited path remains.
- The E.1/E.2/E.3a/E.5a triggers no longer accept `nomi_maintenance`; they accept only `nomi_migration`. A restored grant therefore still cannot bypass the guard: maintenance writes only through functions owned by `nomi_migration`, where `current_user` is the owner.
- Three repairs replace the direct DML:
  | Function | Target validation | Transition/eligibility |
  |---|---|---|
  | `nomi_repair_file_asset_owner(asset, expected_owner, new_owner, ticket, reason, exception_approval)` | asset exists, `ownership_scope='enterprise_owned'`, current owner equals the reviewed expected owner, new enterprise exists and is active; **default path requires a verifiable old→new relation** (active cooperation, shared active factory, existing asset relation, attachment evidence, or product-image evidence) | new owner must differ and be non-null; optimistic lock prevents repairing a different row than the ticket described. Without a relation, a pre-approved `maintenance_exception_approval` (two distinct approvers, neither the operator, ticket-bound, expiring, single-use) is required and consumed in the same transaction |
  | `nomi_delete_file_asset_version(version, expected_asset, expected_sha256, ticket, reason)` | version exists, asset and digest equal the reviewed values | refuses while any attachment, scan job or product image still references the version; deletes the scan-state row and the version in one transaction |
  | `nomi_repair_scan_state(version, expected_status, expected_availability, new_status, new_availability, evidence_job, ticket, reason)` | version and canonical state exist; current state equals the reviewed pair | narrow table: anything→infected/quarantined; unknown/error/not_scanned/pending→not_scanned/unavailable; unknown/error/not_scanned→pending only with a live job; infected→clean only with a terminal clean evidence job for the same version whose digest matches the version |
- **Mandatory audit in the same transaction.** Each function calls the internal `nomi_write_maintenance_audit`, which inserts the audit row before the function returns. If that insert fails, the exception aborts the repair's transaction; there is no commit without the row. The helper is not callable by any application role (EXECUTE revoked from PUBLIC, runtime, maintenance, operator, scanner — F.4 asserts), so a free-standing "write any audit I like" path does not exist.
- **Real identity, membership and window.** `nomi_require_maintenance_authorization` requires `session_user='nomi_operator'`, an unrevoked `maintenance_authorization` row for that login with `now()` inside `[window_start, window_end)`, the same ticket the repair receives, **and** `pg_has_role(session_user,'nomi_maintenance','SET')`. The membership check closes the case where an authorization row outlives a revoked role membership (including a session that still has SET ROLE active). The audit row stores `actor_db_session_user=session_user` (real login), `actor_db_role=current_user` (the definer that performed the write), `authorization_id`, `exception_approval_id`, `ticket_ref`, and metadata with old/new values and the reason. A missing/expired/revoked window, a mismatched ticket, or revoked membership raises 42501 before any DML.
- **Bootstrap/grant/revoke ownership.** Only a database/role administrator (CREATEROLE/ADMIN OPTION) grants `nomi_maintenance` to `nomi_operator`, inserts the matching `maintenance_authorization` row (`granted_by_role=session_user`), and after the window sets `revoked_at` and revokes membership. The migration asserts runtime is not a member and never performs a grant or revoke; the API/scanner have no access to either object. The runbook verifies both directions after the window (§11.12).
- **Procedure.** Connect as `nomi_operator` with a named `application_name`, `SET ROLE nomi_maintenance`, `SET statement_timeout`, call exactly one repair function with the ticket and reason, verify the returned audit id, `RESET ROLE`, disconnect. Repair scripts are reviewed and stored with the ticket, not improvised in the API.

**Residual:** the operator role and the authorization row are deployment/runbook artifacts; this design defines the authorization, object privileges, transition checks and audit contract, not production identity issuance. The audit table owner can still alter rows; database-level append-only enforcement against the owner would require a separate immutable audit store. Connection/statement logging remains the independent record.

### 11.17 Full privilege and ownership matrix

The matrix below is the complete surface for the objects this design adds or touches. "None" means no grant; `PUBLIC` is always revoked on every `nomi_*` function by the F.3a loop.

| Object | `nomi_runtime` | `nomi_scanner` | `nomi_maintenance` | `nomi_operator` | Owner |
|---|---|---|---|---|---|
| `upload_session` | SELECT, INSERT; UPDATE(`revoked_at`) | none | none | none | `nomi_migration` |
| `file_asset` | UPDATE(`visibility`) | none | SELECT only | none | `nomi_migration` |
| `file_asset_version` | SELECT only (no write) | none | SELECT only | none | `nomi_migration` |
| `file_asset_version_scan_state` | SELECT | none | SELECT only | none | `nomi_migration` |
| `supplier_attachment_scan_job` | **SELECT only** | none | none | none | `nomi_migration` |
| `supplier_application_attachment` | SELECT; column UPDATE(`revision_id`) only after stage 3; INSERT and scan/status columns only via definer functions | none | SELECT (inspection) | none | `nomi_migration` |
| `file_asset_relation` | SELECT/INSERT/UPDATE/DELETE (business table); every write is filtered by E.10 target/owner guard | none | SELECT (inspection) | none | `nomi_migration` |
| `scan_job_dispatch_proof` | **none** | **none** (read/write only inside definer functions) | none | none | `nomi_migration` |
| `maintenance_authorization` | none | none | none | none (administrator writes it) | `nomi_migration` |
| `maintenance_exception_approval` | none | none | none | none (administrator writes it) | `nomi_migration` |
| `platform_audit_event` | SELECT/INSERT; UPDATE/DELETE revoked | none | **none** (no INSERT/UPDATE/DELETE) | none | `nomi_migration` |
| `nomi_complete_upload_session` | EXECUTE | none | none | none | `nomi_migration`, `search_path=pg_catalog,public` |
| `nomi_enqueue_scan_job` | EXECUTE | none | none | none | same |
| `nomi_claim_scan_jobs` | **none** | EXECUTE | none | none | same |
| `nomi_apply_scan_verdict` | **none** | EXECUTE | none | none | same |
| `nomi_fail_scan_dispatch` | **none** | EXECUTE | none | none | same |
| `nomi_repair_file_asset_owner` | none | none | EXECUTE | none (via SET ROLE) | same |
| `nomi_delete_file_asset_version` | none | none | EXECUTE | none (via SET ROLE) | same |
| `nomi_repair_scan_state` | none | none | EXECUTE | none (via SET ROLE) | same |
| `nomi_write_maintenance_audit` | none | none | **none** | none | same |
| `nomi_require_maintenance_authorization` | none | none | **none** | none | same |
| trigger functions E.1/E.2/E.3/E.3a/E.4b/E.5a/E.5b/E.6/E.10 | none (trigger execution needs no EXECUTE) | none | none | none | `nomi_migration` |

Ownership and bypass notes:

- Every guarded table is owned by `nomi_migration`; F.4 aborts if any is owned by runtime/scanner/maintenance/operator. A table owner can `ALTER TABLE ... DISABLE TRIGGER` or `session_replication_role=replica`; no application role is an owner and none is superuser (PART A), so trigger bypass requires the migration/DBA identity and is therefore itself an auditable administrative act, not an API path.
- Every SECURITY DEFINER function is owned by `nomi_migration` and fixes `search_path=pg_catalog, public`; F.4 aborts otherwise. The migration executor is `nomi_migration` (LOGIN, NOCREATEROLE, no ADMIN OPTION, no superuser); it owns tables and functions but the migration does not grant itself extra capabilities.
- `nomi_operator` owns nothing. Its only power is the time-bound `nomi_maintenance` membership plus the authorization window; it cannot read proof, jobs, authorization rows or audit directly. E.9a also verifies the membership still exists (`pg_has_role(session_user,'nomi_maintenance','SET')`), so a stale session or a leftover window fails.
- Default privileges are not relied on. PR #6 `93bf5e6` already changed the init script to a SELECT-only default ACL and replaced `grant_runtime_role.sql` with an object allowlist; F.3b re-asserts SELECT-only DML-free defaults at the database level, and every new table is still granted explicitly. F.4 proves the effective privileges at migration time; F.5 re-runs the critical checks after migration and after any grant/role script, and blocks deployment on regression.

### 11.18 Scanner claim/verdict trust boundary

**Problem.** Before this repair, runtime held column-level `UPDATE` on the job table and `EXECUTE` on `nomi_apply_scan_verdict`; there was no job INSERT/DELETE revoke and no proof that a callback corresponded to a dispatch. A runtime-credential holder (or an API bug) could insert a job, mark it submitted with a lease, and call the verdict function to obtain `clean`. The DB could not tell the legitimate callback from the forged one.

**Design.**

| Step | Principal | DDL | What the database proves |
|---|---|---|---|
| Enqueue | API runtime | `nomi_enqueue_scan_job(version, attachment, provider, asserted_actor, attempt)` (EXECUTE runtime) | version exists, attachment (if any) belongs to it and matches the digest, the **asserted** actor has active writer membership, idempotency key is version-scoped, no duplicate active job; returns an existing job instead of creating one. The actor is an app-layer assertion; the DB cannot authenticate it (see Honest limits). |
| Claim | scanner service | `nomi_claim_scan_jobs` (EXECUTE scanner only) | login is `nomi_scanner`; job is queued/dispatch-error or its lease expired; row locked `SKIP LOCKED`; old proof invalidated; a 64-hex nonce from two core `gen_random_uuid()` values (no pgcrypto) is issued; hash stored; lease 15 min; dispatch attempt incremented |
| Deliver | scanner → provider | none | provider authenticity is **outside** the DB; the trusted callback service verifies the provider signature/MAC with its own secret |
| Verdict | scanner service | `nomi_apply_scan_verdict(..., nonce)` (EXECUTE scanner only) | login is `nomi_scanner`; job is submitted with a live lease; exactly one active proof; nonce hash matches; proof not expired/consumed/invalidated; provider/event/digest match; infected terminal rule; proof consumed in the same transaction as the verdict |
| Failure | scanner service | `nomi_fail_scan_dispatch` (EXECUTE scanner only) | same login/proof checks; job→error, nonce burned, next claim creates a new attempt |

The scanner service must persist `(job_id → nonce)` in its own durable store *before* handing the job to the provider, and drop it after a terminal verdict or dispatch failure. Losing that state is safe: the job's lease expires or the proof is invalidated by the next claim, and the callback then fails 42501 instead of writing a verdict; the version stays pending and is rescanned under a new nonce.

**Honest limits.**

- The database does **not** authenticate the external provider. Provider HMAC/signature, timestamp skew and replay windows belong to the trusted callback service. If that service is deployed inside the same process/credential boundary as the API runtime, the separation is not achieved; the design requires a distinct service identity and secret store. The DDL cannot enforce process separation.
- A holder of the `nomi_scanner` credential is indistinguishable from the scanner at the DB layer and can claim jobs and submit verdicts for jobs it claimed. Containment is credential management (secret store, rotation, network policy), not SQL. This file does not claim otherwise.
- A holder of the `nomi_runtime` credential cannot: insert/update/delete jobs, set submitted/lease, read proof rows, call claim/verdict/fail, or read the proof table. It can call `nomi_enqueue_scan_job`, which only creates a queued job for a version whose asserted actor has a writer membership; that produces a scan, not a clean verdict.
- **Enqueue actor is an application-layer assertion, not DB authentication.** `nomi_enqueue_scan_job` receives `p_asserted_actor_account_id` from the API. PostgreSQL can only check that the UUID belongs to an active writer of the version owner or application enterprise; it cannot prove the UUID is the authenticated HTTP principal, because the shared `nomi_runtime` login cannot attest it. A compromised runtime credential can pass any writer UUID. The check limits accidental cross-tenant enqueue by a correct caller; it is not a defense against a compromised runtime. DB-level actor proof would require a separate enqueue service identity or a runtime-unforgeable signed assertion; that is a phase-2 residual, and this design does not claim it.
- The proof is one-time and per-dispatch. A late callback after a reclaim, or a second callback racing the first, fails closed (`FOR UPDATE` + unique active proof + 42501), and G.4 surfaces abandoned/consumed-proof drift for review.

### 11.19 REV5-003 negative tests (all NOT RUN)

| # | Test | Expected |
|---|---|---|
| 1 | runtime `INSERT` into `supplier_attachment_scan_job` | 42501 (privilege); after a deliberate re-grant, E.5b 42501 |
| 2 | runtime `DELETE` from the job table | 42501; after re-grant, E.5b 42501; row remains |
| 3 | runtime `UPDATE` job to `submitted`/set lease | 42501; no column grant; after re-grant E.5a/E.5d-only design still has no runtime code path |
| 4 | runtime `UPDATE` a terminal job to error/queued | 42501; after re-grant E.5a 42501 |
| 5 | F.4 run with a restored `INSERT`/`UPDATE`/`DELETE`, a column grant, or runtime joined to scanner | migration aborts with the specific exception |
| 6 | runtime `EXECUTE nomi_claim_scan_jobs` / `nomi_apply_scan_verdict` / `nomi_fail_scan_dispatch` | 42501 |
| 7 | scanner claims 2 jobs; uses nonce A on job B | 42501; both jobs unchanged |
| 8 | scanner verdict without nonce / wrong nonce | 42501 |
| 9 | scanner verdict after proof expiry / after reclaim invalidated it | 42501; job unchanged |
| 10 | scanner exact replay of a committed verdict | idempotent success, no second write |
| 11 | scanner same event id, different body | exception/409 |
| 12 | scanner `nomi_fail_scan_dispatch` burns nonce; next claim succeeds with a new nonce | error → submitted; old nonce 42501 |
| 13 | runtime reads `scan_job_dispatch_proof` | 42501 |
| 14 | maintenance direct owner/version/scan-state DML | 42501; triggers allow only `nomi_migration` |
| 15 | maintenance repair with no window / expired window / revoked window / wrong ticket | 42501 before DML |
| 16 | maintenance repair with a stale expected owner/state | exception; no change |
| 17 | `nomi_delete_file_asset_version` on a referenced version | exception naming attachment/job/image counts; nothing deleted |
| 18 | `nomi_repair_scan_state` infected→clean with no clean evidence job / wrong digest | exception; no change |
| 19 | `nomi_repair_scan_state` clean with a genuinely clean evidence job | state clean/available, `last_scan_job_id` set, one audit row |
| 20 | force the audit insert to fail (e.g. audit trigger raises) and run each repair | repair DML rolls back; no partial state |
| 21 | maintenance calls `nomi_write_maintenance_audit` directly | 42501 |
| 22 | audit row content after a successful repair | `actor_type='maintenance_operator'`, `actor_db_session_user='nomi_operator'`, `authorization_id`, `ticket_ref`, old/new values, reason |
| 23 | administrator revokes membership and window; operator retries | `SET ROLE` fails or repair 42501 |
| 24 | runtime enqueues with an asserted actor UUID that has no writer membership | 42501; no job (DB consistency check) |
| 25 | runtime passes another tenant writer's UUID (known to the runtime) | function **accepts**; classified as an API-authorization test, not a DB privilege rejection; no report may claim DB rejected it |
| 26 | runtime enqueues the same (version, provider, attempt) twice | second call returns the existing job, `job_created=false`; no duplicate |
| 27 | raw unmodified DDL on the real 0024 / 104-table baseline with `ON_ERROR_STOP=1` | must pass; C.5a must not re-add `dispatch_attempts`/`lease_expires_at`/`last_dispatch_error` or duplicate 0008 CHECKs |
| 28 | claim on stock PG16 without pgcrypto | succeeds; no `CREATE EXTENSION` needed (nonce from two core `gen_random_uuid()` values) |
| 29 | owner repair old→new with no business relation and no exception | raises; no change |
| 30 | owner repair with a valid two-person exception approval | succeeds once, consumes the approval, audit has `relation_evidence='exception_approval'`, both approvers, ticket |
| 31 | exception approval: operator is one of the approvers / expired / reused / asset-from-to-ticket mismatch | raises; no change |
| 32 | owner repair with a real relation and an exception id supplied | raises (`exception approval is not applicable`) |
| 33 | administrator revokes `nomi_maintenance` membership but leaves the authorization row unrevoked; operator retries in an existing session | 42501 from `pg_has_role(session_user,'nomi_maintenance','SET')` |
| 34 | re-run the legacy `grant_runtime_role.sql` / restore default DML after migration, then run F.5 | F.5 raises; deployment blocked |
| 35 | exception approval with two identical subjects / requester equals an approver / requested_by_role is another operator | CHECK or repair 42501; no change |
| 36 | F.4b with a deliberately added REFERENCES/TRIGGER/column UPDATE or function EXECUTE for any app role | migration aborts naming the role/table/privilege tuple |
| 37 | grant membership then window insert fails (simulated), and window close then revoke fails | fallback leaves no usable state; E.9a denies repair in both partial states |
| 38 | product-image bind inserts `file_asset_relation(relation_type='product_image', product_id=own product)` | succeeds under C.6 + E.10 |
| 39 | relation insert to another enterprise's enterprise/factory/product target (all three types) | E.10 raises; no relation row |
| 40 | relation insert with an unknown/omitted relation_type or two targets | C.6 CHECK raises; no row |
| 41 | product_image session created by a non-writer, or with product outside the owner enterprise | E.3a raises; no session |
| 42 | new_supplier (enterprise_id NULL) attachment session by the applicant: create + complete | applicant-owned asset/version, canonical pending, attachment `pending_validation/pending`, queued job with attachment id; session consumed |
| 43 | existing enterprise application attachment session by an active writer | enterprise-owned asset/version, same projection/job, session consumed |
| 44 | application attachment session by an unrelated account or a viewer membership | E.3a raises (applicant must match; enterprise requires writer); no session |
| 45 | application submits between session creation and completion | E.4 raises `application is no longer editable`; no asset/version/state/projection/job; session remains unconsumed and can be revoked |
| 46 | exact replay of a consumed session (same account, digest, size, MIME, name) | returns the original asset/version/attachment ids; counts unchanged |
| 47 | replay with different account or content fingerprint | raises `already consumed`; no new rows |
| 48 | stage 3: runtime INSERT attachment / UPDATE `scan_status` / DELETE attachment | 42501 |
| 49 | stage 3: submit path sets `revision_id` NULL→same-application revision | succeeds; clear or rebind and another-application revision raise (E.4b/0019) |
| 50 | completion forced to fail after the asset insert (invalid step or duplicate job) | transaction rolls back; no asset/version/state/projection/job; session unconsumed |
| 51 | product detail read for a canonical clean/available version with no attachment row after cutover | image is visible; legacy join no longer gates visibility |
| 52 | `upload_session` CHECK/E.3a matrix (owner_kind, purpose, product/application target combinations) | only the two documented purpose shapes are accepted |

**Status:** all rows NOT RUN. No database was connected; no DDL, Alembic revision or scanner service exists.

### 11.20 REV6 repair — bootstrap gap and enqueue actor boundary

**Finding P1 (bootstrap gap).** The design said `nomi_scanner` and `nomi_operator` are created by `backend/scripts/postgres-init-roles.sh`, but the PR #6 script creates only `nomi_migration`, `nomi_runtime`, `nomi_maintenance`. A fresh install running only the current script would stop at PART A.

**Repair.** The DDL comment and §11.12 now state the two-source reality explicitly: the current script creates three roles; the other two are **not** created and must be added by a controlled bootstrap change before the migration. The design defines who creates/rotates/revokes each role, requires credentials from the secret manager (never SQL/repo/logs), and keeps the migration assertion-only. PART A failing closed on a fresh install is documented as the intended gate until the bootstrap change ships. The implementation follow-up — extend the script or add an equivalent reviewed bootstrap, plus a fresh-install PG16 test `bootstrap → precheck passes` — is out of scope for this design-only PR and **NOT RUN**. No file in PR #6 is modified.

**Finding P2 (enqueue actor).** `nomi_enqueue_scan_job(p_actor_account_id)` looked up membership for a caller-supplied UUID, and the comment claimed a runtime credential could not enqueue for another tenant. That claim was false: the shared `nomi_runtime` login cannot attest the HTTP principal, so a compromised runtime can pass any writer UUID.

**Repair.** The parameter is renamed `p_asserted_actor_account_id`; the DDL comment, §11.18 and the test matrix now classify the membership lookup as an **application-layer assertion**, not database authentication. The API must pass its already-authenticated principal; the DB check only catches an inconsistent or non-writer UUID. Test #25 explicitly expects the function to **accept** another tenant's writer UUID and is classified as an API-authorization test, so no report can cite it as a DB rejection. DB-level actor proof (separate enqueue service identity or a runtime-unforgeable signed assertion) is recorded as a phase-2 residual, not claimed. The scanner nonce boundary is unchanged and remains the mechanism that prevents a forged clean verdict.

**Status:** design-only; both findings are corrected in the two PR #8 documents. All PG16/HTTP/E2E tests remain NOT RUN.

### 11.21 REV6 二次修复 — 迁移可执行性、权限回流与 repair 边界

**P1-1 / P2-2 — C.5a 与 0008 重复。** `0008_scan_dispatch_leases.py` 已经创建 `dispatch_attempts`、`lease_expires_at`、`last_dispatch_error`，并建立 `ck_supplier_scan_job_submitted_lease`（submitted 必须有 lease，其他状态必须为 NULL）和 `ck_supplier_scan_job_dispatch_attempts`。C.5a 旧稿再次无条件 ADD 三列并新增语义冲突的 lease CHECK，真实 0024 基线会在第 753 行失败。修复：C.5a 只新增 `policy_code` 与 `claimed_by`；保留并复用 0008 的列与约束，不 DROP、不替换。claim 写 submitted+lease，fail/terminal 写 NULL lease，均符合旧约束。实施迁移必须在真实 0024 / 104 表基线上运行**原始未手工修补 DDL** 且 `ON_ERROR_STOP=1`；本轮未运行（NOT RUN）。

**P1-2 — pgcrypto 依赖。** `nomi_claim_scan_jobs` 旧稿使用 `gen_random_bytes(32)`（pgcrypto），stock PG16 会报函数不存在并回滚。修复：nonce 改为两个核心 `gen_random_uuid()` 拼接（64 hex，约 244 位随机），不依赖任何扩展；verdict 的 64-hex 校验不变。测试 #28 覆盖无 pgcrypto 的 claim；本轮未运行（NOT RUN）。

**P2-1 — 既有 grant 脚本/default privileges 回流。** PR #6 的 `postgres-init-roles.sh` 对 migration 未来创建的表默认授予 runtime SELECT/INSERT/UPDATE/DELETE；`grant_runtime_role.sql` 又对 ALL TABLES 授全量 DML。PART F 的 REVOKE/F.4 只在迁移当时有效，重跑脚本会静默恢复写权。修复：
- F.3b 在迁移内收紧 default privileges：撤销 runtime 对未来表的 INSERT/UPDATE/DELETE/TRUNCATE，仅保留 SELECT；未来表必须逐对象显式授权。
- F.5 是部署门禁 DO block，在迁移后以及**任何** grant/role 脚本执行后重跑，检查 job/asset/version/scan-state 与 default ACL；失败即阻断部署。
- 实施 follow-up：将 `grant_runtime_role.sql` 改为对象 allowlist（或废弃），并把 F.5 纳入部署验收。该脚本不在 PR #8 内，本轮未修改、未运行（NOT RUN）。
- F.4 同时补齐 operator 无直接表权限、runtime/scanner 不可读 proof/authorization 表、scanner/maintenance 无 TRUNCATE。

**P2-3 — 授权行与 membership 绑定。** E.9a 增加 `pg_has_role(session_user,'nomi_maintenance','SET')`。仅撤销 authorization 行或仅撤销 membership 都不够；两者都必须由管理员处理。这也覆盖“成员已撤销但旧会话仍持有 SET ROLE”的情况。测试 #33 覆盖。

**P2 — owner repair 跨无关企业。** E.9b 默认要求旧/新企业之间存在可验证关系：active cooperation、共享 active factory、资产已有的 enterprise relation、附件所属申请企业、或产品图片所属产品企业。没有关系时必须提供预建的 `maintenance_exception_approval`：绑定 asset/from/to/ticket，两名不同审批人（都不是 operator），有过期时间，单次消费；修复函数在同一事务消费并写入审计（`relation_evidence='exception_approval'`、两名审批人、ticket、旧/新 owner）。有关系时若仍传 exception id 则拒绝。测试 #29–#32 覆盖。

**P3 记录（本轮不实现）：** callback timestamp 新鲜度、拒绝路径的 denied 审计（同事务 RAISE 无法保留，需连接日志或独立审计通道）、scanner 实例级 `claimed_by` 标识。均在文档中保留为后续改进，不宣称已实现。

**Status:** 设计层修复；PR #8 仍 Open / Draft / BLOCKED。所有 PG16/HTTP/E2E 测试 NOT RUN。

### 11.22 Exception approver identity boundary

`maintenance_exception_approval` now records three distinct subjects (`requested_by_subject`, `approved_by_subject`, `second_approver_subject`), their database role names, `approval_source` and `approval_reference`, in addition to asset/from/to/ticket/expiry/single-use. The repair function additionally requires `requested_by_role = session_user` and rejects an approval where either approver role equals the operator.

**What the database proves:** two distinct approver identities were recorded, neither is the executing database login, the request names the executing operator, the binding matches asset/old/new enterprise/ticket, it is unexpired and unconsumed, and it is consumed in the same transaction as the repair + audit.

**What the database does NOT prove:** that the two subject strings correspond to two real, independent humans. The table is written only by the administrator/DBA identity from an authenticated approval system (ticket/change-management), not by the API, scanner, operator or a repair function. Human authentication, separation-of-duties and anti-collusion are properties of that approval system and its audit. If DB-level proof is required, the approval system must supply a signed approval artifact whose key the administrator verifies out of band; that integration is out of scope and is not claimed.

**Who can do what:**

| Action | Allowed identity | Not allowed |
|---|---|---|
| Insert authorization window / exception approval | DB/role administrator from the authenticated approval system | migration, API runtime, scanner, operator, repair functions |
| Approve (named as approver) | authenticated human recorded as subject; must differ from requester and from the second approver | the executing operator; the same subject twice |
| Consume | the repair function, exactly once, in the repair transaction | any application role, manual SQL |
| Revoke | administrator closes `revoked_at` / `consumed_at`; membership revoke in the same transaction | API/scanner/operator |

Tests #29–#32 and #35 cover the binding, self-approval, reuse, mismatch and subject-distinctness cases. All are NOT RUN.

### 11.23 Machine-checked ACL matrix

F.4b turns the §11.17 matrix into an executable check with explicit coverage:

- every protected table × `{runtime, scanner, maintenance, operator}` × `{SELECT, INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER}`;
- every protected table column × every role × `{SELECT, INSERT, UPDATE, REFERENCES}` (the column-level privilege set), with the table-level expected value reused so a table grant cannot hide a missing column grant;
- EXECUTE on every `nomi_*` function per role;
- PUBLIC table ACLs (`pg_class.relacl`), PUBLIC column ACLs (`pg_attribute.attacl`) and PUBLIC EXECUTE on every `nomi_*` function.

The comment now states the exact coverage and its limits (it does not enumerate owner-implicit rights, and a new application role must be added to the `roles` array). This closes the "partial spot-check" gap: a future grant that is not in the allowlist aborts the migration with the exact role/table/column/privilege tuple.

F.5a is the post-grant deployment gate for `upload_session`; it runs inside `db-grants`, so a failure prevents the API from starting. **Status:** design checks only; PG16 execution is NOT RUN.

### 11.24 Revision 5 (REV7) — cross-module attachment and relation contract

**Task:** `CLAUDE-PR8-REV6-P1-P2-REPAIR-004`; reviews OWN-013 INT-3 (caller matrix gaps) and OWN-014 P1-1/P1-2/P2.
**Baseline at the time of this section (historical, superseded by the Revision 5 addendum):** PR #8 branch rebased onto PR #6 HEAD `93bf5e616b611f8b0d806a40eb545a4282ca3737`; PR #6 base / PR #2 HEAD `a58d424637d867a5e0cc77ff6b8e08c51d610390`; migration chain still ends at `0024_file_visibility_shared`.

**Evidence refresh.** OWN-013 noted that the revision-4 text cited PR #6 `569ea27` while the actual base had moved. `git diff --name-only 569ea27..93bf5e6` returns only `.github/workflows/{compose-ci,database-schema}.yml`, `backend/scripts/{grant_runtime_role.sql,postgres-init-roles.sh}`, `docker-compose.yml`, `docs/deployment/DATABASE_ROLES_V1.md` and `docs/product/PAGE_API_DATA_MATRIX_V1.md`. No file under `backend/app`, `backend/alembic` or `backend/tests` changed, so every API/migration line reference in this document still resolves. The role-script and default-ACL statements were updated to the hardened `93bf5e6` behavior (§11.17, DDL F.3b).

**R7-1 — relation type `product_image` (OWN-014 P1-1).** PR #2's `workbench_product_media.py:337-358` inserts `file_asset_relation(file_asset_id, relation_type='product_image', product_id)`. The revision-4 C.6 CHECK accepted only `enterprise_document`, `factory_document` and `product_document`, so adding it would have broken every product-image bind. Revision 5 adds `product_image` as a first-class target type with `product_id` only. The API, its read/delete paths and the historical rows keep the existing value; no data mapping is needed.

**R7-2 — relation target/owner guard (OWN-014 P2).** C.6 constrains the shape but not the tenant. E.10 (`nomi_validate_file_asset_relation_target`) derives the target enterprise — relation enterprise; active `enterprise_factory_relation` for a factory; `product.enterprise_id` for product document/image — and requires it to equal `file_asset.owner_enterprise_id` on every insert/update. API prechecks remain, but the tenant invariant now survives a compromised or buggy runtime. It never widens sharing: shared access stays an explicit cooperation/factory reader path.

**R7-3 — generic supplier application attachment completion (OWN-014 P1-2).** Stage 3 previously revoked runtime direct writes to `file_asset`/`file_asset_version`/scan job while the only completion function accepted `purpose='product_image'`; the generic `supplier_attachments.py` upload path would have had no controlled write path for PDF/JPEG/PNG evidence, including applicant-owned `new_supplier` uploads. Revision 5:

| Change | Detail |
|---|---|
| `upload_session` | shared table with `owner_kind` enterprise/applicant; purpose product_image or supplier_application_attachment; application/step/category target for the latter; owner enterprise is NULL for applicant-owned sessions |
| E.3a | purpose branch validates writer membership for enterprise sessions, applicant-account equality for enterprise-less applications, editable application status, MIME set and immutable intent |
| E.4 | one completion function for both purposes; takes the raw client token and hashes it in-function, inserts asset (`enterprise_owned` or `applicant_owned`), version, canonical `pending`, attachment projection, version-bound scan job and session consumption in the caller transaction; requires the membership/enterprise rows `FOR SHARE`; re-validates the application at consumption; exact replay returns the same ids including `scan_job_id` only while unrevoked/authorized (§11.26) |
| E.4b | `revision_id` may only move NULL → one same-application revision; never cleared or rebound |
| F.1a | stage-3 revoke of runtime INSERT/DELETE and all UPDATE except `revision_id` on the attachment projection |
| F.5a | post-grant deployment gate re-checks the upload_session allowlist (SELECT/INSERT/UPDATE(revoked_at)); failure blocks API startup |
| Phase D2 / `0035`–`0036` | API and callback cut over in the same release as the permission revoke; no window where the old path is denied and no new path exists |

Uploader identity: the completion function requires the raw-token presenter to equal `created_by_account_id`, matching the shipped upload endpoint (`supplier_attachments.py:305-307`). The stored `token_hash` is a digest, not a bearer (§11.25). Enterprise sessions additionally require a live writer membership; applicant sessions require the application's `applicant_account_id`. The database still cannot prove that the account is a real person; that remains the authentication system's property.

**R7-4 — caller matrix and projection drift (OWN-013 INT-3).** §10.10 now has explicit rows for: attachment intent creation, attachment upload completion, supplier submit/revision binding (`supplier_applications.py:406`, `:465-472`), product-image bind relation insert, product detail aggregation (`workbench_products.py:632-667`), platform review attachment reads (`platform_supplier_attachments.py:98-148`) and relation create/delete (`workbench_files.py:515-628`). Product detail aggregation currently gates visibility on a legacy attachment `scan_status='clean'`; the target join uses `file_asset_version_scan_state` and keeps the attachment join only for metadata during the compatibility window. That drift is now classified, not silently inherited.

**Ordering constraints.**

1. C.6 and E.10 depend on the deterministic owner backfill D.1; any asset with multiple candidate owners still blocks the migration rather than being assigned one silently.
2. E.10 ships with the relation migration (`0031`), before any runtime can insert a relation.
3. E.4b and F.1a ship in the stage-3 release, after the API uses the completion function and the callback uses the scanner function. The submission path needs only the `revision_id` column grant.
4. The product-image bind keeps working across all stages: readiness comes from canonical state, and the relation target stays `product_image`.

**Test status.** New PostgreSQL/API tests #38–#52 are design-only and **NOT RUN**. No database was connected, no DDL or Alembic revision was executed, and no API/E2E test was run for this revision. What must be proven by the reviewer's PG16 run: C.6 accepts `product_image` and rejects every other shape; E.10 rejects cross-tenant targets for all three target types; both completion purposes create the expected rows atomically; replay is idempotent; stage-3 grants reject direct attachment writes but allow the submit binding; the product detail read works with no attachment row after cutover.

**Residual boundaries.** (a) The scanner worker/provider is still not implemented (§10.9); (b) storage objects published before a failed DB transaction are reconciled by the conservative storage scan described in Phase E, not by the database; (c) DB-level applicant identity is an account UUID, not proof of a person; (d) the product detail reader SQL change is an implementation step (`0034`/Phase D), not included in this design PR.

**Status:** design addressed; PR #8 remains Open / Draft / BLOCKED. All tests NOT RUN.

### 11.25 Upload-session token capability and replay contract (OWN-018)

**Finding.** The revision-5 session stored `token_hash` and the completion function accepted that hash as its lookup value. Runtime also had SELECT on `upload_session`. Anyone able to read the table could therefore present the stored hash as a bearer capability and consume another account's session. The shared `nomi_runtime` login cannot authenticate an end user, so `p_account_id` alone is not an identity proof.

**Repair — token capability (option A).**

1. `nomi_complete_upload_session` takes `p_raw_token text`, validates its format (`^[A-Za-z0-9_-]{20,200}$`) and computes `sha256(convert_to(raw_token,'UTF8'))` **inside** the SECURITY DEFINER function. Only the digest is compared with `upload_session.token_hash`.
2. The stored hash is never accepted as a token: presenting the hash makes the function hash it a second time, which does not match. Reading `upload_session` (runtime has SELECT) no longer grants consumption.
3. The raw token is supplied by the client on the upload request, is never persisted, never returned by any function and must not be logged. The application must use parameter binding (PostgreSQL logs bind parameters as placeholders); deployments must not enable logging modes that capture parameter values, and the API must not log the token header.
4. Grants do not change: runtime keeps SELECT/INSERT/UPDATE(revoked_at) because it must create sessions and read the intent before storing the object. F.4b/F.5 verify that surface. If a future revision also revokes column SELECT on `token_hash`, the API must switch session lookup to a minimal SECURITY DEFINER function; that is not required for this fix and is explicitly not claimed.

**Threat model (what the database proves and does not).**

| Scenario | Result |
|---|---|
| Runtime credential can read `upload_session` but not the raw client token | Cannot consume another account's session; hash is not a bearer |
| Caller passes a wrong/consumed/revoked/expired token | Rejected; no rows created |
| Caller passes the correct raw token but another `p_account_id` | Rejected (`created_by_account_id` mismatch) |
| Fully compromised runtime that can read the incoming HTTP token | Can consume the session as its owner; the database cannot distinguish this from the legitimate API. Mitigation is runtime isolation, secret handling and audit, not this schema |
| Malicious DB role able to SET ROLE to `nomi_runtime` | Same as a runtime compromise; role membership is checked by PART A and the grant script |
| Raw token in PostgreSQL logs | Prevented by parameter binding and log configuration, not by the database schema; documented as a deployment gate |

`p_account_id` remains an **application-layer assertion**, not authentication. The database proves only that the value equals the session's `created_by_account_id` and, for enterprise sessions, that account has an active writer membership. This boundary is stated in §11.18 and must not be presented as DB-authenticated end-user identity.

**Repair — replay job id (P2).** `upload_session` gains `consumed_scan_job_id`, set in the same transaction as the job insert. The consumed CHECK requires it when `consumed_at` is set. Exact replay returns the original job id; first completion returns the newly created id. A caller may therefore rely on `scan_job_id` being non-NULL for both first completion and exact replay. No API path may treat NULL as "no scan job".

**Negative test matrix (all NOT RUN).**

| # | Test | Expected |
|---|---|---|
| 53 | raw token correct + bound account + matching content | success; one asset/version/attachment (when applicable)/job |
| 54 | stored `token_hash` passed as `p_raw_token` | `upload session not found`; no rows |
| 55 | runtime SELECTs `token_hash`, then calls completion with that value | rejected; cannot consume another account's session |
| 56 | exact replay after success | same asset/version/job/attachment ids; `scan_job_id` non-NULL; counts unchanged |
| 57 | wrong account with the correct raw token | rejected; no rows |
| 58 | concurrent two completions with the same raw token | one session consumption; at most one asset/version/attachment/job set (second sees consumed or replays) |
| 59 | token value appears in database logs (configuration probe) | must not appear; parameter binding + log config verified, else deployment blocked |
| 60 | runtime INSERT/UPDATE/DELETE/TRUNCATE matrix after grant script (PR #6 67a7c51 + F.5a) | exactly SELECT/INSERT/UPDATE(revoked_at); all else 42501 |

**Status:** design addressed; PG16/API/E2E NOT RUN. The DDL parses statically, but no migration was executed for this revision.

### 11.26 Upload completion vs membership revocation (OWN-019)

**Finding (CHATGPT-OWN-019, P2).** Revision 5 checked "the uploader is still an active writer" with an unlocked `EXISTS`/`SELECT` in both the creation trigger (E.3a) and the completion function (E.4). Another transaction could revoke the membership, downgrade `owner/admin/editor` to `viewer`, or suspend the enterprise between that read and the inserts, and commit first. The database then had no defined linearization order: completion could succeed using an authorization snapshot that was already stale, after the revocation had committed. The same unlocked read existed in the consumed-session replay branch, which returned the original ids before re-checking membership at all.

**Policy.**

1. **Creation (E.3a)** locks the enterprise row (`FOR SHARE`) and then the exact membership row recorded in the new session (`created_by_membership_id`, `FOR SHARE`), then validates status/role under the locks. A revocation that committed earlier is visible and rejects the session; one that arrives while the insert transaction holds the share lock waits for the (short) creation transaction. The application status read in E.3a stays unlocked and advisory; E.4's `FOR SHARE` application re-read is authoritative.
2. **Completion (E.4)** locks the session row `FOR UPDATE` first, then the enterprise row and the membership row `FOR SHARE`, then re-validates. If completion gets the share lock first, a concurrent revocation waits until completion commits; if the revocation gets the exclusive lock first, completion's locked re-read sees `revoked`/`viewer`/suspended and raises. There is no unlocked path. (Enterprise before membership since OWN-024; see §11.27.)
3. **Replay is not a revocation-proof capability.** The consumed branch runs only after the same authorization gate: account equality, session not revoked, not expired, membership still an active writer, enterprise still active. Revoking the session or the membership after a successful upload therefore stops further replay of the ids; it does not roll back the completed asset/version/job, and the design does not claim to. The database enforces this in the SECURITY DEFINER function itself (no trigger or grant is needed because there is no other read path that returns the consumed ids).
4. **Consumed sessions remain revocable** (`NULL -> timestamp` one-way). We do not choose "consumption makes revocation impossible"; that would need a trigger and would remove the only way to stop replay.
5. **Enterprise record status and application status.** Enterprise suspension is locked `FOR SHARE` for the same reason as membership (completion must not succeed after a committed suspension). `supplier_application` stays `FOR SHARE` at completion, as before; the application's editability gate is unchanged. Other mutable reference data (product/model/variant) is re-read without locking: the canonical target guard and FKs are the authority there, and losing that race produces a stable error, not an authorization bypass.

**Lock order and deadlock analysis.**

Canonical order: `upload_session` -> `enterprise` -> `enterprise_membership` -> `supplier_application` -> `file_asset`.

- Completion: session `FOR UPDATE` -> enterprise `FOR SHARE` -> membership `FOR SHARE` -> application `FOR SHARE` -> asset `FOR UPDATE`.
- Creation: enterprise `FOR SHARE` -> membership `FOR SHARE` (no existing session row; the inserted row is new).
- Controlled membership writers (E.11): enterprise `FOR UPDATE` -> actor membership `FOR SHARE` -> target membership `FOR UPDATE`; the deferred `nomi_assert_enterprise_owner` trigger also locks the enterprise row at commit.
- Pure revocation: one membership row `UPDATE`; no session, enterprise or application lock. It cannot cycle with completion.
- Enterprise suspension: one enterprise row `UPDATE`; no other locks.
- Application submit: one application row `UPDATE`; no other locks.
- Two completions: different sessions take compatible share locks on the same membership; the same session serializes on `FOR UPDATE`.
- Enterprise before membership is mandatory: membership writers and the deferred owner guard lock the enterprise row first. Taking membership first in completion would let a demotion hold the enterprise row while waiting for a membership row that completion holds, and vice versa.
- Only a bulk job that updates a membership row *and* session rows in one transaction can invert the order. Such a job must lock session rows first (the canonical order), or accept that PostgreSQL aborts one side of a detected deadlock. Documented as an operational rule.

**Replay test matrix (design, NOT RUN in the original revision).**

| # | Test | Expected |
|---|---|---|
| 61 | membership revoked and committed before completion | rejected `active writer membership required`; no rows |
| 62 | membership downgraded to `viewer` before completion | rejected; no rows |
| 63 | completion holds the share lock; concurrent revocation UPDATE with `lock_timeout` | revocation blocks/times out; after completion commits the revocation succeeds; completion rows remain |
| 64 | revocation commits first, then completion | rejected; no rows |
| 65 | membership revoked after success, then exact replay | rejected; ids not returned |
| 66 | session `revoked_at` set after success, then exact replay | rejected `upload session revoked`; completed rows untouched |
| 67 | session revoked or expired before completion; replay after expiry | rejected; no rows / ids not returned |
| 68 | two concurrent completions of the same session | one row set; both callers observe the same ids (second waits, then replays) |
| 69 | enterprise suspended (committed) before completion | rejected `session enterprise is no longer active`; no rows |
| 70 | creation racing a revocation: revocation committed first rejects E.3a; revocation arriving during the insert waits for it | fail-closed either way |

**PG16 evidence.** See the task report `CLAUDE-PR8-UPLOAD-MEMBERSHIP-REVOCATION-RACE-FIX-001`: two-session probes were executed on a disposable PostgreSQL 16 instance with the real DDL, and the raw outputs are recorded there. The status line below is updated only from that run.

**Status:** design addressed; PG16 two-session probe results are recorded in the task report. HTTP/API/E2E, the full migration chain and production deployment remain NOT RUN.

### 11.27 Replay application gate and membership write ACL (OWN-022 / OWN-024)

**P2-A — application authorization before replay (OWN-022).** Revision 5 ran the application re-read (`FOR SHARE`, editable status, applicant/enterprise binding) only on the first-completion path; the consumed branch returned the original ids earlier. An applicant-owned session has no membership, so after success a caller holding the raw token could replay ids after the application was submitted or its owner binding changed. Fix: E.4 now performs the application gate for every `supplier_application_attachment` session — applicant- and enterprise-owned alike — before the consumed branch, under the canonical lock order. Policy: once the application leaves `draft`/`supplement_required`, exact replay returns `application is no longer editable` rather than ids. The upload step's idempotency window ends with the application's editable state; this is intentionally stricter than "return ids because HTTP retries", because the review requires that a store that can no longer change the application not keep handing back attachment/asset/application identifiers. Callers that need idempotency across submission must use the submit/revision API, not upload replay. Product-image replay is unchanged (no application binding); it still requires the session's account, enterprise and membership gate.

**P2-B — runtime could write enterprise_membership directly (OWN-024).** The PR #6 `grant_runtime_role.sql` protected-list and the business-DML exclusion list did not contain `enterprise_membership`/`enterprise_membership_event`, so the loop granted runtime INSERT/UPDATE/DELETE on both. The API's member-management endpoints execute those statements directly as runtime. The E.3a/E.4 `FOR SHARE` model is therefore not a boundary: any SQL running as runtime can change roles/statuses and bypass the API's validation, including self-promotion and last-owner removal. F.4b/F.5 did not check the table.

**Write-path inventory (historical pre-E.11 state: PR #8 HEAD `44cd17b`, PR #6 base `21554b0`).**

| Path | Operation | Role today | Notes |
|---|---|---|---|
| `backend/app/api/workbench_members.py:261` | INSERT membership (invite) | nomi_runtime | owner/admin check in API, enterprise `FOR UPDATE` retry |
| `backend/app/api/workbench_members.py:328` | UPDATE invitation to revoked | nomi_runtime | manager check, target `FOR UPDATE` |
| `backend/app/api/workbench_members.py:387` | UPDATE invitation accept (`invited → active`) | nomi_runtime | invitee account equality |
| `backend/app/api/workbench_members.py:428` | UPDATE invitation decline (`invited → revoked`) | nomi_runtime | invitee account equality |
| `backend/app/api/workbench_members.py:531` | UPDATE role/status (incl. revoke, suspend, restore) | nomi_runtime | owner/admin, self-change, last-owner checks |
| `backend/app/api/workbench_members.py:61` | INSERT `enterprise_membership_event` | nomi_runtime | audit row for each operation above |
| `backend/alembic/versions/0018_membership_lifecycle.py:106` | UPDATE backfill | nomi_migration | migration role; not an application path |
| `backend/tests/**` | fixtures | test role | not a production path |
| `backend/scripts/audit_membership_lifecycle.sql` | SELECT only | operator read-only | no write |

No ORM model or hidden writer exists: `grep` finds no other INSERT/UPDATE/DELETE on either table outside tests and the migration. `enterprise_membership_event` is append-only (trigger rejects UPDATE/DELETE except maintenance DELETE).

**Controlled writer contract (DDL E.11).** Runtime keeps `SELECT` on both tables and receives EXECUTE on four SECURITY DEFINER functions owned by `nomi_migration`:

- `nomi_invite_enterprise_member(enterprise, actor, invitee, role)` — actor active owner/admin (admin cannot invite admin), invitee active account, no active/invited duplicate, `enterprise FOR UPDATE`, event `invited`.
- `nomi_respond_membership_invitation(membership, account, accept)` — invitee only, `enterprise FOR UPDATE`, membership `FOR UPDATE`, event `accepted`/`declined`.
- `nomi_revoke_membership_invitation(membership, enterprise, actor)` — owner/admin, admin cannot revoke owner/admin invite, event `revoked`.
- `nomi_update_enterprise_member(membership, enterprise, actor, role, status)` — owner/admin, self-change restricted to owner, admin cannot manage owner/admin, owner-only promotion, invited/revoked transitions rejected, last-active-owner invariant under the enterprise lock, events `role_changed`/`status_changed`.

All four treat `p_actor_account_id` as an application-layer assertion, not authentication (same boundary as E.4/§11.18), and prove tenant binding from `p_enterprise_id`/membership id. Lock order is enterprise first, then memberships, matching E.3a/E.4 and the deferred owner guard.

**Privilege changes in PR #8.** F.1b revokes runtime/scanner/operator INSERT/UPDATE/DELETE/TRUNCATE plus residual column ACLs on both tables and grants runtime SELECT; maintenance keeps its documented DELETE cleanup grant. F.4b adds both tables to the table/column/PUBLIC matrix and the four functions to the EXECUTE matrix. F.5b fails the deployment gate if runtime regains DML or PUBLIC can write membership.

**E.11 completeness gate (OWN-029).** Checking only the invite function let F.4b/F.5b accept a deployment where accept/decline, invitation-revoke or member-update are missing or signature-drifted while runtime had already lost direct DML — the API then had no working write path. Both gates now require the exact four signatures `nomi_invite_enterprise_member(uuid,uuid,uuid,varchar)`, `nomi_respond_membership_invitation(uuid,uuid,boolean)`, `nomi_revoke_membership_invitation(uuid,uuid,uuid)` and `nomi_update_enterprise_member(uuid,uuid,uuid,varchar,varchar)`, and fail closed when any is missing. Each must be `SECURITY DEFINER`, owned by `nomi_migration`, carry the fixed `search_path=pg_catalog, public`, grant runtime EXECUTE and grant PUBLIC nothing. Any additional overload of these names (for example a three-argument invite) also fails the gate. F.4b and F.5b implement the same contract independently, so either gate alone rejects a partial switch.

**PR #6 dependency (APPLIED at `f5d6c63`; still present at `9de9b20`).** `grant_runtime_role.sql` adds both tables to the protected list and business-DML exclusion list and switches to the hardened ACL only when `nomi_membership_writers_complete()` finds all four exact signatures (`to_regprocedure`; `to_regclass` looks up relations, not functions). The legacy window keeps direct DML until every function exists; no partial switch is possible. PR #6 `f5d6c63` also syncs the upload_session ACL fixture with C.1 and adds the fixture drift gate. The later PR #6 OWN-033 commits add role-attribute convergence in `postgres-init-roles.sh` and a pre-GRANT catalog precheck for role attributes, inheritance and object ownership in `grant_runtime_role.sql`; neither changes the E.11 contract. PR #8 is rebased onto PR #6 `9de9b20`; F.5b no longer fails against the current PR #6 script.

**Tests (design, NOT RUN unless stated).**

| # | Test | Expected |
|---|---|---|
| 71 | runtime direct INSERT into enterprise_membership | 42501 |
| 72 | runtime direct UPDATE role/status | 42501 |
| 73 | runtime direct DELETE | 42501 |
| 74 | runtime column-level INSERT/UPDATE | 42501 |
| 75 | admin calls update to promote self/other to owner, or invites admin | rejected by function |
| 76 | actor/target in another enterprise | rejected; no rows |
| 77 | controlled invite/accept/decline/revoke/update via E.11 | success; event row written in the same transaction |
| 78 | demote/revoke last active owner via function | rejected; owner retained |
| 79 | E.3a/E.4 share locks vs controlled writer (double session) | writer waits, no deadlock, canonical order |
| 80 | old PR #6 grant script rerun after hardening | F.5b fails |
| 81 | applicant-owned session: complete, submit application, exact replay | rejected `application is no longer editable`; ids not returned |
| 82 | enterprise-owned application session: same sequence | same rejection |
| 83 | application applicant/enterprise binding changed after completion (where allowed) | replay rejected; no ids |
| 84 | product_image replay after success, membership/enterprise unchanged | same ids (control case, unchanged behavior) |
| 85 | full E.11 set with exact signatures, runtime EXECUTE, no PUBLIC, SECURITY DEFINER, nomi_migration owner, fixed search_path | F.4b and F.5b pass |
| 86 | drop each of the four writers in turn (4 scenarios) | F.4b and F.5b fail closed naming the missing signature |
| 87 | three-argument invite overload added | F.4b and F.5b fail: unexpected overload / signature drift |
| 88 | runtime EXECUTE revoked on any writer | F.4b and F.5b fail |
| 89 | PUBLIC EXECUTE granted on any writer | F.4b and F.5b fail |
| 90 | writer altered to SECURITY INVOKER, owned by another role, or search_path reset | F.4b and F.5b fail |
| 91 | restore the full set and rerun the grant script and both gates | pass; idempotent |

**Status:** design addressed. PG16 evidence for the new E.11 writers, the replay gate and the ACL gate is recorded in the submitter report `CLAUDE-PR8-REPLAY-AND-MEMBERSHIP-ACL-HARDENING-001`; the OWN-029 completeness matrix is recorded in the submitter report `CLAUDE-PR8-OWN029-COMPLETE-SET-GATE-001`. Both reports were produced by the implementer (Claude); ChatGPT has not independently reproduced them. PR #6 CI validates its fixture drift and upload_session/membership ACL gates; the PR #8 design DDL itself has no execution or CI evidence. After the rebase push, the PR #6 workflows also ran on this branch and passed, but they do not execute the design DDL. F.4/F.5 also assert that `nomi_runtime` has no effective CREATE on any non-system schema (OWN-045), paired with the PR #6 OWN-044 bootstrap convergence and precheck; that matrix is design-only and NOT RUN. HTTP/API/E2E remain NOT RUN.

### 11.28 Backfill preview contract (read-only; CLAUDE-DESIGN-005/006)

**Status: DESIGN DEFINED — NOT RUN.** PART D (D.1–D.3 in stage 1, D.1a in stage 3) writes directly; it has no dry-run switch. Tests 99/102 must use the read-only preflight defined here instead of assuming a migration feature that does not exist.

**Artifact.** `docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1_BACKFILL_PREVIEW.sql`. It is not Alembic-managed, is never called by the migration, and must not run in production. Run it against a database already at the migration baseline:

```text
psql "$DATABASE_URL" -v ON_ERROR_STOP=1 \
  -f docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1_BACKFILL_PREVIEW.sql
```

**Read-only and snapshot semantics.** Every statement is a **pure SELECT/CTE query**: no `CREATE TEMP TABLE`, no write to a temporary or persistent table, no side-effecting function call, and no explicit lock that can change business state. The script opens `BEGIN TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY` and ends with `ROLLBACK`; the READ ONLY transaction is additional protection, not a substitute for the statement-level review. Any write in that transaction fails (25006), and the rollback is defensive. With `psql -v ON_ERROR_STOP=1`, any error exits non-zero; a successful preview exits 0 after ROLLBACK. It takes no explicit table locks and uses one stable MVCC snapshot. The output is a **preflight snapshot**, not a strong-consistency promise for a later backfill. Test 102 asserts equality with the actual backfill only on a quiescent test database; if data changes between preview and backfill, run the preview again. With concurrent writers, only the classification counts are interpretable.

**Output schema.** One row per `(stage, metric, class)`; `value` is `bigint`.

| stage | metric | class | meaning |
|---|---|---|---|
| owner | `total_enterprise_owned` | NULL | enterprise-owned assets (scope) |
| owner | `already_owned` | NULL | scope rows that already have an owner |
| owner | `scope_null_owner` | NULL | scope rows still needing an owner |
| owner | `precheck_blockers` | NULL | B.1 blockers: candidate count ≠ 1 (all scope rows) |
| owner | `precheck_zero_candidates` / `precheck_multiple_candidates` | NULL | the two blocker classes |
| owner | `updatable` | NULL | D.1 would update (exactly one candidate) |
| owner | `conflict` / `no_candidate` | NULL | non-updatable NULL-owner rows |
| version_metadata | `scope_missing_metadata` | NULL | versions missing original_name and/or mime |
| version_metadata | `updatable` | NULL | D.2 would update (both NULL, one pair) |
| version_metadata | `conflict` | NULL | both NULL and >1 distinct pair (D.2 skips; disjoint from `partial_metadata`) |
| version_metadata | `no_candidate` | NULL | both NULL and zero pairs |
| version_metadata | `partial_metadata` | NULL | exactly one of the two fields is NULL (D.2 intentionally skips) |
| version_metadata | `precheck_multiple_pairs` | NULL | B.2 global blocker: distinct versions with >1 distinct legacy pair, over **all** versions; outside the D.2 partition and may overlap `partial_metadata` |
| scan_state | `total_versions` | NULL | all versions considered by D.3 |
| scan_state | `would_insert` / `would_skip_existing` | NULL | D.3 insert vs ON CONFLICT skip |
| scan_state | `blockers_conflicting_pairs` | NULL | versions with >1 distinct legacy pair |
| scan_state | `blockers_deleted_without_timestamp` | NULL | B.11 class (`deleted` with no `deleted_at`) |
| scan_state | `classification` | `canonical_scan/canonical_availability` | result of the D.3 CASE over all versions |
| scan_state | `would_insert_classification` | same | result restricted to rows D.3 would insert |
| scan_state | `source_mapping` | `source_scan/source_attachment -> canonical_scan/canonical_availability` | each unique legacy pair and its mapping |

**D.3 mapping is authoritative.** The preview reproduces the mapping table, including: `pending`+`pending_validation` → `pending/unavailable`; `error`+`pending_validation` → `error/unavailable`; `error`+`rejected` and `error`+`deleted` → `unknown/unavailable`; `infected`+any recognized projection → `infected/quarantined`; unrecognized pairs → `unknown/unavailable`; NULL digest → `not_scanned`; conflicting pairs → `unknown`; no attachment with a live job → `pending`; no attachment without one → `not_scanned`. `source_mapping` makes the two error→unknown rows observable; no test may claim that every legacy `error` row becomes canonical `error`.

**Parity and partitions.** The candidate/update predicates above are copied from D.1–D.3; the owner predicate is also reused unchanged by the stage-3 D.1a re-run. `precheck_multiple_pairs` mirrors the B.2 blocker predicate. D.1–D.3, D.1a (and B.2) and the preview must change in the same commit; the preview is not an independent algorithm and may not diverge. Each stage's classes are mutually exclusive and cover its scope:
- `owner.scope_null_owner = owner.updatable + owner.conflict + owner.no_candidate`; `owner.precheck_*` is a separate B.1 view over **all** enterprise-owned rows and does not overlap that partition.
- `version_metadata.scope_missing_metadata = version_metadata.updatable + version_metadata.conflict + version_metadata.no_candidate + version_metadata.partial_metadata`. `conflict` counts only rows where both fields are NULL, so it cannot overlap `partial_metadata`.
- `version_metadata.precheck_multiple_pairs` is a separate B.2 view over **all** versions (distinct `file_asset_version_id` with more than one distinct legacy `(file_name, detected_mime_type)` pair, `deleted_at IS NULL`), mirroring the B.2 blocker. It is deliberately outside the D.2 partition: a version with exactly one NULL metadata field **and** multiple pairs is counted in both `partial_metadata` and `precheck_multiple_pairs`. That overlap is the point — the partition answers "what does D.2 touch", while this metric answers "what will B.2 block". It is not added to any partition equation, and existing `conflict` semantics are unchanged.
- `scan_state.would_insert + scan_state.would_skip_existing = scan_state.total_versions`, and the `classification` rows sum to `total_versions`.

**Test 99 — deterministic, zero-write preview.**
1. Statically confirm the script contains only SELECT/CTE statements — no `CREATE TEMP TABLE`, no DML/DDL, no side-effecting function call.
2. Run the preview twice into two files; `diff` must be empty.
3. The transaction is READ ONLY; assert a write attempt in the same transaction fails (25006).
4. Assert row counts of `file_asset`, `file_asset_version` and `file_asset_version_scan_state` are unchanged before/after, and `alembic_version` is unchanged.
5. Assert the partitions: `owner.updatable + owner.conflict + owner.no_candidate = owner.scope_null_owner`; `version_metadata.updatable + conflict + no_candidate + partial_metadata = scope_missing_metadata`; `scan_state.would_insert + would_skip_existing = total_versions`; the `classification` rows sum to `total_versions`.
6. Assert the B.2 observation independently: `version_metadata.precheck_multiple_pairs` equals the B.2 count (`SELECT count(*) FROM (SELECT file_asset_version_id FROM (SELECT DISTINCT file_asset_version_id, file_name, detected_mime_type FROM supplier_application_attachment WHERE file_asset_version_id IS NOT NULL AND deleted_at IS NULL) p GROUP BY file_asset_version_id HAVING count(*) > 1) b`).
7. Fixture for the deliberate overlap: inject one version with exactly one NULL metadata field and two distinct legacy pairs. Then `partial_metadata` increases by 1 **and** `precheck_multiple_pairs` increases by 1; the D.2 partition equation is unchanged and no other class moves. This proves the metric is a global blocker view, not a fourth partition class.

**Test 102 — after fixing the injected cause, preview and backfill agree.**
1. Run the preview and record `owner.updatable`, `version_metadata.updatable` and `scan_state.would_insert`.
2. Run PART D on the quiescent database. Assert: the drop in `file_asset` rows with `owner_enterprise_id IS NULL` equals `owner.updatable`; the drop in versions with both metadata fields NULL equals `version_metadata.updatable`; the number of new `file_asset_version_scan_state` rows equals `scan_state.would_insert`.
3. If the data changed between the preview and PART D, the preview must be rerun; equality is asserted only on a quiescent database and is not a concurrency guarantee.
4. Rerun the preview: `owner.updatable = 0`, `version_metadata.updatable = 0` for still-missing pairs, `scan_state.would_insert = 0`; rerun PART D writes nothing and leaves values identical.

Tests 100/101 follow the same invariants: after a successful backfill the preview reports `updatable = 0`/`would_insert = 0`, and a failed backfill rollback leaves the preview unchanged.

**Boundaries.** This section and the preview file define an executable preflight; they do not execute it in this task. Every preview test is `TEST DEFINED — NOT RUN`. The migration never invokes the preview.



