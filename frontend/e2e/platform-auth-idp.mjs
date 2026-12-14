// Disposable OIDC provider for the platform-auth integration Chromium E2E.
//
// It is a test double with ephemeral keys and in-memory accounts only. It
// supports:
//   - selecting pre-seeded test identities (admin / operator / owner / admin,
//     plus unverified-email identities used for negative boundary tests)
//   - registering a brand-new account with an e-mail verification code step
//   - Authorization Code + PKCE and RS256 access/ID tokens verified by the
//     real Next.js BFF (jose + JWKS) and FastAPI (PyJWT + JWKS).
//
// The API access token models Logto + NOMI's Custom JWT claims script: it only
// carries email/email_verified/name when the identity fixture declares them
// (no unconditional email_verified=true), so missing/false verified-email
// claims reach the real FastAPI boundary instead of being masked here.
import { createHash, generateKeyPairSync, randomBytes, sign } from "node:crypto";
import { readFileSync } from "node:fs";
import http from "node:http";

const PORT = Number(process.env.IDP_PORT || 19190);
const ISSUER = process.env.IDP_ISSUER || `http://127.0.0.1:${PORT}/issuer`;
const CLIENT_ID = process.env.IDP_CLIENT_ID || "nomi-platform-e2e-client";
const RESOURCE = process.env.IDP_RESOURCE || "nomi-platform-e2e-api";
const REDIRECT_URI = process.env.IDP_REDIRECT_URI || "http://localhost:3000/api/auth/callback";
const KID = `nomi-platform-e2e-${randomBytes(4).toString("hex")}`;
const identityJson =
  process.env.IDP_IDENTITIES ||
  (process.env.IDP_IDENTITIES_FILE ? readFileSync(process.env.IDP_IDENTITIES_FILE, "utf8") : "[]");
const identities = new Map(
  JSON.parse(identityJson).map((identity) => [identity.key, identity]),
);

const { privateKey, publicKey } = generateKeyPairSync("rsa", { modulusLength: 2048 });
const publicJwk = { ...publicKey.export({ format: "jwk" }), kid: KID, alg: "RS256", use: "sig" };
const pendingFlows = new Map();
const pendingVerifications = new Map();
const codes = new Map();

function b64url(value) {
  return Buffer.from(value).toString("base64url");
}

function signJwt(payload) {
  const header = b64url(JSON.stringify({ alg: "RS256", typ: "JWT", kid: KID }));
  const body = b64url(JSON.stringify(payload));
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

function readBody(request) {
  return new Promise((resolve) => {
    const chunks = [];
    request.on("data", (chunk) => chunks.push(chunk));
    request.on("end", () => resolve(Buffer.concat(chunks).toString("utf8")));
  });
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

function sendHtml(response, status, html) {
  response.writeHead(status, {
    "Content-Type": "text/html; charset=utf-8",
    "Cache-Control": "no-store",
  });
  response.end(html);
}

function page(title, body) {
  return `<!doctype html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>${escapeHtml(title)}</title>
<style>
body{font-family:Segoe UI,Microsoft YaHei,sans-serif;background:#f4f6f8;margin:0;padding:32px}
.card{max-width:540px;margin:0 auto;background:#fff;border:1px solid #dfe5ea;padding:28px}
h1{color:#24496d;font-size:20px;margin:0 0 8px}
p,label{color:#5f6f7e;line-height:1.6}
input{display:block;width:100%;box-sizing:border-box;padding:10px;margin:6px 0 14px;border:1px solid #b9c6d3;font-size:15px}
button{display:block;width:100%;margin:10px 0;padding:12px;border:1px solid #24496d;background:#24496d;color:#fff;font-size:15px;cursor:pointer}
button.secondary{background:#fff;color:#24496d}
small{color:#5f6f7e}
</style></head><body><div class="card">${body}<p><small>Disposable test provider · ${escapeHtml(ISSUER)}</small></p></div></body></html>`;
}

function issueAuthorizationCode(flow, identity) {
  const code = randomBytes(24).toString("base64url");
  codes.set(code, { ...flow, identity });
  const target = new URL(flow.redirectUri);
  target.searchParams.set("code", code);
  if (flow.state) target.searchParams.set("state", flow.state);
  return target.toString();
}

function currentFlow(rid) {
  const flow = pendingFlows.get(rid || "");
  if (!flow) return null;
  return flow;
}

function authRequestHtml(rid, flow, extra = "") {
  const buttons = Array.from(identities.values())
    .map(
      (identity) =>
        `<button type="button" data-identity-key="${escapeHtml(identity.key)}" ` +
        `onclick="location.href='/authorize/approve?rid=${encodeURIComponent(rid)}&identity=${encodeURIComponent(identity.key)}'">` +
        `${escapeHtml(identity.label || identity.email)}</button>`,
    )
    .join("");
  return page(
    "NOMI 测试身份提供方",
    `<h1>NOMI 测试身份提供方</h1>
<p>这是端到端测试专用的 OIDC 提供方，不包含任何生产账号或密钥。请选择已有测试身份，或注册一个新账号。</p>
${extra || buttons}
<hr style="border:0;border-top:1px solid #dfe5ea;margin:22px 0">
<h2 style="font-size:16px;color:#24496d">注册新账号</h2>
<form method="post" action="/register">
<input type="hidden" name="rid" value="${escapeHtml(rid)}">
<label>邮箱<input name="email" type="email" required placeholder="new-user@example.test"></label>
<label>显示名称<input name="name" type="text" required placeholder="新用户"></label>
<button type="submit" data-testid="idp-register-submit">注册并发送邮箱验证码</button>
</form>`,
  );
}

const server = http.createServer(async (request, response) => {
  const url = new URL(request.url || "/", `http://127.0.0.1:${PORT}`);

  if (url.pathname === "/health") return sendJson(response, 200, { status: "ok" });

  if (
    url.pathname === "/.well-known/jwks.json" ||
    url.pathname === "/issuer/jwks" ||
    url.pathname === "/jwks"
  ) {
    return sendJson(response, 200, { keys: [publicJwk] });
  }

  if (url.pathname === "/.well-known/openid-configuration") {
    return sendJson(response, 200, {
      issuer: ISSUER,
      authorization_endpoint: `http://127.0.0.1:${PORT}/authorize`,
      token_endpoint: `http://127.0.0.1:${PORT}/token`,
      jwks_uri: `http://127.0.0.1:${PORT}/.well-known/jwks.json`,
      end_session_endpoint: `http://127.0.0.1:${PORT}/endsession`,
    });
  }

  if (request.method === "GET" && url.pathname === "/authorize") {
    const clientId = url.searchParams.get("client_id");
    const redirectUri = url.searchParams.get("redirect_uri");
    const state = url.searchParams.get("state");
    const nonce = url.searchParams.get("nonce");
    const challenge = url.searchParams.get("code_challenge");
    const method = url.searchParams.get("code_challenge_method");
    const resource = url.searchParams.get("resource");
    if (
      url.searchParams.get("response_type") !== "code" ||
      clientId !== CLIENT_ID ||
      redirectUri !== REDIRECT_URI ||
      resource !== RESOURCE ||
      !state ||
      !nonce ||
      !challenge ||
      method !== "S256"
    ) {
      return sendHtml(response, 400, page("Invalid request", "<h1>无效的授权请求</h1>"));
    }
    const rid = randomBytes(16).toString("base64url");
    const flow = { clientId, redirectUri, state, nonce, challenge, resource };
    pendingFlows.set(rid, flow);
    return sendHtml(response, 200, authRequestHtml(rid, flow));
  }

  if (request.method === "GET" && url.pathname === "/authorize/approve") {
    const rid = url.searchParams.get("rid");
    const key = url.searchParams.get("identity") || "";
    const identity = identities.get(key);
    const flow = currentFlow(rid);
    if (!flow || !identity) {
      return sendHtml(response, 400, page("Unknown flow", "<h1>未知的登录请求</h1>"));
    }
    pendingFlows.delete(rid);
    response.writeHead(302, {
      Location: issueAuthorizationCode(flow, identity),
      "Cache-Control": "no-store",
    });
    response.end();
    return;
  }

  if (request.method === "POST" && url.pathname === "/register") {
    const form = new URLSearchParams(await readBody(request));
    const rid = form.get("rid") || "";
    const email = (form.get("email") || "").trim().toLowerCase();
    const name = (form.get("name") || "").trim() || email;
    const flow = currentFlow(rid);
    if (!flow || !/^[^@\s]+@[^@\s]+\.[^@\s]+$/.test(email)) {
      return sendHtml(response, 400, page("Invalid registration", "<h1>注册信息不完整</h1>"));
    }
    const code = String(Math.floor(100000 + Math.random() * 900000));
    pendingVerifications.set(`${rid}:${email}`, { code, name, flow });
    return sendHtml(
      response,
      200,
      page(
        "验证邮箱",
        `<h1>验证邮箱</h1>
<p>注册账号：${escapeHtml(email)}</p>
<p>测试邮件已发送。测试验证码：<strong data-testid="idp-verification-code">${escapeHtml(code)}</strong></p>
<form method="post" action="/verify">
<input type="hidden" name="rid" value="${escapeHtml(rid)}">
<input type="hidden" name="email" value="${escapeHtml(email)}">
<label>邮箱验证码<input name="code" inputmode="numeric" required placeholder="请输入邮箱验证码"></label>
<button type="submit" data-testid="idp-verify-submit">验证邮箱并登录</button>
</form>`,
      ),
    );
  }

  if (request.method === "POST" && url.pathname === "/verify") {
    const form = new URLSearchParams(await readBody(request));
    const rid = form.get("rid") || "";
    const email = (form.get("email") || "").trim().toLowerCase();
    const code = (form.get("code") || "").trim();
    const pending = pendingVerifications.get(`${rid}:${email}`);
    if (!pending || pending.code !== code) {
      const flow = currentFlow(rid);
      if (!flow) return sendHtml(response, 400, page("Expired", "<h1>验证请求已过期</h1>"));
      return sendHtml(
        response,
        400,
        page(
          "验证失败",
          `<h1>验证码不正确</h1>
<form method="post" action="/verify">
<input type="hidden" name="rid" value="${escapeHtml(rid)}">
<input type="hidden" name="email" value="${escapeHtml(email)}">
<label>邮箱验证码<input name="code" inputmode="numeric" required placeholder="请输入邮箱验证码"></label>
<button type="submit" data-testid="idp-verify-submit">验证邮箱并登录</button>
</form>`,
        ),
      );
    }
    pendingVerifications.delete(`${rid}:${email}`);
    pendingFlows.delete(rid);
    const key = `registered:${email}`;
    const identity =
      identities.get(key) || {
        key,
        sub: `reg-${email}`,
        email,
        name: pending.name,
        email_verified: true,
      };
    identities.set(key, identity);
    response.writeHead(302, {
      Location: issueAuthorizationCode(pending.flow, identity),
      "Cache-Control": "no-store",
    });
    response.end();
    return;
  }

  if (request.method === "POST" && url.pathname === "/token") {
    const form = new URLSearchParams(await readBody(request));
    const code = form.get("code") || "";
    const entry = codes.get(code);
    if (!entry) return sendJson(response, 400, { error: "invalid_grant" });
    codes.delete(code);
    const verifier = form.get("code_verifier") || "";
    const challenge = createHash("sha256").update(verifier).digest("base64url");
    if (
      form.get("grant_type") !== "authorization_code" ||
      form.get("client_id") !== CLIENT_ID ||
      form.get("redirect_uri") !== entry.redirectUri ||
      challenge !== entry.challenge
    ) {
      return sendJson(response, 400, { error: "invalid_grant" });
    }
    const now = Math.floor(Date.now() / 1000);
    const { identity } = entry;
    // Model the real Logto contract: Logto's default API access token does NOT
    // contain email/name. NOMI installs a Logto Custom JWT claims script that
    // emits email/email_verified/name into the signed access token. This
    // disposable provider mirrors the verified claims declared by each test
    // identity and never invents `email_verified: true` unconditionally:
    // `email_verified` is copied from the fixture exactly (false stays false,
    // an omitted fixture claim stays omitted). The ID token also reflects the
    // fixture so browser registration and BFF verification stay realistic.
    const tokenIdentityClaims = {
      ...(identity.email ? { email: identity.email } : {}),
      ...(typeof identity.email_verified === "boolean"
        ? { email_verified: identity.email_verified }
        : {}),
      ...(identity.name ? { name: identity.name } : {}),
    };
    const accessToken = signJwt({
      iss: ISSUER,
      aud: RESOURCE,
      sub: identity.sub,
      client_id: CLIENT_ID,
      ...tokenIdentityClaims,
      scope: "openid profile email",
      iat: now,
      exp: now + 3600,
    });
    const idToken = signJwt({
      iss: ISSUER,
      aud: CLIENT_ID,
      sub: identity.sub,
      ...tokenIdentityClaims,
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
      response.writeHead(302, { Location: target, "Cache-Control": "no-store" });
      response.end();
      return;
    }
    return sendHtml(response, 200, page("Signed out", "<h1>已退出测试身份提供方</h1>"));
  }

  response.writeHead(404, { "Content-Type": "text/plain" });
  response.end("not found");
});

server.listen(PORT, "127.0.0.1", () => {
  console.log(`platform-auth disposable OIDC provider ready on ${ISSUER}`);
});
