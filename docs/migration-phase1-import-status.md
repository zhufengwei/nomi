# NOMI migration phase 1 — source import status

Date: 2026-12-10

## Verified repository state

- Destination repository: `zhufengwei/nomi`
- Working branch: `migration/legacy-source-audit`
- Comparison base: `main`
- The migration branch contains the audited supplier-portal/workbench source chain plus independent membership, private-storage, reviewer-snapshot and backup/restore additions.
- Source import and CI verification were performed through GitHub. The user's local `D:\` working directory was not accessed or modified.

## Imported and reconciled areas

- FastAPI backend, configuration, database session, API route modules and selected tests.
- Supplier enrollment, platform review, factory workbench, enterprise search, product catalog, cooperation messages and group production.
- Private local storage adapter, upload intents, attachment metadata, scan-job ledger and reviewer revision-snapshot authorization test.
- Alembic revisions 0001–0013, including the previously missing `0003_attachment_metadata` revision. The `0003` SQL bootstrap file and the Alembic revision are distinct artifacts; both are now present.
- Canonical SQL bootstrap files 0001–0005 under `backend/alembic/sql/`.
- GitHub Actions workflows, Docker Compose configuration, environment examples, backup/restore scripts and operational runbook.
- Portal static prototype, API client, company application bridge, reviewer UI and factory workbench prototype.
- Current NOMI bilingual marketing site. The older GNB marketing site is preserved under `docs/legacy-source/marketing-site-v1/` and is not the active site.
- Earlier product drafts, design reviews and the old mobile collector prototype are preserved under `docs/legacy-source/` as historical references.

## Independent source changes incorporated

- PR #32: active enterprise membership can read linked supplier applications; owner/admin/editor can write; viewer is read-only. Regression tests added.
- PR #33: private local storage adapter and filesystem security tests added.
- PR #35: reviewer attachment access is constrained to the exact immutable revision snapshot; regression test added.
- PR #25: PostgreSQL backup/restore scripts and runbook added. These have syntax/safety CI coverage only; no real restore drill has been performed.

## CI verification evidence

- Backend CI: Alembic `upgrade head` succeeded; **81 tests passed**; Ruff reported all checks passed. One non-blocking warning was reported.
- PostgreSQL 16 schema CI: passed against a disposable PostgreSQL 16 service; the schema assertion checked the expected 88 public tables and key authorization/constraint invariants.
- Prototype CI: JavaScript syntax, API contract, company application workflow and reviewer attachment UI contract checks passed.
- Compose Configuration CI: passed.
- PostgreSQL Backup Script CI: PowerShell parsing and safety-guard checks passed.
- An earlier database-schema CI run failed because it referenced the old `docs/database/` SQL paths. The workflow was corrected to use the canonical `backend/alembic/sql/` files; the subsequent run passed.

## Remaining production gates (not migration blockers)

1. OIDC provider selection, credentials and production callback configuration remain unprovisioned.
2. Malware scanner provider and production private object-storage provider remain unconfigured. The safe unavailable scanner state must never be interpreted as clean.
3. The static portal remains a prototype, not a production-deployed application.
4. The active marketing site's `contact@nomi.global` address is a placeholder and must be replaced with a confirmed address before public launch.
5. Backup/restore scripts still require a controlled disposable-PostgreSQL restore drill before production use; they do not back up private object storage.
6. No production deployment or production database migration was performed.

## Product boundary adjustments

- Enterprise data remains enterprise-declared and disclosure-controlled.
- Submission is not admission.
- No third-party factory verification, certification, site inspection or product testing service is activated in Phase 1.
- Historical GNB marketing content and product documents are archived, not treated as current NOMI requirements.
- Enterprise membership access is explicitly role-checked; viewer membership is read-only.
- Internal cooperation messages are not mixed with AI or external-web leads.

## Decision

The source/dependency gaps identified in the first import report have been closed. PR #1 was squash-merged into `main` at commit `6034b5217ebe723e37bad8488f01f4b6c9991471`; the merged `main` tree was verified. This completes the source migration, but it is **not** a production launch approval. Old GNB remains unchanged.
