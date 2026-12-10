# NOMI migration phase 1 — source import status

Date: 2026-12-10

## Verified repository state

- Destination repository: `zhufengwei/nomi`
- Working branch: `migration/legacy-source-audit`
- Comparison base: `main`
- Latest GitHub compare result: branch is 91 commits ahead of `main`; 71 changed paths (70 added, 1 modified).
- This is a GitHub-side source import. It is not a local build or runtime verification.

## Imported areas

- Backend FastAPI entry point, configuration, database session, API route modules.
- Supplier enrollment and platform review APIs.
- Workbench APIs for factory search, products, messages and group production.
- A subset of attachment upload and scan-job APIs/storage.
- Alembic migration files 0001, 0002, and 0004–0013.
- A subset of backend tests for health, identity, permissions, supplier applications, attachment scanning and workbench.
- Portal static prototype files, including the factory workbench revision.
- A new bilingual marketing site (English and Simplified Chinese) written to NOMI's current positioning.

## Important gaps and gates

1. Alembic revision 0003 is absent from the imported set. Migration history must be reconciled before any database upgrade.
2. Attachment storage dependencies are incomplete; do not enable uploads in a live environment.
3. The scanner integration remains a safe unavailable implementation unless a real scanner is configured. An unavailable scan must never be interpreted as clean.
4. OIDC/production identity provider configuration and secrets are not provisioned here.
5. Backend test files are imported but have not been executed in a local environment.
6. Database schema has not been applied to a real PostgreSQL instance in this migration branch.
7. Frontend prototype is static and must not be described as a fully integrated production UI.
8. Marketing email `contact@nomi.global` is a placeholder and must be replaced with a confirmed address before public launch.

## Product boundary adjustments

The new landing pages describe NOMI as a supplier information network. Enterprise information is self-declared and enterprise-controlled for disclosure. The new pages do not claim NOMI performs factory verification, certification, site inspections, product testing or third-party audit work.

## Decision

Keep this branch isolated. Do not merge into `main` until the missing migration, dependency closure, local compile/test, database migration and frontend checks have passed. Old GNB remains unchanged.
