import assert from "node:assert/strict";
import test from "node:test";

import {
  checkWriteOrigin,
  resolvePublicOrigin,
  sanitizeReturnTo,
} from "../src/lib/public-origin.ts";

const ENV = {
  publicOrigins: "https://nomi.example.com,http://localhost:3000",
  redirectUri: "http://localhost:3000/api/auth/callback",
  trustProxyHeaders: "false",
};

test("accepts the canonical public host and rejects spoofed Host headers", () => {
  assert.deepEqual(
    resolvePublicOrigin(
      { url: "http://localhost:3000/api/auth/login", host: "localhost:3000" },
      ENV,
    ),
    { ok: true, origin: "http://localhost:3000" },
  );
  assert.deepEqual(
    resolvePublicOrigin(
      { url: "http://evil.example/api/auth/login", host: "evil.example" },
      ENV,
    ),
    { ok: false, status: 400, reason: "untrusted_public_origin" },
  );
  assert.deepEqual(
    resolvePublicOrigin(
      { url: "https://localhost:3000/api/auth/login", host: "localhost:3000" },
      ENV,
    ),
    { ok: false, status: 400, reason: "untrusted_public_origin" },
  );
});

test("rejects X-Forwarded-* headers unless the trusted proxy boundary is enabled", () => {
  assert.deepEqual(
    resolvePublicOrigin(
      {
        url: "http://localhost:3000/api/auth/login",
        host: "localhost:3000",
        forwardedHost: "localhost:3000",
        forwardedProto: "https",
      },
      ENV,
    ),
    { ok: false, status: 400, reason: "untrusted_forwarded_headers" },
  );
  assert.deepEqual(
    resolvePublicOrigin(
      {
        url: "http://localhost:3000/api/auth/login",
        host: "localhost:3000",
        forwardedHost: "evil.example",
        forwardedProto: "https",
      },
      { ...ENV, trustProxyHeaders: "true" },
    ),
    { ok: false, status: 400, reason: "untrusted_public_origin" },
  );
  assert.deepEqual(
    resolvePublicOrigin(
      {
        url: "https://nomi.example.com/api/auth/login",
        host: "localhost:3000",
        forwardedHost: "nomi.example.com",
        forwardedProto: "https",
      },
      { ...ENV, trustProxyHeaders: "true" },
    ),
    { ok: true, origin: "https://nomi.example.com" },
  );
  assert.deepEqual(
    resolvePublicOrigin(
      {
        url: "https://nomi.example.com/api/auth/login",
        forwardedHost: "nomi.example.com",
        forwardedProto: "http, https",
      },
      { ...ENV, trustProxyHeaders: "true" },
    ),
    { ok: false, status: 400, reason: "invalid_forwarded_proto" },
  );
  assert.deepEqual(
    resolvePublicOrigin(
      {
        url: "https://nomi.example.com/api/auth/login",
        forwardedHost: "nomi.example.com",
      },
      { ...ENV, trustProxyHeaders: "true" },
    ),
    { ok: false, status: 400, reason: "incomplete_forwarded_headers" },
  );
});

test("rejects all requests when no public origin is configured", () => {
  const result = resolvePublicOrigin(
    { url: "http://localhost:3000/", host: "localhost:3000" },
    { publicOrigins: "", redirectUri: "", trustProxyHeaders: "" },
  );
  assert.deepEqual(result, { ok: false, status: 503, reason: "public_origin_not_configured" });
});

test("falls back to the OIDC redirect URI origin when NOMI_PUBLIC_ORIGINS is absent", () => {
  const result = resolvePublicOrigin(
    { url: "http://localhost:3000/", host: "localhost:3000" },
    { redirectUri: "http://localhost:3000/api/auth/callback" },
  );
  assert.deepEqual(result, { ok: true, origin: "http://localhost:3000" });
});

test("write-origin guard rejects cross-origin, opaque and missing Origin headers", () => {
  const request = (origin?: string) =>
    new Request("http://localhost:3000/api/backend/workbench/enterprises", {
      method: "POST",
      headers: origin === undefined ? {} : { Origin: origin },
    });
  assert.deepEqual(checkWriteOrigin(request("http://localhost:3000"), "http://localhost:3000"), {
    ok: true,
  });
  assert.deepEqual(checkWriteOrigin(request("https://evil.example"), "http://localhost:3000"), {
    ok: false,
    reason: "cross_origin_write",
  });
  assert.deepEqual(checkWriteOrigin(request("null"), "http://localhost:3000"), {
    ok: false,
    reason: "opaque_origin",
  });
  assert.deepEqual(checkWriteOrigin(request(), "http://localhost:3000"), {
    ok: false,
    reason: "missing_origin",
  });
});

test("returnTo sanitizer only allows same-site workbench/platform-admin paths", () => {
  assert.equal(sanitizeReturnTo("/platform-admin/overview"), "/platform-admin/overview");
  assert.equal(sanitizeReturnTo("/workbench/products"), "/workbench/products");
  assert.equal(sanitizeReturnTo("https://evil.example/platform-admin"), "/workbench");
  assert.equal(sanitizeReturnTo("//evil.example/platform-admin"), "/workbench");
  assert.equal(sanitizeReturnTo("/\\evil.example"), "/workbench");
  assert.equal(sanitizeReturnTo("/platform-admin/overview\r\nSet-Cookie: x"), "/workbench");
  assert.equal(sanitizeReturnTo(null), "/workbench");
});
