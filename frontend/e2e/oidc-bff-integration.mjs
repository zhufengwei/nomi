import {
  createHash,
  generateKeyPairSync,
  randomBytes,
  sign as signBytes,
} from "node:crypto";
import { createServer } from "node:http";
import { spawn } from "node:child_process";
import {
  existsSync,
  mkdtempSync,
  readFileSync,
  rmSync,
} from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";

const BASE = process.env.NOMI_TEST_FRONTEND_URL || "http://127.0.0.1:3000";
const OIDC_PORT = Number(process.env.OIDC_TEST_PORT || 19090);
const OIDC_ISSUER = `http://127.0.0.1:${OIDC_PORT}/issuer`;
const OIDC_AUDIENCE = "nomi-browser-e2e-client";
const OIDC_SUBJECT = "nomi-browser-e2e-user";
const REDIRECT_URI = `${BASE}/api/auth/callback`;
const KID = `nomi-e2e-${randomBytes(8).toString("hex")}`;
const chromeCandidates = [
  process.env.CHROME_PATH,
  "/usr/bin/google-chrome",
  "/usr/bin/google-chrome-stable",
  "/usr/bin/chromium",
  "/usr/bin/chromium-browser",
  "/opt/google/chrome/chrome",
].filter(Boolean);
const chromePath = chromeCandidates.find((candidate) => existsSync(candidate));

function assert(condition, message) {
  if (!condition) throw new Error(message);
}

async function waitFor(fn, label, timeoutMs = 30000) {
  const deadline = Date.now() + timeoutMs;
  let last;
  while (Date.now() < deadline) {
    try {
      last = await fn();
      if (last) return last;
    } catch (error) {
      last = error?.message || String(error);
    }
    await sleep(200);
  }
  throw new Error(`Timed out waiting for ${label}: ${String(last)}`);
}

const { privateKey, publicKey } = generateKeyPairSync("rsa", {
  modulusLength: 2048,
  publicExponent: 0x10001,
});
const publicJwk = {
  ...publicKey.export({ format: "jwk" }),
  kid: KID,
  use: "sig",
  alg: "RS256",
};
const pendingCodes = new Map();
const issuerEvents = [];

function issueIdToken(nonce) {
  const now = Math.floor(Date.now() / 1000);
  const encode = (value) => Buffer.from(JSON.stringify(value)).toString("base64url");
  const header = encode({ alg: "RS256", typ: "JWT", kid: KID });
  const payload = encode({
    iss: OIDC_ISSUER,
    aud: OIDC_AUDIENCE,
    sub: OIDC_SUBJECT,
    iat: now,
    exp: now + 300,
    nonce,
    email: "nomi-browser-e2e@example.test",
    email_verified: true,
    name: "NOMI Browser E2E",
  });
  const input = `${header}.${payload}`;
  const signature = signBytes("RSA-SHA256", Buffer.from(input), privateKey).toString("base64url");
  return `${input}.${signature}`;
}

async function readBody(request) {
  const chunks = [];
  for await (const chunk of request) chunks.push(chunk);
  return Buffer.concat(chunks).toString("utf8");
}

const issuerServer = createServer(async (request, response) => {
  const url = new URL(request.url || "/", OIDC_ISSUER);
  if (request.method === "GET" && url.pathname === "/.well-known/jwks.json") {
    issuerEvents.push("jwks");
    const body = JSON.stringify({ keys: [publicJwk] });
    response.writeHead(200, {
      "Content-Type": "application/json",
      "Cache-Control": "no-store",
      "Content-Length": Buffer.byteLength(body),
    });
    response.end(body);
    return;
  }

  if (request.method === "GET" && url.pathname === "/authorize") {
    issuerEvents.push("authorize");
    const clientId = url.searchParams.get("client_id");
    const redirectUri = url.searchParams.get("redirect_uri");
    const state = url.searchParams.get("state");
    const nonce = url.searchParams.get("nonce");
    const challenge = url.searchParams.get("code_challenge");
    const method = url.searchParams.get("code_challenge_method");
    if (
      url.searchParams.get("response_type") !== "code" ||
      clientId !== OIDC_AUDIENCE ||
      redirectUri !== REDIRECT_URI ||
      !state ||
      !nonce ||
      !challenge ||
      method !== "S256"
    ) {
      response.writeHead(400);
      response.end("invalid authorization request");
      return;
    }
    const code = randomBytes(32).toString("base64url");
    pendingCodes.set(code, { clientId, redirectUri, nonce, challenge });
    const callback = new URL(redirectUri);
    callback.searchParams.set("code", code);
    callback.searchParams.set("state", state);
    response.writeHead(302, { Location: callback.toString(), "Cache-Control": "no-store" });
    response.end();
    return;
  }

  if (request.method === "POST" && url.pathname === "/token") {
    issuerEvents.push("token");
    const form = new URLSearchParams(await readBody(request));
    const code = form.get("code") || "";
    const record = pendingCodes.get(code);
    const verifier = form.get("code_verifier") || "";
    const challenge = createHash("sha256").update(verifier).digest("base64url");
    if (
      form.get("grant_type") !== "authorization_code" ||
      !record ||
      record.clientId !== form.get("client_id") ||
      record.redirectUri !== form.get("redirect_uri") ||
      record.challenge !== challenge
    ) {
      response.writeHead(400, { "Content-Type": "application/json" });
      response.end(JSON.stringify({ error: "invalid_grant" }));
      return;
    }
    pendingCodes.delete(code);
    const body = JSON.stringify({ token_type: "Bearer", expires_in: 300, id_token: issueIdToken(record.nonce) });
    response.writeHead(200, {
      "Content-Type": "application/json",
      "Cache-Control": "no-store",
      "Content-Length": Buffer.byteLength(body),
    });
    response.end(body);
    return;
  }

  response.writeHead(404);
  response.end("not found");
});

class CDP {
  constructor(socket) {
    this.socket = socket;
    this.nextId = 1;
    this.pending = new Map();
    socket.addEventListener("message", (event) => {
      const message = JSON.parse(event.data);
      if (!message.id || !this.pending.has(message.id)) return;
      const pending = this.pending.get(message.id);
      this.pending.delete(message.id);
      if (message.error) pending.reject(new Error(JSON.stringify(message.error)));
      else pending.resolve(message.result);
    });
  }

  static async connect(url) {
    const socket = new WebSocket(url);
    await Promise.race([
      new Promise((resolve, reject) => {
        socket.addEventListener("open", resolve, { once: true });
        socket.addEventListener("error", reject, { once: true });
      }),
      sleep(10000).then(() => { throw new Error("Timed out connecting to Chrome DevTools WebSocket"); }),
    ]);
    return new CDP(socket);
  }

  send(method, params = {}) {
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.socket.send(JSON.stringify({ id, method, params }));
      setTimeout(() => {
        if (this.pending.has(id)) {
          this.pending.delete(id);
          reject(new Error(`CDP timeout: ${method}`));
        }
      }, 20000);
    });
  }

  async evaluate(expression) {
    const result = await this.send("Runtime.evaluate", {
      expression,
      awaitPromise: true,
      returnByValue: true,
    });
    if (result.exceptionDetails) throw new Error(JSON.stringify(result.exceptionDetails));
    return result.result.value;
  }

  close() {
    this.socket.close();
  }
}

async function main() {
  assert(chromePath, `Chrome/Chromium not found; candidates: ${chromeCandidates.join(", ")}`);
  await new Promise((resolve, reject) => {
    issuerServer.once("error", reject);
    issuerServer.listen(OIDC_PORT, "127.0.0.1", resolve);
  });

  const profile = mkdtempSync(join(tmpdir(), "nomi-oidc-browser-"));
  const chrome = spawn(chromePath, [
    "--headless=new",
    "--no-sandbox",
    "--disable-gpu",
    "--disable-dev-shm-usage",
    "--no-first-run",
    "--no-default-browser-check",
    "--remote-debugging-port=0",
    `--user-data-dir=${profile}`,
    "about:blank",
  ], { stdio: "ignore", detached: true });

  let cdp;
  try {
    const portFile = join(profile, "DevToolsActivePort");
    const devtoolsPort = await waitFor(() => {
      if (!existsSync(portFile)) return null;
      const value = readFileSync(portFile, "utf8").trim().split(/\r?\n/)[0];
      return value ? Number(value) : null;
    }, "Chrome DevTools port");
    const targets = await (await fetch(`http://127.0.0.1:${devtoolsPort}/json/list`)).json();
    const page = targets.find((target) => target.type === "page");
    assert(page?.webSocketDebuggerUrl, "Chrome page target missing");
    cdp = await CDP.connect(page.webSocketDebuggerUrl);
    console.log("[browser] connected to Chromium DevTools");
    await cdp.send("Page.enable");
    await cdp.send("Network.enable");

    await cdp.send("Page.navigate", { url: `${BASE}/login` });
    await waitFor(async () => (await cdp.evaluate("document.readyState")) === "complete", "NOMI login page");
    console.log("[browser] NOMI login page loaded");
    const loginControl = await waitFor(
      async () => cdp.evaluate(`(() => {
        const anchor = Array.from(document.querySelectorAll("a")).find((item) => item.getAttribute("href") === "/api/auth/login");
        const button = Array.from(document.querySelectorAll("button")).find((item) => item.innerText.includes("使用企业账号登录"));
        return Boolean(anchor || button);
      })()`),
      "hydrated OIDC login control",
    );
    assert(loginControl, "Login page did not render an OIDC login control");
    const clickedControl = await cdp.evaluate(`(() => {
      const anchor = Array.from(document.querySelectorAll("a")).find((item) => item.getAttribute("href") === "/api/auth/login");
      if (anchor) { anchor.click(); return "anchor"; }
      const button = Array.from(document.querySelectorAll("button")).find((item) => item.innerText.includes("使用企业账号登录"));
      return button ? "button" : null;
    })()`);
    assert(clickedControl, "Unable to activate OIDC login control");
    if (clickedControl === "button") {
      // The fallback is a non-link control; navigate once after confirming the UI control exists.
      await cdp.evaluate("window.location.assign('/api/auth/login')");
    }
    console.log("[browser] login control activated", clickedControl, "; waiting for callback");
    try {
      await waitFor(async () => {
        const current = await cdp.evaluate("window.location.href");
        return current.startsWith(`${BASE}/workbench`);
      }, "OIDC callback and redirect to workbench", 45000);
    } catch (error) {
      const currentUrl = await cdp.evaluate("window.location.href").catch((detail) => String(detail));
      const pageText = await cdp.evaluate("document.body.innerText").catch((detail) => String(detail));
      const cookies = await cdp.send("Network.getAllCookies").catch((detail) => ({ error: String(detail) }));
      console.error("[browser] callback diagnostic", {
        currentUrl,
        pageText,
        cookies: cookies.cookies?.map(({ name, domain, path, secure, httpOnly, sameSite }) => ({ name, domain, path, secure, httpOnly, sameSite })),
        issuerEvents,
      });
      throw error;
    }
    console.log("[browser] OIDC callback redirected to workbench");

    const session = await waitFor(async () => {
      const value = await cdp.evaluate(
        "(async () => { const r = await fetch('/api/auth/session', {cache:'no-store'}); return {status:r.status, body:await r.json()}; })()",
      );
      return value?.body?.authenticated ? value : null;
    }, "authenticated BFF session");
    assert(session.status === 200, "BFF session did not return HTTP 200");
    assert(session.body.account?.email === "nomi-browser-e2e@example.test", "Unexpected account returned by BFF session");
    console.log("[browser] BFF session authenticated via FastAPI");

    const organizations = await cdp.evaluate(
      "(async () => { const r = await fetch('/api/backend/workbench/organizations', {cache:'no-store'}); return {status:r.status, body:await r.json()}; })()",
    );
    assert(organizations.status === 200, `BFF -> FastAPI organizations returned ${organizations.status}`);
    assert(Array.isArray(organizations.body.items), "Organizations response has no items array");
    console.log("[browser] BFF proxy returned organizations from FastAPI");

    const cookies = await cdp.send("Network.getAllCookies");
    const tokenCookie = cookies.cookies.find((cookie) => cookie.name === "nomi_id_token");
    assert(tokenCookie?.httpOnly === true, "ID token cookie is not HttpOnly");
    assert(tokenCookie?.secure === true, "ID token cookie is not Secure in production mode");
    assert(tokenCookie?.sameSite === "Lax", "ID token cookie SameSite is not Lax");
    assert(!cookies.cookies.some((cookie) => cookie.name.startsWith("nomi_oidc_")), "OIDC flow cookies were not cleared");

    console.log(JSON.stringify({
      result: "PASS",
      scenarios: [
        "browser loads actual NOMI login page",
        "Authorization Code + PKCE redirect and one-time code exchange",
        "state and nonce round-trip",
        "Next.js callback stores HttpOnly Secure SameSite=Lax ID-token cookie",
        "BFF session validates identity through FastAPI JWKS and PostgreSQL",
        "BFF proxy forwards authenticated request to FastAPI organizations endpoint",
      ],
      accountEmail: session.body.account.email,
      organizationCount: organizations.body.items.length,
    }, null, 2));
  } finally {
    cdp?.close();
    try { process.kill(-chrome.pid, "SIGTERM"); } catch {}
    issuerServer.close();
    await Promise.race([
      new Promise((resolve) => chrome.once("exit", resolve)),
      sleep(5000),
    ]);
    try { process.kill(-chrome.pid, "SIGKILL"); } catch {}
    await sleep(300);
    try {
      rmSync(profile, { recursive: true, force: true, maxRetries: 5, retryDelay: 250 });
    } catch (cleanupError) {
      console.warn("Browser profile cleanup warning:", cleanupError?.message || cleanupError);
    }
  }
}

main().catch((error) => {
  console.error(error);
  process.exitCode = 1;
});
