# NOMI Product Taxonomy v1 — bounded seed operator notes

- Status: Draft PR, local/development operator tooling only
- Source of truth: [NOMI_PRODUCT_TAXONOMY_AND_ATTRIBUTE_MODEL_V1.md](NOMI_PRODUCT_TAXONOMY_AND_ATTRIBUTE_MODEL_V1.md) (PR #18)
- Manifest: `backend/app/taxonomy/nomi_taxonomy_v1_seed.json`
- Seeder library: `backend/app/taxonomy/seed_v1.py`
- CLI: `backend/scripts/seed_nomi_taxonomy_v1.py`
- Tests: `backend/tests/test_nomi_taxonomy_seed.py`

## Bounded scope

The manifest is the approved Option A V1 seed (GitHub Issue #7, 2026-12-15):

- `scheme_code = NOMI`, `scheme_version = v1`, `taxonomy_version = v1`
- 58 category nodes: 18 top-level families `N01`–`N18` (`parent_code = null`)
  and 40 second/third-level nodes from PR #18 §4 examples
- 11 attribute templates (`template_version = 1`) with attributes, options,
  units and required flags taken from the frontend contract fixture
  `frontend/src/lib/product-taxonomy.ts` (`ATTRIBUTE_TEMPLATES`)
- No invented nodes, no external standard codes: GS1 GPC / UNSPSC / ETIM stay
  unmapped and no external mapping rows are created
- N14 industrial turnover crate / material box placeholder has no code and is
  not seeded (PR #18 ruling C)

## Manifest version and checksum rules

- The manifest file carries `manifest_format_version = 1` and a top-level
  `checksum` object: `algorithm = sha256`, `value` = SHA-256 over the manifest
  without the `checksum` key, serialized as canonical JSON:
  `sort_keys=true`, `ensure_ascii=false`, compact separators `(",", ":")`,
  encoded as UTF-8.
- The CLI/library verifies the checksum and structural invariants *before* any
  database connection is opened. A tampered manifest (content or checksum
  mismatch, duplicate/unknown codes, parent cycle, depth > 4, wrong sort order,
  unexpected keys, invalid attribute data types/options/units, pending-review
  placeholder name, N14 child) aborts immediately.
- Any content change requires a new reviewed manifest/version; do not edit
  rows in place to "fix" a published version.

### Deterministic ordering

- Top-level `N01`–`N18`: `sort_order` 10, 20, …, 180.
- Children: direct children of each parent are ordered by `category_code`
  ascending and receive 10, 20, 30, … (sibling-scoped).
- Template attributes and attribute options keep manifest/fixture order and
  receive 10, 20, 30, ….

### Attribute definition code scoping

`product_attribute_definition.attribute_code` is globally unique in the
existing schema, while some fixture attribute codes (`material`, `forming`,
`structure`, `size`) have template-specific labels/options/descriptions. To
keep every template's fixture attributes, options, units and required flags
exact without merging option sets across templates:

- If all occurrences of an `attribute_code` across the 11 templates share one
  signature (label, data_type, description, unit, options), the definition code
  is the plain `attribute_code`.
- Otherwise each occurrence uses `<category_code lowercased, '-' -> '_'>_<attribute_code>`,
  e.g. `n06_02_01_material` and `n06_01_01_material`. The manifest stores
  `definition_code` explicitly for each template attribute.

Template-level `default_unit_code` and `is_required` remain per template, as
the schema intends.

## Preview (default) and apply

Run from `backend/` against a local/dev PostgreSQL 16 database only:

```powershell
# Preview / dry-run: prints would_insert / would_skip / conflicts; writes nothing.
$env:DATABASE_URL = "postgresql+asyncpg://gnb:gnb_local_change_me@localhost:5432/gnb"
.\.venv\Scripts\python.exe scripts\seed_nomi_taxonomy_v1.py
```

```powershell
# Explicit apply: INSERT-only in a single transaction; aborts on any conflict.
$env:DATABASE_URL = "postgresql+asyncpg://gnb:gnb_local_change_me@localhost:5432/gnb"
.\.venv\Scripts\python.exe scripts\seed_nomi_taxonomy_v1.py --apply
```

Optional flags: `--manifest PATH` (defaults to the packaged v1 manifest),
`--database-url URL` (defaults to `DATABASE_URL`). The report is JSON printed
to stdout. Exit codes: `0` success (clean preview or applied), `2` conflicts
or missing database URL, `3` manifest checksum/validation failure, `4`
production guard.

The seed is **not** an Alembic migration and is **not** executed at
application startup. Schema must already be at the current Alembic head
(no new migration is added by this slice).

## Immutability and conflict rules

- Category key: `(scheme_code, scheme_version, category_code)`.
- Attribute definition key: `attribute_code` (the manifest `definition_code`).
- Option key: `(attribute_definition_id, option_code)`.
- Template row key: `(category_id, attribute_definition_id, template_version)`.
- Existing identical rows are skipped; a second `--apply` reports zero inserts
  and changes nothing.
- Existing rows with any differing field (name, parent, description,
  `is_active`, `sort_order`, definition type/label/description/unit_dimension,
  option label/order/active flag, template required flag/order/unit/config)
  abort with a conflict report and no writes. Published version content is
  never overwritten.
- Unexpected extra option rows for a seeded definition, unexpected extra
  template rows for a seeded category/version, or any other template version
  for a seeded category also abort (fail closed).
- No `UPDATE`, `DELETE` or `TRUNCATE` is issued. Rows are never deleted.
- Only these tables are written: `gnb_product_category`,
  `product_attribute_definition`, `product_attribute_option`,
  `product_category_attribute`.
- `enterprise_product_category`, `product_enterprise_category`,
  `product_gnb_category`, `product`, enterprise data and capability
  declarations are never touched.

## Production boundary

- Do **not** run preview or apply against a production database (or any shared
  database) without separate approval. Preview still opens a read connection;
  run it against a local/dev database only.
- `--apply` refuses to run when `APP_ENV` is `production` / `prod`; this is a
  guard rail, not a substitute for operational approval.
- No merge, deployment, production migration or production seed is authorized
  by this slice.

## Verification

```powershell
cd backend
ruff check app tests scripts alembic
pytest -q tests/test_nomi_taxonomy_seed.py
```

PostgreSQL integration tests use the existing disposable test database guard
(`NOMI_TEST_DATABASE_URL`, `NOMI_TEST_DATABASE_DISPOSABLE`, disposable
`PRIVATE_STORAGE_ROOT` / `NOMI_TEST_STORAGE_ROOT`) and skip cleanly when that
environment is unavailable. Manifest-only tests run without a database.
