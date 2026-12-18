# NOMI Site Identity, Directory, and Ingestion V1

Status: implementation baseline for Issue #73; architecture boundary for the future push-ingestion proposal in PR #74.

## Decision

NOMI uses one canonical site identity for every customer website. Directory listing, source-click analytics, and future authenticated ingestion are separate capabilities attached to that identity; they are not separate competing site registries.

Issue #73 remains the lightweight V1:
- An authorized platform operator manually registers a canonical site URL.
- NOMI fetches the site's public `/.well-known/nomi-site.json` feed on demand.
- A valid feed is stored as a source snapshot and enters manual review.
- Only an operator-approved snapshot is published in the public directory.
- Public directory traffic goes through NOMI's `/go/{slug}` route and is counted without collecting visitor PII.
- No site credential, push endpoint, scheduled crawler, or automatic enterprise-core write is part of Issue #73.

PR #74 describes a later, optional authenticated push capability. It must extend the same site identity rather than create a second independent website registry.

## Canonical data model

### `nomi_site` — canonical website identity and directory state

One row represents one canonical website origin. It may exist as an operator-registered public listing before it is linked to a NOMI enterprise. The canonical URL and slug are operator-controlled; feed content never silently changes either.

Core responsibilities:
- Stable `site_id` and unique public `slug`.
- Canonical `site_url` and validated `feed_url`.
- Directory publication state and approved display fields.
- Last fetch status/time and reviewer decision metadata.
- Optional, explicitly confirmed link to an NOMI enterprise only when a separate ownership/authorization workflow establishes it. A feed's claimed company name is not proof of enterprise ownership.

### `nomi_site_snapshot` — immutable source evidence

One row per received source snapshot, whether obtained by NOMI pull or a future authenticated push.

Required provenance:
- `site_id`, `ingest_method` (`pull` or `push`), schema version, generated/received timestamps.
- Original JSON payload and SHA-256 digest.
- Validation result and processing/review status.
- For future push snapshots, nullable `integration_id` and stable source idempotency key.

Snapshots are immutable. Refreshes create new snapshots. Rejection or transient fetch failure must not overwrite the last approved snapshot. The current public directory view is a separately approved projection on `nomi_site`, not a live rendering of unreviewed JSON.

### `nomi_site_click` — independent referral events

Click events reference `site_id` and UTC occurrence time. They are not mixed into snapshot records. Store no IP address, User-Agent, cookies, email, or other visitor PII. Use indexed site/time queries for total, 7-day, and 30-day counts.

### `external_site_integration` — future optional push authorization

This is an extension, not a second site registry. It references exactly one `nomi_site` and binds that site to one NOMI `enterprise_id` and immutable `source_id`. It stores only a credential digest, consent grant state, and lifecycle metadata. The opaque secret is shown once and never returned again.

A site cannot select its own enterprise/source identity in a request. The server resolves these from the credential-bound integration. Integration creation requires an authorized enterprise owner/admin and explicit authorization for the site-to-enterprise relationship.

## Data flow boundaries

### Lightweight pull (Issue #73)

`operator registers URL → NOMI validates and fetches public feed → immutable pull snapshot → operator review → approved directory projection → public directory → /go/{slug} click event → redirect to operator-approved canonical site_url`

Security requirements:
- Server-side fetch only; never proxy raw feed JSON to a browser.
- Validate every DNS resolution and every redirect hop; reject loopback, private, link-local, multicast, reserved, and metadata destinations.
- Bound redirects, response size, timeout, JSON depth, string lengths, and collection sizes.
- Feed `site.url` origin must match the registered canonical origin. The feed never controls the redirect destination.
- 404/410 `not_listed` immediately withdraws a published listing. Transient errors preserve the last approved snapshot and publication state while marking the feed stale/error.
- Public API returns an explicit field allowlist only. Contact, owner consent identity, review notes, raw payload, and operator metadata remain private.

### Future authenticated push (PR #74)

`enterprise owner/admin authorizes integration → one-time secret → site server pushes bounded snapshot → credential resolves site/enterprise/source → immutable push snapshot → manual review/normalization`

The push path must reuse `nomi_site` and `nomi_site_snapshot`. It must not write directly into canonical enterprise/factory/product records. Credential rotation/revocation, consent revocation, idempotency, body limits, and cross-tenant isolation remain mandatory.

## Trust and enterprise data boundary

All external website data is `source_submitted` and `unverified` until reviewed under a separate workflow. Public directory approval means only that NOMI approved publication of the submitted public listing; it is not factory verification, certification, a guarantee, or proof of manufacturing capability.

No marketing page or image may be used to infer equipment, actual capacity, certification validity, manufacturing ownership, MOQ, or other unsubmitted facts. The directory is a public discovery surface and remains separate from NOMI's private supplier data pool.

## Migration and compatibility rules

- Issue #73 owns the initial additive creation of `nomi_site`, `nomi_site_snapshot`, and `nomi_site_click`.
- Future PR #74 must add only the push-specific integration authorization fields/table and any snapshot idempotency constraints/indexes that are genuinely missing; it must not create a second canonical site table or duplicate raw snapshot store.
- Existing enterprise, factory, supplier-directory, and product canonical tables remain untouched by Issue #73.
- All migrations must have tested upgrade and downgrade paths in isolated PostgreSQL. No production migration is authorized by these PRs.

## Scope guard

This document aligns the architecture only. It does not expand Issue #73 to include push ingestion, site credentials, scheduled crawling, automatic discovery, AI indexing, paid listing, or automatic writes to canonical supplier data.
