import assert from "node:assert/strict";
import test from "node:test";

import { createLocalJWKSet, exportJWK, generateKeyPair, SignJWT } from "jose";

import { verifyIdToken } from "../src/lib/oidc-id-token.ts";

const ISSUER = "http://127.0.0.1:19090/issuer";
const CLIENT_ID = "nomi-web";
const NONCE = "nonce-123";
const NOW = 1_800_000_000;

const { publicKey, privateKey } = await generateKeyPair("RS256");
const { privateKey: attackerPrivateKey } = await generateKeyPair("RS256");
const jwk = await exportJWK(publicKey);
jwk.kid = "test-key";
const jwks = createLocalJWKSet({ keys: [jwk] });

function baseClaims(overrides: Record<string, unknown> = {}) {
  return {
    iss: ISSUER,
    aud: CLIENT_ID,
    sub: "user-1",
    nonce: NONCE,
    iat: NOW - 10,
    exp: NOW + 300,
    ...overrides,
  };
}

async function signed(
  claims: Record<string, unknown>,
  options: { key?: CryptoKey; kid?: string; expiresAt?: number; issuer?: string; audience?: string } = {},
) {
  return new SignJWT(claims)
    .setProtectedHeader({ alg: "RS256", typ: "JWT", kid: options.kid ?? "test-key" })
    .sign(options.key ?? privateKey);
}

test("verifies a correctly signed ID token with issuer, audience, expiry and nonce", async () => {
  const token = await signed(baseClaims());
  const result = await verifyIdToken(token, {
    issuer: ISSUER,
    clientId: CLIENT_ID,
    nonce: NONCE,
    jwks,
    nowSeconds: NOW,
  });
  assert.equal(result.ok, true);
  assert.equal(result.ok && result.claims.sub, "user-1");
  assert.equal(result.ok && result.expiresAt, NOW + 300);
});

test("rejects malformed tokens", async () => {
  for (const bad of ["", "not-a-jwt", "a.b", "a.b.c.d", "eyJhbGciOiJub25lIn0.eyJzdWIiOiIxIn0."]) {
    const result = await verifyIdToken(bad, {
      issuer: ISSUER,
      clientId: CLIENT_ID,
      nonce: NONCE,
      jwks,
      nowSeconds: NOW,
    });
    assert.equal(result.ok, false, bad);
  }
});

test("rejects an expired ID token", async () => {
  const token = await signed(baseClaims({ exp: NOW - 1 }));
  const result = await verifyIdToken(token, {
    issuer: ISSUER,
    clientId: CLIENT_ID,
    nonce: NONCE,
    jwks,
    nowSeconds: NOW,
  });
  assert.deepEqual(result, { ok: false, reason: "identity_token_expired" });
});

test("rejects an ID token from the wrong issuer", async () => {
  const token = await signed(baseClaims({ iss: "https://attacker.example/issuer" }));
  const result = await verifyIdToken(token, {
    issuer: ISSUER,
    clientId: CLIENT_ID,
    nonce: NONCE,
    jwks,
    nowSeconds: NOW,
  });
  assert.deepEqual(result, { ok: false, reason: "identity_token_issuer_mismatch" });
});

test("rejects an ID token for the wrong audience", async () => {
  const token = await signed(baseClaims({ aud: "another-client" }));
  const result = await verifyIdToken(token, {
    issuer: ISSUER,
    clientId: CLIENT_ID,
    nonce: NONCE,
    jwks,
    nowSeconds: NOW,
  });
  assert.deepEqual(result, { ok: false, reason: "identity_token_audience_mismatch" });
});

test("rejects an ID token signed by an attacker key", async () => {
  const token = await signed(baseClaims(), { key: attackerPrivateKey as unknown as CryptoKey });
  const result = await verifyIdToken(token, {
    issuer: ISSUER,
    clientId: CLIENT_ID,
    nonce: NONCE,
    jwks,
    nowSeconds: NOW,
  });
  assert.deepEqual(result, { ok: false, reason: "identity_token_signature_invalid" });
});

test("rejects an ID token with an unknown key id", async () => {
  const token = await signed(baseClaims(), { kid: "unknown-kid" });
  const result = await verifyIdToken(token, {
    issuer: ISSUER,
    clientId: CLIENT_ID,
    nonce: NONCE,
    jwks,
    nowSeconds: NOW,
  });
  assert.equal(result.ok, false);
});

test("rejects a nonce mismatch and missing subject", async () => {
  const wrongNonce = await signed(baseClaims({ nonce: "other-nonce" }));
  assert.deepEqual(
    await verifyIdToken(wrongNonce, {
      issuer: ISSUER,
      clientId: CLIENT_ID,
      nonce: NONCE,
      jwks,
      nowSeconds: NOW,
    }),
    { ok: false, reason: "identity_token_nonce_mismatch" },
  );

  const missingSub = await signed(baseClaims({ sub: undefined }));
  const result = await verifyIdToken(missingSub, {
    issuer: ISSUER,
    clientId: CLIENT_ID,
    nonce: NONCE,
    jwks,
    nowSeconds: NOW,
  });
  assert.equal(result.ok, false);
});

test("rejects an unsigned alg=none token and requires configured issuer", async () => {
  const header = Buffer.from(JSON.stringify({ alg: "none", typ: "JWT" })).toString("base64url");
  const payload = Buffer.from(JSON.stringify(baseClaims())).toString("base64url");
  const unsigned = `${header}.${payload}.`;
  const result = await verifyIdToken(unsigned, {
    issuer: ISSUER,
    clientId: CLIENT_ID,
    nonce: NONCE,
    jwks,
    nowSeconds: NOW,
  });
  assert.equal(result.ok, false);

  const noIssuer = await verifyIdToken(await signed(baseClaims()), {
    issuer: "",
    clientId: CLIENT_ID,
    nonce: NONCE,
    jwks,
    nowSeconds: NOW,
  });
  assert.deepEqual(noIssuer, { ok: false, reason: "identity_issuer_not_configured" });
});
