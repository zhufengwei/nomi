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
14. `0014_platform_admin_console` — platform console role/permissions (no account is granted).

For an existing database, do not run the initial bootstrap SQL manually or blindly stamp a revision. Inspect the actual schema and Alembic state first, then prepare a reviewed forward migration.

## API areas

- Identity: `GET /api/v1/auth/me` (requires a verified OIDC bearer token).
- Supplier applications: create/list/read drafts, save six data steps, submit immutable revisions and read revision history.
- Supplier attachments: create one-time upload intents, upload allowed PDF/JPEG/PNG files, list metadata and request authorized downloads.
- Platform review: review queue, revision detail, attachment list/download and review transitions.
- Platform console: overview, enterprise/user administration, review center, factory/product/file read views, audit query and read-only system configuration under `/api/v1/platform/admin/*`.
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
- Reviewer attachment access is bound to the exact immutable revision snapshot and matching asset version/checksum.
- The default malware scanner is deliberately unavailable unless a trusted provider is configured. **Unavailable never means clean.** Downloads are denied unless the attachment is marked available and its scan status is clean.
- The local adapter is development infrastructure, not a production object-storage configuration. Do not enable production uploads/downloads until private storage, a trusted scanner, retention policy and operational monitoring are configured.

## Product and evidence boundary

Enterprise/factory/product/capacity information is enterprise-declared. API validation checks payload shape and completeness; it does not establish that a claim is true. Submission is not admission. NOMI does not perform third-party factory verification, certification, field inspection or product testing in Phase 1.

## Platform operator bootstrap

The initial platform access manager is provisioned only through the controlled out-of-band SQL procedure in `backend/scripts/bootstrap_first_platform_operator.sql`, after the intended operator has completed verified OIDC login. The script refuses to proceed if the account is not uniquely active or an active platform role already exists. Never expose this operation as a public API.

The OIDC provider, issuer, audience, JWKS endpoint and production credentials are not provisioned in this repository. Configure them through deployment secrets before using authenticated workflows outside local tests.

## Tests and lint

```powershell
pytest -q
ruff check app tests alembic
```

The migration branch's GitHub Actions backend job has passed Alembic `upgrade head`, 81 tests and Ruff. PostgreSQL 16 schema assertions and prototype contract tests also pass. This is CI evidence, not a production deployment or backup/restore drill.

## Production gates

Before production use, configure and validate:

1. OIDC provider and production secrets.
2. Private object-storage provider and trusted malware scanner.
3. Browser end-to-end tests and deployment-domain CORS allowlist.
4. Backup/restore rehearsal, including object storage when enabled.
5. Monitoring, retention, deletion and incident-response procedures.

No production database, object-storage bucket, OIDC secret or deployment is created by the migration process.
