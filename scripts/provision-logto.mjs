import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join, resolve } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";
import { pathToFileURL } from "node:url";

import { NOMI_ACCESS_TOKEN_CLAIMS_SCRIPT } from "./logto-access-token-claims.mjs";

/**
 * Provisions the isolated Logto development tenant for NOMI:
 *
 *   1. creates (or reuses) the NOMI API resource that issues JWT access tokens;
 *   2. creates (or reuses) the NOMI single-page application used by Next.js;
 *   3. registers the login / logout redirect URIs on that application;
 *   4. configures the Logto API access-token Custom JWT claims so verified
 *      email/name claims are signed into the NOMI API access token.
 *
 * It drives the Logto Admin Console in a headless Chrome because Logto has no
 * CLI or bootstrap API for applications/resources: the Management API itself
 * requires an M2M token that can only be created from the console. The JWT
 * customizer is written through the tenant Management API using the console's
 * own authenticated session token (never logged or persisted by this script).
 * Everything runs against the local development stack; no production resource
 * is touched.
 *
 * Usage (admin password comes from the environment and is never logged):
 *   LOGTO_ADMIN_PASSWORD=... node scripts/provision-logto.mjs
 */

const chromePath = process.env.CHROME_PATH || "C:/Program Files/Google/Chrome/Application/chrome.exe";
const adminUsername = process.env.LOGTO_ADMIN_USERNAME || "admin";
const adminPassword = process.env.LOGTO_ADMIN_PASSWORD;

const endpoint = process.env.LOGTO_ENDPOINT || "http://127.0.0.1:3301";
const adminEndpoint = process.env.LOGTO_ADMIN_ENDPOINT || "http://127.0.0.1:3302";
const resourceIndicator = process.env.LOGTO_API_RESOURCE_INDICATOR || "http://127.0.0.1:8000/api/v1";
const resourceName = process.env.LOGTO_API_RESOURCE_NAME || "NOMI API";
const appName = process.env.LOGTO_SPA_APP_NAME || "NOMI Web (dev)";
const redirectUri = process.env.LOGTO_SPA_REDIRECT_URI || "http://localhost:3100/api/auth/callback";
const postLogoutRedirectUri = process.env.LOGTO_SPA_POST_LOGOUT_URI || "http://localhost:3100/login";
const corsOrigin = new URL(redirectUri).origin;
const emailConnectorEndpoint = process.env.LOGTO_EMAIL_CONNECTOR_ENDPOINT || "http://host.docker.internal:4318/logto-email";
const apiPermissionName = process.env.LOGTO_API_PERMISSION || "access";
const roleName = process.env.LOGTO_USER_ROLE || "nomi_user";

const DEFAULT_CHROME_EXIT_TIMEOUT_MS = 15000;
const DEFAULT_PROFILE_REMOVE_ATTEMPTS = 20;
const DEFAULT_PROFILE_REMOVE_RETRY_DELAY_MS = 100;

function chromeHasExited(chrome) {
  if (!chrome) return true;
  return (
    (chrome.exitCode !== null && chrome.exitCode !== undefined) ||
    (chrome.signalCode !== null && chrome.signalCode !== undefined)
  );
}

function createChromeExitError(code, message, cause) {
  const error = new Error(message, cause === undefined ? undefined : { cause });
  error.code = code;
  return error;
}

function createCleanupError(code, message, { cause, profileDir } = {}) {
  const error = new Error(message, cause === undefined ? undefined : { cause });
  error.name = "ProvisioningCleanupError";
  error.code = code;
  if (profileDir) {
    error.remainingProfileDir = profileDir;
  }
  return error;
}

export async function waitForChromeExit(chrome, timeoutMs = DEFAULT_CHROME_EXIT_TIMEOUT_MS) {
  if (!chrome || chromeHasExited(chrome)) return;
  await new Promise((resolveExit, rejectExit) => {
    let settled = false;
    let timer;
    const settle = (callback, value) => {
      if (settled) return;
      settled = true;
      clearTimeout(timer);
      chrome.removeListener?.("exit", onExit);
      chrome.removeListener?.("close", onClose);
      chrome.removeListener?.("error", onError);
      callback(value);
    };
    const settleIfExited = () => {
      if (!chromeHasExited(chrome)) return;
      settle(resolveExit);
    };
    const onExit = () => settleIfExited();
    const onClose = () => settleIfExited();
    const onError = (error) => {
      if (chromeHasExited(chrome)) {
        settle(resolveExit);
        return;
      }
      // A ChildProcess "error" event is not proof that the process exited.
      settle(
        rejectExit,
        createChromeExitError(
          "CHROME_EXIT_ERROR",
          "Chrome emitted an error before its process exit was confirmed",
          error,
        ),
      );
    };
    timer = setTimeout(() => {
      if (chromeHasExited(chrome)) {
        settle(resolveExit);
        return;
      }
      settle(
        rejectExit,
        createChromeExitError(
          "CHROME_EXIT_TIMEOUT",
          `Chrome process exit was not confirmed within ${timeoutMs}ms`,
        ),
      );
    }, Math.max(0, timeoutMs));
    chrome.once("exit", onExit);
    chrome.once("close", onClose);
    chrome.once("error", onError);
  });
  if (!chromeHasExited(chrome)) {
    throw createChromeExitError(
      "CHROME_EXIT_UNCONFIRMED",
      "Chrome process exit could not be confirmed",
    );
  }
}

export async function terminateChromeProcess(
  chrome,
  { timeoutMs = DEFAULT_CHROME_EXIT_TIMEOUT_MS } = {},
) {
  if (!chrome || chromeHasExited(chrome)) return;
  const exited = waitForChromeExit(chrome, timeoutMs);
  let killError;
  try {
    const signalled = chrome.kill("SIGKILL");
    if (signalled === false && !chromeHasExited(chrome)) {
      killError = createChromeExitError(
        "CHROME_SIGNAL_FAILED",
        "Failed to signal the Chrome process to terminate",
      );
    }
  } catch (error) {
    // The process may still be alive; only a confirmed exit counts as success.
    killError = error;
  }
  try {
    await exited;
  } catch (error) {
    if (killError !== undefined && error && typeof error === "object" && error.cause === undefined) {
      error.cause = killError;
    }
    throw error;
  }
  if (!chromeHasExited(chrome)) {
    throw createChromeExitError(
      "CHROME_EXIT_UNCONFIRMED",
      "Chrome process exit could not be confirmed",
      killError,
    );
  }
}

export async function removeProfileDirectory(
  profileDir,
  {
    attempts = DEFAULT_PROFILE_REMOVE_ATTEMPTS,
    retryDelayMs = DEFAULT_PROFILE_REMOVE_RETRY_DELAY_MS,
    removeImpl = rmSync,
  } = {},
) {
  if (!profileDir) return;
  let lastError;
  for (let attempt = 1; attempt <= attempts; attempt += 1) {
    try {
      removeImpl(profileDir, {
        recursive: true,
        force: true,
        maxRetries: 5,
        retryDelay: Math.max(1, Math.min(retryDelayMs, 100)),
      });
      return;
    } catch (error) {
      if (error && error.code === "ENOENT") return;
      lastError = error;
      if (attempt < attempts) {
        await sleep(retryDelayMs);
      }
    }
  }
  throw lastError;
}

export async function cleanupProvisioningSession({
  chrome,
  profileDir,
  exitTimeoutMs = DEFAULT_CHROME_EXIT_TIMEOUT_MS,
  removeOptions = {},
} = {}) {
  try {
    await terminateChromeProcess(chrome, { timeoutMs: exitTimeoutMs });
  } catch (terminationError) {
    // Never delete the temporary profile while Chrome may still be running
    // with the Admin Console session and Management API token.
    throw createCleanupError(
      "CHROME_TERMINATION_UNCONFIRMED",
      `Chrome termination could not be confirmed; temporary Logto provisioning profile was not removed and remains at ${profileDir}`,
      { cause: terminationError, profileDir },
    );
  }
  if (!chromeHasExited(chrome)) {
    throw createCleanupError(
      "CHROME_TERMINATION_UNCONFIRMED",
      `Chrome termination could not be confirmed; temporary Logto provisioning profile was not removed and remains at ${profileDir}`,
      { profileDir },
    );
  }
  try {
    await removeProfileDirectory(profileDir, removeOptions);
  } catch (removalError) {
    throw createCleanupError(
      "PROFILE_REMOVAL_FAILED",
      `Failed to remove temporary Logto provisioning profile at ${profileDir}`,
      { cause: removalError, profileDir },
    );
  }
}

export async function runProvisioningSession({
  profileDir,
  chrome,
  provision,
  cleanup = cleanupProvisioningSession,
}) {
  let failure;
  try {
    return await provision({ profileDir, chrome });
  } catch (error) {
    failure = error;
    throw error;
  } finally {
    try {
      await cleanup({ chrome, profileDir });
    } catch (cleanupError) {
      if (failure) {
        throw new AggregateError(
          [failure, cleanupError],
          "Logto provisioning failed and temporary profile cleanup failed",
        );
      }
      throw cleanupError;
    }
  }
}

export async function launchProvisioning({
  spawnChrome = spawn,
  createProfileDir = () => mkdtempSync(join(tmpdir(), "logto-provision-")),
  provision = ({ profileDir: activeProfileDir }) => main(activeProfileDir),
  cleanup = cleanupProvisioningSession,
} = {}) {
  const profileDir = createProfileDir();
  let chrome;
  try {
    chrome = spawnChrome(chromePath, [
      "--headless=new",
      "--disable-gpu",
      "--no-first-run",
      "--no-default-browser-check",
      "--remote-debugging-port=0",
      `--user-data-dir=${profileDir}`,
    ], { stdio: "ignore" });
  } catch (error) {
    let cleanupError;
    try {
      await removeProfileDirectory(profileDir);
    } catch (failure) {
      cleanupError = failure;
    }
    if (cleanupError) {
      throw new AggregateError(
        [error, cleanupError],
        "Failed to launch Chrome and remove the temporary Logto provisioning profile",
      );
    }
    throw error;
  }
  return runProvisioningSession({
    profileDir,
    chrome,
    provision,
    cleanup,
  });
}

class CDP {
  constructor(url) { this.ws = new WebSocket(url); this.id = 0; this.pending = new Map(); this.events = []; }
  async open() {
    await new Promise((resolve, reject) => { this.ws.onopen = resolve; this.ws.onerror = reject; });
    this.ws.onmessage = (event) => {
      const msg = JSON.parse(event.data);
      if (!msg.id) { if (msg.method) this.events.push(msg); return; }
      const pending = this.pending.get(msg.id);
      if (!pending) return;
      this.pending.delete(msg.id);
      if (msg.error) pending.reject(new Error(JSON.stringify(msg.error)));
      else pending.resolve(msg.result);
    };
  }
  send(method, params = {}) {
    return new Promise((resolve, reject) => {
      const id = ++this.id;
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
    });
  }
  async evaluate(expression) {
    const result = await this.send("Runtime.evaluate", { expression, awaitPromise: true, returnByValue: true });
    if (result.exceptionDetails) throw new Error(JSON.stringify(result.exceptionDetails));
    return result.result.value;
  }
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
    await sleep(250);
  }
  throw new Error(`Timed out waiting for ${label}: ${String(last)}`);
}

function setInput(selector, value) {
  return `(() => {
    const input = document.querySelector(${JSON.stringify(selector)});
    if (!input) return false;
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, ${JSON.stringify(value)});
    input.dispatchEvent(new Event("input", {bubbles:true}));
    input.dispatchEvent(new Event("change", {bubbles:true}));
    return true;
  })()`;
}

function clickSubmit() {
  return `(() => {
    const buttons = Array.from(document.querySelectorAll('button[type=submit], button'));
    const target = buttons.find((item) => item.type === 'submit' && !item.disabled)
      || buttons.find((item) => ['登录','注册','下一步','继续','Sign in','Continue','Create account'].some((label) => item.innerText.trim() === label) && !item.disabled);
    if (!target) return false;
    target.click();
    return true;
  })()`;
}

async function signInOrRegister(cdp) {
  await cdp.send("Page.navigate", { url: `${adminEndpoint}/console` });
  const state = await waitFor(async () => {
    const signIn = await cdp.evaluate("Boolean(document.querySelector('input[name=identifier]'))");
    const welcome = await cdp.evaluate("document.body.innerText.includes('Create account')");
    const dashboard = await cdp.evaluate("location.pathname.startsWith('/console') && !document.querySelector('input[name=identifier]') && document.body.innerText.length > 200");
    return signIn ? "signin" : welcome ? "welcome" : dashboard ? "dashboard" : false;
  }, "console landing state");
  if (state === "dashboard") return;
  if (state === "welcome") {
    await cdp.evaluate("(() => { const b = Array.from(document.querySelectorAll('button,a')).find((item) => item.innerText.includes('Create account')); b?.click(); return true; })()");
    await waitFor(() => cdp.evaluate("location.pathname.includes('/register')"), "register page");
    await cdp.evaluate(setInput("input[name=identifier]", adminUsername));
    await cdp.evaluate(clickSubmit());
    await waitFor(() => cdp.evaluate("Boolean(document.querySelector('input[name=newPassword]'))"), "password fields");
    await cdp.evaluate(setInput("input[name=newPassword]", adminPassword));
    await cdp.evaluate(setInput("input[name=confirmPassword]", adminPassword));
    await cdp.evaluate(clickSubmit());
  } else {
    await waitFor(() => cdp.evaluate("Boolean(document.querySelector('input[name=identifier]'))"), "identifier field");
    await cdp.evaluate(setInput("input[name=identifier]", adminUsername));
    await cdp.evaluate(clickSubmit());
    await waitFor(() => cdp.evaluate("Boolean(document.querySelector('input[name=password]'))"), "password field");
    await cdp.evaluate(setInput("input[name=password]", adminPassword));
    await cdp.evaluate(clickSubmit());
  }
  await waitFor(() => cdp.evaluate("location.pathname.startsWith('/console') && Boolean(localStorage.getItem('logto:admin-console:refreshToken'))"), "console session");
}

async function clickByText(cdp, text) {
  return cdp.evaluate(`(() => {
    const target = ${JSON.stringify(text)};
    const elements = Array.from(document.querySelectorAll('button,a,[role=button]'));
    const element = elements.filter((item) => (item.innerText || '').trim() === target).pop();
    if (!element) return false;
    element.click();
    return true;
  })()`);
}

async function fillInput(cdp, name, value) {
  const filled = await cdp.evaluate(setInput(`input[name="${name}"]`, value));
  if (!filled) throw new Error(`input[name="${name}"] not found`);
}

async function ensureApiResource(cdp) {
  await cdp.send("Page.navigate", { url: `${adminEndpoint}/console/api-resources` });
  await waitFor(() => cdp.evaluate("document.body.innerText.includes('Create API resource')"), "api resources page");
  const exists = await cdp.evaluate(`document.body.innerText.includes(${JSON.stringify(resourceIndicator)})`);
  if (exists) {
    console.log(`API resource already present: ${resourceIndicator}`);
    return;
  }
  if (!(await clickByText(cdp, "Create API resource"))) throw new Error("Create API resource button not found");
  await waitFor(() => cdp.evaluate("Boolean(document.querySelector('input[name=indicator]'))"), "api resource form");
  await fillInput(cdp, "name", resourceName);
  await fillInput(cdp, "indicator", resourceIndicator);
  await sleep(200);
  if (!(await clickByText(cdp, "Create API resource"))) throw new Error("api resource submit button not found");
  await waitFor(() => cdp.evaluate(`document.body.innerText.includes(${JSON.stringify(resourceIndicator)})`), "api resource created");
  console.log(`Created API resource: ${resourceIndicator}`);
}

async function ensureApiAccessTokenClaims(cdp) {
  // The console's Logto SDK stores its Management API access token map in
  // localStorage under `logto:<appId>:accessToken`. Navigating to the API
  // resources page makes the console call the Management API and populate it.
  await cdp.send("Page.navigate", { url: `${adminEndpoint}/console/api-resources` });
  await waitFor(
    () => cdp.evaluate(`document.body.textContent.includes(${JSON.stringify(resourceName)})`),
    "api resources list before custom claims",
    40000,
  );
  const managementToken = await waitFor(async () => {
    const raw = await cdp.evaluate("localStorage.getItem('logto:admin-console:accessToken')");
    if (!raw) return false;
    try {
      const map = JSON.parse(raw);
      const entry = Object.entries(map).find(
        ([key]) => key.includes("@https://default.logto.app/api"),
      );
      const value = entry?.[1];
      const token = typeof value === "string" ? value : value?.token;
      return typeof token === "string" && token.length > 0 ? token : false;
    } catch {
      return false;
    }
  }, "console Management API access token", 20000);

  const payload = {
    script: NOMI_ACCESS_TOKEN_CLAIMS_SCRIPT,
    blockIssuanceOnError: true,
  };
  const headers = {
    Authorization: `Bearer ${managementToken}`,
    "Content-Type": "application/json",
  };
  const put = await fetch(`${endpoint}/api/configs/jwt-customizer/access-token`, {
    method: "PUT",
    headers,
    body: JSON.stringify(payload),
  });
  if (!put.ok) {
    throw new Error(
      `failed to configure API access-token custom claims: HTTP ${put.status} ${await put.text()}`,
    );
  }
  const saved = await put.json();
  if (saved?.script !== payload.script || saved?.blockIssuanceOnError !== true) {
    throw new Error("API access-token custom claims response did not match the requested script");
  }

  const verify = await fetch(`${endpoint}/api/configs/jwt-customizer/access-token`, {
    headers: { Authorization: `Bearer ${managementToken}` },
  });
  if (!verify.ok) {
    throw new Error(
      `failed to read back API access-token custom claims: HTTP ${verify.status} ${await verify.text()}`,
    );
  }
  const persisted = await verify.json();
  if (persisted?.script !== payload.script || persisted?.blockIssuanceOnError !== true) {
    throw new Error("API access-token custom claims did not persist");
  }
  console.log(
    "Configured API access-token Custom JWT claims: email, email_verified, name (block issuance on error)",
  );
}

async function createApplication(cdp) {
  await cdp.send("Page.navigate", { url: `${adminEndpoint}/console/applications` });
  await waitFor(() => cdp.evaluate("document.body.innerText.includes('My apps')"), "applications page");
  await sleep(1200);
  const existing = await cdp.evaluate(`(() => {
    const name = ${JSON.stringify(appName)};
    const anchor = Array.from(document.querySelectorAll('a[href^="/console/applications/"]'))
      .find((item) => (item.innerText || '').includes(name));
    if (!anchor) return null;
    return anchor.getAttribute('href');
  })()`);
  if (existing) {
    const appId = existing.split("/").pop();
    console.log(`SPA application already present: ${appId}`);
    return appId;
  }

  await cdp.send("Page.navigate", { url: `${adminEndpoint}/console/applications/create` });
  await waitFor(() => cdp.evaluate("document.body.innerText.includes('Start building')"), "application guide page");
  const clicked = await cdp.evaluate(`(() => {
    const blocks = Array.from(document.querySelectorAll('div,section,li,article'))
      .filter((block) => block.innerText && block.innerText.startsWith('Vanilla JS'))
      .filter((block) => Array.from(block.querySelectorAll('button,a')).some((el) => (el.innerText || '').trim() === 'Start building'))
      .sort((a, b) => a.innerText.length - b.innerText.length);
    if (!blocks.length) return false;
    const button = Array.from(blocks[0].querySelectorAll('button,a')).find((el) => (el.innerText || '').trim() === 'Start building');
    button.click();
    return true;
  })()`);
  if (!clicked) throw new Error("SPA Vanilla JS guide card not found");
  await waitFor(() => cdp.evaluate("Boolean(document.querySelector('input[name=name]'))"), "application form");
  const type = await cdp.evaluate("document.querySelector('input[name=type]')?.value || ''");
  if (type.toLowerCase() !== "spa") throw new Error(`expected SPA application, guide produced type=${type}`);
  await fillInput(cdp, "name", appName);
  await fillInput(cdp, "description", "NOMI Next.js frontend (development)");
  await sleep(200);
  if (!(await clickByText(cdp, "Create application"))) throw new Error("Create application button not found");
  const appId = await waitFor(async () => {
    const path = await cdp.evaluate("location.pathname");
    const match = path.match(/^\/console\/applications\/([^/]+)(\/|$)/);
    return match && match[1] !== "create" ? match[1] : false;
  }, "application detail page");
  console.log(`Created SPA application: ${appId}`);
  return appId;
}

async function ensureEmailConnector(cdp) {
  await cdp.send("Page.navigate", { url: `${adminEndpoint}/console/connectors/passwordless` });
  await waitFor(() => cdp.evaluate("document.body.innerText.includes('Email and SMS connectors')"), "connectors page");
  await sleep(1200);
  const configured = await cdp.evaluate("/HTTP Email/i.test(document.body.textContent || '')");
  if (configured) {
    console.log("Email connector already present: HTTP Email");
    return;
  }
  await cdp.send("Page.navigate", { url: `${adminEndpoint}/console/connectors/passwordless/create/Email` });
  await waitFor(() => cdp.evaluate("Boolean(document.querySelector('input[type=radio][value=http-email]'))"), "email connector list");
  await cdp.evaluate("(() => { const input = document.querySelector('input[type=radio][value=http-email]'); (input.closest('[role=radio]') || input).click(); return true; })()");
  await sleep(600);
  if (!(await clickByText(cdp, "Next"))) throw new Error("Next button not found on connector list");
  await waitFor(() => cdp.evaluate("Boolean(document.querySelector('input[name=\"formConfig.endpoint\"]'))"), "http email connector form");
  await fillInput(cdp, "formConfig.endpoint", emailConnectorEndpoint);
  const authorization = process.env.LOGTO_EMAIL_CONNECTOR_AUTHORIZATION;
  if (authorization) await fillInput(cdp, "formConfig.authorization", authorization);
  await sleep(300);
  if (!(await clickByText(cdp, "Save and Done"))) throw new Error("Save and Done button not found");
  await waitFor(() => cdp.evaluate("!location.pathname.includes('/guide/http-email')"), "connector saved");
  await sleep(1200);
  const active = await cdp.evaluate("/HTTP Email/i.test(document.body.textContent || '')");
  if (!active) throw new Error("email connector was not activated");
  console.log(`Configured email connector: HTTP Email -> ${emailConnectorEndpoint}`);
}

async function ensureDefaultApiResource(cdp) {
  await cdp.send("Page.navigate", { url: `${adminEndpoint}/console/api-resources` });
  await waitFor(() => cdp.evaluate(`document.body.textContent.includes(${JSON.stringify(resourceName)})`), "api resources list");
  await sleep(1000);
  const clicked = await cdp.evaluate(`(() => {
    const name = ${JSON.stringify(resourceName)};
    const candidates = Array.from(document.querySelectorAll('tr,div,li'))
      .filter((element) => (element.innerText || '').includes(name) && element.innerText.length < 160)
      .sort((a, b) => a.innerText.length - b.innerText.length);
    if (!candidates.length) return false;
    candidates[0].click();
    return true;
  })()`);
  if (!clicked) throw new Error("API resource row not found");
  await waitFor(() => cdp.evaluate("location.pathname.includes('/api-resources/')"), "api resource detail");
  const resourceId = (await cdp.evaluate("location.pathname")).match(/\/api-resources\/([^/]+)/)?.[1];
  if (!resourceId) throw new Error("API resource id not found in URL");

  await cdp.send("Page.navigate", { url: `${adminEndpoint}/console/api-resources/${resourceId}/general` });
  await waitFor(() => cdp.evaluate("Boolean(document.querySelector('input[name=isDefault]'))"), "api resource general settings", 40000);
  await sleep(800);
  const alreadyDefault = await cdp.evaluate("document.querySelector('input[name=isDefault]')?.checked === true");
  if (!alreadyDefault) {
    await cdp.evaluate(`(() => {
      const input = document.querySelector('input[name=isDefault]');
      if (!input.checked) input.click();
      return input.checked;
    })()`);
    await sleep(400);
    if (!(await clickByText(cdp, "Save changes"))) throw new Error("save default API setting button not found");
    await sleep(1500);
  }
  await cdp.send("Page.reload", { ignoreCache: true });
  await waitFor(() => cdp.evaluate("Boolean(document.querySelector('input[name=isDefault]'))"), "api resource settings reload", 40000);
  await sleep(800);
  const isDefault = await cdp.evaluate("document.querySelector('input[name=isDefault]')?.checked === true");
  if (!isDefault) throw new Error("NOMI API resource is not the default API; Logto will issue opaque access tokens");
  console.log(`API resource is the default API (JWT access tokens): ${resourceIndicator}`);
  return resourceId;
}

async function ensureApiPermission(cdp, resourceId) {
  await cdp.send("Page.navigate", { url: `${adminEndpoint}/console/api-resources/${resourceId}/permissions` });
  await waitFor(() => cdp.evaluate("document.body.textContent.includes('Permissions')"), "resource permissions page");
  await sleep(1000);
  const exists = await cdp.evaluate(`(() => {
    const name = ${JSON.stringify(apiPermissionName)};
    return Array.from(document.querySelectorAll('td,div'))
      .some((element) => (element.innerText || '').trim() === name);
  })()`);
  if (exists) {
    console.log(`API permission already present: ${apiPermissionName}`);
    return;
  }
  if (!(await clickByText(cdp, "Create permission"))) throw new Error("create permission button not found");
  await waitFor(() => cdp.evaluate("Boolean(document.querySelector('input[name=name]'))"), "permission form");
  await fillInput(cdp, "name", apiPermissionName);
  await fillInput(cdp, "description", "Access the NOMI API");
  await sleep(300);
  if (!(await clickByText(cdp, "Create permission"))) throw new Error("permission submit button not found");
  await waitFor(() => cdp.evaluate(`/\\b${apiPermissionName}\\b/.test(document.body.textContent || '')`), "permission created");
  console.log(`Created API permission: ${apiPermissionName}`);
}

async function roleHref(cdp) {
  return cdp.evaluate(`(() => {
    const name = ${JSON.stringify(roleName)};
    const link = Array.from(document.querySelectorAll('a[href^="/console/roles/"]')).find((item) => (item.innerText || '').includes(name));
    return link?.getAttribute('href') || null;
  })()`);
}

async function ensureRole(cdp) {
  await cdp.send("Page.navigate", { url: `${adminEndpoint}/console/roles` });
  await waitFor(() => cdp.evaluate("document.body.textContent.includes('Create role')"), "roles page");
  await sleep(1000);
  let href = await roleHref(cdp);
  if (!href) {
    await cdp.send("Page.navigate", { url: `${adminEndpoint}/console/roles/create` });
    await waitFor(() => cdp.evaluate("Boolean(document.querySelector('input[name=name]'))"), "role form");
    await fillInput(cdp, "name", roleName);
    await fillInput(cdp, "description", "NOMI API user");
    await sleep(300);
    if (!(await clickByText(cdp, "Create role"))) throw new Error("create role button not found");
    await waitFor(
      async () => {
        const path = await cdp.evaluate("location.pathname");
        const onRolePage =
          path === "/console/roles" ||
          (/^\/console\/roles\/[^/]+/.test(path) && !path.endsWith("/create"));
        const skipVisible = await cdp.evaluate(
          "Array.from(document.querySelectorAll('button')).some((item) => (item.innerText || '').trim() === 'Skip for now')",
        );
        return onRolePage || skipVisible;
      },
      "role created",
    );
    await sleep(1500);
    const skip = await cdp.evaluate(`(() => {
      const button = Array.from(document.querySelectorAll('button')).find((item) => (item.innerText || '').trim() === 'Skip for now');
      if (!button) return false;
      button.click();
      return true;
    })()`);
    if (skip) await sleep(1500);
    await cdp.send("Page.navigate", { url: `${adminEndpoint}/console/roles` });
    await sleep(1500);
    href = await roleHref(cdp);
    if (!href) throw new Error("created role was not found in the role list");
    console.log(`Created role: ${roleName}`);
  } else {
    console.log(`Role already present: ${roleName}`);
  }

  // The default role makes every newly registered NOMI user inherit the API
  // scope, so a fresh Logto account can obtain a JWT for the NOMI API.
  await cdp.send("Page.navigate", { url: `${adminEndpoint}${href}/general` });
  await waitFor(() => cdp.evaluate("Boolean(document.querySelector('input[name=isDefault]'))"), "role general settings", 40000);
  await sleep(800);
  const isDefault = await cdp.evaluate("document.querySelector('input[name=isDefault]')?.checked === true");
  if (!isDefault) {
    await cdp.evaluate("(() => { const input = document.querySelector('input[name=isDefault]'); if (!input.checked) input.click(); return input.checked; })()");
    await sleep(300);
    if (!(await clickByText(cdp, "Save changes"))) throw new Error("role save button not found");
    await sleep(1500);
  }

  await cdp.send("Page.navigate", { url: `${adminEndpoint}${href}/permissions` });
  await waitFor(() => cdp.evaluate("document.body.textContent.includes('Assign permissions')"), "role permissions page", 40000);
  await sleep(1000);
  const hasPermission = await cdp.evaluate(`(() => {
    const name = ${JSON.stringify(apiPermissionName)};
    return Array.from(document.querySelectorAll('td,div'))
      .some((element) => (element.innerText || '').trim() === name);
  })()`);
  if (!hasPermission) {
    if (!(await clickByText(cdp, "Assign permissions"))) throw new Error("assign permissions button not found");
    await waitFor(() => cdp.evaluate("document.body.textContent.includes('permissions added') || Array.from(document.querySelectorAll('input[type=checkbox]')).length > 0"), "permission picker");
    await sleep(800);
    const selected = await cdp.evaluate(`(() => {
      const name = ${JSON.stringify(apiPermissionName)};
      const label = Array.from(document.querySelectorAll('[role=button]'))
        .find((element) => (element.innerText || '').trim() === name);
      if (!label) return false;
      let container = label.parentElement;
      while (container && !container.querySelector('[role=checkbox]')) container = container.parentElement;
      const checkbox = container?.querySelector('[role=checkbox]');
      if (!checkbox) return false;
      if (checkbox.getAttribute('aria-checked') !== 'true') checkbox.click();
      return true;
    })()`);
    if (!selected) throw new Error(`permission ${apiPermissionName} was not selectable`);
    await sleep(500);
    const assigned = await cdp.evaluate(`(() => {
      const buttons = Array.from(document.querySelectorAll('button')).filter((item) => (item.innerText || '').trim() === 'Assign permissions' && !item.disabled);
      const button = buttons[buttons.length - 1];
      if (!button) return false;
      button.click();
      return true;
    })()`);
    if (!assigned) throw new Error("permission assign submit button not found");
    await sleep(2000);
    await cdp.send("Page.reload", { ignoreCache: true });
    await waitFor(() => cdp.evaluate("document.body.textContent.includes('Assign permissions')"), "role permissions reload", 40000);
    await sleep(1000);
    const persisted = await cdp.evaluate(`(() => {
      const name = ${JSON.stringify(apiPermissionName)};
      return Array.from(document.querySelectorAll('td,div'))
        .some((element) => (element.innerText || '').trim() === name);
    })()`);
    if (!persisted) throw new Error("role permission did not persist");
    console.log(`Assigned API permission ${apiPermissionName} to role ${roleName}`);
  }
}

async function main(profileDir) {
  let devtoolsPort;
  for (let i = 0; i < 100; i++) {
    const file = join(profileDir, "DevToolsActivePort");
    if (existsSync(file)) {
      devtoolsPort = Number(readFileSync(file, "utf8").trim().split(/\r?\n/)[0]);
      break;
    }
    await sleep(200);
  }
  const targets = await (await fetch(`http://127.0.0.1:${devtoolsPort}/json/list`)).json();
  const page = targets.find((item) => item.type === "page");
  const cdp = new CDP(page.webSocketDebuggerUrl);
  await cdp.open();
  await cdp.send("Page.enable");
  await cdp.send("Runtime.enable");

  await signInOrRegister(cdp);
  if (process.env.LOGTO_PROBE_APP) {
    const probePath = process.env.LOGTO_PROBE_APP.startsWith("/") ? process.env.LOGTO_PROBE_APP : `/${process.env.LOGTO_PROBE_APP}`;
    await cdp.send("Page.navigate", { url: `${adminEndpoint}${probePath}` });
    await sleep(4000);
    if (process.env.LOGTO_PROBE_RADIO) {
      console.log("RADIO", await cdp.evaluate(`(() => {
        const input = document.querySelector('input[type=radio][value=${JSON.stringify(process.env.LOGTO_PROBE_RADIO)}]');
        if (!input) return 'not found';
        (input.closest('[role=radio]') || input).click();
        return 'clicked';
      })()`));
      await sleep(800);
      console.log("NEXT", await cdp.evaluate(`(() => {
        const button = Array.from(document.querySelectorAll('button')).find((el) => (el.innerText || '').trim() === 'Next' && !el.disabled);
        if (!button) return 'not found';
        button.click();
        return 'clicked';
      })()`));
      await sleep(3000);
    }
    if (process.env.LOGTO_PROBE_CLICK) {
      console.log("CLICK", await cdp.evaluate(`(() => {
        const target = ${JSON.stringify(process.env.LOGTO_PROBE_CLICK)};
        const matching = Array.from(document.querySelectorAll('button,a,[role=button]')).filter((el) => (el.innerText || '').trim() === target);
        const el = matching[Number(${JSON.stringify(process.env.LOGTO_PROBE_INDEX || "0")})] || matching[0];
        if (!el) return 'not found';
        el.click();
        return 'clicked';
      })()`));
      await sleep(3000);
    }
    console.log("URL", await cdp.evaluate("location.href"));
    if (process.env.LOGTO_PROBE_JS) {
      console.log("JS", await cdp.evaluate(process.env.LOGTO_PROBE_JS));
    }
    console.log("TEXT", (await cdp.evaluate("document.body.innerText")).slice(0, 3000));
    console.log("INPUTS", await cdp.evaluate("JSON.stringify(Array.from(document.querySelectorAll('input,textarea')).map((i) => ({tag:i.tagName, name:i.name, type:i.type, placeholder:i.placeholder, value:i.value, aria:i.getAttribute('aria-label')})))"));
    console.log("BUTTONS", await cdp.evaluate("JSON.stringify(Array.from(document.querySelectorAll('button,a,[role=tab]')).map((b) => (b.innerText||'').trim()).filter(Boolean).slice(0,80))"));
    cdp.ws.close();
    return;
  }
  if (process.env.LOGTO_PROBE_CREATE) {    await cdp.send("Page.navigate", { url: `${adminEndpoint}/console/applications/create` });
    await sleep(4000);
    console.log("CARDS", await cdp.evaluate(`JSON.stringify(Array.from(document.querySelectorAll('div,section,li,article'))
      .filter((block) => Array.from(block.querySelectorAll('button,a')).some((el) => (el.innerText || '').trim() === 'Start building'))
      .map((block) => block.innerText.replace(/\\n/g, ' | ').slice(0, 120))
      .filter((text, index, all) => all.indexOf(text) === index)
      .slice(-80))`));
    cdp.ws.close();
    return;
  }
  if (process.env.LOGTO_PROBE_ONLY) {
    await ensureApiResource(cdp);
    const appId = await createApplication(cdp);
    await sleep(3000);
    console.log("URL", await cdp.evaluate("location.href"));
    console.log("TEXT", (await cdp.evaluate("document.body.innerText")).slice(0, 4000));
    console.log("INPUTS", await cdp.evaluate("JSON.stringify(Array.from(document.querySelectorAll('input,textarea')).map((i) => ({tag:i.tagName, name:i.name, type:i.type, placeholder:i.placeholder, value:i.value, aria:i.getAttribute('aria-label')})))"));
    console.log("BUTTONS", await cdp.evaluate("JSON.stringify(Array.from(document.querySelectorAll('button,a,[role=tab]')).map((b) => (b.innerText||'').trim()).filter(Boolean).slice(0,80))"));
    cdp.ws.close();
    return;
  }

  await ensureApiResource(cdp);
  const resourceId = await ensureDefaultApiResource(cdp);
  await ensureApiPermission(cdp, resourceId);
  await ensureApiAccessTokenClaims(cdp);
  const appId = await createApplication(cdp);
  await configureApplication(cdp, appId);
  await ensureEmailConnector(cdp);
  await ensureRole(cdp);

  const discovery = await (await fetch(`${endpoint}/oidc/.well-known/openid-configuration`)).json();
  console.log(JSON.stringify({
    issuer: discovery.issuer,
    apiResourceIndicator: resourceIndicator,
    spaClientId: appId,
    redirectUri,
    postLogoutRedirectUri,
    corsOrigin,
    tokenEndpoint: discovery.token_endpoint,
    endSessionEndpoint: discovery.end_session_endpoint,
    jwksUri: discovery.jwks_uri,
    idTokenSigningAlgValuesSupported: discovery.id_token_signing_alg_values_supported,
  }, null, 2));
  cdp.ws.close();
}

async function configureApplication(cdp, appId) {
  await cdp.send("Page.navigate", { url: `${adminEndpoint}/console/applications/${appId}/settings` });
  await waitFor(() => cdp.evaluate("Boolean(document.querySelector('input[placeholder=\"https://your.website.com/app\"]'))"), "application settings page", 40000);
  await sleep(800);
  await cdp.evaluate(setInput('input[placeholder="https://your.website.com/app"]', redirectUri));
  await cdp.evaluate(setInput('input[placeholder="https://your.website.com/home"]', postLogoutRedirectUri));
  await cdp.evaluate(setInput('input[placeholder="https://your.website.com"]', corsOrigin));
  await sleep(400);

  // Let the single-page application receive rotating refresh tokens so the
  // BFF can renew an expired access token without a full login round-trip.
  const refreshEnabled = await cdp.evaluate(`(() => {
    const input = document.querySelector('input[name="customClientMetadata.alwaysIssueRefreshToken"]');
    if (!input) return "missing";
    if (!input.checked) input.click();
    return input.checked ? "enabled" : "disabled";
  })()`);
  if (refreshEnabled !== "enabled") {
    throw new Error(`could not enable refresh tokens on the application (${refreshEnabled})`);
  }

  const savedCount = await cdp.evaluate(`(() => {
    const buttons = Array.from(document.querySelectorAll('button')).filter((item) => (item.innerText || '').trim() === 'Save changes' && !item.disabled);
    for (const button of buttons) button.click();
    return buttons.length;
  })()`);
  console.log(`Clicked ${savedCount} save button(s) on application settings`);
  await sleep(2500);

  await cdp.send("Page.reload", { ignoreCache: true });
  await waitFor(() => cdp.evaluate("Boolean(document.querySelector('input[placeholder=\"https://your.website.com/app\"]'))"), "application settings reload", 40000);
  await sleep(1200);
  const values = await cdp.evaluate(`({
    redirectUris: document.querySelector('input[placeholder="https://your.website.com/app"]')?.value,
    postLogoutRedirectUris: document.querySelector('input[placeholder="https://your.website.com/home"]')?.value,
    corsAllowedOrigins: document.querySelector('input[placeholder="https://your.website.com"]')?.value,
    alwaysIssueRefreshToken: document.querySelector('input[name="customClientMetadata.alwaysIssueRefreshToken"]')?.checked,
  })`);
  if (values.redirectUris !== redirectUri || values.postLogoutRedirectUris !== postLogoutRedirectUri || values.corsAllowedOrigins !== corsOrigin) {
    throw new Error(`application settings did not persist: ${JSON.stringify(values)}`);
  }
  if (values.alwaysIssueRefreshToken !== true) {
    throw new Error(`refresh token setting did not persist: ${JSON.stringify(values)}`);
  }
  console.log(`Configured application redirect URI: ${redirectUri}`);
  console.log(`Configured application post sign-out URI: ${postLogoutRedirectUri}`);
  console.log(`Configured application CORS origin: ${corsOrigin}`);
}

function describeProvisioningError(error) {
  if (error instanceof AggregateError) {
    const nested = Array.from(error.errors ?? [], describeProvisioningError).filter(Boolean);
    return nested.length > 0 ? `${error.message}: ${nested.join("; ")}` : error.message;
  }
  if (error && typeof error === "object") {
    const code = typeof error.code === "string" && error.code ? `${error.code}: ` : "";
    const message = typeof error.message === "string" ? error.message : String(error);
    return `${code}${message}`;
  }
  return String(error);
}

const invokedDirectly = Boolean(process.argv[1]) && import.meta.url === pathToFileURL(resolve(process.argv[1])).href;
if (invokedDirectly) {
  if (!adminPassword) throw new Error("LOGTO_ADMIN_PASSWORD is required");
  try {
    await launchProvisioning();
  } catch (error) {
    // Report only the sanitized message/code and remaining profile location;
    // never print profile contents, cookies, tokens or credentials.
    console.error(describeProvisioningError(error));
    process.exitCode = 1;
  }
}
