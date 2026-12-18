# External Site Data Ingestion V1

Status: design proposal for implementation on an isolated feature branch. No production migration or deployment is authorized by this document.

## 1. Purpose and ownership

NOMI is the enterprise data foundation. A customer website (for example, a Boli/Payload site) is an enterprise-controlled source that pushes an explicitly consented snapshot to NOMI over HTTPS.

The website is not a marketplace and NOMI must not crawl or connect to its database. The site initiates outbound requests to NOMI. NOMI records source provenance and does not silently convert submitted marketing copy into verified factory facts.

The first implementation is an **ingestion inbox**, not an automatic write into canonical enterprise, factory, equipment, or product tables. Normalization and publication into NOMI's structured data pool must be a separate reviewed workflow.

## 2. Identity model

Every accepted record must be scoped server-side to:

- `enterprise_id`: NOMI enterprise that owns the integration.
- `site_id`: one registered website integration under that enterprise.
- `source_id`: immutable integration/source identity used for provenance.
- `entity_id`: identifier from the source system for an individual source entity, where present.

The caller must never choose or override `enterprise_id` or `source_id` in the submitted payload. They are resolved from the authenticated site credential. A site cannot submit data for another enterprise.

Store the source URL and source entity IDs as provenance, not as authorization inputs.

## 3. Proposed API

### Register a site integration (authenticated NOMI workbench)

`POST /api/v1/integrations/sites`

Requires an active enterprise owner/admin membership. Request contains a validated HTTPS `site_url`, a human-readable `site_name`, and optional source-system label. The server creates a site integration and returns the opaque bearer credential exactly once. Only its SHA-256 digest is stored. The response must never be logged.

A site integration is bound to exactly one enterprise. Site credentials can be revoked and rotated. Rotation invalidates the previous credential immediately.

### Push a snapshot (site-to-server)

`POST /api/v1/integrations/sites/{site_id}/snapshots`

Headers:

- `Authorization: Bearer <site-secret>`
- `Content-Type: application/json`
- `Idempotency-Key: <unique source snapshot key>`

The server must enforce HTTPS at the edge, a strict request-body size limit, JSON content type, bounded arrays/strings, and rate limits per site. Authentication must use constant-time digest comparison. Do not accept a caller-supplied enterprise ID.

Response:
- `202 Accepted` for a newly recorded snapshot.
- `200 OK` for a replay of the same idempotency key and same payload digest.
- `409 Conflict` if the same idempotency key is reused with a different payload.
- `401/403` for invalid, revoked, or disabled credentials.
- `422` for invalid schema or withdrawn/incomplete consent.
- `413` for an oversized payload.

### Inspect integration status (authenticated NOMI workbench)

`GET /api/v1/integrations/sites/{site_id}`

Only active members of the owning enterprise can inspect site metadata, last receipt time, and integration status. The bearer secret is never returned.

## 4. Snapshot contract

The initial adapter accepts the existing Boli feed format without making the public feed URL itself an authentication mechanism.

Envelope:

```json
{
  "schemaVersion": "1.0",
  "kind": "nomi-site-listing",
  "generatedAt": "2026-12-19T00:00:00.000Z",
  "site": {
    "url": "https://customer.example",
    "nameEn": "Example Glass",
    "nameZh": "示例玻璃",
    "summary": { "en": "Company summary", "zh": "企业简介" }
  },
  "pages": {
    "home": "https://customer.example/",
    "products": "https://customer.example/products",
    "factory": "https://customer.example/factory",
    "oemOdm": "https://customer.example/oem-odm",
    "quality": "https://customer.example/quality-control",
    "about": "https://customer.example/about",
    "contact": "https://customer.example/contact"
  },
  "categories": [],
  "products": [],
  "consent": {
    "version": "NOMI-LISTING-v1",
    "acceptedAt": "2026-12-19T00:00:00.000Z"
  }
}
```

The real payload may contain the existing optional bilingual profile, public image URLs, categories, products, and optional contact fields. Unknown schema versions must be rejected, not guessed.

NOMI must independently validate:
- `kind` and supported `schemaVersion`;
- `site.url` matches the registered site's normalized origin (not a request Host header);
- `generatedAt` and consent timestamp are parseable and not implausibly future-dated;
- consent version is supported and consent is explicitly accepted;
- all URLs are HTTPS and remain within the registered site's origin, except explicitly approved external asset hosts (initial V1 should reject external hosts);
- image URLs are optional and are not evidence that the image is safe, licensed, or verified;
- payload size, object counts, nesting depth, string lengths, and duplicate source entity IDs are bounded.

The feed currently carries only a consent version and acceptance timestamp. The authenticated integration's server-side consent record is authoritative for the integration grant. The website's feed consent is corroborating evidence, not a substitute for the grant record.

## 5. Persistence model (additive migration)

Proposed tables:

### `external_site_integration`

- `id` (site_id, UUID primary key)
- `enterprise_id` (FK to enterprise, RESTRICT)
- `source_id` (UUID, immutable source identity)
- `site_url` (normalized HTTPS origin)
- `site_name`
- `credential_digest` (SHA-256 digest only)
- `status` (`active`, `revoked`, `disabled`)
- `consent_version`, `consent_accepted_at`, `consent_revoked_at`
- `created_by_account_id`, timestamps, `last_received_at`

Unique constraints: one active integration per (enterprise_id, normalized site_url); unique credential digest; unique source_id.

### `external_site_snapshot`

- `id` UUID
- `enterprise_id`, `site_id`, `source_id`
- `idempotency_key`
- `payload_sha256`
- `schema_version`, `generated_at`, `received_at`
- `payload` JSONB (immutable original snapshot)
- `processing_status` (`received`, `rejected`, `review_required`, `processed`)
- `validation_report` JSONB (safe structured errors only)

Unique constraint: (site_id, idempotency_key). Add indexes for (enterprise_id, received_at DESC), (source_id, received_at DESC), and status.

Every snapshot must be immutable. Corrections are new snapshots, not edits to prior evidence. Keep rejected-payload retention bounded and avoid storing credentials or secrets in payloads/logs.

## 6. Consent and revocation

- The integration is created only by an authorized enterprise owner/admin.
- A site integration has an explicit server-side consent grant with version and timestamp.
- Revocation disables ingestion immediately and prevents new snapshots.
- Credential rotation invalidates the prior credential immediately.
- A source payload that says consent is false, missing, or uses an unsupported version is rejected.
- Revocation does not silently delete historical snapshots. Retention/deletion is a separate auditable policy and must respect legal requirements.
- Changes to enterprise ownership or site URL require reauthorization or an explicit reviewed update.

## 7. Data trust and disclosure

Ingested site content is classified as `source_submitted` and `unverified` by default. NOMI must preserve:
- source site and source entity ID;
- first received time and source generated time;
- original snapshot/version and content hash;
- explicit disclosure/consent scope;
- processing and reviewer history.

Do not infer factory capacity, equipment, certifications, manufacturing ownership, MOQ, or verification status from a marketing page. Do not expose contact details unless the consent scope explicitly includes them. Do not treat a site logo, certificate image, or product photo as proof of a claim.

## 8. Security and operational requirements

- Site credentials are high-entropy random opaque tokens; store only SHA-256 digests and compare in constant time.
- Never place credentials in URLs, query strings, browser code, public JSON, source control, logs, analytics, or error messages.
- Registration/rotation responses reveal a secret once; no later read endpoint can reveal it.
- Per-site rate limits and strict body limits; reject compressed bodies initially unless decompression limits are implemented.
- Validate origin and URL paths; block redirects and arbitrary remote fetches. NOMI stores URL strings only and does not fetch site assets in V1.
- Idempotency is transactional. Same key/same digest is a safe replay; same key/different digest is a conflict.
- Use server-side membership checks for management endpoints and server-side credential-to-enterprise binding for push endpoints.
- Add audit events for integration creation, rotation, revocation, consent changes, and snapshot acceptance/rejection.
- No cross-enterprise lookup or shared-factory behavior is introduced by this ingestion feature.

## 9. Implementation sequence and acceptance gates

1. Add additive migration and tests for tenant/source constraints and immutable snapshots.
2. Add workbench create/status/rotate/revoke endpoints with owner/admin checks and one-time secret display.
3. Add push endpoint with strict schema validation, idempotency, size/rate limits, and server-side enterprise binding.
4. Add integration tests for cross-tenant isolation, revoked credentials, replay, payload tampering, invalid consent, unsupported schema, URL spoofing, and oversized payloads.
5. Add Boli server-side push adapter. It reads the existing consent-gated feed, signs/authenticates only from server-side environment secrets, sends idempotency keys, and never exposes the secret to the browser.
6. Add an admin-visible ingestion receipt/status view and a manual review queue before any normalization into NOMI canonical records.

No production migration, merge to `main`, credential provisioning, or deployment is part of this design/PR.
