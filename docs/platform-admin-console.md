# Platform operations console (NOMI-PLATFORM-ADMIN-CONSOLE-001)

Independent platform-operations console served under `/platform-admin` by the
Next.js app in `frontend/`. It is separate from the enterprise workbench: no
enterprise page, API or data model is modified by this app.

## Architecture

- **UI layer:** Refine 5 (`@refinedev/core` 5.0.12, MIT) +
  `@refinedev/nextjs-router` 7.0.5 (MIT) on Next.js 16 App Router and antd 6.
  `@refinedev/antd` is intentionally **not** used: its peer requirement is
  `antd ^5.23`, which conflicts with the repository's antd 6. Lists, tables and
  forms are antd 6 components driven by Refine data hooks.
- **Business API / policy enforcement:** FastAPI is the only business API and
  the only authorization enforcement point. The console never connects to
  PostgreSQL and never receives database credentials.
- **AuthN:** Logto-compatible OIDC authorization code + PKCE. The console-local
  BFF (`frontend/src/app/api/platform-admin/*`) keeps the access token in an
  HttpOnly cookie and forwards it as a Bearer token. FastAPI verifies signature,
  issuer, audience and expiry against the OIDC JWKS on every request.
- **AuthZ:** database grants only. Effective platform access requires an active,
  unexpired, global `user_platform_role` → `platform_role` →
  `platform_permission` row. Enterprise memberships and token role claims are
  never consulted for platform access.
- **Audit:** every console mutation writes `platform_audit_event` in the same
  transaction. Denied platform-console requests are recorded with
  `action=platform_admin.access.denied` and `outcome=denied`. Audit query is
  read-only; there is no delete route and no delete control in the UI.

## Pages and API status

Every page renders its own status tag plus the exact endpoints it calls.

| Page | Route | Status | APIs |
|---|---|---|---|
| Platform overview | `/platform-admin/overview` | Real API | `GET /api/v1/platform/admin/overview` |
| Enterprise review | `/platform-admin/enterprises`, `/enterprises/{id}` | Partial | `GET /api/v1/platform/admin/enterprises`, `GET .../{id}`, `POST .../{id}/status` |
| User management | `/platform-admin/users` | Real API | `GET /api/v1/platform/admin/users`, `GET .../{id}`, `POST .../{id}/status` |
| Review center | `/platform-admin/reviews` | Real API | `GET /api/v1/platform/admin/reviews`, existing `GET/POST /api/v1/platform/supplier-applications/{id}/*` |
| Factories | `/platform-admin/factories` | Partial (read-only) | `GET /api/v1/platform/admin/factories` |
| Products | `/platform-admin/products` | Partial (read-only) | `GET /api/v1/platform/admin/products` |
| Files | `/platform-admin/files` | Partial | `GET /api/v1/platform/admin/files`, existing attachment download |
| Security audit | `/platform-admin/audit` | Real API (read-only) | `GET /api/v1/platform/admin/audit-events` (no DELETE) |
| System config | `/platform-admin/system-config` | Real API (read-only) | `GET /api/v1/platform/admin/system-config` |

### Why "partial"

- Enterprise review shows applications and review records but has no platform
  API for field-level enterprise profile diffs or online profile editing. The
  enterprise workbench remains the writer of enterprise profile data.
- Factory and product pages are read-only because no platform-side processing
  API exists yet (no platform edit/archive/re-merge endpoints). No mock actions
  are shown.
- Files exposes application-attachment metadata and scan state. Download reuses
  the existing platform attachment endpoint, which requires the attachment to
  belong to the current immutable revision and to be `clean`. Generic
  `file_asset` download / quarantine operations are **BLOCKED** (no API
  contract).

### Missing / blocked API contracts

| Capability | Status | Needed contract |
|---|---|---|
| Enterprise profile field-level review (diff/accept/reject) | BLOCKED | Revision diff + field decision endpoints, object-level authorization |
| Enterprise admission suspend/revoke from console | BLOCKED | `supplier_admission` platform mutation API (permission exists; endpoint not implemented) |
| Platform factory/product processing (archive, merge, unpublish) | BLOCKED | Platform write APIs with tenant/object checks and audit |
| Generic file-asset download / quarantine / retention | BLOCKED | Platform file policy API that preserves scan and revision binding |
| System configuration write | NOT IMPLEMENTED (by design) | Deployment-time change control; console is read-only |
| Time-series / trend analytics | BLOCKED | Aggregation API with explicit metric definitions |

## Database

Alembic `0014_platform_admin_console` seeds:

- permissions `platform_admin.read`, `platform_admin.manage`,
  `platform_audit.read`;
- role `platform_admin` with those permissions plus the existing supplier
  application read/review/supplement/decide permissions.

The migration grants the role to **no account**. The first operator is granted
through the audited, out-of-band DBA script
`backend/scripts/bootstrap_platform_admin.sql` (requires the account to have
completed a verified OIDC login first). It is deliberately not exposed as an
HTTP endpoint, so a platform access manager cannot self-escalate into the
console role. Existing supplier review roles can still be granted through the
normal platform access API. There is no hard-coded administrator and no hidden
super-admin entry.

## Local development

Backend (empty PostgreSQL 16 database):

```powershell
cd backend
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
$env:DATABASE_URL = "postgresql+asyncpg://USER:PASSWORD@127.0.0.1:5432/nomi_dev"
alembic upgrade head
uvicorn app.main:app --port 8000
```

Frontend:

```powershell
cd frontend
npm ci
$env:NOMI_API_BASE_URL = "http://127.0.0.1:8000"
$env:NOMI_OIDC_ISSUER = "https://your-logto-issuer"
$env:NOMI_OIDC_AUTHORIZATION_ENDPOINT = "https://your-logto-issuer/oidc/auth"
$env:NOMI_OIDC_TOKEN_ENDPOINT = "https://your-logto-issuer/oidc/token"
$env:NOMI_OIDC_CLIENT_ID = "nomi-platform-admin"
$env:NOMI_OIDC_REDIRECT_URI = "http://127.0.0.1:3000/api/platform-admin/auth/callback"
$env:NOMI_OIDC_RESOURCE = "nomi-platform-admin-api"
npm run dev
```

The Logto application must issue a JWT access token for the
`nomi-platform-admin-api` resource; FastAPI validates that audience. Never put a
client secret, database URL or token into `NEXT_PUBLIC_*` variables.

## Tests

- Backend: `pytest` (negative tests: enterprise Owner/Admin get 403, operators
  cannot disable themselves, audit DELETE is 405) and `ruff check`.
- Frontend: `npm run lint`, `npm run typecheck`, `npm run build`.
- Chromium E2E: `npm run e2e` after `npm run build`. It starts a disposable OIDC
  test provider, the real FastAPI backend and the production Next build, then
  verifies admin sign-in, a persisted review decision, audit query/immutability,
  enterprise Owner/Admin denial at both UI and API level, and mobile layout.
  Requires Node >= 22, Chrome/Chromium, a migrated isolated development
  database and `backend/.venv`. Use a **dedicated** E2E database (the runner
  defaults to `nomi_platform_admin_e2e`) because every run seeds a pending
  application; override with `NOMI_E2E_DATABASE_URL`. Never point it at a
  shared test database that assumes an empty review queue.

## Rollback

1. Revert the Draft PR / delete the branch; the enterprise workbench is
   untouched.
2. If the migration was applied to a development database, `alembic downgrade
   0013_group_production` removes the seeded role/permissions. It fails
   deliberately while any account still holds `platform_admin`; revoke those
   grants first.
3. No production migration, deployment or DNS/secret change is part of this
   work.

## Coordination with the Logto / workbench frontend branch

`main` currently contains no Next.js application; `frontend/` was a placeholder.
This branch creates the app skeleton and a console-local OIDC BFF. PR #47
(Logto auth integration) maintains the shared workbench BFF. Before merging
both, unify:

- session cookie names/paths and refresh behavior;
- OIDC client and API resource configuration;
- `frontend/package.json`, root layout and global styles (expected conflicts).

Recommended order: land the workbench frontend first, then move the
`/platform-admin` routes into that application and delete the duplicate BFF.

The new Alembic revision is a sibling of 0014+ revisions on parallel branches;
merge with an Alembic merge revision rather than rewriting history.
