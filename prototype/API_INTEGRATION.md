# NOMI supplier portal API integration

## Current boundary

The browser prototype includes `api.js`, a small API client for the supplier-application and platform-review endpoints. It is not yet wired into the registration, application wizard, or review screens. The UI continues to label those flows as prototype-only.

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
| `review.list(limit, offset)` | `GET /api/v1/platform/supplier-applications` |
| `review.get(id)` | `GET /api/v1/platform/supplier-applications/{id}` |
| `review.start(id)` | `POST /api/v1/platform/supplier-applications/{id}/start-review` |
| `review.requestSupplement(id, comment)` | `POST /api/v1/platform/supplier-applications/{id}/request-supplement` |
| `review.approve(id)` | `POST /api/v1/platform/supplier-applications/{id}/approve` |
| `review.reject(id, comment)` | `POST /api/v1/platform/supplier-applications/{id}/reject` |

## Remaining production blockers

1. Select and configure an OIDC identity provider; do not accept a client-supplied role or unverified identity.
2. Complete the first platform-operator bootstrap through the documented controlled SQL procedure.
3. Wire the UI only after the OIDC callback can provide a verified, short-lived access token.
4. Implement private binary upload and object-storage authorization; the current six-step API stores JSON payloads and does not upload files.
5. Complete browser-level integration tests, authorization tests, backup/restore rehearsal, and deployment verification.

An accepted application is not automatically a verified or approved core supplier. Submission records an immutable application revision; the review workflow remains a separate decision.
