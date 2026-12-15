# NOMI Product Taxonomy API Contract V1

- Status: implementation slice, Draft PR
- Baseline: PR #6 `71a1342` (contains all PR #2 code; PR #2 `4610327` is docs-only)
- Design source: PR #18 `docs/product/NOMI_PRODUCT_TAXONOMY_AND_ATTRIBUTE_MODEL_V1.md` §5, 7, 8, 9, 11, 12, 15
- Database: PostgreSQL 16, Alembic `0025_nomi_product_taxonomy_v1`

This slice reuses `gnb_product_category` (NOMI scheme v1), `product_gnb_category`
and `product_enterprise_category`. It does not create a parallel taxonomy table
and does not modify existing product classification data.

## Common semantics

- All endpoints require a valid Bearer identity token (`401` without one).
- Mutations require an active enterprise membership role `owner`, `admin` or
  `editor` (`403` otherwise). Reads require any active membership where an
  `enterprise_id` is in scope.
- Unknown or cross-tenant resources return `404`; they are not distinguished
  from missing resources.
- Enterprise capability declarations are self-declared (`source_kind =
  enterprise_declared`). `active` never means verified or certified.
- No endpoint creates products, factory process capabilities, capacity records,
  or application snapshots.

## 1. List taxonomy categories

`GET /api/v1/workbench/product-categories`

| Query | Default | Rules |
|---|---|---|
| `scheme_code` | `NOMI` | must be exactly `NOMI` in V1; other values return `422` |
| `scheme_version` | `v1` | must be exactly `v1` in V1; other values return `422` |
| `parent_id` | none | UUID; filters direct children |
| `q` | none | ≤120 chars; matches category name or code |
| `include_inactive` | `false` | when false only `is_active = true` |

Only the published NOMI v1 taxonomy is exposed to enterprise clients. External
standards (GS1/UNSPSC/ETIM) require a separate licensed, version-fixed and
approved mapping/publication flow and are not reachable through this endpoint.
An empty `items` array means the taxonomy has not been published yet; the UI
must show "taxonomy not published", not a load failure.

Response `200`:

```json
{
  "scheme_code": "NOMI",
  "scheme_version": "v1",
  "items": [
    {
      "category_id": "uuid",
      "scheme_code": "NOMI",
      "scheme_version": "v1",
      "category_code": "N02",
      "category_name": "服装与服饰",
      "parent_id": null,
      "description": null,
      "is_active": true,
      "sort_order": 10
    }
  ]
}
```

Ordering: `sort_order`, `category_name`, `category_code`. The response is flat;
clients build the tree from `parent_id`.

## 2. Set a product's primary category

`PUT /api/v1/workbench/products/{product_id}/classification`

```json
{
  "enterprise_id": "uuid",
  "primary_category_id": "uuid"
}
```

Rules:

- Product must belong to `enterprise_id` (`404` otherwise).
- Category must exist in `NOMI` / `v1` and be active (`422` otherwise).
- V1 allows exactly one primary category. Any previous primary relation is
  demoted (row retained, `is_primary=false`,
  `confirmed_by_enterprise=false`, `confirmed_at=null`).
- The confirmed relation is written with `is_primary=true`,
  `confirmed_by_enterprise=true`, `confirmed_at=now()`.
- Enterprise-owned category relations (`product_enterprise_category`) and the
  legacy `category_name` field are not touched.
- Category validation runs in the same transaction as the write and locks the
  category row (`FOR SHARE`); a concurrent deactivation waits for this write,
  and a category that is already inactive returns `422` without writing any
  relation.
- Concurrent writes that violate the single-primary partial unique index
  (`uq_product_primary_gnb_category`) return `409`. Any other integrity
  failure is a server error (`500`) and is never reported as a concurrency
  conflict.

Response `200`:

```json
{
  "product_id": "uuid",
  "primary_category_id": "uuid",
  "confirmed_by_enterprise": true,
  "confirmed_at": "2026-12-12T00:00:00Z"
}
```

## 3. Enterprise product capability declarations

Base path: `/api/v1/workbench/enterprise-product-capabilities`

### List

`GET ?enterprise_id=uuid&include_withdrawn=false`

Any active member may read. Withdrawn declarations are excluded by default.

```json
{
  "items": [
    {
      "capability_id": "uuid",
      "enterprise_id": "uuid",
      "category_id": "uuid",
      "category_code": "N02",
      "category_name": "服装与服饰",
      "scheme_code": "NOMI",
      "scheme_version": "v1",
      "capability_scope": "self_performed",
      "declaration_note": "针织类自有产线",
      "source_kind": "enterprise_declared",
      "status": "active",
      "declared_at": "...",
      "updated_at": "...",
      "factory_ids": ["uuid"],
      "factory_relations": [
        {
          "factory_profile_id": "uuid",
          "enterprise_factory_relation_id": "uuid",
          "relation_status": "active"
        }
      ]
    }
  ]
}
```

`factory_relations` reports the exact stored relation id and its **current**
`relation_status` (`active` / `ended` / `disputed` / `unknown`). Declarations
keep historical links, so clients must not present an `ended` or `disputed`
relation as a currently active factory.

### Create

`POST`

```json
{
  "enterprise_id": "uuid",
  "category_id": "uuid",
  "capability_scope": "self_performed",
  "declaration_note": "optional",
  "factory_ids": ["uuid"]
}
```

- `capability_scope`: `self_performed` (default), `outsourced`,
  `partner_supported`, `mixed`.
- `factory_ids` is required: the field must be present and non-null
  (`422` when omitted or `null`). An empty array is an explicit
  enterprise-level declaration. Every factory must have an active
  `enterprise_factory_relation` with the enterprise (`422` otherwise).
  Duplicates are rejected (`422`).
- The database stores the exact `enterprise_factory_relation` row id used at
  declaration time. A composite foreign key `(relation_id, enterprise_id)`
  makes a cross-enterprise link impossible even for direct SQL writes. If the
  relation is later ended or disputed, the declaration keeps the historical
  link; the relation's current status must be read from
  `enterprise_factory_relation` before presenting it as currently active.
- Category rules match §2 (`422` for unknown, non-NOMI, or inactive).
- Category scheme/version/code/name are returned from the current taxonomy
  row. V1 does not snapshot them; a future slice will add declaration-time
  category snapshots before taxonomy versions are retired.
- `source_kind` is always `enterprise_declared` and is not client-settable.
- Response `201` with the created declaration.

### Update

`PUT /{capability_id}`

```json
{
  "enterprise_id": "uuid",
  "capability_scope": "mixed",
  "declaration_note": "optional",
  "factory_ids": ["uuid"]
}
```

- `category_id` is immutable in V1.
- `factory_ids` is required and performs a **full replacement**: omission or
  `null` returns `422`; an empty array explicitly clears factory links.
- The capability row is locked with `SELECT ... FOR UPDATE` before the status
  check; a concurrent withdrawal makes the update return `409`.
- Withdrawn declarations cannot be updated (`409`).
- Cross-tenant or missing declaration: `404`.

### Withdraw

`DELETE /{capability_id}?enterprise_id=uuid`

- Sets `status = withdrawn`; the row and its historical factory links are kept.
- Idempotent: withdrawing an already withdrawn declaration returns `204`.
- Missing or cross-tenant declaration: `404`.
- Declarations are never hard-deleted in V1.

## 5. Migration rollback guard

`0025_nomi_product_taxonomy_v1.downgrade()` refuses to run while either
capability table contains rows: it raises with the row count and asks for an
explicit backup/migration of the declarations. Empty tables downgrade by
dropping only the two tables and the composite-FK index added by the revision.

The composite-FK target index `uq_enterprise_factory_relation_id_enterprise` is
built with `CREATE UNIQUE INDEX CONCURRENTLY` inside an Alembic
`autocommit_block`; the build takes `SHARE UPDATE EXCLUSIVE` on
`enterprise_factory_relation`, so it does not block reads or writes, and it
cannot run inside the migration transaction. No object in this revision depends
on the index until the capability tables are created, so upgrade drops and
recreates the index (healing an `INVALID` index left by a failed concurrent
build). Downgrade drops the tables transactionally, then drops the index with
`DROP INDEX CONCURRENTLY` in a second `autocommit_block`; a retry after a
failed index drop skips the missing tables via a `to_regclass` guard. For the
deployment window: no DML lock is held on `enterprise_factory_relation`; the
build is cancelled rather than corrupted if interrupted, and the retry path
repairs it.

## 6. Explicit non-goals

- No attribute template implementation (next slice).
- No external taxonomy import (GS1/UNSPSC/ETIM).
- No production category seed in this slice. The bounded NOMI v1 seed (18
  top-level + 40 child nodes and 11 attribute templates) is operated through a
  versioned manifest and a local/dev preview/apply CLI with SHA-256 checksum
  verification and INSERT-only semantics; applying it to a production database
  requires separate approval. Tests create their own categories.
- No automatic product creation from capability declarations.
- No writes to `factory_process_capability` or `factory_capacity_record`.
- No change to upload-intent, scan, file asset/version or private read flows.
- No production migration or deployment in this slice.
