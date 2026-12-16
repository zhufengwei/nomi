## Summary

Adds a design-only architecture proposal for Issue #7, based on read-only inspection of the current product media, supplier attachment, and scanner callback paths.

The proposal decouples enterprise product uploads from supplier application editability while preserving one private file/version scanning lifecycle and legacy supplier attachment compatibility.

## Current baseline (post-rebase, 2026-12-11)

- Design HEAD: `381d3dadf1f41b72b8570a3ae5a3bada9c60e275`
- Base branch: `fix/nomi-core-acceptance-v1` (PR #6) @ `9de9b201d3a9c046060f8c5f0fad9e09fd2dbedb`
- PR #2 HEAD (PR #6 base): `4610327fa8f9c47b57696e0370f18be96603bfa2`
- Current migration chain: `0021_product_image_asset → 0022_group_order_integrity → 0023_product_config_version → 0024_file_visibility_shared` (single head). Future design starts after `0024`.
- Status: **DESIGN ONLY / NOT EXECUTED / NOT ALEMBIC-MANAGED / DO NOT RUN**. Draft PR; implementation remains **BLOCKED**.
- PR #8 changes only two design files: `docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1.md` and `docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1_DDL_DRAFT.sql`. No application code, Alembic migration or CI file is added by this PR.

### CI evidence boundary

PR #6's `database-schema` and Compose workflows validate their own fixture-drift and upload_session/membership ACL gates. When the rebased branch was pushed, those PR #6 workflows also ran on it (runs `48702651018`, `48702651027`, `48702651025` at commit `8dcc548`, all success), including a real `git fetch` of the fixture `SOURCE_SHA` and the branch tip. They do **not** execute the PR #8 design DDL. The docs-only tip `dfcb8e2` triggered no checks. The design DDL has no execution or CI evidence of its own; all PG16 results are submitter-reported and not independently reproduced.

## Rebase history (2026-12-11)

- 24 design commits were replayed in their original order (no squash, no merge) from the old base PR #6 `f5d6c63` onto PR #6 `9de9b20`; there were no conflicts, and the `docs/architecture` tree after replay is byte-identical to the pre-rebase tip `7db897f`.
- Baseline commit: `8dcc548` (`docs(pr8): rebase the design baseline onto PR #6 9de9b20`). Documentation-only follow-up: `dfcb8e2` (CI attribution).
- Historical pre-rebase baseline (not current): PR #6 `f5d6c63`; PR #8 `3c0de0f` (reviewed design baseline), `87614bd`, `7db897f` (pre-rebase tip); PR #2 `a58d424`.
- Revision 5 (REV7) closes OWN-014 P1-1/P1-2/P2, OWN-013 INT-3, OWN-017/018/019/022/024. F.4b/F.5b now require the complete four-function E.11 writer set with exact signatures, runtime EXECUTE, no PUBLIC, SECURITY DEFINER, `nomi_migration` ownership and the fixed `search_path=pg_catalog, public`; replay is gated on the application and membership ACLs are hardened. F.4/F.5 also reject effective runtime `CREATE` on any non-system schema (OWN-045), paired with the PR #6 OWN-044 bootstrap convergence. See the design header and §11.24–§11.27.

## Revision 4 changes (historical)

- Rewrote the DDL draft as one ordered, self-consistent revision: role topology assertions, executable fail-closed prechecks (B.1–B.8), deterministic backfills (D.1–D.3), INSERT and UPDATE owner guards, the full SECURITY DEFINER completion function, a single canonical scan-verdict writer (`nomi_apply_scan_verdict`), one active job per (version, provider), and exactly-one-target relation constraints.
- Freezes phase 1 to one scan policy (`default_v1`) and adds `UNIQUE (file_asset_id, version_no)`.
- Adds design §11 with item-by-item closure for CHATGPT-PR8-REV3-REVIEW-001 P1-A…P1-D / P2-E/F and DB-REVIEW-002 M2/M4/N3, plus additional PostgreSQL 16 tests (all **NOT RUN**).
- No application code, migration or database was executed; implementation remains **BLOCKED**.
- Historical revision 4 baseline: PR #6 `569ea27a267a26bc0af42a4d52124cdba8fc2c9a`, PR #2 `2e40d6261fa408ab2f6070c1145cb94410404a4b`, design HEAD `a512e28849c32a3408e20539159d5dda83b2f127`; previous design heads revision 4 `23d32a12bc4cb7434020db4bbfe4183c81034753`, revision 3 `fd8cc13db80e932a7f470f71effca86de886222c`. Backup refs: `backup/pr8-before-rev4-rebase-23d32a1` → `23d32a12bc4cb7434020db4bbfe4183c81034753`; `backup/pr8-before-design-rebase-cc69336` → `cc69336002283d1c1485b298a8ed7da22f61a463`. These SHAs are history only.

## Revision 3 changes (history)

- Records the fixed-SHA evidence that the file center and product media still depend on `supplier_application_attachment` for upload, clean state, owner resolution and shared reads.
- Defines one canonical owner (`file_asset.owner_enterprise_id`), one canonical scan state (`file_asset_version_scan_state`), and immutable version metadata/content identity.
- Replaces the `0021` product-image trigger additively so session-only clean versions can bind without an attachment.
- Adds the shared historical-version policy: partners see/download the latest clean version only; owners retain historical access; revocation applies to the next request; frontend hiding is not a security control.
- Documents the scanner worker boundary honestly: queue/claim/callback contracts exist, but no runnable worker/provider is in the repository; end-to-end scanning is explicitly NOT IMPLEMENTED / NOT RUN.
- Expands the caller matrix, closure table for DB-ARCH-001 / DB-REVIEW-001 / INT-1 / INT-2 / Addendum-01, and the PostgreSQL 16 design test matrix.

## Review focus

- Canonical ownership and privilege enforcement (no runtime superuser/GUC bypass)
- Deterministic fail-closed scan-state backfill (no `min()` selection)
- Version scan state, job/claim/lease/callback atomicity and idempotency
- Legacy supplier attachment compatibility and canonical reader contract
- Shared historical version access and revocation semantics
- Migration ordering, prechecks, batches and forward-only recovery

## Safety

- Documentation only; no application code, migration or database was changed or executed.
- All PG16/HTTP/API tests in the design are **NOT RUN**.
- Does not modify PR #6, PR #2 or `main`; no merge or deployment.
- Implementation remains **BLOCKED** until owner/scan-state migrations, product-image trigger replacement, a real scanner worker/provider, and PG16/E2E acceptance are completed.

🤖 Generated with [Claude Code](https://claude.com/claude-code)
