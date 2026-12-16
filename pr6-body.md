## TEAM-005 — core workbench acceptance fixes

Stacked on PR #2 (`design/page-inventory-v1`, base commit `2e40d6261fa408ab2f6070c1145cb94410404a4b`). Reviewing this PR alone shows only the acceptance fixes and regression tests.

- Baseline SHA: `2e40d6261fa408ab2f6070c1145cb94410404a4b`
- Branch: `fix/nomi-core-acceptance-v1`
- Latest HEAD: `8fcb02e9f3d392f3f47344421dda32b779ca540e`
- Backup ref before integration: `backup/pr6-before-integrate-8496554` (`849655499a02ef67eaa3451fb98fff74ae30cbc4`)
- Full TEAM-005 report: https://github.com/zhufengwei/nomi/pull/3#issuecomment-7586767573

### Fixes

1. **Search disclosure** — platform profiles could leak names through location/business-type matches; every result name/location/summary is now projected through the same `searchable_fields` authorization used for filtering (partial location-only, products-only and business-types-only cases covered).
2. **File-center cross-tenant writes** — shared readers cannot PATCH visibility or create/delete relations; mutations are owner-only.
3. **Shared file reads** — only `visibility='shared'` files with active relations on both sides plus an active cooperation relationship can be read cross-tenant. For each factory relation, both the viewing enterprise and the asset-owning enterprise must have an active factory relation to that factory, and the two enterprises must have an active enterprise-level cooperation relationship. The cooperation relationship is scoped to the enterprise pair, not to an individual factory.
4. **File-center read consistency** — shared readers see versions/status and can download clean content.
5. **Download descriptor leak** — file and product-image content use a tested streaming helper that closes handles on completion, disconnect and read failure.
6. **Product configuration concurrency** — `product.configuration_version` is a monotonic revision; structure/commercial-terms use an atomic conditional UPDATE in the transaction and return 409 with the current version. Two-writer test asserts exactly one success, one 409 and one version increment.
7. **Group-production product race** — a tested latest-selection tracker discards stale detail responses and suppresses updates after unmount.
8. **CI** — Frontend CI runs on `design/**` pull requests and `fix/**` pushes and now includes unit tests.

### Verification

- Backend (isolated PostgreSQL 16, empty DB): `alembic upgrade head` → `0024_file_visibility_shared`
- `pytest -q`: **124 passed, 2 skipped**
- `ruff check app tests alembic`: passed
- Frontend: `npm ci` (417 packages), `npm run lint`, `npm run typecheck`, `npm test` (4 passed), `npm run build` (19 routes) all passed
- Added PG16 precheck test: missing/renamed legacy `file_asset_visibility_check` makes migration `0024` fail closed.

### Migrations

- PR #2 baseline: `0022_group_order_integrity` — participant/group/buyer composite identity for group-production orders.
- `0023_product_config_version`: adds `product.configuration_version bigint not null default 1` with a positive CHECK; additive/backward compatible.
- `0024_file_visibility_shared`: replaces the exact legacy constraint `file_asset_visibility_check` with `ck_file_asset_visibility` allowing `shared`; the migration asserts the legacy constraint exists exactly once with the expected values and fails closed otherwise. No dynamic `%visibility%` deletion.
- Applied only to isolated test databases; no real/NAS/production migration was run.

### Known risks

- `frontend/package-lock.json` is committed and CI uses `npm ci`; dependency updates require regenerating the lockfile.
- No browser E2E; OIDC, trusted scanner and production object storage remain unconfigured/unverified.
- Group-production concurrency/idempotency is not stress-tested; platform operations/audit APIs remain missing.
- Integration required a force-push; recovery ref `backup/pr6-before-integrate-8496554` is retained.

Not merged, not deployed, no production configuration changed.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
