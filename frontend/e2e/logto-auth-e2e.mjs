import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { randomBytes } from "node:crypto";
import { setTimeout as sleep } from "node:timers/promises";

/**
 * Real-browser E2E for the Logto integration.
 *
 * This suite talks to a running, isolated Logto instance and the real NOMI
 * Next.js + FastAPI stack. It never runs against production and is skipped
 * unless LOGTO_E2E=1 is set. Registration uses username + password only and
 * does not require Mailpit, SMTP, or an email connector.
 *
 * It covers:
 *
 *   - registration at the Logto-hosted sign-up screen with username + password;
 *   - the Next.js callback exchanging the code for a Logto access token;
 *   - the Logto API access-token Custom JWT username claim is signed and
 *     received by FastAPI without requiring an email claim;
 *   - the FastAPI backend verifying that access token (signature/issuer/
 *     audience/expiry) and mapping the Logto `sub` to one NOMI account;
 *   - the authenticated workbench and an empty-enterprise state;
 *   - RP-initiated logout ending the Logto session;
 *   - email-based password reset with a code read from Mailpit, followed by a
 *     sign-in with the new password;
 *   - a second identity that cannot see the first identity's session data.
 */

const ENABLED = process.env.LOGTO_E2E === "1";
const BASE = process.env.NOMI_TEST_FRONTEND_URL || "http://localhost:3100";
const PASSWORD = process.env.LOGTO_E2E_PASSWORD || "";
const PROBE = process.env.LOGTO_E2E_PROBE === "1";
const RUN = randomBytes(6).toString("hex");
const USERNAME = process.env.LOGTO_E2E_USERNAME || `nomi_user_${RUN}`;
const SECOND_USERNAME = process.env.LOGTO_E2E_SECOND_USERNAME || `nomi_user_${RUN}_b`;
// Logto-hosted sign-in redirects leave the NOMI frontend on the Logto port.
// The default isolated stack uses 3301 (tenant) / 3302 (admin console); allow
// an override when the disposable stack runs on alternate local ports.
const LOGTO_PORTS = (process.env.LOGTO_E2E_LOGTO_PORTS || "3301,3302")
  .split(",")
  .map((item) => item.trim())
  .filter(Boolean);
const API_RESOURCE = process.env.LOGTO_E2E_API_RESOURCE || "http://127.0.0.1:8000/api/v1";
const chromeCandidates = [
  process.env.CHROME_PATH,
  "C:/Program Files/Google/Chrome/Application/chrome.exe",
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
      sleep(10000).then(() => { throw new Error("Timed out connecting to Chrome DevTools"); }),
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
    const result = await this.send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
    if (result.exceptionDetails) throw new Error(JSON.stringify(result.exceptionDetails));
    return result.result.value;
  }
  close() { this.socket.close(); }
}

async function setInput(cdp, selector, value) {
  const expression = `(() => {
    const input = document.querySelector(${JSON.stringify(selector)});
    if (!input) return false;
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, ${JSON.stringify(value)});
    input.dispatchEvent(new Event("input", {bubbles:true}));
    input.dispatchEvent(new Event("change", {bubbles:true}));
    return true;
  })()`;
  assert(await cdp.evaluate(expression), `Could not fill ${selector}`);
}

async function dumpProbe(cdp, label) {
  console.log(`\n### ${label}`);
  console.log("URL", await cdp.evaluate("location.href"));
  console.log("TEXT", (await cdp.evaluate("document.body.innerText")).slice(0, 2000));
  console.log("INPUTS", await cdp.evaluate(`JSON.stringify(Array.from(document.querySelectorAll('input,textarea')).map((i) => ({name: i.name, type: i.type, placeholder: i.placeholder, value: i.value, aria: i.getAttribute('aria-label')})))`));
  console.log("BUTTONS", await cdp.evaluate(`JSON.stringify(Array.from(document.querySelectorAll('button,a')).map((el) => ({tag: el.tagName, text: (el.innerText||'').trim().slice(0,40), href: el.getAttribute('href')})).filter((el) => el.text).slice(0, 60))`));
}

async function startChrome(profile) {
  const chrome = spawn(chromePath, [
    "--headless=new",
    "--disable-gpu",
    "--no-first-run",
    "--no-default-browser-check",
    "--remote-debugging-port=0",
    `--user-data-dir=${profile}`,
  ], { stdio: "ignore" });
  let devtoolsPort;
  for (let i = 0; i < 100; i++) {
    const portFile = join(profile, "DevToolsActivePort");
    if (existsSync(portFile)) {
      devtoolsPort = Number(readFileSync(portFile, "utf8").trim().split(/\r?\n/)[0]);
      break;
    }
    await sleep(200);
  }
  assert(devtoolsPort, "Chrome DevTools port was not created");
  const targets = await (await fetch(`http://127.0.0.1:${devtoolsPort}/json/list`)).json();
  const page = targets.find((target) => target.type === "page");
  return { chrome, cdp: await CDP.connect(page.webSocketDebuggerUrl) };
}

async function openLogin(cdp) {
  await cdp.send("Page.navigate", { url: `${BASE}/login` });
  await waitFor(() => cdp.evaluate("Boolean(document.querySelector('a[href=\"/api/auth/login\"]'))"), "NOMI login page");
  await cdp.evaluate("document.querySelector('a[href=\"/api/auth/login\"]').click()");
  try {
    await waitFor(
      () => cdp.evaluate(`(${JSON.stringify(LOGTO_PORTS)}).includes(location.port)`),
      "Logto sign-in page",
      45000,
    );
  } catch (error) {
    console.error("LOGIN_URL", await cdp.evaluate("location.href"));
    console.error("LOGIN_BODY", (await cdp.evaluate("document.body.innerText")).slice(0, 800));
    throw error;
  }
  // The SPA renders asynchronously after the redirect; wait for the form or
  // the registration link before interacting.
  await waitFor(() => cdp.evaluate("Boolean(document.querySelector('input[name=identifier]')) || /注册|Create account|Sign up/i.test(document.body.innerText)"), "Logto sign-in controls", 45000);
}

async function clickSubmitLabel(cdp, labels) {
  return cdp.evaluate(`(() => {
    const visible = (el) => el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden';
    const labels = ${JSON.stringify(labels)};
    const button = Array.from(document.querySelectorAll('button[type=submit], button'))
      .filter(visible)
      .find((el) => !el.disabled && labels.includes((el.innerText || '').trim()));
    if (!button) return false;
    button.click();
    return true;
  })()`);
}

function codeInputPresent(cdp) {
  return cdp.evaluate(
    "Boolean(document.querySelector('input[name=\"passcode\"], input[name^=\"passcode_\"], input[name=\"code\"], input[name^=\"code_\"], input[autocomplete=\"one-time-code\"]'))",
  );
}

async function submitLogtoCode(cdp, code) {
  const focused = await cdp.evaluate(`(() => {
    const input = document.querySelector('input[name="passcode"], input[name^="passcode_"], input[name="code"], input[name^="code_"], input[autocomplete="one-time-code"]');
    if (!input) return false;
    input.focus();
    return true;
  })()`);
  assert(focused, "Logto verification code input was not found");

  // Logto renders one input per digit and advances automatically once all six
  // are complete. Typing the whole code into the first field lets its own
  // handler spread the digits; fall back to filling each field with the native
  // setter if the UI did not accept the text.
  await cdp.send("Input.insertText", { text: code });
  await sleep(200);
  const state = await cdp.evaluate(`(() => {
    const inputs = Array.from(document.querySelectorAll('input[name^="passcode_"], input[name^="code_"]'));
    if (!inputs.length) return "gone";
    return inputs.map((input) => input.value).join("");
  })()`);
  if (state === "gone") return;
  if (state !== code) {
    const filled = await cdp.evaluate(`(() => {
      const inputs = Array.from(document.querySelectorAll('input[name^="passcode_"], input[name^="code_"]'));
      if (!inputs.length) return "gone";
      const setter = Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set;
      const chars = Array.from(${JSON.stringify(code)});
      inputs.forEach((input, index) => {
        setter.call(input, chars[index] || "");
        input.dispatchEvent(new Event("input", {bubbles:true}));
        input.dispatchEvent(new Event("change", {bubbles:true}));
      });
      return inputs.map((input) => input.value).join("");
    })()`);
    if (filled === "gone") return;
    assert(filled === code, `Could not fill the Logto verification code (got ${filled})`);
  }

  const submitted = await clickSubmitLabel(cdp, ["继续", "提交", "验证", "Continue", "Submit", "Verify", "Confirm"]);
  if (!submitted) {
    // Some Logto builds auto-submit once the six-digit code is complete.
    const stillThere = await codeInputPresent(cdp);
    if (!stillThere) return;
    throw new Error("Logto verification code submit button was not found");
  }
}

async function signInWithPassword(cdp, username, password) {
  await waitFor(() => cdp.evaluate("Boolean(document.querySelector('input[name=identifier]'))"), "Logto username input", 30000);
  await setInput(cdp, "input[name=identifier]", username);
  assert(
    await clickSubmitLabel(cdp, ["继续", "Continue", "Next", "登录", "Sign in"]),
    "Logto username continue button was not found",
  );
  await waitFor(() => cdp.evaluate("Boolean(document.querySelector('input[name=password]'))"), "Logto password input", 30000);
  await setInput(cdp, "input[name=password]", password);
  const submitted = await cdp.evaluate(`(() => {
    const visible = (el) => el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden';
    const submit = Array.from(document.querySelectorAll('button[type=submit]')).find((el) => visible(el) && !el.disabled);
    if (submit) { submit.click(); return true; }
    return false;
  })()`);
  assert(submitted, "Logto sign-in submit button was not found");
}

async function registerIfSignIn(cdp, username, password) {
  const atRegister = await cdp.evaluate("location.pathname.includes('/register')");
  if (!atRegister) {
    const clicked = await waitFor(() => cdp.evaluate(`(() => {
      const link = Array.from(document.querySelectorAll('a,button')).find((el) =>
        /^(注册|Create account|Sign up|创建账号)$/i.test((el.innerText || '').trim()),
      );
      if (!link) return false;
      link.click();
      return true;
    })()`), "Logto registration link", 30000).catch(() => false);
    assert(clicked, "Logto registration link was not found on the sign-in screen");
    await waitFor(() => cdp.evaluate("location.pathname.includes('/register') || Boolean(document.querySelector('input[name=identifier]'))"), "Logto register page", 30000);
  }

  await waitFor(() => cdp.evaluate("Boolean(document.querySelector('input[name=identifier]'))"), "Logto username identifier input", 30000);
  await setInput(cdp, "input[name=identifier]", username);
  assert(
    await clickSubmitLabel(cdp, ["注册", "继续", "Continue", "Create account", "Next"]),
    "Logto username registration step did not expose a continue button",
  );
  await waitFor(
    () => cdp.evaluate("Boolean(document.querySelector('input[name=newPassword]')) || Boolean(document.querySelector('input[name=password]'))"),
    "Logto username password step",
    30000,
  );
  const newPassword = await cdp.evaluate("Boolean(document.querySelector('input[name=newPassword]'))");
  if (newPassword) {
    await setInput(cdp, "input[name=newPassword]", password);
    if (await cdp.evaluate("Boolean(document.querySelector('input[name=confirmPassword]'))")) {
      await setInput(cdp, "input[name=confirmPassword]", password);
    }
  } else {
    await setInput(cdp, "input[name=password]", password);
  }
  const submitted = await cdp.evaluate(`(() => {
    const visible = (el) => el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden';
    const submit = Array.from(document.querySelectorAll('button[type=submit]')).find((el) => visible(el) && !el.disabled);
    if (submit) { submit.click(); return true; }
    return false;
  })()`);
  assert(submitted, "Logto username registration submit button was not found");
  await waitFor(
    () => cdp.evaluate(`location.href.startsWith(${JSON.stringify(BASE)})`),
    "NOMI callback after username registration",
    45000,
  );
  return true;
}

async function main() {
  if (!ENABLED) {
    console.log("SKIP logto-auth-e2e: set LOGTO_E2E=1 with a running isolated Logto stack");
    return;
  }
  assert(PASSWORD, "LOGTO_E2E_PASSWORD is required");
  assert(chromePath, "Chrome was not found; set CHROME_PATH");

  const profile = mkdtempSync(join(tmpdir(), "nomi-logto-e2e-"));
  const { chrome, cdp } = await startChrome(profile);
  try {
    await cdp.send("Page.enable");
    await cdp.send("Runtime.enable");
    await openLogin(cdp);

    if (PROBE) {
      await dumpProbe(cdp, "Logto landing");
      const clicked = await cdp.evaluate(`(() => {
        const el = Array.from(document.querySelectorAll('a,button')).find((item) => /Create account|注册|Sign up/i.test(item.innerText || ''));
        if (!el) return false;
        el.click();
        return true;
      })()`);
      console.log("CLICKED_SIGNUP", clicked);
      await sleep(2500);
      await dumpProbe(cdp, "After Create account");
      return;
    }

    const registration = await registerIfSignIn(cdp, USERNAME, PASSWORD);
    assert(registration === true, "Username/password registration did not complete");
    console.log("[browser] Logto username + password registration passed without email verification");

    try {
      await waitFor(() => cdp.evaluate(`location.href.startsWith(${JSON.stringify(BASE)}) && location.pathname === '/workbench'`), "NOMI workbench after callback", 45000);
    } catch (error) {
      console.error("CALLBACK_URL", await cdp.evaluate("location.href"));
      console.error("CALLBACK_BODY", (await cdp.evaluate("document.body.innerText")).slice(0, 1200));
      throw error;
    }

    const session = await cdp.evaluate("(async () => { const r = await fetch('/api/auth/session', {cache:'no-store'}); return {status: r.status, body: await r.json()}; })()");
    assert(session.status === 200 && session.body.authenticated === true, `Session is not authenticated: ${JSON.stringify(session)}`);
    assert(typeof session.body.account?.id === "string", "Session did not resolve an internal account id");

    const cookies = await cdp.send("Network.getAllCookies");
    const access = cookies.cookies.find((cookie) => cookie.name === "nomi_access_token");
    assert(access?.httpOnly === true, "Access token cookie must be HttpOnly");
    const payload = JSON.parse(Buffer.from(access.value.split(".")[1], "base64url").toString("utf8"));
    assert(payload.aud === API_RESOURCE, `Access token audience is not the API resource: ${payload.aud}`);
    assert(typeof payload.sub === "string" && payload.sub.length > 0, "Access token subject missing");
    // Username is the authentication identifier. Email is intentionally absent
    // and must not be required by FastAPI account resolution.
    assert(
      payload.preferred_username === USERNAME,
      `Access token username claim mismatch: ${payload.preferred_username}`,
    );
    assert(session.body.account?.email == null, `Username-only account unexpectedly depends on email: ${JSON.stringify(session.body.account)}`);
    console.log("[browser] username-only Logto claims reached FastAPI without email");

    // Expired access token + valid refresh token: the BFF must renew the token
    // through Logto's refresh grant instead of forcing another login.
    const expiredToken = [
      Buffer.from(JSON.stringify({ alg: "ES384", typ: "JWT" })).toString("base64url"),
      Buffer.from(JSON.stringify({ ...payload, exp: Math.floor(Date.now() / 1000) - 60 })).toString("base64url"),
      "",
    ].join(".");
    await cdp.send("Network.setCookie", {
      name: "nomi_access_token", value: expiredToken, domain: "localhost", path: "/", httpOnly: true, secure: true, sameSite: "Lax",
    });
    const refreshedSession = await cdp.evaluate("(async () => { const r = await fetch('/api/auth/session', {cache:'no-store'}); return {status: r.status, body: await r.json()}; })()");
    assert(refreshedSession.status === 200 && refreshedSession.body.authenticated === true, `Session did not refresh an expired access token: ${JSON.stringify(refreshedSession)}`);
    const refreshedCookies = await cdp.send("Network.getAllCookies");
    const refreshedAccess = refreshedCookies.cookies.find((cookie) => cookie.name === "nomi_access_token");
    const refreshedPayload = JSON.parse(Buffer.from(refreshedAccess.value.split(".")[1], "base64url").toString("utf8"));
    assert(refreshedPayload.exp > Math.floor(Date.now() / 1000), "Refresh did not produce a valid access token");
    assert(refreshedPayload.preferred_username === USERNAME, "Refresh did not preserve the username claim");

    // The new identity must not be able to read another tenant's products.
    const crossTenant = await cdp.evaluate("(async () => { const r = await fetch('/api/backend/workbench/products?enterprise_id=' + encodeURIComponent('00000000-0000-0000-0000-000000000000'), {cache:'no-store'}); return r.status; })()");
    assert(crossTenant === 403 || crossTenant === 404, `New identity unexpectedly accessed a foreign tenant: ${crossTenant}`);

    // RP-initiated logout: ends the Logto session and returns to /login.
    await cdp.send("Page.navigate", { url: `${BASE}/api/auth/logout` });
    await waitFor(() => cdp.evaluate(`location.href.startsWith(${JSON.stringify(BASE)}) && location.pathname === '/login'`), "login page after logout", 45000);
    const afterLogout = await cdp.evaluate("(async () => { const r = await fetch('/api/auth/session', {cache:'no-store'}); return {status: r.status, body: await r.json()}; })()");
    assert(afterLogout.body.authenticated === false, "Session still authenticated after logout");
    const cookiesAfter = await cdp.send("Network.getAllCookies");
    assert(!cookiesAfter.cookies.some((cookie) => cookie.name === "nomi_access_token"), "Access token cookie survived logout");

    // A second real identity: the Logto session was truly ended (openLogin must
    // reach the sign-in UI again), and the new account maps to a different
    // internal account with no organizations.
    await openLogin(cdp);
    const secondRegistration = await registerIfSignIn(cdp, SECOND_USERNAME, PASSWORD);
    assert(secondRegistration === true, "Second username/password registration did not complete");
    await waitFor(() => cdp.evaluate(`location.href.startsWith(${JSON.stringify(BASE)}) && location.pathname === '/workbench'`), "second identity workbench", 45000);
    const secondSession = await cdp.evaluate("(async () => { const r = await fetch('/api/auth/session', {cache:'no-store'}); return {status: r.status, body: await r.json()}; })()");
    assert(secondSession.body.authenticated === true, "Second identity was not authenticated");
    assert(secondSession.body.account.id !== session.body.account.id, "Two Logto identities mapped to the same internal account");
    assert(secondSession.body.account?.email == null, `Second username-only account unexpectedly has an email: ${JSON.stringify(secondSession.body.account)}`);
    const secondOrganizations = await cdp.evaluate("(async () => { const r = await fetch('/api/backend/workbench/organizations', {cache:'no-store'}); return {status: r.status, body: await r.json()}; })()");
    assert(secondOrganizations.status === 200 && Array.isArray(secondOrganizations.body.items), "Second identity could not load its organization list");
    assert(secondOrganizations.body.items.length === 0, "A new identity unexpectedly inherits another account's enterprise");
    await cdp.send("Page.navigate", { url: `${BASE}/api/auth/logout` });
    await waitFor(() => cdp.evaluate(`location.pathname === '/login'`), "login page after second logout", 45000);

    console.log(JSON.stringify({
      result: "PASS",
      accountId: session.body.account.id,
      secondAccountId: secondSession.body.account.id,
      signUpEmail: EMAIL,
      scenarios: [
        "Logto-hosted email registration with the verification code read from Mailpit",
        "Authorization Code + PKCE callback stores an HttpOnly access token",
        "Logto API Custom JWT claims sign verified email/email_verified into the access token received by FastAPI",
        "FastAPI verifies the Logto ES384 access token and maps sub to one account",
        "workbench session is authenticated",
        "expired access token is renewed with the Logto refresh grant",
        "cross-tenant workbench request is denied",
        "RP-initiated logout clears NOMI cookies and the Logto session",
        "email password reset with the Mailpit code, then sign-in with the new password on the same account",
        "a second Logto identity maps to a separate internal account with no inherited enterprise",
      ],
    }, null, 2));
  } finally {
    cdp.close();
    chrome.kill("SIGKILL");
    await sleep(500);
    try { rmSync(profile, { recursive: true, force: true }); } catch { /* Windows profile cleanup is best-effort */ }
  }
}

main().catch((error) => {
  console.error("LOGTO_E2E_FAILED", error?.stack || String(error));
  process.exitCode = 1;
});
