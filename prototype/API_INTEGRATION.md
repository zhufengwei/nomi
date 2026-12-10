# NOMI supplier portal API integration

## Current boundary

The browser prototype includes `api.js` and `company-application.js`. The company wizard is wired to the API adapter: once an OIDC callback injects a verified short-lived token, it loads or creates the applicant's draft, restores the six step payloads, saves partial or completed steps, uploads PDF/JPEG/PNG evidence through a one-time upload intent, lists attachment validation states, and submits an immutable revision containing attachment/version/checksum references. Downloads are authorized server-side and are served only after the attachment is marked available and its scan status is clean. Without an authenticated OIDC callback, the page remains explicitly in preview mode. The platform review workspace also has a protected API bridge: the OIDC callback can call `NomiAdminPortal.authenticate(verifiedAccessToken)` to load the real review queue; reviewers can open revision snapshots and perform permission-checked review transitions. Without that callback, the workspace continues to show clearly labeled demo rows.

## Configure the API

Pass the API origin, not the versioned path. The client adds the configured `/api/v1` routes itself.

```js
NomiApi.configure({ baseUrl: 'https://api.example.com' });
NomiApi.setAccessToken(verifiedOidcAccessToken);
// ...
NomiApi.clearAccessToken();
```

For local development only, `http://localhost`, `http://127.0.0.1`, and `http://[::1]` are accepted. Remote API origins must use HTTPS.

Access tokens are held in memory only. The client does not write tokens to browser storage, cookies, or URLs; requests omit cookies and reject redirects. Requests have a 15-second timeout; network failures and timeouts return distinct error codes (`API_NETWORK_ERROR` and `API_TIMEOUT`).


## Company wizard authentication bridge

The OIDC integration must configure the API origin and then pass only the verified access token to the portal bridge:

```js
NomiCompanyPortal.configure('https://api.example.com');
await NomiCompanyPortal.authenticate(verifiedOidcAccessToken);
// On logout:
NomiCompanyPortal.signOut();
```

Do not call `authenticate` from an untrusted form field or with an ID token that the API is not configured to accept. The bridge stores the access token only through `NomiApi` in memory. It loads the current account's draft (or creates a new supplier application when none exists), maps the six UI steps to the backend's validated payload shape, and submits only after all six steps are complete. The bridge does not make a claim that submitted declarations are true; evidence review remains a separate operator process.


## Platform review authentication bridge

After the platform operator has authenticated through the configured OIDC provider, the callback may pass the verified access token to:

```js
await NomiAdminPortal.authenticate(verifiedOidcAccessToken);
```

This first calls `GET /api/v1/auth/me`, then loads the review queue. The backend independently checks the operator's permissions for each queue and transition endpoint; the frontend does not assign or trust role claims. The review detail view displays the immutable submitted revision and SHA-256 digest, lists only attachment/version/checksum records referenced by that exact current revision, and permits downloads only for available + clean files. Attachment list refreshes and download actions are wired into the review UI. Review transitions are recorded as events and require a comment for supplement requests and rejections. The bridge does not create a platform account or grant permissions.

## Endpoint contract

| Client method | Backend route |
|---|---|
| `currentAccount()` | `GET /api/v1/auth/me` |
| `applications.list()` | `GET /api/v1/supplier-applications` |
| `applications.create(data)` | `POST /api/v1/supplier-applications` |
| `applications.get(id)` | `GET /api/v1/supplier-applications/{id}` |
| `applications.saveStep(id, step, payload, status)` | `PUT /api/v1/supplier-applications/{id}/steps/{step}` |
| `applications.submit(id)` | `POST /api/v1/supplier-applications/{id}/submit` |
| `applications.revisions(id)` | `GET /api/v1/supplier-applications/{id}/revisions` |
| `applications.createUploadIntent(id, data)` | `POST /api/v1/supplier-applications/{id}/upload-intents` |
| `applications.uploadAttachment(id, token, file)` | `POST /api/v1/supplier-applications/{id}/attachments` (multipart; `X-Upload-Token`) |
| `applications.attachments(id)` | `GET /api/v1/supplier-applications/{id}/attachments` |
| `applications.downloadAttachment(id, attachmentId)` | `GET /api/v1/supplier-applications/{id}/attachments/{attachmentId}/download` |
| `review.list(limit, offset)` | `GET /api/v1/platform/supplier-applications` |
| `review.get(id)` | `GET /api/v1/platform/supplier-applications/{id}` |
| `review.attachments(id)` | `GET /api/v1/platform/supplier-applications/{id}/attachments` (requires `supplier_application.read`; scoped to the current immutable revision snapshot) |
| `review.downloadAttachment(id, attachmentId)` | `GET /api/v1/platform/supplier-applications/{id}/attachments/{attachmentId}/download` (requires permission; available + clean only) |
| `review.start(id)` | `POST /api/v1/platform/supplier-applications/{id}/start-review` |
| `review.requestSupplement(id, comment)` | `POST /api/v1/platform/supplier-applications/{id}/request-supplement` |
| `review.approve(id)` | `POST /api/v1/platform/supplier-applications/{id}/approve` |
| `review.reject(id, comment)` | `POST /api/v1/platform/supplier-applications/{id}/reject` |

## Remaining production blockers

1. Select and configure an OIDC identity provider and wire its Authorization Code + PKCE callback to the authentication bridge; do not accept client-supplied roles or unverified identity.
2. Complete the first platform-operator bootstrap through the documented controlled SQL procedure.
3. Configure malware scanning/quarantine and a production private-storage provider; uploads currently remain pending until a trusted scanner marks them clean.
4. Complete browser-level end-to-end tests, deeper attachment snapshot authorization tests, backup/restore rehearsal, and deployment verification.

An accepted application is not automatically a verified or approved core supplier. Submission records an immutable application revision; the review workflow remains a separate decision.
