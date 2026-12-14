// Minimal OIDC authorization-code + PKCE provider for the platform console E2E.
// It is a test double: it mints RS256 tokens that the real FastAPI backend
// verifies against this server's JWKS. No production identity data is used.
import { createHash, generateKeyPairSync, randomBytes, sign } from "node:crypto";
import http from "node:http";

const PORT = Number(process.env.IDP_PORT || 18111);
const ISSUER = process.env.IDP_ISSUER || `http://127.0.0.1:${PORT}`;
const CLIENT_ID = process.env.IDP_CLIENT_ID || "nomi-platform-admin";
const CLIENT_SECRET = process.env.IDP_CLIENT_SECRET || "";
const REDIRECT_URI = process.env.IDP_REDIRECT_URI || "";
const IDENTITIES = JSON.parse(process.env.IDP_IDENTITIES || "[]");
const KID = "nomi-e2e-key";

const { privateKey, publicKey } = generateKeyPairSync("rsa", { modulusLength: 2048 });
const publicJwk = { ...publicKey.export({ format: "jwk" }), kid: KID, alg: "RS256", use: "sig" };

const pending = new Map();
const codes = new Map();

function base64url(value) {
  return Buffer.from(value).toString("base64url");
}

function signJwt(payload) {
  const header = base64url(JSON.stringify({ alg: "RS256", typ: "JWT", kid: KID }));
  const body = base64url(JSON.stringify(payload));
  const signature = sign("RSA-SHA256", Buffer.from(`${header}.${body}`), privateKey);
  return `${header}.${body}.${signature.toString("base64url")}`;
}

function escapeHtml(value) {
  return String(value)
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;");
}

function identityByKey(key) {
  return IDENTITIES.find((identity) => identity.key === key);
}

function sendJson(response, status, payload) {
  const body = JSON.stringify(payload);
  response.writeHead(status, {
    "Content-Type": "application/json",
    "Cache-Control": "no-store",
    "Content-Length": Buffer.byteLength(body),
  });
  response.end(body);
}

function readBody(request) {
  return new Promise((resolve) => {
    let body = "";
    request.on("data", (chunk) => {
      body += chunk;
    });
    request.on("end", () => resolve(body));
  });
}

const server = http.createServer(async (request, response) => {
  const url = new URL(request.url, ISSUER);

  if (url.pathname === "/health") {
    return sendJson(response, 200, { status: "ok" });
  }

  if (url.pathname === "/jwks") {
    return sendJson(response, 200, { keys: [publicJwk] });
  }

  if (url.pathname === "/.well-known/openid-configuration") {
    return sendJson(response, 200, {
      issuer: ISSUER,
      authorization_endpoint: `${ISSUER}/authorize`,
      token_endpoint: `${ISSUER}/token`,
      jwks_uri: `${ISSUER}/jwks`,
      end_session_endpoint: `${ISSUER}/endsession`,
    });
  }

  if (url.pathname === "/authorize") {
    const clientId = url.searchParams.get("client_id");
    const redirectUri = url.searchParams.get("redirect_uri");
    const state = url.searchParams.get("state");
    const nonce = url.searchParams.get("nonce");
    const challenge = url.searchParams.get("code_challenge");
    if (clientId !== CLIENT_ID || (REDIRECT_URI && redirectUri !== REDIRECT_URI)) {
      response.writeHead(400, { "Content-Type": "text/plain" });
      response.end("invalid authorize request");
      return;
    }
    const rid = randomBytes(16).toString("base64url");
    pending.set(rid, { clientId, redirectUri, state, nonce, challenge });
    const buttons = IDENTITIES.map(
      (identity) =>
        `<button id="idp-${escapeHtml(identity.key)}" ` +
        `onclick="location.href='/authorize/approve?rid=${rid}&identity=${encodeURIComponent(
          identity.key,
        )}'">${escapeHtml(identity.label || identity.email)}</button>`,
    ).join("");
    const html = `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<title>NOMI 测试身份提供方</title>
<style>
body{font-family:Segoe UI,Microsoft YaHei,sans-serif;background:#f4f6f8;margin:0;padding:48px}
.card{max-width:520px;margin:0 auto;background:#fff;border:1px solid #dfe5ea;padding:28px}
h1{color:#24496d;font-size:20px;margin:0 0 8px}
p{color:#5f6f7e;line-height:1.6}
button{display:block;width:100%;margin:10px 0;padding:12px;border:1px solid #24496d;
background:#24496d;color:#fff;font-size:15px;cursor:pointer}
small{color:#5f6f7e}
</style></head><body><div class="card">
<h1>NOMI 平台后台测试身份提供方</h1>
<p>这是端到端测试使用的 OIDC 模拟提供方，仅验证浏览器登录链路。请选择测试身份：</p>
${buttons}
<small>Issuer: ${escapeHtml(ISSUER)}</small>
</div></body></html>`;
    response.writeHead(200, {
      "Content-Type": "text/html; charset=utf-8",
      "Cache-Control": "no-store",
    });
    response.end(html);
    return;
  }

  if (url.pathname === "/authorize/approve") {
    const rid = url.searchParams.get("rid");
    const identity = identityByKey(url.searchParams.get("identity") || "");
    const flow = pending.get(rid);
    if (!flow || !identity) {
      response.writeHead(400, { "Content-Type": "text/plain" });
      response.end("unknown authorization flow");
      return;
    }
    pending.delete(rid);
    const code = randomBytes(24).toString("base64url");
    codes.set(code, { ...flow, identity });
    const target = new URL(flow.redirectUri);
    target.searchParams.set("code", code);
    if (flow.state) target.searchParams.set("state", flow.state);
    response.writeHead(302, { Location: target.toString(), "Cache-Control": "no-store" });
    response.end();
    return;
  }

  if (url.pathname === "/token" && request.method === "POST") {
    const form = new URLSearchParams(await readBody(request));
    const code = form.get("code") || "";
    const entry = codes.get(code);
    if (!entry) return sendJson(response, 400, { error: "invalid_grant" });
    codes.delete(code);
    if (form.get("client_id") !== CLIENT_ID) {
      return sendJson(response, 400, { error: "invalid_client" });
    }
    if (CLIENT_SECRET && form.get("client_secret") !== CLIENT_SECRET) {
      return sendJson(response, 400, { error: "invalid_client" });
    }
    if (form.get("redirect_uri") !== entry.redirectUri) {
      return sendJson(response, 400, { error: "invalid_grant" });
    }
    const verifier = form.get("code_verifier") || "";
    const challenge = createHash("sha256").update(verifier).digest("base64url");
    if (!entry.challenge || challenge !== entry.challenge) {
      return sendJson(response, 400, { error: "invalid_grant" });
    }

    const now = Math.floor(Date.now() / 1000);
    const { identity } = entry;
    const accessToken = signJwt({
      iss: ISSUER,
      aud: process.env.IDP_RESOURCE || "nomi-platform-admin-api",
      sub: identity.sub,
      email: identity.email,
      email_verified: true,
      name: identity.name,
      scope: "openid profile email",
      iat: now,
      exp: now + 3600,
    });
    const idToken = signJwt({
      iss: ISSUER,
      aud: CLIENT_ID,
      sub: identity.sub,
      email: identity.email,
      email_verified: true,
      name: identity.name,
      nonce: entry.nonce,
      iat: now,
      exp: now + 3600,
    });
    return sendJson(response, 200, {
      access_token: accessToken,
      id_token: idToken,
      token_type: "Bearer",
      expires_in: 3600,
    });
  }

  if (url.pathname === "/endsession") {
    const target = url.searchParams.get("post_logout_redirect_uri");
    if (target) {
      response.writeHead(302, { Location: target });
      response.end();
      return;
    }
    response.writeHead(200, { "Content-Type": "text/plain" });
    response.end("signed out");
    return;
  }

  response.writeHead(404, { "Content-Type": "text/plain" });
  response.end("not found");
});

server.listen(PORT, "127.0.0.1", () => {
  console.log(`fake-idp ready on ${ISSUER}`);
});
