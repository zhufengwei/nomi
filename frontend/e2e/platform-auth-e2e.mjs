// Real-Chromium end-to-end test for the unified platform-auth integration.
//
// Preconditions (started by .github/workflows/platform-auth-integration-e2e.yml
// or locally):
//   - Next.js production server on NOMI_E2E_FRONTEND_URL (default
//     http://localhost:3000)
//   - FastAPI on NOMI_API_BASE_URL with a disposable OIDC provider configured
//   - disposable OIDC provider on IDP_PORT (default 19190)
//   - isolated PostgreSQL 16 database seeded by backend/scripts/seed_platform_admin_e2e.py
//     with the JSON result stored in NOMI_E2E_SEED_FILE
//
// Covered scenarios:
//   1. New account register -> e-mail verification -> OIDC login -> empty workbench
//   2. Self-service enterprise creation -> creator is Owner -> pending review (non-certified)
//   2b. Unverified identity (email_verified=false and missing claim): login is
//      allowed, enterprise creation is rejected with 403 verified_email_required
//      in UI + API and creates no enterprise/membership/registration rows
//   3. Reload keeps the user in the enterprise; duplicate creation / existing-enterprise
//      claim / duplicate claim / unauthorized invitation are rejected and audited
//   4. Platform operator explicit login -> /platform-admin; review registration &
//      claim with audit records; Owner/Admin enterprise roles are denied in UI+API
//   5. Operator offboarding: revoke platform role then disable account, audited;
//      self-revocation refused
//   6. Archived enterprise denies direct API access to an existing active member
//      without silently revoking the membership
//   7. Origin / Host / X-Forwarded-* spoofing and cross-origin writes are rejected
//   8. Mobile viewport basic layout has no horizontal overflow
import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import http from "node:http";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";

const BASE = (process.env.NOMI_E2E_FRONTEND_URL || "http://localhost:3000").replace(/\/+$/, "");
const IDP_PORT = Number(process.env.IDP_PORT || 19190);
const RUN_SUFFIX = process.env.NOMI_E2E_RUN_SUFFIX;
if (!RUN_SUFFIX) throw new Error("NOMI_E2E_RUN_SUFFIX is required");
const SEED_FILE = process.env.NOMI_E2E_SEED_FILE;
if (!SEED_FILE) throw new Error("NOMI_E2E_SEED_FILE is required");
const SEED = JSON.parse(readFileSync(SEED_FILE, "utf8"));

const EMAILS = {
  admin: `pa-admin-${RUN_SUFFIX}@example.test`,
  operator: `pa-operator-${RUN_SUFFIX}@example.test`,
  owner: `pa-owner-${RUN_SUFFIX}@example.test`,
  enterpriseAdmin: `pa-ent-admin-${RUN_SUFFIX}@example.test`,
};
const IDENTITY_KEYS = {
  admin: "admin",
  operator: "operator",
  owner: "owner",
  enterpriseAdmin: "ent-admin",
  unverified: "unverified",
  missingVerified: "missing-verified",
};
const NEW_EMAIL = `self-${RUN_SUFFIX}@example.test`;
const NEW_NAME = `自助新用户 ${RUN_SUFFIX}`;
const ENTERPRISE_NAME = `自助创建企业 ${RUN_SUFFIX}`;
const REGISTRATION_NUMBER = `9133E2E${RUN_SUFFIX.toUpperCase()}`;

const chromeCandidates = [
  process.env.CHROME_PATH,
  "/usr/bin/google-chrome",
  "/usr/bin/google-chrome-stable",
  "/usr/bin/chromium",
  "/usr/bin/chromium-browser",
  "/opt/google/chrome/chrome",
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe",
  "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
  "C:/Program Files/Microsoft/Edge/Application/msedge.exe",
].filter(Boolean);
const chromePath = chromeCandidates.find((candidate) => existsSync(candidate));

const results = [];
function log(message) {
  console.log(message);
}
function record(name, detail = "") {
  results.push({ name, detail });
  log(`PASS  ${name}${detail ? ` — ${detail}` : ""}`);
}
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
      sleep(10000).then(() => {
        throw new Error("Timed out connecting to Chrome DevTools WebSocket");
      }),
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
      }, 30000);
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

async function diagnostic(cdp) {
  try {
    return await cdp.evaluate(`(() => ({
      url: location.href,
      text: document.body.innerText.slice(-3000),
      alerts: Array.from(document.querySelectorAll('.ant-alert,.ant-message-notice-content'))
        .filter((item) => item.getClientRects().length > 0)
        .map((item) => item.innerText),
      buttons: Array.from(document.querySelectorAll('button'))
        .filter((item) => item.getClientRects().length > 0)
        .map((item) => item.innerText.trim()),
      modals: Array.from(document.querySelectorAll('.ant-modal'))
        .filter((item) => item.getClientRects().length > 0)
        .map((item) => item.innerText.slice(0, 1200)),
    }))()`);
  } catch (error) {
    return { diagnosticError: String(error) };
  }
}

async function navigate(cdp, url) {
  await cdp.send("Page.navigate", { url });
  await waitFor(
    async () => (await cdp.evaluate("document.readyState")) === "complete",
    `page load ${url}`,
    30000,
  );
}

async function waitPath(cdp, pathOrPrefix, timeoutMs = 45000) {
  await waitFor(
    async () => {
      const href = await cdp.evaluate("window.location.href");
      return href.startsWith(`${BASE}${pathOrPrefix}`);
    },
    `redirect to ${pathOrPrefix}`,
    timeoutMs,
  );
}

async function bodyText(cdp) {
  return (await cdp.evaluate("document.body.innerText")) || "";
}

async function waitBodyIncludes(cdp, text, timeoutMs = 30000) {
  await waitFor(
    async () => (await bodyText(cdp)).includes(text),
    `visible text ${text}`,
    timeoutMs,
  );
}

const VISIBLE_FN =
  "const visible = (item) => item.getClientRects().length > 0 && getComputedStyle(item).visibility !== 'hidden';";

async function clickButtonText(cdp, text, scope) {
  const expression = `(() => { ${VISIBLE_FN}
    const roots = ${JSON.stringify(scope || null)} === null
      ? [document]
      : Array.from(document.querySelectorAll(${JSON.stringify(scope || "body")})).filter(visible);
    const buttons = roots.flatMap((root) => Array.from(root.querySelectorAll('button,a')));
    const target = buttons.find((item) => visible(item) &&
      item.innerText.replace(/\\s+/g, '').includes(${JSON.stringify(text.replace(/\s+/g, ""))}));
    if (!target) return false;
    target.click();
    return true;
  })()`;
  const clicked = await cdp.evaluate(expression);
  if (!clicked) {
    throw new Error(`Could not find visible button "${text}"; ${JSON.stringify(await diagnostic(cdp))}`);
  }
}

async function clickModalButton(cdp, modalTitle, buttonText) {
  const expression = `(() => { ${VISIBLE_FN}
    const modal = Array.from(document.querySelectorAll('.ant-modal')).filter(visible)
      .find((item) => item.innerText.includes(${JSON.stringify(modalTitle)}));
    if (!modal) return 'no-modal';
    const button = Array.from(modal.querySelectorAll('button')).filter(visible)
      .find((item) => item.innerText.replace(/\\s+/g, '').includes(${JSON.stringify(buttonText.replace(/\s+/g, ""))}));
    if (!button) return 'no-button';
    if (button.disabled) return 'disabled';
    button.click();
    return 'clicked';
  })()`;
  const outcome = await cdp.evaluate(expression);
  if (outcome !== "clicked") {
    throw new Error(
      `Could not click modal button "${buttonText}" in "${modalTitle}": ${outcome}; ${JSON.stringify(await diagnostic(cdp))}`,
    );
  }
}

async function clickButtonInRow(cdp, rowText, buttonText) {
  const expression = `(() => { ${VISIBLE_FN}
    const rows = Array.from(document.querySelectorAll('tr')).filter(visible)
      .filter((row) => row.innerText.includes(${JSON.stringify(rowText)}));
    for (const row of rows) {
      const button = Array.from(row.querySelectorAll('button')).filter(visible)
        .find((item) => item.innerText.replace(/\\s+/g, '').includes(${JSON.stringify(buttonText.replace(/\s+/g, ""))}));
      if (button) { button.click(); return true; }
    }
    return false;
  })()`;
  const clicked = await waitFor(
    async () => cdp.evaluate(expression),
    `button "${buttonText}" in row containing "${rowText}"`,
    30000,
  );
  assert(clicked, "row button click failed");
}

async function fillInput(cdp, selector, value) {
  const expression = `(() => { ${VISIBLE_FN}
    const el = Array.from(document.querySelectorAll(${JSON.stringify(selector)})).find(visible);
    if (!el) return false;
    const proto = el instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, 'value')?.set;
    if (!setter) return false;
    setter.call(el, ${JSON.stringify(value)});
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
    return true;
  })()`;
  const ok = await cdp.evaluate(expression);
  if (!ok) throw new Error(`Could not fill input ${selector}; ${JSON.stringify(await diagnostic(cdp))}`);
}

async function fillModalTextarea(cdp, modalTitle, value) {
  const expression = `(() => { ${VISIBLE_FN}
    const modal = Array.from(document.querySelectorAll('.ant-modal')).filter(visible)
      .find((item) => item.innerText.includes(${JSON.stringify(modalTitle)}));
    if (!modal) return false;
    const el = modal.querySelector('textarea');
    if (!el) return false;
    const setter = Object.getOwnPropertyDescriptor(HTMLTextAreaElement.prototype, 'value')?.set;
    setter.call(el, ${JSON.stringify(value)});
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
    return true;
  })()`;
  const ok = await cdp.evaluate(expression);
  if (!ok) throw new Error(`Could not fill textarea in modal "${modalTitle}"; ${JSON.stringify(await diagnostic(cdp))}`);
}

async function pageFetch(cdp, path, init = {}) {
  const expression = `(async () => {
    try {
      const response = await fetch(${JSON.stringify(path)}, ${JSON.stringify(init)});
      const text = await response.text();
      let body = null;
      try { body = text ? JSON.parse(text) : null; } catch { body = text; }
      return { status: response.status, body };
    } catch (error) {
      return { status: 0, error: String(error) };
    }
  })()`;
  return await cdp.evaluate(expression);
}

async function pageJson(cdp, path, init = {}) {
  const result = await pageFetch(cdp, path, init);
  if (result.status < 200 || result.status >= 300) {
    throw new Error(
      `Expected 2xx for ${init.method || "GET"} ${path}, got ${result.status}: ${JSON.stringify(result.body)}`,
    );
  }
  return result.body;
}

async function logout(cdp) {
  await navigate(cdp, `${BASE}/api/auth/logout`);
  await waitFor(
    async () => {
      const result = await pageFetch(cdp, "/api/auth/session", { cache: "no-store" });
      return result.status === 200 && result.body?.authenticated === false;
    },
    "session cleared after logout",
    30000,
  );
}

async function clickIdpIdentity(cdp, key) {
  await waitBodyIncludes(cdp, "NOMI 测试身份提供方", 30000);
  const clicked = await cdp.evaluate(`(() => {
    const button = document.querySelector('button[data-identity-key="${key}"]');
    if (!button) return false;
    button.click();
    return true;
  })()`);
  if (!clicked) {
    throw new Error(`Identity button ${key} missing on test provider; ${JSON.stringify(await diagnostic(cdp))}`);
  }
}

async function loginThroughPlatformLogin(cdp, identityKey) {
  await navigate(cdp, `${BASE}/platform-admin/login`);
  await waitFor(
    async () => cdp.evaluate(`document.querySelector('[data-testid="platform-admin-sign-in"]') !== null`),
    "platform-admin sign-in control",
  );
  await cdp.evaluate(`document.querySelector('[data-testid="platform-admin-sign-in"]').click()`);
  await clickIdpIdentity(cdp, identityKey);
  await waitPath(cdp, "/platform-admin/", 45000);
}

async function loginThroughWorkbench(cdp, identityKey) {
  await navigate(cdp, `${BASE}/login`);
  await waitFor(
    async () =>
      cdp.evaluate(`(() => {
        const anchor = Array.from(document.querySelectorAll('a')).find((item) => item.getAttribute('href') === '/api/auth/login');
        const button = Array.from(document.querySelectorAll('button')).find((item) => item.innerText.includes('使用企业账号登录'));
        return Boolean(anchor || button);
      })()`),
    "workbench login control",
  );
  const clicked = await cdp.evaluate(`(() => {
    const anchor = Array.from(document.querySelectorAll('a')).find((item) => item.getAttribute('href') === '/api/auth/login');
    if (anchor) { anchor.click(); return true; }
    const button = Array.from(document.querySelectorAll('button')).find((item) => item.innerText.includes('使用企业账号登录'));
    if (!button) return false;
    button.click();
    return true;
  })()`);
  assert(clicked, "workbench login control not clickable");
  await clickIdpIdentity(cdp, identityKey);
  await waitPath(cdp, "/workbench", 45000);
}

async function waitSessionEmail(cdp, email) {
  const session = await waitFor(
    async () => {
      const result = await pageFetch(cdp, "/api/auth/session", { cache: "no-store" });
      return result.status === 200 && result.body?.authenticated ? result.body : null;
    },
    `authenticated session for ${email}`,
    45000,
  );
  assert(
    session.account?.email?.toLowerCase() === email.toLowerCase(),
    `Session email mismatch: ${session.account?.email} !== ${email}`,
  );
  return session;
}

async function assertUnverifiedIdentityBlockedFromEnterpriseCreation(cdp, identityKey, label) {
  await logout(cdp);
  await loginThroughWorkbench(cdp, identityKey);
  const session = await pageJson(cdp, "/api/auth/session", { cache: "no-store" });
  assert(session.authenticated === true, `${label}: login must remain allowed`);
  assert(
    session.account?.email_verified === false,
    `${label}: session must report email_verified=false, got ${JSON.stringify(session.account)}`,
  );
  assert(
    session.account?.email == null,
    `${label}: unverified token email must not be trusted as account email`,
  );
  await waitFor(
    () => cdp.evaluate(`Boolean(document.querySelector('[data-testid="unverified-email-notice"]'))`),
    `${label}: unverified email notice`,
    30000,
  );
  const organizationsBefore = await pageJson(cdp, "/api/backend/workbench/organizations");
  assert(
    organizationsBefore.items?.length === 0,
    `${label}: unverified identity must start with no enterprise`,
  );

  // UI boundary: submit the real create-enterprise modal and surface the
  // clear verified-email message from FastAPI (403 verified_email_required).
  const uiEnterpriseName = `未验证企业 UI ${label} ${RUN_SUFFIX}`;
  await clickButtonText(cdp, "创建企业");
  await waitFor(
    async () => cdp.evaluate(`Array.from(document.querySelectorAll('.ant-modal')).some((item) =>
      item.getClientRects().length > 0 && item.innerText.includes('创建后你将成为企业所有者'))`),
    `${label}: create enterprise modal`,
  );
  await fillInput(cdp, 'input[placeholder="例如：杭州某某科技有限公司"]', uiEnterpriseName);
  await clickModalButton(cdp, "创建后你将成为企业所有者", "创建企业");
  await waitBodyIncludes(cdp, "当前账号未完成邮箱验证，暂时不能创建企业", 15000);
  await clickModalButton(cdp, "创建后你将成为企业所有者", "取消");
  await waitFor(
    async () => !(await cdp.evaluate(`Array.from(document.querySelectorAll('.ant-modal')).some((item) =>
      item.getClientRects().length > 0 && item.innerText.includes('创建后你将成为企业所有者'))`)),
    `${label}: create enterprise modal closed`,
  );

  // API boundary: the same rejection is enforced server-side, independent of UI.
  const apiEnterpriseName = `未验证企业 API ${label} ${RUN_SUFFIX}`;
  const apiAttempt = await pageFetch(cdp, "/api/backend/workbench/enterprises", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "Idempotency-Key": `unverified-${identityKey}-${RUN_SUFFIX}`,
    },
    body: JSON.stringify({
      legal_name: apiEnterpriseName,
      country_code: "CN",
      profile_description: "Unverified email claim must not create an enterprise",
    }),
  });
  assert(
    apiAttempt.status === 403,
    `${label}: unverified enterprise creation must be 403, got ${apiAttempt.status}: ${JSON.stringify(apiAttempt.body)}`,
  );
  assert(
    apiAttempt.body?.detail?.code === "verified_email_required",
    `${label}: expected verified_email_required detail, got ${JSON.stringify(apiAttempt.body)}`,
  );
  const detailMessage = String(apiAttempt.body?.detail?.message || "");
  assert(
    detailMessage.toLowerCase().includes("verified email") &&
      detailMessage.toLowerCase().includes("sms/phone verification is not supported"),
    `${label}: unclear verified-email error message: ${detailMessage}`,
  );

  const organizationsAfter = await pageJson(cdp, "/api/backend/workbench/organizations");
  assert(
    organizationsAfter.items?.length === 0,
    `${label}: rejected creation must not create an enterprise or membership`,
  );
  record(
    `unverified identity (${label}) can log in but enterprise creation is rejected by UI + API with no rows`,
  );
}

function rawRequest({ method = "GET", path, headers = {}, body }) {
  const base = new URL(BASE);
  return new Promise((resolve, reject) => {
    const request = http.request(
      {
        hostname: base.hostname === "localhost" ? "127.0.0.1" : base.hostname,
        port: Number(base.port || 80),
        path,
        method,
        headers: {
          Host: base.host,
          ...headers,
        },
      },
      (response) => {
        const chunks = [];
        response.on("data", (chunk) => chunks.push(chunk));
        response.on("end", () =>
          resolve({
            status: response.statusCode,
            headers: response.headers,
            body: Buffer.concat(chunks).toString("utf8"),
          }),
        );
      },
    );
    request.on("error", reject);
    if (body) request.write(body);
    request.end();
  });
}

async function main() {
  assert(chromePath, `Chrome/Chromium not found; candidates: ${chromeCandidates.join(", ")}`);
  assert(SEED.enterprise_id, "Seed data missing enterprise_id");

  const profile = mkdtempSync(join(tmpdir(), "nomi-platform-auth-e2e-"));
  const chrome = spawn(
    chromePath,
    [
      "--headless=new",
      "--no-sandbox",
      "--disable-gpu",
      "--disable-dev-shm-usage",
      "--no-first-run",
      "--no-default-browser-check",
      "--remote-debugging-port=0",
      `--user-data-dir=${profile}`,
      "about:blank",
    ],
    { stdio: "ignore", detached: true },
  );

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
    await cdp.send("Page.enable");
    await cdp.send("Network.enable");
    log("[browser] connected to Chromium DevTools");

    // 1. New account: register -> verify e-mail -> OIDC login -> empty workbench.
    await navigate(cdp, `${BASE}/login`);
    await waitFor(
      async () =>
        cdp.evaluate(
          `Boolean(document.querySelector('a[href="/api/auth/login"], button'))`,
        ),
      "NOMI login page hydrated",
    );
    const clickedLogin = await cdp.evaluate(`(() => {
      const anchor = Array.from(document.querySelectorAll('a')).find((item) => item.getAttribute('href') === '/api/auth/login');
      if (anchor) { anchor.click(); return true; }
      const button = Array.from(document.querySelectorAll('button')).find((item) => item.innerText.includes('使用企业账号登录'));
      if (button) { button.click(); return true; }
      return false;
    })()`);
    assert(clickedLogin, "OIDC login control missing on /login");
    await waitBodyIncludes(cdp, "NOMI 测试身份提供方", 30000);
    await fillInput(cdp, 'input[name="email"]', NEW_EMAIL);
    await fillInput(cdp, 'input[name="name"]', NEW_NAME);
    await clickButtonText(cdp, "注册并发送邮箱验证码");
    await waitBodyIncludes(cdp, "验证邮箱", 20000);
    const verificationCode = await waitFor(
      async () => cdp.evaluate(`document.querySelector('[data-testid="idp-verification-code"]')?.innerText?.trim()`),
      "disposed verification code",
    );
    assert(/^\d{6}$/.test(verificationCode), `Unexpected verification code: ${verificationCode}`);
    await fillInput(cdp, 'input[name="code"]', verificationCode);
    await clickButtonText(cdp, "验证邮箱并登录");
    await waitPath(cdp, "/workbench", 45000);
    await waitSessionEmail(cdp, NEW_EMAIL);
    record("new account register -> email verification -> OIDC login", NEW_EMAIL);

    await waitFor(
      async () =>
        cdp.evaluate(`Array.from(document.querySelectorAll('button')).some((item) =>
          item.getClientRects().length > 0 && item.innerText.trim() === '创建企业')`),
      "create enterprise entry on empty workbench",
    );
    record("new account with no enterprise sees 创建企业 entry");

    // 2. Create enterprise; creator becomes Owner; review pending.
    await clickButtonText(cdp, "创建企业");
    await waitFor(
      async () => cdp.evaluate(`Array.from(document.querySelectorAll('.ant-modal')).some((item) =>
        item.getClientRects().length > 0 && item.innerText.includes('创建后你将成为企业所有者'))`),
      "create enterprise modal",
    );
    await fillInput(cdp, 'input[placeholder="例如：杭州某某科技有限公司"]', ENTERPRISE_NAME);
    await fillInput(cdp, 'input[placeholder="例如：CN-SAMR"]', "CN-SAMR");
    await fillInput(cdp, 'input[placeholder="填写登记机关时需同时填写注册号"]', REGISTRATION_NUMBER);
    await fillInput(cdp, 'input[placeholder="例如：有限责任公司"]', "有限责任公司");
    await fillInput(cdp, 'input[placeholder="例如：杭州"]', "杭州");
    await fillInput(cdp, ".ant-modal textarea", "端到端测试自助创建企业");
    await clickModalButton(cdp, "创建后你将成为企业所有者", "创建企业");
    await waitFor(
      async () => !(await cdp.evaluate(`Array.from(document.querySelectorAll('.ant-modal')).some((item) =>
        item.getClientRects().length > 0 && item.innerText.includes('创建后你将成为企业所有者'))`)),
      "create enterprise modal closed",
    );
    await waitBodyIncludes(cdp, "待平台审核（非认证）", 30000);
    const organizations = await pageJson(cdp, "/api/backend/workbench/organizations");
    assert(organizations.items?.length === 1, `Expected one organization, got ${JSON.stringify(organizations)}`);
    const createdOrg = organizations.items[0];
    assert(createdOrg.legal_name === ENTERPRISE_NAME, `Unexpected legal name: ${createdOrg.legal_name}`);
    assert(createdOrg.membership_role === "owner", `Creator role is not owner: ${createdOrg.membership_role}`);
    assert(createdOrg.review_status === "pending_review", `Unexpected review_status: ${createdOrg.review_status}`);
    record("self-service enterprise creation -> creator is Owner, pending review (non-certified)", createdOrg.enterprise_id);

    // 3. Refresh keeps the user in the enterprise.
    await cdp.send("Page.reload", { ignoreCache: true });
    await waitFor(async () => (await cdp.evaluate("document.readyState")) === "complete", "reload workbench");
    await waitBodyIncludes(cdp, "待平台审核（非认证）", 30000);
    const organizationsAfterReload = await pageJson(cdp, "/api/backend/workbench/organizations");
    assert(
      organizationsAfterReload.items?.some(
        (item) => item.enterprise_id === createdOrg.enterprise_id && item.membership_role === "owner",
      ),
      "Enterprise membership did not persist after reload",
    );
    record("refresh keeps creator in enterprise as Owner");

    // Duplicate creation / claim / unauthorized join rejected (+ audited).
    const duplicate = await pageFetch(cdp, "/api/backend/workbench/enterprises", {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        "Idempotency-Key": `e2e-dup-${RUN_SUFFIX}`,
      },
      body: JSON.stringify({
        legal_name: ENTERPRISE_NAME,
        country_code: "CN",
        profile_description: "duplicate attempt",
      }),
    });
    assert(duplicate.status === 409, `Duplicate enterprise creation should be 409, got ${duplicate.status}`);

    const claim = await pageFetch(cdp, "/api/backend/workbench/enterprise-claims", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        enterprise_id: SEED.enterprise_id,
        requested_role: "owner",
        justification: "E2E claimant trying to take over an existing enterprise without authorization",
      }),
    });
    assert(claim.status === 201, `Controlled claim submission should be 201, got ${claim.status}: ${JSON.stringify(claim.body)}`);
    const claimAfter = await pageFetch(
      cdp,
      `/api/backend/workbench/summary?enterprise_id=${encodeURIComponent(SEED.enterprise_id)}`,
    );
    assert(claimAfter.status === 403, `Pending claimant must not access existing enterprise, got ${claimAfter.status}`);
    const duplicateClaim = await pageFetch(cdp, "/api/backend/workbench/enterprise-claims", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        enterprise_id: SEED.enterprise_id,
        requested_role: "owner",
        justification: "Duplicate pending claim for the same existing enterprise",
      }),
    });
    assert(duplicateClaim.status === 409, `Duplicate pending claim should be 409, got ${duplicateClaim.status}`);
    const unauthorizedJoin = await pageFetch(cdp, "/api/backend/workbench/members/invitations", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        enterprise_id: SEED.enterprise_id,
        email: NEW_EMAIL,
        membership_role: "editor",
      }),
    });
    assert(unauthorizedJoin.status === 403, `Unauthorized join/invite should be 403, got ${unauthorizedJoin.status}`);
    record("duplicate creation, existing-enterprise claim and unauthorized join rejected");

    // 3b. Unverified email claims: login is allowed, enterprise creation is
    // rejected with a clear 403 and creates no business rows. The disposable
    // IdP emits email_verified=false for one identity and omits the claim for
    // the other; neither is masked with unconditional email_verified=true.
    await assertUnverifiedIdentityBlockedFromEnterpriseCreation(
      cdp,
      IDENTITY_KEYS.unverified,
      "email_verified=false",
    );
    await assertUnverifiedIdentityBlockedFromEnterpriseCreation(
      cdp,
      IDENTITY_KEYS.missingVerified,
      "missing email_verified",
    );
    await logout(cdp);

    // 4. Platform admin explicit login and review actions.
    await loginThroughPlatformLogin(cdp, IDENTITY_KEYS.admin);
    await waitBodyIncludes(cdp, "平台总览", 30000);
    const me = await pageJson(cdp, "/api/backend/platform/admin/me");
    assert(me.is_platform_operator === true, "Admin identity is not a platform operator");
    assert(me.roles.includes("platform_admin"), "Admin identity lacks platform_admin role");
    record("operator logs in through /platform-admin/login and reaches /platform-admin/overview");

    await navigate(cdp, `${BASE}/platform-admin/onboarding`);
    await waitBodyIncludes(cdp, "入驻与权限审核", 30000);
    await waitFor(async () => (await bodyText(cdp)).includes(ENTERPRISE_NAME), "pending registration row");
    await clickButtonInRow(cdp, ENTERPRISE_NAME, "通过");
    await waitFor(
      async () => cdp.evaluate(`Array.from(document.querySelectorAll('.ant-modal')).some((item) =>
        item.getClientRects().length > 0 && item.innerText.includes('通过企业入驻资料审核'))`),
      "approve registration modal",
    );
    await fillModalTextarea(cdp, "通过企业入驻资料审核", "E2E 资料齐备，审核通过（非认证）");
    await clickModalButton(cdp, "通过企业入驻资料审核", "确认提交");
    const approvedRegistration = await waitFor(
      async () => {
        const result = await pageJson(
          cdp,
          `/api/backend/platform/admin/enterprise-registrations?q=${encodeURIComponent(ENTERPRISE_NAME)}`,
        );
        const item = result.items?.[0];
        return item?.review_status === "approved" ? item : null;
      },
      "registration approved persisted",
      30000,
    );
    assert(approvedRegistration.review_status === "approved", "Registration was not approved");
    record("platform admin approves self-service registration (non-certified)", approvedRegistration.id);

    // Reject the pending ownership claim through the UI.
    await cdp.evaluate(`(() => {
      const tab = Array.from(document.querySelectorAll('.ant-tabs-tab'))
        .find((item) => item.getClientRects().length > 0 && item.innerText.includes('企业权限申请'));
      if (tab) tab.click();
    })()`);
    await waitFor(async () => (await bodyText(cdp)).includes(NEW_EMAIL), "claim row by claimant email", 30000);
    await clickButtonInRow(cdp, NEW_EMAIL, "拒绝");
    await waitFor(
      async () => cdp.evaluate(`Array.from(document.querySelectorAll('.ant-modal')).some((item) =>
        item.getClientRects().length > 0 && item.innerText.includes('拒绝企业权限申请'))`),
      "reject claim modal",
    );
    await fillModalTextarea(cdp, "拒绝企业权限申请", "E2E 缺乏授权材料，拒绝申请");
    await clickModalButton(cdp, "拒绝企业权限申请", "确认提交");
    const rejectedClaim = await waitFor(
      async () => {
        const result = await pageJson(cdp, "/api/backend/platform/admin/enterprise-claims?status=rejected&limit=50");
        return result.items?.find((item) => item.claimant_email === NEW_EMAIL) || null;
      },
      "claim rejected persisted",
      30000,
    );
    assert(rejectedClaim.status === "rejected", "Claim was not rejected");

    const auditApproved = await pageJson(
      cdp,
      "/api/backend/platform/admin/audit-events?action=enterprise.registration.approved&limit=50",
    );
    assert(auditApproved.items?.length >= 1, "Missing enterprise.registration.approved audit event");
    const auditClaimRejected = await pageJson(
      cdp,
      "/api/backend/platform/admin/audit-events?action=enterprise.claim.rejected&limit=50",
    );
    assert(auditClaimRejected.items?.length >= 1, "Missing enterprise.claim.rejected audit event");
    const auditDeniedCreate = await pageJson(
      cdp,
      "/api/backend/platform/admin/audit-events?action=enterprise.self_registration.rejected&outcome=denied&limit=50",
    );
    assert(auditDeniedCreate.items?.length >= 1, "Missing denied self-registration audit event");
    const auditDeniedClaim = await pageJson(
      cdp,
      "/api/backend/platform/admin/audit-events?action=enterprise.claim.requested&outcome=denied&limit=50",
    );
    assert(auditDeniedClaim.items?.length >= 1, "Missing denied claim audit event");
    record("review actions and rejected attempts are persisted and audited");

    // 5. Operator offboarding: revoke platform role, then disable account.
    await navigate(cdp, `${BASE}/platform-admin/users`);
    await waitBodyIncludes(cdp, EMAILS.operator, 30000);
    await clickButtonInRow(cdp, EMAILS.operator, "角色 / 离岗");
    await waitFor(
      async () => cdp.evaluate(`(() => { ${VISIBLE_FN}
        const modal = Array.from(document.querySelectorAll('.ant-modal')).filter(visible)
          .find((item) => item.innerText.includes('平台角色与离岗'));
        if (!modal) return false;
        return Array.from(modal.querySelectorAll('button')).some((button) =>
          visible(button) && button.innerText.includes('撤销角色') && !button.disabled);
      })()`),
      "operator roles loaded in modal",
      30000,
    );
    await clickModalButton(cdp, "平台角色与离岗", "撤销角色");
    await waitFor(
      async () => cdp.evaluate(`Array.from(document.querySelectorAll('.ant-modal')).some((item) =>
        item.getClientRects().length > 0 && item.innerText.includes('撤销平台角色'))`),
      "revoke role modal",
    );
    await fillModalTextarea(cdp, "撤销平台角色", "E2E 离岗：撤销平台操作员角色");
    await clickModalButton(cdp, "撤销平台角色", "确认撤销");
    await waitFor(
      async () => {
        const detail = await pageJson(cdp, `/api/backend/platform/admin/users/${SEED.operator_id}`);
        const adminRole = detail.platform_roles?.find((role) => role.role_code === "platform_admin");
        return adminRole?.assignment_status === "revoked" ? detail : null;
      },
      "operator platform role revoked",
      30000,
    );
    const auditOffboard = await pageJson(
      cdp,
      "/api/backend/platform/admin/audit-events?action=platform_access.offboard_role_revoked&limit=50",
    );
    assert(auditOffboard.items?.length >= 1, "Missing offboarding revoke audit event");

    // Close the role modal, then disable the now role-less operator account.
    await clickModalButton(cdp, "平台角色与离岗", "关闭");
    await waitFor(
      async () => !(await cdp.evaluate(`Array.from(document.querySelectorAll('.ant-modal')).some((item) =>
        item.getClientRects().length > 0 && getComputedStyle(item).visibility !== 'hidden' && item.innerText.includes('平台角色与离岗'))`)),
      "roles modal closed",
      30000,
    );
    await clickButtonInRow(cdp, EMAILS.operator, "停用");
    await waitFor(
      async () => cdp.evaluate(`Array.from(document.querySelectorAll('.ant-modal')).some((item) =>
        item.getClientRects().length > 0 && item.innerText.includes('停用账号'))`),
      "disable account modal",
    );
    await fillModalTextarea(cdp, "停用账号", "E2E 离岗：停用账号");
    await clickModalButton(cdp, "停用账号", "确认");
    await waitFor(
      async () => {
        const detail = await pageJson(cdp, `/api/backend/platform/admin/users/${SEED.operator_id}`);
        return detail.account_status === "disabled" ? detail : null;
      },
      "operator account disabled",
      30000,
    );

    // Self-revocation is refused (409).
    const adminDetail = await pageJson(cdp, `/api/backend/platform/admin/users/${SEED.admin_id}`);
    const adminAssignment = adminDetail.platform_roles.find(
      (role) => role.role_code === "platform_admin" && role.assignment_status === "active",
    );
    assert(adminAssignment?.id, "Admin platform_admin assignment missing");
    const selfRevoke = await pageFetch(
      cdp,
      `/api/backend/platform/admin/users/${SEED.admin_id}/platform-roles/${adminAssignment.id}/revoke`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ reason: "E2E self revocation must be refused" }),
      },
    );
    assert(selfRevoke.status === 409, `Self-revocation must be 409, got ${selfRevoke.status}`);
    record("operator offboarding revokes platform role, disables account, blocks self-revoke, audits");

    // 6. Mobile basic layout on platform admin pages.
    await cdp.send("Emulation.setDeviceMetricsOverride", {
      width: 390,
      height: 844,
      deviceScaleFactor: 1,
      mobile: true,
    });
    await navigate(cdp, `${BASE}/platform-admin/overview`);
    await waitBodyIncludes(cdp, "平台总览", 30000);
    const mobileLayout = await waitFor(
      async () =>
        cdp.evaluate(`(() => {
          const overflow = document.documentElement.scrollWidth - window.innerWidth;
          const toggle = Array.from(document.querySelectorAll('button'))
            .some((item) => item.getClientRects().length > 0 && item.getAttribute('aria-label'));
          return overflow <= 2 && toggle ? { overflow, width: window.innerWidth } : null;
        })()`),
      "mobile layout without horizontal overflow",
      15000,
    );
    assert(mobileLayout.width === 390, "Mobile viewport override not applied");
    await cdp.send("Emulation.clearDeviceMetricsOverride");
    record("platform-admin mobile viewport basic layout has no horizontal overflow", JSON.stringify(mobileLayout));

    // 7. Enterprise Owner and Admin are denied platform admin UI and API.
    await logout(cdp);
    await loginThroughPlatformLogin(cdp, IDENTITY_KEYS.owner);
    await waitBodyIncludes(cdp, "无权访问平台管理后台", 30000);
    const ownerAdminApi = await pageFetch(cdp, "/api/backend/platform/admin/overview");
    assert(ownerAdminApi.status === 403, `Owner platform admin API must be 403, got ${ownerAdminApi.status}`);
    const ownerSummaryActive = await pageFetch(
      cdp,
      `/api/backend/workbench/summary?enterprise_id=${encodeURIComponent(SEED.enterprise_id)}`,
    );
    assert(ownerSummaryActive.status === 200, `Owner workbench summary should be 200 before archive, got ${ownerSummaryActive.status}`);
    record("enterprise Owner denied platform-admin UI and API, allowed own workbench API");

    await logout(cdp);
    await loginThroughPlatformLogin(cdp, IDENTITY_KEYS.enterpriseAdmin);
    await waitBodyIncludes(cdp, "无权访问平台管理后台", 30000);
    const enterpriseAdminApi = await pageFetch(cdp, "/api/backend/platform/admin/overview");
    assert(enterpriseAdminApi.status === 403, `Enterprise Admin platform admin API must be 403, got ${enterpriseAdminApi.status}`);
    record("enterprise Admin denied platform-admin UI and API");

    // 8. Archive enterprise as platform admin; owner membership preserved but API denied.
    await logout(cdp);
    await loginThroughPlatformLogin(cdp, IDENTITY_KEYS.admin);
    await waitPath(cdp, "/platform-admin/", 30000);
    await waitBodyIncludes(cdp, "平台总览", 30000);
    const archive = await pageFetch(
      cdp,
      `/api/backend/platform/admin/enterprises/${SEED.enterprise_id}/status`,
      {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-Request-ID": `e2e-archive-${RUN_SUFFIX}` },
        body: JSON.stringify({ record_status: "archived", reason: "E2E archived enterprise access denial" }),
      },
    );
    assert(archive.status === 200, `Archive enterprise failed: ${archive.status} ${JSON.stringify(archive.body)}`);
    const enterpriseDetail = await pageJson(cdp, `/api/backend/platform/admin/enterprises/${SEED.enterprise_id}`);
    const ownerMembership = enterpriseDetail.memberships?.find(
      (membership) => membership.user_account_id === SEED.owner_id,
    );
    assert(ownerMembership?.membership_status === "active", "Archiving must not silently revoke memberships");
    await logout(cdp);
    await loginThroughWorkbench(cdp, IDENTITY_KEYS.owner);
    const archivedSummary = await pageFetch(
      cdp,
      `/api/backend/workbench/summary?enterprise_id=${encodeURIComponent(SEED.enterprise_id)}`,
    );
    assert(archivedSummary.status === 403, `Archived enterprise summary must be 403 for active member, got ${archivedSummary.status}`);
    const archivedProducts = await pageFetch(
      cdp,
      `/api/backend/workbench/products?enterprise_id=${encodeURIComponent(SEED.enterprise_id)}`,
    );
    assert(archivedProducts.status === 403, `Archived enterprise products must be 403, got ${archivedProducts.status}`);
    const archivedProfile = await pageFetch(
      cdp,
      `/api/backend/workbench/enterprise-profile?enterprise_id=${encodeURIComponent(SEED.enterprise_id)}`,
    );
    assert(archivedProfile.status === 403, `Archived enterprise profile must be 403, got ${archivedProfile.status}`);
    const archivedOrganizations = await pageJson(cdp, "/api/backend/workbench/organizations");
    assert(
      !archivedOrganizations.items?.some((item) => item.enterprise_id === SEED.enterprise_id),
      "Archived enterprise should not be listed as an active workspace",
    );
    record("archived enterprise denies existing member API access without revoking membership");

    // 9. Origin / Host / forwarded-header spoofing and cross-origin writes rejected.
    const loginHostSpoof = await rawRequest({
      method: "GET",
      path: "/api/auth/login",
      headers: { Host: "evil.example" },
    });
    assert(loginHostSpoof.status === 400, `Spoofed Host on /api/auth/login must be 400, got ${loginHostSpoof.status}`);

    const loginForwarded = await rawRequest({
      method: "GET",
      path: "/api/auth/login",
      headers: {
        Host: new URL(BASE).host,
        "X-Forwarded-Host": "evil.example",
        "X-Forwarded-Proto": "https",
      },
    });
    assert(
      loginForwarded.status === 400,
      `Untrusted X-Forwarded-* headers must be rejected with 400, got ${loginForwarded.status}`,
    );

    const loginForwardedCanonical = await rawRequest({
      method: "GET",
      path: "/api/auth/login",
      headers: {
        Host: new URL(BASE).host,
        "X-Forwarded-Host": new URL(BASE).host,
        "X-Forwarded-Proto": "https",
      },
    });
    assert(
      loginForwardedCanonical.status === 400,
      `Forwarded headers without trusted proxy boundary must be rejected, got ${loginForwardedCanonical.status}`,
    );

    const crossOriginWrite = await rawRequest({
      method: "POST",
      path: "/api/backend/workbench/enterprises",
      headers: {
        Host: new URL(BASE).host,
        Origin: "https://evil.example",
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ legal_name: "cross origin", country_code: "CN" }),
    });
    assert(crossOriginWrite.status === 403, `Cross-origin BFF write must be 403, got ${crossOriginWrite.status}`);

    const missingOriginWrite = await rawRequest({
      method: "POST",
      path: "/api/backend/workbench/enterprises",
      headers: {
        Host: new URL(BASE).host,
        "Content-Type": "application/json",
      },
      body: JSON.stringify({ legal_name: "missing origin", country_code: "CN" }),
    });
    assert(missingOriginWrite.status === 403, `BFF write without Origin must be 403, got ${missingOriginWrite.status}`);

    const proxyHostSpoof = await rawRequest({
      method: "GET",
      path: "/api/backend/platform/admin/overview",
      headers: { Host: "evil.example" },
    });
    assert(proxyHostSpoof.status === 400, `Spoofed Host on BFF proxy must be 400, got ${proxyHostSpoof.status}`);

    const validLogin = await rawRequest({
      method: "GET",
      path: "/api/auth/login?returnTo=%2Fplatform-admin%2Foverview",
      headers: { Host: new URL(BASE).host },
    });
    assert(
      validLogin.status >= 300 && validLogin.status < 400,
      `Valid canonical login request should redirect to IdP, got ${validLogin.status}`,
    );
    assert(
      String(validLogin.headers.location || "").startsWith(`http://127.0.0.1:${IDP_PORT}/authorize`),
      `Unexpected authorization redirect: ${validLogin.headers.location}`,
    );
    record("Host / X-Forwarded-* spoofing and cross-origin or Origin-less writes rejected");

    console.log(
      JSON.stringify(
        {
          result: "PASS",
          scenarios: results,
          seed: { enterprise_id: SEED.enterprise_id, admin_id: SEED.admin_id, operator_id: SEED.operator_id },
        },
        null,
        2,
      ),
    );
  } catch (error) {
    console.error("[browser] failure diagnostic", JSON.stringify(await diagnostic(cdp)));
    throw error;
  } finally {
    cdp?.close();
    try {
      process.kill(-chrome.pid, "SIGTERM");
    } catch {}
    try {
      chrome.kill();
    } catch {}
    await Promise.race([new Promise((resolve) => chrome.once("exit", resolve)), sleep(5000)]);
    try {
      process.kill(-chrome.pid, "SIGKILL");
    } catch {}
    try {
      chrome.kill("SIGKILL");
    } catch {}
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
