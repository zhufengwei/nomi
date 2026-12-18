# NOMI External Site Directory V1

This document describes the pull-only website directory implemented for Issue #73.

## Scope

- Platform operators register a canonical website root URL.
- NOMI manually fetches `/.well-known/nomi-site.json` on registration and when an operator clicks Refresh.
- A valid source response is stored as an immutable evidence snapshot and waits for manual review.
- Only approved fields from the approved snapshot are exposed in the public directory.
- Visitors leave NOMI through `/go/{slug}`; successful redirects create a non-PII click event.
- No push credential, scheduled crawler, automatic discovery, contact disclosure, or write to canonical enterprise/factory/product records is included.

## Routes

### Platform operator (existing OIDC/BFF authentication)

All management routes require database-backed `platform_admin.read` or `platform_admin.manage` permission. Enterprise Owner/Admin membership is not sufficient.

| Method | Path | Permission | Purpose |
|---|---|---|---|
| GET | `/api/v1/platform/admin/nomi-sites` | `platform_admin.read` | Search/list and total click count |
| POST | `/api/v1/platform/admin/nomi-sites` | `platform_admin.manage` | Register canonical root URL and perform initial fetch |
| GET | `/api/v1/platform/admin/nomi-sites/{id}` | `platform_admin.read` | Approved projection, latest raw snapshot, click metrics and audit history |
| POST | `/api/v1/platform/admin/nomi-sites/{id}/refresh` | `platform_admin.manage` | Manually fetch a new snapshot |
| POST | `/api/v1/platform/admin/nomi-sites/{id}/review` | `platform_admin.manage` | Approve, reject, withdraw, or archive |
| GET | `/api/v1/platform/admin/nomi-sites/{id}/stats` | `platform_admin.read` | Total, 7-day, 30-day and last-click statistics |

Create request:

```json
{ "site_url": "https://www.example.com", "note": "Optional operator note" }
```

Review request:

```json
{ "decision": "approve", "reason": "Reviewed public listing" }
```

### Public

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/v1/public/nomi-sites?q=glass&category=cup&limit=20&offset=0` | Published-only search and pagination |
| GET | `/api/v1/go/{slug}` | Record a click and redirect to the operator-registered canonical URL |

The public API returns only the explicit listing projection: localized name/summary/location, category labels, product count, logo URL and slug. It never returns contact data, owner identity, raw feed JSON, operator notes, or audit details.

## State and refresh behavior

- `draft`: registered, no successful feed snapshot yet.
- `pending_review`: a valid snapshot is awaiting an operator decision.
- `published`: an approved projection is publicly visible.
- `rejected`: latest candidate was rejected; it is not publicly visible unless an earlier approved projection is still published.
- `withdrawn`: source returned HTTP 404/410 `not_listed`, or an operator withdrew the listing.
- `archived`: operator archived the listing.

A refresh creates a new immutable snapshot. It does not replace the currently approved public projection. A rejected refresh leaves an existing published projection visible. HTTP 404/410 immediately withdraws the public listing. Timeouts, HTTP 5xx, invalid JSON and other transient failures mark the fetch as errored but preserve the last approved projection. A withdrawn/archived site is never automatically republished.

## Feed validation and SSRF controls

- Only HTTP/HTTPS URLs are accepted; the registered URL is canonicalized to its origin.
- Feed path is derived server-side as `/.well-known/nomi-site.json`; the feed cannot change the canonical URL or redirect destination.
- DNS is resolved afresh for each connection; every returned address must be globally routable. Loopback, private, link-local, multicast, reserved and unspecified IPs are rejected.
- Redirects are followed manually, at most twice; every redirect hop is resolved and validated again. Environment proxy settings are ignored.
- Total timeout is 10 seconds, response body is capped at 1 MiB, and compressed responses are not requested.
- Required protocol fields: `schemaVersion=1.0`, `kind=nomi-site-listing`, a site URL matching the registered origin, and non-empty consent version/time.
- Only zh/en values actually supplied by the feed are stored. Missing languages are not fabricated or copied from the other language.
- Logo URLs are exposed only when they share the registered site origin.
- Source contact fields may exist in the raw snapshot but are never included in the public projection.

## Data and audit

- `nomi_site`: canonical site identity and currently approved public projection.
- `nomi_site_snapshot`: immutable raw source evidence; only review status may change.
- `nomi_site_click`: timestamp and fixed source labels only; no IP, User-Agent, cookie, email or visitor identity.
- Mutating operator actions use the existing append-only `platform_audit_event` table.

The schema is additive Alembic revision `0032_nomi_site_directory`. Upgrade and downgrade are isolated-test-only until the PR is approved. Production migration/deployment is not authorized by this change.

## Future push ingestion

PR #74 remains a design proposal. If implemented later, it must extend the same `nomi_site` identity and `nomi_site_snapshot` evidence store with a credential-bound integration. It must not create a second site registry or bypass manual review.
