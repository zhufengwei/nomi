import assert from "node:assert/strict";
import test from "node:test";

import {
  decodeJwtClaims,
  validateAccessToken,
  validateIdToken,
} from "../src/lib/oidc-claims.ts";
import { isAccessTokenExpired } from "../src/lib/oidc-refresh.ts";

const ISSUER = "http://127.0.0.1:3301/oidc";
const RESOURCE = "http://127.0.0.1:8000/api/v1";
const CLIENT_ID = "nomi-web-dev";
const NOW = 1_800_000_000;

function token(claims: Record<string, unknown>) {
  const encode = (value: unknown) => Buffer.from(JSON.stringify(value)).toString("base64url");
  return `${encode({ alg: "ES384", typ: "JWT" })}.${encode(claims)}.signature`;
}

function accessClaims(overrides: Record<string, unknown> = {}) {
  return {
    iss: ISSUER,
    aud: RESOURCE,
    sub: "logto-user-1",
    client_id: CLIENT_ID,
    scope: "openid profile email",
    iat: NOW - 10,
    exp: NOW + 3600,
    ...overrides,
  };
}

test("accepts a Logto access token for the NOMI API resource", () => {
  const result = validateAccessToken(token(accessClaims()), {
    issuer: ISSUER,
    audience: RESOURCE,
    clientId: CLIENT_ID,
    nowSeconds: NOW,
  });

  assert.equal(result.ok, true);
  assert.equal(result.ok && result.expiresAt, NOW + 3600);
});

test("accepts an array audience that includes the API resource", () => {
  const result = validateAccessToken(token(accessClaims({ aud: [RESOURCE, "other"] })), {
    audience: RESOURCE,
    nowSeconds: NOW,
  });

  assert.equal(result.ok, true);
});

test("rejects an ID token replayed as an API access token", () => {
  const result = validateAccessToken(
    token(accessClaims({ aud: CLIENT_ID })),
    { audience: RESOURCE, clientId: CLIENT_ID, nowSeconds: NOW },
  );

  assert.deepEqual(result, { ok: false, reason: "access_token_audience_mismatch" });
});

test("rejects expired, wrong-issuer and wrong-client access tokens", () => {
  assert.equal(
    validateAccessToken(token(accessClaims({ exp: NOW - 1 })), {
      audience: RESOURCE,
      nowSeconds: NOW,
    }).ok,
    false,
  );
  assert.equal(
    validateAccessToken(token(accessClaims()), {
      issuer: "https://attacker.example/oidc",
      audience: RESOURCE,
      nowSeconds: NOW,
    }).ok,
    false,
  );
  assert.equal(
    validateAccessToken(token(accessClaims({ client_id: "another-app" })), {
      audience: RESOURCE,
      clientId: CLIENT_ID,
      nowSeconds: NOW,
    }).ok,
    false,
  );
});

test("rejects access tokens without a subject", () => {
  const result = validateAccessToken(token(accessClaims({ sub: "" })), {
    audience: RESOURCE,
    nowSeconds: NOW,
  });

  assert.deepEqual(result, { ok: false, reason: "access_token_subject_missing" });
});

test("binds the ID token to the login nonce, issuer and client audience", () => {
  const claims = {
    iss: ISSUER,
    aud: CLIENT_ID,
    sub: "logto-user-1",
    nonce: "nonce-1",
    iat: NOW - 10,
    exp: NOW + 300,
  };

  assert.equal(
    validateIdToken(token(claims), {
      issuer: ISSUER,
      clientId: CLIENT_ID,
      nonce: "nonce-1",
      nowSeconds: NOW,
    }).ok,
    true,
  );
  assert.deepEqual(
    validateIdToken(token({ ...claims, nonce: "nonce-2" }), {
      issuer: ISSUER,
      clientId: CLIENT_ID,
      nonce: "nonce-1",
      nowSeconds: NOW,
    }),
    { ok: false, reason: "identity_token_nonce_mismatch" },
  );
  assert.deepEqual(
    validateIdToken(token({ ...claims, aud: RESOURCE }), {
      issuer: ISSUER,
      clientId: CLIENT_ID,
      nonce: "nonce-1",
      nowSeconds: NOW,
    }),
    { ok: false, reason: "identity_token_audience_mismatch" },
  );
});

test("decodeJwtClaims rejects non-JWT values", () => {
  assert.equal(decodeJwtClaims("not-a-jwt"), null);
  assert.equal(decodeJwtClaims("a.!!!.c"), null);
});

test("isAccessTokenExpired treats missing and expiring tokens as expired", () => {
  const realNow = Math.floor(Date.now() / 1000);
  assert.equal(isAccessTokenExpired(undefined), true);
  assert.equal(isAccessTokenExpired("not-a-jwt"), true);
  assert.equal(isAccessTokenExpired(token(accessClaims({ exp: realNow - 1 })), 30), true);
  assert.equal(
    isAccessTokenExpired(token(accessClaims({ exp: realNow + 3600 })), 30),
    false,
  );
});
