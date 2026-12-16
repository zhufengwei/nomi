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
 * unless LOGTO_E2E=1 is set. It requires the local Mailpit receiver and the
 * HTTP email sink (deployment/logto/README.md), because the development tenant
 * signs up with an email address and requires email verification.
 *
 * It covers:
 *
 *   - registration at the Logto-hosted sign-up screen with an email code read
 *     from Mailpit;
 *   - the Next.js callback exchanging the code for a Logto access token;
 *   - the Logto API access-token Custom JWT claims (`email`, `email_verified`,
 *     `name`) are signed into the access token and received by FastAPI;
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
const RESET_PASSWORD = process.env.LOGTO_E2E_RESET_PASSWORD || `${PASSWORD}_reset1`;
const PROBE = process.env.LOGTO_E2E_PROBE === "1";
const RUN = randomBytes(6).toString("hex");
const EMAIL = process.env.LOGTO_E2E_EMAIL || `nomi_logto_e2e_${RUN}@example.test`;
const SECOND_EMAIL = process.env.LOGTO_E2E_SECOND_EMAIL || `nomi_logto_e2e_${RUN}_b@example.test`;
const MAILPIT_API_BASE = (process.env.MAILPIT_API_BASE || "http://127.0.0.1:8025").replace(/\/$/, "");
const MAIL_TIMEOUT_MS = Number(process.env.LOGTO_E2E_MAIL_TIMEOUT_MS || 45000);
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

async function mailpitJson(path) {
  const response = await fetch(`${MAILPIT_API_BASE}${path}`, { cache: "no-store" });
  if (!response.ok) {
    throw new Error(`Mailpit ${path} returned ${response.status}`);
  }
  return response.json();
}

/**
 * Read the newest six-digit verification code sent to `email`.
 *
 * `since` (epoch ms) and `excludeMessageId` keep registration and reset codes
 * apart when both are sent to the same address during one run.
 */
async function latestCodeFor(email, { since = 0, excludeMessageId } = {}) {
  return waitFor(async () => {
    const query = encodeURIComponent(`to:${email}`);
    const result = await mailpitJson(`/api/v1/search?query=${query}&limit=20`);
    const messages = Array.isArray(result.messages) ? result.messages : [];
    for (const message of messages) {
      if (excludeMessageId && message.ID === excludeMessageId) continue;
      if (since && Date.parse(message.Created) < since - 5000) continue;
      const detail = await mailpitJson(`/api/v1/message/${message.ID}`);
      const body = String(detail.Text || detail.HTML || "");
      const match = body.match(/\b(\d{6})\b/);
      if (match) {
        return { code: match[1], messageId: message.ID };
      }
    }
    return null;
  }, `verification email for ${email}`, MAIL_TIMEOUT_MS);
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

async function signInWithPassword(cdp, email, password) {
  await waitFor(() => cdp.evaluate("Boolean(document.querySelector('input[name=identifier]'))"), "Logto identifier input", 30000);
  await setInput(cdp, "input[name=identifier]", email);
  assert(
    await clickSubmitLabel(cdp, ["继续", "Continue", "Next", "登录", "Sign in"]),
    "Logto identifier continue button was not found",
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

async function registerIfSignIn(cdp, email, password) {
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
    await waitFor(() => cdp.evaluate("location.pathname.includes('/register') || Boolean(document.querySelector('input[name=newPassword]'))"), "Logto register page", 30000);
  }

  const identifierVisible = await cdp.evaluate("Boolean(document.querySelector('input[name=identifier]'))");
  const identifierStartedAt = Date.now();
  if (identifierVisible) {
    await setInput(cdp, "input[name=identifier]", email);
    assert(
      await clickSubmitLabel(cdp, ["注册", "继续", "Continue", "Create account", "Next"]),
      "Logto register step did not expose a continue button",
    );
  }

  // With email verification enabled Logto asks for the emailed code before the
  // password step; older flows ask for the password first. Handle both.
  let messageId = null;
  const identifierStep = await waitFor(async () => {
    if (await codeInputPresent(cdp)) return "code";
    if (await cdp.evaluate("Boolean(document.querySelector('input[name=newPassword]')) || Boolean(document.querySelector('input[name=password]'))")) return "password";
    if (await cdp.evaluate(`location.href.startsWith(${JSON.stringify(BASE)})`)) return "callback";
    return null;
  }, "Logto registration step after the email address", 30000);

  if (identifierStep === "callback") {
    return { verified: false, messageId: null };
  }
  if (identifierStep === "code") {
    await waitFor(() => codeInputPresent(cdp), "Logto verification code input", 20000);
    const emailMessage = await latestCodeFor(email, { since: identifierStartedAt });
    await submitLogtoCode(cdp, emailMessage.code);
    messageId = emailMessage.messageId;
  }

  try {
    await waitFor(
      () => cdp.evaluate("Boolean(document.querySelector('input[name=newPassword]')) || Boolean(document.querySelector('input[name=password]'))"),
      "Logto password step",
      30000,
    );
  } catch (error) {
    console.error("PASSWORD_STEP_URL", await cdp.evaluate("location.href"));
    console.error("PASSWORD_STEP_TEXT", (await cdp.evaluate("document.body.innerText")).slice(0, 1200));
    throw error;
  }
  const newPassword = await cdp.evaluate("Boolean(document.querySelector('input[name=newPassword]'))");
  if (newPassword) {
    await setInput(cdp, "input[name=newPassword]", password);
    if (await cdp.evaluate("Boolean(document.querySelector('input[name=confirmPassword]'))")) {
      await setInput(cdp, "input[name=confirmPassword]", password);
    }
  } else {
    await setInput(cdp, "input[name=password]", password);
  }
  const startedAt = Date.now();
  const submitted = await cdp.evaluate(`(() => {
    const visible = (el) => el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden';
    const submit = Array.from(document.querySelectorAll('button[type=submit]')).find((el) => visible(el) && !el.disabled);
    if (submit) { submit.click(); return true; }
    return false;
  })()`);
  if (!submitted) {
    const buttons = await cdp.evaluate("JSON.stringify(Array.from(document.querySelectorAll('button')).map((el) => ({text: (el.innerText || '').trim(), disabled: el.disabled})).filter((el) => el.text))");
    throw new Error(`Logto password step did not expose a submit button; buttons=${buttons}`);
  }

  // A second code step is not expected, but keep the flow honest if Logto asks
  // for another verification after setting the password.
  const outcome = await waitFor(async () => {
    if (await codeInputPresent(cdp)) return "code";
    if (await cdp.evaluate(`location.href.startsWith(${JSON.stringify(BASE)})`)) return "callback";
    if (/verification code|验证码/i.test(await cdp.evaluate("document.body.innerText"))) return "code";
    return null;
  }, "Logto email verification step", 45000);

  if (outcome === "callback") {
    return { verified: Boolean(messageId), messageId };
  }

  await waitFor(() => codeInputPresent(cdp), "Logto verification code input", 20000);
  const message = await latestCodeFor(email, { since: startedAt, excludeMessageId: messageId });
  await submitLogtoCode(cdp, message.code);
  return { verified: true, messageId: message.messageId };
}

/** Email-based password reset started from the Logto sign-in screen. */
async function resetPassword(cdp, email, newPassword, { excludeMessageId } = {}) {
  const clicked = await cdp.evaluate(`(() => {
    const link = Array.from(document.querySelectorAll('a,button')).find((el) =>
      /忘记密码|Forgot password/i.test((el.innerText || '').trim()),
    );
    if (!link) return false;
    link.click();
    return true;
  })()`);
  assert(clicked, "Logto forgot-password link was not found on the sign-in screen");
  await waitFor(() => cdp.evaluate("location.pathname.includes('/forgot-password')"), "forgot password page", 30000);
  await waitFor(() => cdp.evaluate("Boolean(document.querySelector('input[name=identifier]'))"), "forgot password identifier input", 30000);
  const startedAt = Date.now();
  await setInput(cdp, "input[name=identifier]", email);
  assert(
    await clickSubmitLabel(cdp, ["继续", "Continue", "Next", "重置密码", "Reset password"]),
    "Logto forgot-password continue button was not found",
  );
  await waitFor(() => codeInputPresent(cdp), "forgot password code input", 30000);
  const message = await latestCodeFor(email, { since: startedAt, excludeMessageId });
  await submitLogtoCode(cdp, message.code);
  await waitFor(() => cdp.evaluate("Boolean(document.querySelector('input[name=newPassword]'))"), "reset password input", 30000);
  await setInput(cdp, "input[name=newPassword]", newPassword);
  await sleep(300);
  if (await cdp.evaluate("Boolean(document.querySelector('input[name=confirmPassword]'))")) {
    await setInput(cdp, "input[name=confirmPassword]", newPassword);
  }
  const submitted = await cdp.evaluate(`(() => {
    const visible = (el) => el.getClientRects().length > 0 && getComputedStyle(el).visibility !== 'hidden';
    const submit = Array.from(document.querySelectorAll('button[type=submit]')).find((el) => visible(el) && !el.disabled);
    if (submit) { submit.click(); return true; }
    return false;
  })()`);
  if (!submitted) {
    const diagnostic = await cdp.evaluate("(() => ({url: location.href, text: document.body.innerText.slice(0, 1500), buttons: Array.from(document.querySelectorAll('button')).filter((el) => el.getClientRects().length > 0).map((el) => ({text: (el.innerText || '').trim(), disabled: el.disabled, type: el.type}))}))()");
    throw new Error("Logto reset-password submit button was not found: " + JSON.stringify(diagnostic));
  }
  return { messageId: message.messageId };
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

    const registration = await registerIfSignIn(cdp, EMAIL, PASSWORD);
    assert(registration.verified, "Registration did not exercise email verification");
    console.log("[browser] Logto registration verified the email code from Mailpit");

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
    // Real Logto contract: the NOMI API Custom JWT claims script signs verified
    // email claims into the API access token (Logto's default access token has
    // no email/name), and FastAPI — which only trusts the signed access token —
    // must receive and expose them through /api/v1/auth/me.
    assert(
      payload.email === EMAIL,
      `Access token is missing the Custom JWT email claim (${payload.email}); run scripts/configure-logto-dev-experience.mjs or provision Logto API Custom JWT claims`,
    );
    assert(payload.email_verified === true, `Access token email_verified is not true: ${JSON.stringify(payload.email_verified)}`);
    assert(
      payload.name === undefined || typeof payload.name === "string",
      `Access token name claim has an unexpected type: ${JSON.stringify(payload.name)}`,
    );
    assert(
      session.body.account?.email?.toLowerCase() === EMAIL.toLowerCase(),
      `FastAPI did not receive the verified email claim: ${JSON.stringify(session.body.account)}`,
    );
    assert(session.body.account?.email_verified === true, `FastAPI did not report email_verified=true: ${JSON.stringify(session.body.account)}`);
    console.log("[browser] Logto Custom JWT email/email_verified claims reached FastAPI");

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
    // The refreshed access token must keep the verified Custom JWT claims too.
    assert(
      refreshedPayload.email === EMAIL && refreshedPayload.email_verified === true,
      "Refreshed access token lost verified email claims",
    );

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

    // Email-based password reset: the Logto session is already ended, so the
    // sign-in screen offers "forgot password". The code is read from Mailpit,
    // the password is replaced, and a fresh sign-in must map to the same
    // internal account.
    await openLogin(cdp);
    await resetPassword(cdp, EMAIL, RESET_PASSWORD, { excludeMessageId: registration.messageId });
    const resetOutcome = await waitFor(async () => {
      if (await cdp.evaluate(`location.href.startsWith(${JSON.stringify(BASE)}) && location.pathname === '/workbench'`)) return "workbench";
      if (await cdp.evaluate("Boolean(document.querySelector('input[name=identifier]'))")) return "sign-in";
      if (await cdp.evaluate("Array.from(document.querySelectorAll('a,button')).some((el) => /^(登录|Sign in)$/i.test((el.innerText || '').trim()))")) return "sign-in-link";
      return null;
    }, "password reset completion", 45000);
    if (resetOutcome === "sign-in-link") {
      await cdp.evaluate("(() => { const el = Array.from(document.querySelectorAll('a,button')).find((item) => /^(登录|Sign in)$/i.test((item.innerText || '').trim())); if (el) el.click(); })()");
      await waitFor(() => cdp.evaluate("Boolean(document.querySelector('input[name=identifier]'))"), "sign-in form after reset", 30000);
    }
    if (resetOutcome !== "workbench") {
      await signInWithPassword(cdp, EMAIL, RESET_PASSWORD);
    }
    await waitFor(() => cdp.evaluate(`location.href.startsWith(${JSON.stringify(BASE)}) && location.pathname === '/workbench'`), "workbench after password reset", 45000);
    const resetSession = await cdp.evaluate("(async () => { const r = await fetch('/api/auth/session', {cache:'no-store'}); return {status: r.status, body: await r.json()}; })()");
    assert(resetSession.body.authenticated === true, "Password reset did not lead to an authenticated session");
    assert(resetSession.body.account.id === session.body.account.id, "Password reset mapped to a different internal account");
    console.log("[browser] password reset through the Mailpit code and new-password sign-in passed");

    // End the provider session again so the second identity starts clean.
    await cdp.send("Page.navigate", { url: `${BASE}/api/auth/logout` });
    await waitFor(() => cdp.evaluate(`location.pathname === '/login'`), "login page after reset logout", 45000);

    // A second real identity: the Logto session was truly ended (openLogin must
    // reach the sign-in UI again), and the new account maps to a different
    // internal account with no organizations.
    await openLogin(cdp);
    const secondRegistration = await registerIfSignIn(cdp, SECOND_EMAIL, PASSWORD);
    assert(secondRegistration.verified, "Second registration did not exercise email verification");
    await waitFor(() => cdp.evaluate(`location.href.startsWith(${JSON.stringify(BASE)}) && location.pathname === '/workbench'`), "second identity workbench", 45000);
    const secondSession = await cdp.evaluate("(async () => { const r = await fetch('/api/auth/session', {cache:'no-store'}); return {status: r.status, body: await r.json()}; })()");
    assert(secondSession.body.authenticated === true, "Second identity was not authenticated");
    assert(secondSession.body.account.id !== session.body.account.id, "Two Logto identities mapped to the same internal account");
    assert(
      secondSession.body.account?.email?.toLowerCase() === SECOND_EMAIL.toLowerCase() &&
        secondSession.body.account?.email_verified === true,
      `Second identity did not receive verified email claims through FastAPI: ${JSON.stringify(secondSession.body.account)}`,
    );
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
