# NOMI Factory Workbench V1

- Status: product baseline confirmed by the product owner; implementation in progress.
- Scope: first role-specific workbench in the NOMI platform.
- This document records product decisions. It does not claim that the described features are already implemented.

## 1. Product principle

NOMI uses one shared platform with different workbench views for different enterprise types and business roles. The factory workbench is the first workbench to deliver. Do not create a separate database or account system for every enterprise type.

A user account may participate in multiple enterprises. An enterprise may have multiple business roles and multiple factory locations. The visible navigation and permitted actions are determined by the current enterprise, selected business identity, membership, role, and permissions.

## 2. Confirmed factory workbench navigation

The factory workbench has exactly these nine first-level modules for V1:

1. Workbench home
2. Enterprise search
3. Product center
4. Cooperation messages
5. Group production
6. Factory profiles
7. Customers and partners
8. Documents and files
9. Organization management

The workbench home is an operational landing page, not a public marketing page or an operator-only research dashboard.

## 3. Module responsibilities

### 3.1 Workbench home

Show real, permission-scoped business data, including relevant unread messages, pending cooperation requests, products, group-production participation, and tasks. Quick actions may link to create a product, search an enterprise, review a message, or open a group-production opportunity.

No fabricated statistics, sample inbox items, or hard-coded business records may be presented as live data. Empty states are explicit.

### 3.2 Enterprise search

Purpose: let a factory proactively find upstream and downstream partners already participating in NOMI.

Searchable internal platform entities include:
- Manufacturing enterprises and factories
- Suppliers and trading enterprises
- Procurement/buyer enterprises
- Foreign-trade enterprises
- Professional service providers
- Products and published enterprise profile information

Search dimensions may include enterprise name, entity type/business role, product name/category, location, manufacturing process, equipment category, and enterprise-declared capability.

Search results must respect each record's visibility and the current user's access rights. Search is not an unrestricted export endpoint. A search result does not create a cooperation relationship. A user may view permitted details, save/favorite an enterprise, and initiate a platform cooperation request.

This module searches the NOMI platform's own records. External web-search results and AI-inferred company intentions are not inserted as internal enterprise records or inbox messages.

### 3.3 Product center

Manage enterprise product records and their actual producing-factory relationships. The product model supports:
- Product name, category, images, and description
- Multiple models per product
- Flexible specifications and units
- Material where applicable
- Brand where applicable
- MOQ
- The product center is MOQ-only: no product price or price-tier fields (currency, amount, price unit, disclosure scope, validity) are collected or stored through the API, exposed, or rendered
- One or more actual producing factories, with factory-specific declared capacity

A product catalog record is not proof that the enterprise manufactures the product. The actual producing factory must be explicitly related. One product may be produced by multiple factories; capacity declarations remain factory-specific.

Do not introduce a complex BOM, component tree, cost model, or supplier bill-of-materials workflow into this scope.

### 3.4 Cooperation messages

This is the factory's platform-internal business inbox.

Allowed sources:
- A registered NOMI procurement/buyer user
- A registered NOMI foreign-trade or trading enterprise
- Another registered NOMI factory or enterprise
- A registered NOMI individual business user
- A real NOMI platform workflow or operator notification

Examples include a cooperation request, purchase inquiry, sourcing request, group-production invitation, a reply, or a business status notification.

Every business message must be attributable to a real platform account or an identified platform system event and must retain its business source and timestamps. Message states include at least unread/read and handled/unhandled; favorites may be supported.

External internet search results, scraped prospect lists, and AI guesses about a company's willingness to cooperate must never appear as incoming cooperation messages.

System notifications may share the inbox interface but must remain distinguishable from person-to-person cooperation messages.

### 3.5 Group production

Support the first-stage same-product/same-model group-production workflow:
- A group-production opportunity identifies the product/model/specification and target quantity.
- Participating buyers retain separate commitments and separate orders.
- The factory can review the aggregated demand and proposed production terms.
- Participation and quantity progress are visible to authorized participants.
- Do not imply that NOMI holds funds, guarantees product quality, or guarantees production fulfillment unless a separately approved service is later designed.

Matching must consider compatible model, specification, material, quality requirements, and delivery conditions; product-name similarity alone is insufficient.

### 3.6 Factory profiles

An enterprise may maintain multiple factory profiles. Enterprise identity and factory/site identity are separate.

Factory-specific records include location, facility/site attributes, manufacturing mode, equipment registration, product relationships, and enterprise-declared production capacity. Switching between factories must not mix records.

Equipment registration is descriptive. Do not collect purchase year, require per-machine capacity, or calculate actual factory capacity by multiplying equipment count by theoretical output.

Production capacity is an enterprise declaration linked to a specific product and factory, with value, unit, and reporting period. Keep the declaration source and update history. There is no standalone production-capacity calibration center.

### 3.7 Customers and partners

Manage saved enterprises, platform cooperation relationships, contacts, and relationship notes that the current enterprise is authorized to maintain. A search/favorite action alone is not an accepted cooperation relationship. Sensitive customer identities and contact details must follow visibility and consent rules.

### 3.8 Documents and files

Manage enterprise-submitted documents, product/factory files, and relevant business attachments using the existing private file/asset/version foundation. Preserve file ownership, immutable versions, hashes, validation/scan state, and authorization. Enterprise-submitted files and NOMI-created field evidence remain distinct.

### 3.9 Organization management

Manage enterprise members, invitations, membership status, and role-scoped permissions. The existing shared user-account and enterprise-membership foundation should be reused. Do not create a separate login/account per workbench.

## 4. Data and authorization invariants

- All tenant-owned records must be scoped through the enterprise and/or factory relationship.
- Active membership and permission checks are required on every read and write endpoint.
- Viewer membership is read-only; write roles must be explicitly authorized.
- Search must not reveal restricted enterprise fields or files.
- The sender identity, recipient, message source, and business association of inbox messages must be persisted and auditable.
- Draft, submitted, reviewed, approved, and archived states must not be conflated.
- Enterprise declarations, third-party documents, and NOMI field records must remain distinguishable and must not overwrite one another.
- Do not use hard-coded admin roles as a substitute for permission checks.

## 5. Implementation sequence

### Phase 0 — Repository and dependency audit
- Reconcile open PR dependency order and current branch heads.
- Identify which migrations and APIs are already present on the selected integration base.
- Preserve existing unmerged work; do not merge or force-push unrelated branches as a shortcut.
- Record the verified baseline commit and CI state.

### Phase 1 — Shared factory-workbench shell
- Add a factory-specific workbench shell and navigation.
- Add current-enterprise/current-factory context switching.
- Add permission-aware empty states and real API integration boundaries.
- Do not ship static demo counts or fake inbox/search results.

### Phase 2 — Core factory data APIs
- Reuse enterprise, factory, product, model, variant/specification, MOQ, product-factory, equipment, and capacity records.
- Implement authorized list/detail/create/update endpoints as needed.
- Add tenant isolation, validation, and integration tests.

### Phase 3 — Internal enterprise search
- Search only NOMI platform records.
- Add filters, pagination, field-level visibility, and authorization tests.
- Add favorite/save and cooperation-request initiation only when the underlying relationship/request model is implemented.

### Phase 4 — Cooperation inbox
- Add durable platform-internal messages and business-event references.
- Implement inbox list/detail, read state, reply, and handled state.
- Test sender/recipient authorization, tenant isolation, idempotency, and audit behavior.
- Explicitly exclude external intelligence results.

### Phase 5 — Group production
- Add group-production opportunity, participant, factory, progress, and separate-order relationships.
- Implement lifecycle and quantity aggregation with transactional tests.

### Phase 6 — Supporting workbench modules
- Customers and partners
- Documents and files
- Organization management
- Real home-page aggregates and task lists

### Phase 7 — Acceptance
- Empty-database migration and Alembic head checks
- Backend unit and PostgreSQL integration tests
- Frontend syntax, behavior, and browser tests
- Tenant isolation and permission tests
- End-to-end flows for search, cooperation messages, products, and group production
- Deployment runbook and verified smoke test

## 6. Completion gate

A module is not complete because a navigation item or static page exists. It is complete only when its data model, authorized API, frontend behavior, error/empty states, and automated tests are implemented and pass. A feature with an external dependency that is not configured must be explicitly marked blocked, not silently treated as working.
