import {
  createHash,
  generateKeyPairSync,
  randomBytes,
  sign as signBytes,
} from "node:crypto";
import { createServer } from "node:http";
import { spawn, execFileSync } from "node:child_process";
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
const RUN_SUFFIX = randomBytes(8).toString("hex");
const OIDC_SUBJECT = `nomi-browser-e2e-user-${RUN_SUFFIX}`;
const REDIRECT_URI = `${BASE}/api/auth/callback`;
const KID = `nomi-e2e-${RUN_SUFFIX}`;
const TEST_EMAIL = `nomi-browser-e2e-${RUN_SUFFIX}@example.test`;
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
    email: TEST_EMAIL,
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


function runPsql(sql, execOptions = {}) {
  if (process.env.PSQL_DOCKER_CONTAINER) {
    return execFileSync(
      "docker",
      [
        "exec", "-i", process.env.PSQL_DOCKER_CONTAINER,
        "psql",
        "-U", process.env.PSQL_DOCKER_USER || "gnb",
        "-d", process.env.PSQL_DOCKER_DB || "gnb",
        "-X", "-qAt", "-v", "ON_ERROR_STOP=1",
        "-c", sql,
      ],
      execOptions,
    );
  }
  return execFileSync("psql", [process.env.PSQL_URL, "-X", "-qAt", "-v", "ON_ERROR_STOP=1", "-c", sql], execOptions);
}

function seedBrowserEnterprise(accountId) {
  assert(process.env.PSQL_URL || process.env.PSQL_DOCKER_CONTAINER, "PSQL_URL or PSQL_DOCKER_CONTAINER is required for isolated browser product seeding");
  assert(/^[0-9a-f-]{36}$/i.test(accountId), "Unexpected account UUID for browser seed");
  const suffix = randomBytes(5).toString("hex");
  const sql = `
    DO $fixture$
    DECLARE
      v_enterprise_id uuid;
      v_outsider_enterprise_id uuid;
      v_outsider_owner_id uuid;
      v_outsider_owner_membership_id uuid;
      v_third_enterprise_id uuid;
      v_factory_id uuid;
      v_facility_id uuid;
      v_inbound_conversation_id uuid;
      v_third_conversation_id uuid;
    BEGIN
      CREATE TEMP TABLE browser_fixture_result (
        enterprise_id uuid,
        factory_id uuid,
        outsider_enterprise_id uuid,
        outsider_owner_id uuid,
        outsider_owner_membership_id uuid,
        inbound_conversation_id uuid,
        third_enterprise_id uuid,
        third_conversation_id uuid,
        outsider_name text
      );

      INSERT INTO enterprise (legal_name, country_code)
      VALUES ('NOMI Browser E2E ${suffix}', 'CN')
      RETURNING id INTO v_enterprise_id;

      -- Insert the first active owner before any viewer membership. The owner
      -- guard validates each membership write and must never observe an
      -- enterprise without an active owner.
      INSERT INTO enterprise_membership
        (user_account_id, enterprise_id, membership_role, membership_status, joined_at)
      VALUES ('${accountId}'::uuid, v_enterprise_id, 'owner', 'active', now());

      INSERT INTO enterprise (legal_name, country_code)
      VALUES ('NOMI Browser E2E Outsider ${suffix}', 'CN')
      RETURNING id INTO v_outsider_enterprise_id;

      INSERT INTO user_account
        (identity_provider, subject_id, email, display_name)
      VALUES (
        'nomi_browser_fixture',
        'owner-' || '${suffix}',
        'nomi-browser-fixture-owner-' || '${suffix}' || '@example.test',
        'NOMI Browser Fixture Owner'
      )
      RETURNING id INTO v_outsider_owner_id;

      INSERT INTO enterprise_membership
        (user_account_id, enterprise_id, membership_role, membership_status, joined_at)
      VALUES (v_outsider_owner_id, v_outsider_enterprise_id, 'owner', 'active', now())
      RETURNING id INTO v_outsider_owner_membership_id;

      -- The authenticated browser account is a viewer in the second tenant;
      -- a separate fixture owner preserves the active-owner invariant.
      INSERT INTO enterprise_membership
        (user_account_id, enterprise_id, membership_role, membership_status, joined_at)
      VALUES ('${accountId}'::uuid, v_outsider_enterprise_id, 'viewer', 'active', now());

      -- A third tenant used only for a non-participant conversation. The browser
      -- account is deliberately not a member here.
      INSERT INTO enterprise (legal_name, country_code)
      VALUES ('NOMI Browser E2E Third ${suffix}', 'CN')
      RETURNING id INTO v_third_enterprise_id;

      INSERT INTO enterprise_membership
        (user_account_id, enterprise_id, membership_role, membership_status, joined_at)
      VALUES (v_outsider_owner_id, v_third_enterprise_id, 'owner', 'active', now());

      INSERT INTO factory_profile (profile_name)
      VALUES ('NOMI Browser E2E Factory ${suffix}')
      RETURNING id INTO v_factory_id;

      INSERT INTO facility (facility_name, facility_kind, country_code, city, address_line)
      VALUES ('NOMI Browser E2E Site ${suffix}', 'factory', 'CN', 'Huzhou', 'Isolated CI Road')
      RETURNING id INTO v_facility_id;

      INSERT INTO enterprise_factory_relation (enterprise_id, factory_profile_id, relation_type)
      VALUES (v_enterprise_id, v_factory_id, 'owner');

      INSERT INTO factory_profile_facility (factory_profile_id, facility_id, relation_type)
      VALUES (v_factory_id, v_facility_id, 'production_site');

      -- The second tenant is deliberately platform-visible so the browser can
      -- find/bookmark it and address a real conversation to it.
      INSERT INTO enterprise_directory_profile
        (enterprise_id, visibility_scope, searchable_fields, updated_by_account_id)
      VALUES
        (v_outsider_enterprise_id, 'platform', '["name","location"]'::jsonb, v_outsider_owner_id);

      -- Seed one inbound, unread business conversation so the browser can
      -- exercise inbox -> read -> accept -> relationship without fabricating UI state.
      INSERT INTO platform_conversation
        (conversation_type, subject, initiator_account_id,
         initiator_enterprise_id, initiator_membership_id, recipient_enterprise_id)
      VALUES
        ('purchase_inquiry', 'Browser inbound inquiry ${suffix}',
         v_outsider_owner_id, v_outsider_enterprise_id,
         v_outsider_owner_membership_id, v_enterprise_id)
      RETURNING id INTO v_inbound_conversation_id;

      INSERT INTO platform_message
        (conversation_id, sender_kind, sender_account_id,
         sender_enterprise_id, sender_membership_id, message_type, body)
      VALUES
        (v_inbound_conversation_id, 'user', v_outsider_owner_id,
         v_outsider_enterprise_id, v_outsider_owner_membership_id,
         'purchase_inquiry', 'Please quote the browser fixture product.');

      INSERT INTO platform_conversation
        (conversation_type, subject, initiator_account_id,
         initiator_enterprise_id, initiator_membership_id, recipient_enterprise_id)
      VALUES
        ('sourcing_request', 'Browser third-party inquiry ${suffix}',
         v_outsider_owner_id, v_outsider_enterprise_id,
         v_outsider_owner_membership_id, v_third_enterprise_id)
      RETURNING id INTO v_third_conversation_id;

      INSERT INTO browser_fixture_result
      VALUES (
        v_enterprise_id,
        v_factory_id,
        v_outsider_enterprise_id,
        v_outsider_owner_id,
        v_outsider_owner_membership_id,
        v_inbound_conversation_id,
        v_third_enterprise_id,
        v_third_conversation_id,
        'NOMI Browser E2E Outsider ${suffix}'
      );
    END
    $fixture$;

    SELECT json_build_object(
      'enterprise_id', enterprise_id::text,
      'factory_id', factory_id::text,
      'outsider_enterprise_id', outsider_enterprise_id::text,
      'outsider_owner_id', outsider_owner_id::text,
      'outsider_owner_membership_id', outsider_owner_membership_id::text,
      'inbound_conversation_id', inbound_conversation_id::text,
      'third_enterprise_id', third_enterprise_id::text,
      'third_conversation_id', third_conversation_id::text,
      'outsider_name', outsider_name
    )::text
    FROM browser_fixture_result;
  `; 
  const output = runPsql(sql, {
    env: process.env, encoding: "utf8"
  }).trim();
  assert(output, "PostgreSQL browser fixture seeding returned no row");
  return JSON.parse(output);
}

async function clickButtonText(cdp, text, scope) {
  const selector = scope || "document";
  const expression = "(() => { const visible = (item) => item.getClientRects().length > 0 && getComputedStyle(item).visibility !== 'hidden'; const roots = " + (selector === "document" ? "[document]" : "Array.from(document.querySelectorAll(" + JSON.stringify(selector) + ")).filter(visible)") + "; const buttons = roots.flatMap((root) => Array.from(root.querySelectorAll('button'))); const button = buttons.find((item) => visible(item) && item.innerText.replace(/\\s+/g, '').includes(" + JSON.stringify(text) + ")); if (!button) return false; button.click(); return true; })()";
  const clicked = await cdp.evaluate(expression);
  if (!clicked) {
    const diagnostic = await cdp.evaluate("(() => { const visible = (item) => item.getClientRects().length > 0 && getComputedStyle(item).visibility !== 'hidden'; const overlays = ['.ant-modal','.ant-drawer','.ant-popover'].flatMap((selector) => Array.from(document.querySelectorAll(selector)).filter(visible).map((item) => ({selector,text:item.innerText.slice(0,2400),buttons:Array.from(item.querySelectorAll('button')).filter(visible).map((button) => ({text:button.innerText.trim(),disabled:button.disabled,aria:button.getAttribute('aria-label')}))}))); return {url:location.href,overlays,visibleMessages:Array.from(document.querySelectorAll('.ant-message-notice-content,.ant-alert')).filter(visible).map((item)=>item.innerText),bodyTail:document.body.innerText.slice(-2200)}; })()");
    throw new Error("Could not find visible button: " + text + "; click diagnostic=" + JSON.stringify(diagnostic));
  }
}

async function fillInput(cdp, selector, value) {
  const expression = "(() => { const el = document.querySelector(" + JSON.stringify(selector) + "); if (!el) return false; const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype; const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set; if (!setter) return false; setter.call(el, " + JSON.stringify(value) + "); el.dispatchEvent(new Event('input', {bubbles:true})); el.dispatchEvent(new Event('change', {bubbles:true})); el.blur(); return true; })()";
  assert(await cdp.evaluate(expression), "Could not fill input: " + selector);
}

async function clickButtonInRow(cdp, rowText, buttonText) {
  const expression = "(() => { const rows = Array.from(document.querySelectorAll('.ant-table-row')).filter((item) => item.getClientRects().length > 0 && item.innerText.includes(" + JSON.stringify(rowText) + ")); const row = rows.find((item) => Array.from(item.querySelectorAll('button')).some((button) => button.innerText.replace(/\\s+/g, '').includes(" + JSON.stringify(buttonText) + "))); if (!row) return false; const button = Array.from(row.querySelectorAll('button')).find((item) => item.innerText.replace(/\\s+/g, '').includes(" + JSON.stringify(buttonText) + ")); if (!button) return false; button.click(); return true; })()";
  assert(await cdp.evaluate(expression), "Could not click " + buttonText + " in row " + rowText);
}

async function browserFetch(cdp, path, init = {}) {
  const expression = "(async () => { const r = await fetch(" + JSON.stringify(path) + ", " + JSON.stringify({ cache: "no-store", ...init }) + "); let body = null; try { body = await r.json(); } catch {} return { status: r.status, body }; })()";
  return cdp.evaluate(expression);
}

async function clickListRow(cdp, text) {
  const expression = "(() => { const item = Array.from(document.querySelectorAll('.ant-list-item')).find((row) => row.getClientRects().length > 0 && row.innerText.includes(" + JSON.stringify(text) + ")); if (!item) return false; item.click(); return true; })()";
  assert(await cdp.evaluate(expression), "Could not open list row: " + text);
}

async function clickText(cdp, text, scope = "document") {
  const expression = "(() => { const visible = (item) => item.getClientRects().length > 0 && getComputedStyle(item).visibility !== 'hidden'; const root = " + (scope === "document" ? "document" : "document.querySelector(" + JSON.stringify(scope) + ")") + "; if (!root) return false; const candidates = Array.from(root.querySelectorAll('button, .ant-segmented-item-label, .ant-list-item, .ant-table-row, a, div')); const target = candidates.find((item) => visible(item) && item.innerText.trim() === " + JSON.stringify(text) + "); if (!target) return false; target.click(); return true; })()";
  assert(await cdp.evaluate(expression), "Could not click text: " + text);
}

async function fillInviteField(cdp, modalTitle, label, value, selector = "input") {
  const expression = "(() => { const modal = Array.from(document.querySelectorAll('.ant-modal')).find((item) => item.getClientRects().length > 0 && item.innerText.includes(" + JSON.stringify(modalTitle) + ")); const field = Array.from(modal?.querySelectorAll('.invite-field') || []).find((item) => item.innerText.includes(" + JSON.stringify(label) + ")); const el = field?.querySelector(" + JSON.stringify(selector) + "); if (!el) return false; const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype; const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set; if (!setter) return false; setter.call(el, " + JSON.stringify(value) + "); el.dispatchEvent(new Event('input', {bubbles:true})); el.dispatchEvent(new Event('change', {bubbles:true})); return true; })()";
  assert(await cdp.evaluate(expression), "Could not fill " + label + " in " + modalTitle);
}

async function chooseSelectOption(cdp, fieldLabel, optionText) {
  const openExpression = "(() => { const modal = Array.from(document.querySelectorAll('.ant-modal')).find((item) => item.getClientRects().length > 0 && item.innerText.includes('新建产品档案')); const field = Array.from(modal?.querySelectorAll('.invite-field') || []).find((item) => item.innerText.includes(" + JSON.stringify(fieldLabel) + ")); const select = field?.querySelector('.ant-select:not(.ant-select-disabled)'); if (!select) return false; const target = select.querySelector('.ant-select-content') || select; target.dispatchEvent(new MouseEvent('mousedown', {bubbles:true, cancelable:true, view:window})); target.click(); return true; })()";
  const opened = await cdp.evaluate(openExpression);
  if (!opened) {
    const diagnostic = await cdp.evaluate("(() => { const modals = Array.from(document.querySelectorAll('.ant-modal')).map((item) => ({visible: item.getClientRects().length > 0, text: item.innerText.slice(0, 500), fields: Array.from(item.querySelectorAll('.invite-field')).map((field) => ({text: field.innerText, hasSelect: Boolean(field.querySelector('.ant-select-selector')), html: field.outerHTML.slice(0, 1200)}))})); return modals; })()");
    throw new Error("Could not open select for " + fieldLabel + ": " + JSON.stringify(diagnostic));
  }
  let chosen = false;
  try {
    chosen = await waitFor(async () => cdp.evaluate("(() => { const option = Array.from(document.querySelectorAll('.ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option')).find((item) => item.getClientRects().length > 0 && item.innerText.includes(" + JSON.stringify(optionText) + ")); if (!option) return false; option.click(); return true; })()"), "select option " + optionText, 10000);
  } catch (error) {
    const diagnostic = await cdp.evaluate("(() => ({url: location.href, visibleDropdowns: Array.from(document.querySelectorAll('.ant-select-dropdown')).filter((item) => item.getClientRects().length > 0).map((item) => item.innerText), visibleSelects: Array.from(document.querySelectorAll('.ant-modal .ant-select')).filter((item) => item.getClientRects().length > 0).map((item) => ({text:item.innerText, html:item.outerHTML.slice(0,1800)}))}))()");
    throw new Error(error.message + "; select diagnostic: " + JSON.stringify(diagnostic));
  }
  assert(chosen, "Could not select option " + optionText);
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
    assert(session.body.account?.email === TEST_EMAIL, "Unexpected account returned by BFF session");
    console.log("[browser] BFF session authenticated via FastAPI");

    const organizations = await cdp.evaluate(
      "(async () => { const r = await fetch('/api/backend/workbench/organizations', {cache:'no-store'}); return {status:r.status, body:await r.json()}; })()",
    );
    assert(organizations.status === 200, `BFF -> FastAPI organizations returned ${organizations.status}`);
    assert(Array.isArray(organizations.body.items), "Organizations response has no items array");
    assert(organizations.body.items.length === 0, "Fresh browser account unexpectedly already belongs to an enterprise");
    console.log("[browser] BFF proxy returned organizations from FastAPI");

    // Exercise the real no-membership/no-invitation entry point before seeding
    // any enterprise. Opening the enrollment route must not create membership.
    const identityDiagnostics = runPsql(
      "SELECT json_build_object('accounts', (SELECT json_agg(json_build_object('identity_provider', identity_provider, 'subject_id', subject_id, 'email', email)) FROM user_account WHERE lower(email) = lower('" + TEST_EMAIL + "')), 'platform_assignments', (SELECT count(*) FROM user_platform_role WHERE user_account_id IN (SELECT id FROM user_account WHERE lower(email) = lower('" + TEST_EMAIL + "'))))::text",
      { env: process.env, encoding: "utf8" },
    ).trim();
    console.log("[browser] identity authorization fixture", identityDiagnostics);
    try {
      await waitFor(async () => cdp.evaluate(
        "Array.from(document.querySelectorAll('button')).some((item) => item.getClientRects().length > 0 && item.innerText.trim() === '申请企业入驻')"
      ), "self-service enterprise enrollment entry");
    } catch (error) {
      const diagnostic = await cdp.evaluate("({url: window.location.href, text: document.body.innerText, buttons: Array.from(document.querySelectorAll('button')).filter((item) => item.getClientRects().length > 0).map((item) => item.innerText.trim())})");
      console.error("[browser] enrollment entry diagnostic", JSON.stringify(diagnostic));
      throw error;
    }
    await clickButtonText(cdp, "申请企业入驻");
    await waitFor(async () => cdp.evaluate(
      "window.location.pathname === '/enroll' && document.body.innerText.includes('供应商入库申请')"
    ), "enterprise enrollment page");
    const organizationsAfterEntry = await cdp.evaluate(
      "(async () => { const r = await fetch('/api/backend/workbench/organizations', {cache:'no-store'}); return {status:r.status, body:await r.json()}; })()"
    );
    assert(organizationsAfterEntry.status === 200, "Organizations endpoint failed after opening enrollment");
    assert(organizationsAfterEntry.body.items.length === 0, "Opening enrollment unexpectedly created an enterprise membership");
    await cdp.evaluate("window.location.assign('/workbench')");
    await waitFor(async () => cdp.evaluate("window.location.pathname === '/workbench'"), "return to empty workbench");

    const seeded = seedBrowserEnterprise(session.body.account.id);
    const refreshedOrganizations = await cdp.evaluate("(async () => { const r = await fetch('/api/backend/workbench/organizations', {cache:'no-store'}); return {status:r.status, body:await r.json()}; })()");
    assert(refreshedOrganizations.status === 200, "Could not refresh organizations after isolated fixture seeding");
    assert(refreshedOrganizations.body.items.some((item) => item.enterprise_id === seeded.enterprise_id), "Seeded enterprise was not visible through organizations BFF");
    const seededFactories = await cdp.evaluate("(async () => { const r = await fetch('/api/backend/workbench/factories?enterprise_id=' + encodeURIComponent(" + JSON.stringify(seeded.enterprise_id) + "), {cache:'no-store'}); return {status:r.status, body:await r.json()}; })()");
    assert(seededFactories.status === 200, "Factory list BFF returned " + seededFactories.status);
    assert(seededFactories.body.items.some((item) => item.factory_id === seeded.factory_id), "Seeded factory missing from factory list: " + JSON.stringify(seededFactories.body.items));
    await cdp.evaluate("sessionStorage.setItem('nomi:selected-enterprise', " + JSON.stringify(seeded.enterprise_id) + "); window.location.assign('/workbench/products');");
    await waitFor(async () => cdp.evaluate("document.readyState === 'complete' && document.body.innerText.includes('产品中心')"), "product center page");

    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('button')).some((item) => item.getClientRects().length > 0 && item.innerText.trim() === '新建产品')"), "new product button");
    await clickButtonText(cdp, "新建产品");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-modal')).some((item) => item.innerText.includes('新建产品档案'))"), "new product modal");
    const productName = "NOMI Browser Product " + randomBytes(4).toString("hex");
    const setCreateName = "(() => { const modal = Array.from(document.querySelectorAll('.ant-modal')).find((item) => item.innerText.includes('新建产品档案')); const field = Array.from(modal?.querySelectorAll('.invite-field') || []).find((item) => item.innerText.includes('产品名称')); const input = field?.querySelector('input'); if (!input) return false; Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, " + JSON.stringify(productName) + "); input.dispatchEvent(new Event('input',{bubbles:true})); input.dispatchEvent(new Event('change',{bubbles:true})); return true; })()";
    assert(await cdp.evaluate(setCreateName), "Product name field was not available");
    await chooseSelectOption(cdp, "实际生产工厂", "NOMI Browser E2E Factory");
    await chooseSelectOption(cdp, "产品生产关系", "企业自行生产");
    await clickButtonText(cdp, "创建产品", ".ant-modal");
    await waitFor(async () => cdp.evaluate("document.body.innerText.includes(" + JSON.stringify(productName) + ")"), "created product detail");

    const productList = await cdp.evaluate("(async () => { const r = await fetch('/api/backend/workbench/products?enterprise_id=' + encodeURIComponent(" + JSON.stringify(seeded.enterprise_id) + "), {cache:'no-store'}); return {status:r.status, body:await r.json()}; })()");
    assert(productList.status === 200, "Product list returned " + productList.status);
    const product = productList.body.items.find((item) => item.product_name === productName);
    assert(product?.product_id, "Created product was not persisted in product list");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-drawer')).some((item) => item.innerText.includes('编辑型号与规格'))"), "product detail actions");
    await clickButtonText(cdp, "编辑型号与规格", ".ant-drawer");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-modal')).some((item) => item.innerText.includes('编辑型号与规格'))"), "model editor");
    await clickButtonText(cdp, "添加型号", ".ant-modal");
    await waitFor(async () => cdp.evaluate("document.querySelectorAll('.ant-modal .model-editor').length === 1"), "new model draft");
    await fillInput(cdp, ".ant-modal .model-editor .form-grid-two .invite-field:nth-child(1) input", "BROWSER-MODEL-01");
    await fillInput(cdp, ".ant-modal .model-editor .form-grid-two .invite-field:nth-child(2) input", "Browser Model");
    await clickButtonText(cdp, "添加规格组合", ".ant-modal");
    await waitFor(async () => cdp.evaluate("document.querySelectorAll('.ant-modal .variant-editor').length === 1"), "new variant draft");
    await fillInput(cdp, ".ant-modal .variant-editor .form-grid-two .invite-field:nth-child(1) input", "BROWSER-VARIANT-10");
    await fillInput(cdp, ".ant-modal .variant-editor .form-grid-two .invite-field:nth-child(2) input", "10 mm");
    await clickButtonText(cdp, "添加参数", ".ant-modal");
    await waitFor(async () => cdp.evaluate("document.querySelector('.ant-modal input[placeholder=\"参数名称\"]') !== null"), "specification row");
    await fillInput(cdp, ".ant-modal input[placeholder=\"参数名称\"]", "Inner diameter");
    await fillInput(cdp, ".ant-modal input[placeholder=\"参数值\"]", "10");
    await fillInput(cdp, ".ant-modal input[placeholder=\"单位\"]", "mm");
    await clickButtonText(cdp, "保存型号与规格", ".ant-modal");
    try {
      // Ant Design's success toast is transient and may disappear before the
      // next CDP round-trip. Treat the editor closing as the UI transition;
      // the authenticated API read-back below is the persistence assertion.
      await waitFor(async () => cdp.evaluate("!Array.from(document.querySelectorAll('.ant-modal')).some((item) => item.innerText.includes('编辑型号与规格') && item.getClientRects().length > 0 && getComputedStyle(item).visibility !== 'hidden')"), "model editor visibly closed");
    } catch (error) {
      const diagnostic = await cdp.evaluate("(() => { const visible = (item) => item.getClientRects().length > 0 && getComputedStyle(item).visibility !== 'hidden'; const modal = Array.from(document.querySelectorAll('.ant-modal')).find((item) => item.innerText.includes('编辑型号与规格') && visible(item)); return { bodyText: document.body.innerText.slice(-5000), messages: Array.from(document.querySelectorAll('.ant-message-notice-content')).filter(visible).map((item) => item.innerText), alerts: Array.from(document.querySelectorAll('.ant-alert')).filter(visible).map((item) => item.innerText), modalText: modal?.innerText || null, buttons: Array.from(modal?.querySelectorAll('button') || []).filter(visible).map((item) => ({text:item.innerText, disabled:item.disabled, loading:item.className.includes('loading')})) }; })()");
      throw new Error(error.message + "; model-save diagnostic=" + JSON.stringify(diagnostic));
    }
    const detailUrl = "/api/backend/workbench/products/" + product.product_id + "?enterprise_id=" + encodeURIComponent(seeded.enterprise_id);
    const savedStructure = await cdp.evaluate("(async () => { const r = await fetch(" + JSON.stringify(detailUrl) + ", {cache:'no-store'}); return {status:r.status, body:await r.json()}; })()");
    assert(savedStructure.status === 200, "Saved product detail could not be read back");
    assert(savedStructure.body.models?.[0]?.model_code === "BROWSER-MODEL-01", "Model code was not persisted");
    assert(savedStructure.body.models?.[0]?.variants?.[0]?.variant_code === "BROWSER-VARIANT-10", "Variant code was not persisted");
    assert(savedStructure.body.models?.[0]?.variants?.[0]?.specifications?.[0]?.attribute_value === "10", "Variant specification was not persisted");

    await clickButtonText(cdp, "编辑基本资料", ".ant-drawer");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-modal')).some((item) => item.innerText.includes('编辑产品基本资料') && item.getClientRects().length > 0 && getComputedStyle(item).visibility !== 'hidden')"), "edit product modal visibly opened");
    const updatedProductName = productName + " Updated";
    const setUpdatedName = "(() => { const modal = Array.from(document.querySelectorAll('.ant-modal')).find((item) => item.innerText.includes('编辑产品基本资料')); const field = Array.from(modal?.querySelectorAll('.invite-field') || []).find((item) => item.innerText.includes('产品名称')); const input = field?.querySelector('input'); if (!input) return false; Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'value').set.call(input, " + JSON.stringify(updatedProductName) + "); input.dispatchEvent(new Event('input',{bubbles:true})); input.dispatchEvent(new Event('change',{bubbles:true})); return true; })()";
    assert(await cdp.evaluate(setUpdatedName), "Product edit name field was not available");
    await clickButtonText(cdp, "保存", ".ant-modal");
    const updatedDetail = await waitFor(async () => cdp.evaluate("(async () => { const r = await fetch(" + JSON.stringify(detailUrl) + ", {cache:'no-store'}); if (!r.ok) return null; const body = await r.json(); return body.product_name === " + JSON.stringify(updatedProductName) + " ? body : null; })()"), "updated product persisted");
    assert(updatedDetail.models?.[0]?.variants?.[0]?.specifications?.[0]?.attribute_value === "10", "Product update unexpectedly lost model specifications");

    const outsiderList = await cdp.evaluate("(async () => { const r = await fetch('/api/backend/workbench/products?enterprise_id=' + encodeURIComponent(" + JSON.stringify(seeded.outsider_enterprise_id) + "), {cache:'no-store'}); return {status:r.status, body:await r.json()}; })()");
    assert(outsiderList.status === 200, "Authorized second-tenant list returned " + outsiderList.status);
    assert(Array.isArray(outsiderList.body.items) && outsiderList.body.items.length === 0, "Second tenant could enumerate another enterprise product");
    const outsiderDetail = await cdp.evaluate("(async () => { const r = await fetch('/api/backend/workbench/products/" + product.product_id + "?enterprise_id=' + encodeURIComponent(" + JSON.stringify(seeded.outsider_enterprise_id) + "), {cache:'no-store'}); return {status:r.status}; })()");
    assert(outsiderDetail.status === 404, "Cross-enterprise product detail should be hidden, got " + outsiderDetail.status);
    console.log("[browser] product UI CRUD, model/variant/spec persistence and cross-enterprise denial passed");

    // --- Customer/partner bookmark + real persisted business inbox ---
    const outsiderName = seeded.outsider_name;
    const outboundSubject = "Browser outbound inquiry " + RUN_SUFFIX.slice(0, 8);
    const outboundBody = "Please share the current product catalog.";
    const replyBody = "Browser reply " + RUN_SUFFIX.slice(0, 8);

    const crossTenantConversation = await browserFetch(
      cdp,
      "/api/backend/workbench/messages/" + seeded.third_conversation_id + "?enterprise_id=" + encodeURIComponent(seeded.enterprise_id),
    );
    assert(crossTenantConversation.status === 404, "Non-participant conversation was readable: " + JSON.stringify(crossTenantConversation));

    await cdp.evaluate("window.location.assign('/workbench/search')");
    await waitFor(async () => cdp.evaluate("document.readyState === 'complete' && document.body.innerText.includes('企业搜索')"), "enterprise search page");
    await fillInput(cdp, ".search-toolbar input", outsiderName);
    await clickButtonText(cdp, "搜索");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-table-row')).some((row) => row.innerText.includes(" + JSON.stringify(outsiderName) + "))"), "directory search result");
    await clickButtonInRow(cdp, outsiderName, "收藏企业");
    await waitFor(async () => cdp.evaluate("document.body.innerText.includes('已加入合作伙伴收藏')"), "partner bookmark created");

    await cdp.evaluate("window.location.assign('/workbench/partners')");
    await waitFor(async () => cdp.evaluate("document.readyState === 'complete' && document.body.innerText.includes('客户与合作伙伴')"), "partners page");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-table-row')).some((row) => row.innerText.includes(" + JSON.stringify(outsiderName) + "))"), "bookmarked partner row");

    await clickButtonInRow(cdp, outsiderName, "编辑备注");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-modal')).some((item) => item.innerText.includes('编辑伙伴备注'))"), "partner note modal");
    const partnerNote = "Browser partner note " + RUN_SUFFIX.slice(0, 6);
    await fillInviteField(cdp, "编辑伙伴备注", "仅当前企业成员可见", partnerNote, "textarea");
    await clickButtonText(cdp, "保存备注", ".ant-modal");
    await waitFor(async () => cdp.evaluate("document.body.innerText.includes('伙伴备注已保存')"), "partner note saved");
    const partnersAfterNote = await browserFetch(cdp, "/api/backend/workbench/partners?enterprise_id=" + encodeURIComponent(seeded.enterprise_id));
    assert(partnersAfterNote.status === 200, "Partner list failed after note update");
    assert(partnersAfterNote.body.items.some((item) => item.note === partnerNote), "Partner note was not persisted");

    await fillInput(cdp, ".search-toolbar input", outsiderName);
    await clickButtonText(cdp, "筛选");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-table-row')).some((row) => row.innerText.includes(" + JSON.stringify(outsiderName) + "))"), "filtered partner row");

    await clickButtonInRow(cdp, outsiderName, "发起消息");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-modal')).some((item) => item.innerText.includes('发起合作消息'))"), "compose message modal");
    await fillInviteField(cdp, "发起合作消息", "主题", outboundSubject);
    await fillInviteField(cdp, "发起合作消息", "内容", outboundBody, "textarea");
    await clickButtonText(cdp, "发送", ".ant-modal");
    await waitFor(async () => cdp.evaluate("document.body.innerText.includes('合作消息已发送')"), "outbound conversation created");

    const sentList = await browserFetch(
      cdp,
      "/api/backend/workbench/messages?enterprise_id=" + encodeURIComponent(seeded.enterprise_id) + "&box=sent&limit=50",
    );
    assert(sentList.status === 200, "Sent conversation list failed");
    const outbound = sentList.body.items.find((item) => item.subject === outboundSubject);
    assert(outbound?.id, "Outbound conversation missing from sent list: " + JSON.stringify(sentList.body.items));

    await cdp.evaluate("window.location.assign('/workbench/messages')");
    await waitFor(async () => cdp.evaluate("document.readyState === 'complete' && document.body.innerText.includes('合作消息')"), "messages page");
    await clickText(cdp, "已发送");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-list-item')).some((row) => row.innerText.includes(" + JSON.stringify(outboundSubject) + "))"), "sent conversation row");
    await clickListRow(cdp, outboundSubject);
    await waitFor(async () => cdp.evaluate("document.body.innerText.includes(" + JSON.stringify(outboundBody) + ")"), "sent conversation detail");
    await fillInput(cdp, ".ant-drawer textarea", replyBody);
    await clickButtonText(cdp, "发送回复", ".ant-drawer");
    await waitFor(async () => {
      const detail = await browserFetch(
        cdp,
        "/api/backend/workbench/messages/" + outbound.id + "?enterprise_id=" + encodeURIComponent(seeded.enterprise_id),
      );
      return detail.status === 200 && detail.body.messages.some((message) => message.body === replyBody);
    }, "reply persisted");

    await cdp.evaluate("window.location.reload()");
    await waitFor(async () => cdp.evaluate("document.readyState === 'complete' && document.body.innerText.includes('合作消息')"), "messages page after reload");
    await clickText(cdp, "已发送");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-list-item')).some((row) => row.innerText.includes(" + JSON.stringify(outboundSubject) + "))"), "sent conversation after reload");
    await clickListRow(cdp, outboundSubject);
    await waitFor(async () => cdp.evaluate("document.body.innerText.includes(" + JSON.stringify(replyBody) + ")"), "reply rendered after reload");

    await cdp.evaluate("window.location.reload()");
    await waitFor(async () => cdp.evaluate("document.readyState === 'complete' && document.body.innerText.includes('合作消息')"), "inbox after reload");
    const inboxBeforeRead = await browserFetch(
      cdp,
      "/api/backend/workbench/messages?enterprise_id=" + encodeURIComponent(seeded.enterprise_id) + "&box=inbox&limit=50",
    );
    const inbound = inboxBeforeRead.body.items.find((item) => item.id === seeded.inbound_conversation_id);
    assert(inbound?.unread === true, "Seeded inbound conversation was not unread");
    await clickListRow(cdp, "Browser inbound inquiry");
    await waitFor(async () => cdp.evaluate("document.body.innerText.includes('Please quote the browser fixture product.')"), "inbound conversation detail");
    await clickButtonText(cdp, "接受请求", ".ant-drawer");
    await waitFor(async () => {
      const detail = await browserFetch(
        cdp,
        "/api/backend/workbench/messages/" + seeded.inbound_conversation_id + "?enterprise_id=" + encodeURIComponent(seeded.enterprise_id),
      );
      return detail.status === 200 && detail.body.status === "accepted";
    }, "inbound conversation accepted");

    await cdp.evaluate("window.location.assign('/workbench/partners')");
    await waitFor(async () => cdp.evaluate("document.readyState === 'complete' && document.body.innerText.includes('客户与合作伙伴')"), "partners page after accept");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-table-row')).some((row) => row.innerText.includes(" + JSON.stringify(outsiderName) + ") && row.innerText.includes('进行中'))"), "active cooperation relationship");
    await clickButtonInRow(cdp, outsiderName, "结束合作");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-modal')).some((item) => item.innerText.includes('结束合作关系'))"), "end relationship modal");
    await fillInviteField(cdp, "结束合作关系", "结束原因", "Browser acceptance pilot ended", "textarea");
    await clickButtonText(cdp, "确认结束", ".ant-modal");
    await waitFor(async () => cdp.evaluate("document.body.innerText.includes('合作关系已结束')"), "relationship ended");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-table-row')).some((row) => row.innerText.includes(" + JSON.stringify(outsiderName) + ") && row.innerText.includes('已结束'))"), "ended relationship row");
    const endedPartners = await browserFetch(
      cdp,
      "/api/backend/workbench/partners?enterprise_id=" + encodeURIComponent(seeded.enterprise_id) + "&include_ended=true",
    );
    assert(endedPartners.body.relationships.some((item) => item.relationship_status === "ended"), "Ended relationship was not persisted");

    // Viewer in the second tenant may read the conversation but may not write.
    await cdp.evaluate("sessionStorage.setItem('nomi:selected-enterprise', " + JSON.stringify(seeded.outsider_enterprise_id) + "); window.location.assign('/workbench/messages');");
    await waitFor(async () => cdp.evaluate("document.readyState === 'complete' && document.body.innerText.includes('只读身份')"), "viewer read-only message page");
    await waitFor(async () => cdp.evaluate("Array.from(document.querySelectorAll('.ant-list-item')).some((row) => row.innerText.includes(" + JSON.stringify(outboundSubject) + "))"), "viewer inbox conversation");
    await clickListRow(cdp, outboundSubject);
    await waitFor(async () => cdp.evaluate("document.body.innerText.includes(" + JSON.stringify(outboundBody) + ")"), "viewer conversation detail");
    const viewerWriteControls = await cdp.evaluate("Array.from(document.querySelectorAll('button')).filter((item) => item.getClientRects().length > 0 && /发送回复|接受请求|拒绝请求/.test(item.innerText)).length");
    assert(viewerWriteControls === 0, "Viewer saw write controls");
    const viewerReply = await browserFetch(
      cdp,
      "/api/backend/workbench/messages/" + outbound.id + "/replies",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enterprise_id: seeded.outsider_enterprise_id, body: "Viewer must not write" }),
      },
    );
    assert(viewerReply.status === 403, "Viewer reply was not denied: " + JSON.stringify(viewerReply));
    const viewerDecision = await browserFetch(
      cdp,
      "/api/backend/workbench/messages/" + outbound.id + "/decision",
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ enterprise_id: seeded.outsider_enterprise_id, decision: "accept" }),
      },
    );
    assert(viewerDecision.status === 403, "Viewer decision was not denied: " + JSON.stringify(viewerDecision));
    console.log("[browser] partner bookmark/note, compose, inbox read/accept, relationship end and viewer denial passed");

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
        "browser creates a product linked to an explicitly selected producing factory and production relation",
        "browser persists and reads back model, variant and specification data",
        "browser updates product basics without losing saved model specifications",
        "cross-enterprise product list and detail requests are denied",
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
