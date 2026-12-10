# NOMI source migration — final audit

Date: 2026-12-10

## Result

The audited NOMI supplier-portal/workbench source set has been consolidated into this repository on `migration/legacy-source-audit`. PR #1 was squash-merged into `main` at commit `6034b5217ebe723e37bad8488f01f4b6c9991471`. The merged main tree was verified at 161 tracked files; the current main tip is `ec3b730eec034b24e514f5d5e3ca860f748d25b5` after the migration-status documentation updates.

This is a source migration and automated CI validation result. It is not a production deployment or a production-readiness approval.

## Source coverage

- The cumulative supplier-portal/workbench source branch `feat/factory-workbench-v1` (PR #36) contains 118 files, including 95 backend/prototype/CI/config source paths. All active code/config paths are represented in NOMI; the historical prototype review report was moved to `docs/legacy-source/prototype/`.
- The two intentional source adaptations are the NOMI root README and the database-schema workflow. The workflow now applies the canonical SQL files from `backend/alembic/sql/` rather than relying on archived design documents.
- The supplier application access module also includes the enterprise-membership security change from PR #32, so its blob intentionally differs from the PR #36 source snapshot.
- Alembic versions 0001–0013 are present and the dependency chain is continuous. The previously missing `0003_attachment_metadata` revision was recovered from PR #30.
- Required bootstrap SQL 0001–0005, backend storage dependencies, and the missing regression tests are present.

## Incorporated pull requests and source streams

| Source | Treatment in NOMI |
|---|---|
| PR #22 and #23 | Product/database baseline and supplier portal backend/prototype included through the cumulative source chain; selected design docs archived. |
| PR #24/#25 | PostgreSQL backup/restore scripts, runbook and PowerShell syntax/safety CI included. |
| PR #26/#27/#29 | CORS hardening and Compose/Alembic alignment included in the cumulative source chain. |
| PR #28 | Design-only attachment gate archived; its duplicate-table proposal is not treated as current implementation. |
| PR #30/#34 | Attachment metadata, upload intents, scan-job ledger and attachment API included; Alembic revision 0003 recovered. |
| PR #31 | Previous bilingual marketing site archived; a new NOMI landing site is the active site. |
| PR #32 | Enterprise membership access included: active owner/admin/editor can write; active viewer is read-only. |
| PR #33 | Private local storage adapter and filesystem security tests included. |
| PR #35 | Reviewer attachment immutable-revision snapshot isolation test included. |
| PR #36 | Factory workbench, enterprise directory, products, messages and group-production source included. |
| PR #18/#19/#20/#21 | Earlier product reviews, private-factory-intelligence drafts and mobile collector prototype archived as historical material. |

PRs #1–#17 concern an earlier CRM / sales-visit prototype and remediation stream. They were excluded from active NOMI code because they represent a different product workflow. The original GNB repository and its branch history remain unchanged.

## Automated verification

- Backend CI: Alembic `upgrade head` succeeded; 81 tests passed; Ruff reported all checks passed. One non-blocking warning was emitted.
- PostgreSQL 16 schema CI: passed on a disposable PostgreSQL 16 service; the workflow asserted 88 public tables and key authorization/constraint invariants.
- Prototype CI: JavaScript syntax, API contract, company application workflow and reviewer attachment UI contract checks passed.
- Compose Configuration CI: passed.
- PostgreSQL Backup Script CI: PowerShell parse and safety-guard checks passed.

An earlier database-schema run failed because the workflow referenced old `docs/database/` paths. The workflow was corrected to use the canonical Alembic SQL files and the subsequent run passed. Intermediate backup-script workflow attempts also ran while the four-file artifact set was still being added; the final complete-set run passed. After merge, all five workflows were rerun on the main merge commit and passed: Backend CI, PostgreSQL 16 schema CI, Prototype CI, Compose Configuration CI, and PostgreSQL Backup Script CI.

## Active product and security boundaries

- Enterprise information is self-declared and disclosure-controlled; submission is not admission.
- No third-party factory verification, certification, site inspection or product testing service is activated in Phase 1.
- Equipment is registered as declared data; there is no automatic capacity inference or capacity-calibration center.
- Enterprise membership and viewer read-only behavior are enforced in supplier application routes.
- Reviewer attachment listing/download is limited to the exact immutable revision snapshot and matching checksum/version references.
- An unavailable malware scanner never means clean. A production scanner and production object-storage provider are not configured.
- External search/AI leads are not written as platform cooperation messages.

## Remaining non-migration gates

1. Configure the production OIDC provider, credentials and callback.
2. Select and configure production private object storage and a trusted malware-scanning provider; keep attachment downloads unavailable until trusted scan results exist.
3. Complete browser-level end-to-end testing and a deployment rehearsal.
4. Replace the placeholder marketing contact address before public launch.
5. Run a disposable PostgreSQL 16 backup/restore drill. The scripts currently cover PostgreSQL only, not private object storage.
6. Source migration PR #1 was squash-merged into `main` at `6034b5217ebe723e37bad8488f01f4b6c9991471`. Do not treat the merge as permission to deploy.

## Repository safety

- Old `zhufengwei/GNB` was not modified or deleted.
- The migration branch was squash-merged through PR #1; `main` contains the migrated source.
- No production database, paid service, cloud storage bucket, OIDC secret or deployment was created or changed.
- The user's local Windows directory was not accessed or modified by this GitHub-side migration.