# NOMI backend

FastAPI backend for the NOMI Core Supplier Network. Current stack: Python 3.13+, FastAPI, SQLAlchemy 2, Alembic and PostgreSQL 16.

## Local development

From the repository root:

```powershell
cd backend
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install --upgrade pip
pip install -e ".[dev]"
Copy-Item .env.example .env
```

Set `DATABASE_URL` in `.env` to an empty local PostgreSQL 16 database. The example password is for local development only.

Initialize the database and start the API:

```powershell
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

Health endpoints:

- `GET /api/v1/health`
- `GET /api/v1/health/db`

## Database migrations

Alembic is the schema-change authority. Application startup does not run migrations automatically.

The current chain is:

1. `0001_initial_schema` — empty-database baseline from canonical SQL bootstrap files 0001–0004.
2. `0002_platform_ops_auth` — platform roles, permissions and assignments.
3. `0003_attachment_metadata` — immutable file-asset/version links and attachment lifecycle metadata.
4. `0004_supplier_upload_intents` — short-lived, single-use upload intents.
5. `0005_upload_intent_link` — consumed intent to created attachment link.
6. `0006_attachment_scan_jobs` — durable scan-job and callback ledger.
7. `0007_scan_job_verdict` — scanner identity and terminal-verdict constraints.
8. `0008_scan_dispatch_leases` — bounded dispatch leases and retry coordination.
9. `0009_factory_directory` — opt-in enterprise directory visibility and partner bookmarks.
10. `0010_platform_messages` — internal cooperation conversations and inbox state.
11. `0011_product_factory_workbench` — product and factory workbench extensions.
12. `0012_cooperation_relationships` — accepted enterprise cooperation relationships.
13. `0013_group_production` — group-production collaboration records.
14. `0025_nomi_product_taxonomy_v1` — product taxonomy/capability workbench chain (PR #47 branch).
15. `0026_nomi_product_taxonomy_admission` / `0027_nomi_phase1_merge_heads` / `0028_factory_oem_capability` — PR #47 taxonomy merge and factory-level OEM/ODM capabilities.
16. `0014_platform_admin_console` — platform-admin role/permissions from PR #48 (preserved as its independent branch revision; merged into the main chain by `0029_platform_auth_merge_heads`).
17. `0029_platform_auth_merge_heads` — explicit merge revision with `down_revision = ("0028_factory_oem_capability", "0014_platform_admin_console")`.
18. `0030_self_service_enterprise` — `enterprise_registration` / `enterprise_ownership_claim`, membership-event `created` action, narrow `platform_access.offboard` permission for `platform_admin` (single head).

For an existing database, do not run the initial bootstrap SQL manually or blindly stamp a revision. Inspect the actual schema and Alembic state first, then prepare a reviewed forward migration.

## API areas

- Identity: `GET /api/v1/auth/me` (requires a verified OIDC bearer token). The response includes `email_verified`, derived from the signed access-token claims (`email_verified=true` and non-empty `email`); login stays allowed when false. `POST /api/v1/workbench/enterprises` requires a verified email claim and returns `403` with `detail.code="verified_email_required"` (no enterprise/registration/membership rows) when the claim is missing or false. Logto must therefore have API Custom JWT claims configured (`scripts/provision-logto.mjs` or `scripts/configure-logto-dev-experience.mjs`); SMS/phone verification is not supported.
- Supplier applications: create/list/read drafts, save six data steps, submit immutable revisions and read revision history.
- Supplier attachments: create one-time upload intents, upload allowed PDF/JPEG/PNG files, list metadata and request authorized downloads.
- Platform review: review queue, revision detail, attachment list/download and review transitions.
- Platform access: manage narrowly scoped platform role assignments.
- Factory workbench: enterprise directory/search, factory records, product records, internal messages and group production.

## Application access rules

- Applications without an enterprise link are visible only to their applicant account.
- For enterprise-linked applications, active enterprise owners, admins and editors may read and write; active viewers may read but cannot write or submit.
- Invited, suspended, revoked and unrelated accounts do not gain access.
- Existing-factory applications additionally require an active enterprise-factory relationship.
- Platform review is separate from enterprise membership and requires the corresponding platform permission.

## Attachment security boundary

- Upload intents are short-lived and single-use; the bearer token is stored only as a hash.
- Server-side validation checks allowed MIME signatures, file names, size and checksum metadata.
- Local private storage enforces server-controlled keys, path traversal/symlink checks, private filesystem permissions, atomic publication and no-overwrite semantics.
- An optional S3-compatible private adapter (`app/storage/s3.py`, selected via `PRIVATE_STORAGE_BACKEND=s3`) uses conditional create (`IfNoneMatch='*'`) and SHA-256 checksums; the default remains `local`. S3 configuration is validated fail-fast and does not silently fall back to local. Buckets must be private and pre-provisioned; the adapter never creates buckets, grants public access, or migrates existing local objects.
- Reviewer attachment access is bound to the exact immutable revision snapshot and matching asset version/checksum.
- The default malware scanner is deliberately unavailable unless a trusted provider is configured. **Unavailable never means clean.** Downloads are denied unless the attachment is marked available and its scan status is clean.
- The local adapter is development infrastructure, not a production object-storage configuration. Do not enable production uploads/downloads until private storage (including private bucket/credentials/object migration if S3 is selected), a trusted scanner, retention policy and operational monitoring are configured and verified in the target environment.

## Product and evidence boundary

Enterprise/factory/product/capacity information is enterprise-declared. API validation checks payload shape and completeness; it does not establish that a claim is true. Submission is not admission. NOMI does not perform third-party factory verification, certification, field inspection or product testing in Phase 1.

## NOMI taxonomy v1 bounded seed (local/dev operator tooling)

The bounded V1 taxonomy seed is a versioned manifest (`app/taxonomy/nomi_taxonomy_v1_seed.json`: 18 top-level + 40 child categories, 11 attribute templates) applied only through the operator CLI `scripts/seed_nomi_taxonomy_v1.py`. It is not an Alembic migration and never runs at application startup. Default mode is preview/dry-run and writes nothing; `--apply` performs INSERT-only writes in a single transaction and aborts on any conflicting existing row (no UPDATE/DELETE, no overwrite of published content). The manifest SHA-256 checksum is verified before any database access. Only `gnb_product_category`, `product_attribute_definition`, `product_attribute_option` and `product_category_attribute` are written; enterprise categories, product relations and product rows are never touched. **Local/dev databases only — never run against production or a shared database without separate approval.**

Full rules (checksum/versioning, sort order, attribute definition scoping, conflict semantics, exit codes) are in `docs/product/NOMI_TAXONOMY_V1_SEED_OPERATOR_NOTES.md`.

## Platform operator bootstrap and offboarding

The initial platform access manager is provisioned only through the controlled out-of-band SQL procedure in `backend/scripts/bootstrap_first_platform_operator.sql`, after the intended operator has completed verified OIDC login. The script refuses to proceed if the account is not uniquely active or an active platform role already exists. Never expose this operation as a public API.

`platform_admin` is granted out of band with `backend/scripts/bootstrap_platform_admin.sql` (audited; requires an active target and active assigning account). `platform_admin` intentionally does NOT receive `platform_access.manage`. Operator offboarding uses the narrow, audited `platform_access.offboard` permission: revoke each platform role assignment (`POST /api/v1/platform/admin/users/{user_id}/platform-roles/{assignment_id}/revoke`), then disable the account (`POST /api/v1/platform/admin/users/{user_id}/status`). Self-revocation, revoking the last active `platform_admin`, and revoking the protected `platform_access_manager` role are refused. Every revocation and status change writes `platform_audit_event`.

## Self-service enterprise onboarding

- `POST /api/v1/workbench/enterprises` (optional `Idempotency-Key`) atomically creates an enterprise, a `pending_review` `enterprise_registration`, the creator's active `owner` membership, a membership event and audit records. Review is separate from login/account provisioning and does not mark the enterprise certified; approval only unlocks platform directory visibility.
- `GET /api/v1/workbench/enterprise-registrations/{enterprise_id}` returns the review status to active enterprise members.
- `POST /api/v1/workbench/enterprise-claims` submits a controlled join/ownership claim that grants no access until a platform operator approves it; `GET /api/v1/workbench/enterprise-claims/mine` lists the caller's claims.
- Platform review: `GET /api/v1/platform/admin/enterprise-registrations`, `POST .../{id}/decision`, `GET /api/v1/platform/admin/enterprise-claims`, `POST .../{id}/decision`. Ownership changes are audited (`enterprise.ownership.changed`).

## Audit model and runtime role

The platform audit API is read-only (only `GET /api/v1/platform/admin/audit-events`; no update/delete routes). Database-level append-only enforcement requires running `backend/scripts/grant_runtime_role.sql` after every migration (Compose `db-grants` does this), which grants `nomi_runtime` only `SELECT, INSERT` on `platform_audit_event` and self-checks that UPDATE/DELETE/TRUNCATE are absent. New onboarding tables receive normal business DML through the same script.

See `docs/platform-admin-console.md` for the unified architecture, deployment proxy gate (OPEN), and downgrade/forward-recovery guidance. Do not treat downgrading to `0013` / `0025` / `0027` as a general rollback: crossing the `0029` merge leaves an independent `0014_platform_admin_console` stamp, and `0030` guards refuse downgrade when onboarding/claim/`created` membership history exists.

The OIDC provider, issuer, audience, JWKS endpoint and production credentials are not provisioned in this repository. Configure them through deployment secrets before using authenticated workflows outside local tests.

## Tests and lint

```powershell
pytest -q
ruff check app tests scripts alembic
```

The migration branch's GitHub Actions backend job has passed Alembic `upgrade head`, 81 tests and Ruff. PostgreSQL 16 schema assertions and prototype contract tests also pass. This is CI evidence, not a production deployment or backup/restore drill.

## Production gates

Before production use, configure and validate:

1. OIDC provider and production secrets.
2. Private object-storage provider/bucket/credentials (or verified local storage) and trusted malware scanner.
3. Browser end-to-end tests and deployment-domain CORS allowlist.
4. Backup/restore rehearsal, including object storage when enabled.
5. Monitoring, retention, deletion and incident-response procedures.

No production database, object-storage bucket, OIDC secret or deployment is created by the migration process.
