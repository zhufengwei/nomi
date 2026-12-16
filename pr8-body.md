## Summary

Adds a design-only architecture proposal for Issue #7, based on read-only inspection of the current product media, supplier attachment, and scanner callback paths.

The proposal decouples enterprise product uploads from supplier application editability while preserving one private file/version scanning lifecycle and legacy supplier attachment compatibility.

## Revision 3 baseline

- Base branch: `fix/nomi-core-acceptance-v1` (PR #6)
- PR #6 HEAD / base SHA: `8fcb02e9f3d392f3f47344421dda32b779ca540e`
- PR #2 HEAD (PR #6 base): `2e40d6261fa408ab2f6070c1145cb94410404a4b`
- Design HEAD: `fd8cc13db80e932a7f470f71effca86de886222c`
- Backup ref: `backup/pr8-before-design-rebase-cc69336` → `cc69336002283d1c1485b298a8ed7da22f61a463`
- Current migration chain: `0021_product_image_asset → 0022_group_order_integrity → 0023_product_config_version → 0024_file_visibility_shared` (single head). Future design starts after `0024`.

## Revision 3 changes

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
