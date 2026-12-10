# Nomi backend

## Local development

Requires Python 3.13+ and PostgreSQL 16.

```powershell
cd backend
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -e ".[dev]"
Copy-Item .env.example .env
```

Set `DATABASE_URL` in `.env` to a local PostgreSQL database. The example password is local-development-only.

Initialize an empty database:

```powershell
alembic upgrade head
uvicorn app.main:app --reload --port 8000
```

Health endpoints:
- `GET /api/v1/health`
- `GET /api/v1/health/db`

Identity:
- `GET /api/v1/auth/me` — requires a verified OIDC bearer token.

Supplier application draft workflow:
- `POST /api/v1/supplier-applications` — create a draft; the applicant account is derived from the verified session.
- `GET /api/v1/supplier-applications` — list only applications created by the current account.
- `GET /api/v1/supplier-applications/{id}` — read the current account's application and seven step states.
- `PUT /api/v1/supplier-applications/{id}/steps/{step_code}` — save one of the six editable data steps; each payload is limited to 200 KB.
- `POST /api/v1/supplier-applications/{id}/submit` — require all six data steps to be complete, then create an immutable JSON snapshot with a SHA-256 digest and move the application to `submitted`.
- `GET /api/v1/supplier-applications/{id}/revisions` — read the current account's immutable submission history and integrity digests.

Completed-step validation:
- Enterprise requires a legal/company name and a two-letter country code.
- Factory requires a factory/profile name.
- Products requires at least one named product.
- Equipment/capacity requires at least one equipment, process, or capacity item.
- Quality/qualification requires a quality-management description or qualification/certificate declaration.
- Site media requires a site description or a photo/media/attachment declaration.

The same checks run at submission time. These checks validate payload completeness only; they do not verify the truth of claims, validate uploaded binaries, or replace evidence review. File upload and operator verification remain separate work.

Application ownership is enforced in every read/write query. Other accounts receive 404 for an application they do not own. Existing-factory applications additionally require an active enterprise membership with owner/admin/editor role and an active enterprise-factory relation. Draft editing is blocked after submission; review and admission actions are not yet exposed.

Platform operator authorization:
- Alembic head `0002_platform_ops_auth` adds `platform_role`, `platform_permission`, `platform_role_permission`, and `user_platform_role`.
- The migration seeds four narrowly scoped roles and seven action permissions, but intentionally assigns **zero** users to platform roles.
- The initial roles are `supplier_reviewer`, `supplier_decider`, `evidence_verifier`, and `platform_access_manager`; none is a universal super-admin.
- Role assignments are separate from enterprise membership, have status/expiry/revocation fields, and support typed global, enterprise, or administrative-area scopes.
- `app.core.platform_permissions.require_platform_permission` checks current, non-expired, active global grants in the database and denies by default. It does not trust token role claims or client-supplied role headers.
- No review/admission endpoint is exposed until a controlled first-operator bootstrap and audited role-grant workflow are implemented.

First platform operator bootstrap:
1. Configure the chosen OIDC provider and complete a verified login for the intended operator so the account exists in `user_account`.
2. An authorized deployment operator runs `backend/scripts/bootstrap_first_platform_operator.sql` with the exact `OIDC_PROVIDER_ID` and immutable OIDC subject. The script stops if the account is not uniquely active or any active platform role already exists.
3. The script grants only the global `platform_access_manager` role and writes an audit event. It is deliberately not exposed as an HTTP endpoint.
4. The bootstrap manager can grant/revoke reviewer, decision-maker, and evidence-verifier roles. The manager role itself cannot be granted or revoked through the API.

Platform access management:
- `GET /api/v1/platform/access/assignments` — list platform role assignments; requires `platform_access.manage`.
- `POST /api/v1/platform/access/assignments` — grant `supplier_reviewer`, `supplier_decider`, or `evidence_verifier` to an active account; optional expiry must be timezone-aware.
- `POST /api/v1/platform/access/assignments/{id}/revoke` — revoke an active assignment with a mandatory reason.
- Grants and revocations write audit events in the same transaction. Expired grants are ineligible for authorization and are marked expired before a replacement is created.

Platform supplier review API (requires a separately assigned global platform permission):
- `GET /api/v1/platform/supplier-applications` — paginated queue of submitted and under-review applications; requires `supplier_application.read`.
- `GET /api/v1/platform/supplier-applications/{id}` — current immutable revision and append-only review history; requires `supplier_application.read`.
- `POST /api/v1/platform/supplier-applications/{id}/start-review` — submitted to under_review; requires `supplier_application.review`.
- `POST /api/v1/platform/supplier-applications/{id}/request-supplement` — under_review to supplement_required; requires `supplier_application.request_supplement` and a reason.
- `POST /api/v1/platform/supplier-applications/{id}/approve` and `/reject` — under_review to approved/rejected; require `supplier_application.decide`; rejection requires a reason.
- Every transition locks the application, binds its event to the exact current immutable revision, and writes a platform audit event in the same transaction.
- Approval is not supplier admission. No `supplier_admission`, enterprise, or factory master record is created by these review commands.

These endpoints are permission-gated but cannot yet be used by an operator until the first platform operator is provisioned through the controlled out-of-band bootstrap procedure. No public bootstrap endpoint exists.

## Identity integration boundary

The backend now has a provider-neutral OIDC verification boundary:
- `OIDC_ISSUER`, `OIDC_AUDIENCE`, and `OIDC_JWKS_URL` must be configured from the selected provider's official discovery metadata.
- `OIDC_PROVIDER_ID` is Nomi's stable, short internal provider key; do not use email as an identity key.
- Only RS256 tokens with valid signature, issuer, audience, expiry, issued-at time and subject are accepted.
- `GET /api/v1/auth/me` resolves a verified `issuer + subject` identity to the internal `user_account` record.
- First verified login creates only an internal account mapping. It does not create an enterprise, membership, factory claim or supplier admission.
- Verified email is stored only when the provider asserts `email_verified=true`. An email collision with another identity returns HTTP 409 and requires explicit account linking.
- Locked/disabled internal accounts are denied even if the external token is valid.

No identity provider is selected or configured in this repository yet. The endpoint therefore returns HTTP 503 until the deployment environment is configured. Do not put provider secrets or tokens in Git.

## Migration policy

- Alembic is the only supported schema upgrade path for the backend.
- `0001_initial_schema` is an empty-database baseline that applies the reviewed 001–004 SQL in order.
- Never run the baseline against a database containing business data.
- Never use `stamp` unless the complete live schema has been independently fingerprinted and reconciled.
- The initial revision is intentionally non-destructive and has no downgrade.
- Later schema changes must be new immutable revisions; do not edit an applied revision.
- Application startup does not execute migrations.

This remains an implementation foundation, not a production-ready supplier workflow. Review/admission commands, private object storage and upload authorization, broader enterprise membership administration, audit hardening and backup/restore drills remain gated work. A real identity provider must be selected and configured before external users can log in.
