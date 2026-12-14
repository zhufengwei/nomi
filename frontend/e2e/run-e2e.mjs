// Real-Chromium end-to-end test for the NOMI platform operations console.
//
// It starts a disposable test OIDC provider, the real FastAPI backend (against
// an isolated development database), the production Next.js build, and Chrome
// over the DevTools Protocol. It then verifies:
//   1. platform admin can sign in and see real API data;
//   2. a review action is persisted and audited;
//   3. audit records are queryable and cannot be deleted;
//   4. enterprise Owner and Admin are denied by the API and the UI;
//   5. the console remains usable at a mobile viewport.
//
// No password handling, no mock business data: the backend, JWKS verification,
// PostgreSQL authorization and audit writes are real.
import { spawn, spawnSync } from "node:child_process";
import { existsSync, mkdirSync, rmSync, writeFileSync } from "node:fs";
import net from "node:net";
import { tmpdir } from "node:os";
import path from "node:path";
import { fileURLToPath } from "node:url";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const FRONTEND_DIR = path.resolve(__dirname, "..");
const REPO_ROOT = path.resolve(FRONTEND_DIR, "..");
const BACKEND_DIR = path.join(REPO_ROOT, "backend");

const FRONTEND_PORT = Number(process.env.E2E_FRONTEND_PORT || 3117);
const BACKEND_PORT = Number(process.env.E2E_BACKEND_PORT || 8011);
const IDP_PORT = Number(process.env.E2E_IDP_PORT || 18111);
const CHROME_PORT = Number(process.env.E2E_CHROME_PORT || 9333);
const BASE = `http://127.0.0.1:${FRONTEND_PORT}`;
const API = `http://127.0.0.1:${BACKEND_PORT}`;
const IDP = `http://127.0.0.1:${IDP_PORT}`;
const DATABASE_URL =
  process.env.NOMI_E2E_DATABASE_URL ||
  "postgresql+asyncpg://gnb:ci_local_password@127.0.0.1:5437/nomi_platform_admin_e2e";
const RUN = Date.now().toString(36);
const ARTIFACT_DIR = path.join(__dirname, "artifacts", RUN);
const PYTHON =
  process.env.NOMI_E2E_PYTHON ||
  (process.platform === "win32"
    ? path.join(BACKEND_DIR, ".venv", "Scripts", "python.exe")
    : path.join(BACKEND_DIR, ".venv", "bin", "python"));

const IDENTITIES = [
  {
    key: "platform-admin",
    sub: `pa-admin-${RUN}`,
    email: `pa-admin-${RUN}@example.test`,
    name: "平台管理员 E2E",
    label: "平台管理员（E2E）",
  },
  {
    key: "enterprise-owner",
    sub: `pa-owner-${RUN}`,
    email: `pa-owner-${RUN}@example.test`,
    name: "企业 Owner E2E",
    label: "企业 Owner（E2E）",
  },
  {
    key: "enterprise-admin",
    sub: `pa-ent-admin-${RUN}`,
    email: `pa-ent-admin-${RUN}@example.test`,
    name: "企业 Admin E2E",
    label: "企业 Admin（E2E）",
  },
];

const children = [];
const results = [];
const logs = [];
let seed = null;
let cdp = null;

function log(message) {
  console.log(message);
  logs.push(message);
}

function record(name, ok, detail) {
  results.push({ name, ok, detail });
  log(`${ok ? "PASS" : "FAIL"}  ${name}${detail ? ` — ${detail}` : ""}`);
}

function failPrecondition(message) {
  console.error(`PRECONDITION: ${message}`);
  cleanup();
  process.exit(2);
}

function chromePath() {
  const candidates = [
    process.env.CHROME_PATH,
    "C:/Program Files/Google/Chrome/Application/chrome.exe",
    "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe",
    "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
    "C:/Program Files/Microsoft/Edge/Application/msedge.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
  ].filter(Boolean);
  return candidates.find((candidate) => existsSync(candidate));
}

function wait(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function waitForHttp(url, timeoutMs = 60000, label = url) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      const response = await fetch(url, { cache: "no-store" });
      if (response.status < 500) return response;
    } catch {
      // not ready yet
    }
    await wait(300);
  }
  throw new Error(`Timed out waiting for ${label}`);
}

async function portFree(port) {
  return await new Promise((resolve) => {
    const server = net.createServer();
    server.once("error", () => resolve(false));
    server.once("listening", () => server.close(() => resolve(true)));
    server.listen(port, "127.0.0.1");
  });
}

function startProcess(command, args, options) {
  const child = spawn(command, args, {
    stdio: ["ignore", "pipe", "pipe"],
    windowsHide: true,
    ...options,
  });
  children.push(child);
  const capture = (stream, prefix) => {
    stream.setEncoding("utf8");
    stream.on("data", (chunk) => {
      for (const line of chunk.split(/\r?\n/)) {
        if (line.trim()) log(`[${prefix}] ${line}`);
      }
    });
  };
  capture(child.stdout, path.basename(command));
  capture(child.stderr, path.basename(command));
  return child;
}

function stopChild(child) {
  if (!child || child.exitCode !== null) return;
  if (process.platform === "win32") {
    spawnSync("taskkill", ["/PID", String(child.pid), "/T", "/F"], { stdio: "ignore" });
  } else {
    child.kill("SIGTERM");
  }
}

function cleanup() {
  if (cdp) {
    try {
      cdp.close();
    } catch {
      // ignore
    }
  }
  for (const child of children) stopChild(child);
}

class Cdp {
  constructor(url) {
    this.url = url;
    this.nextId = 1;
    this.pending = new Map();
  }

  async connect() {
    this.ws = new WebSocket(this.url);
    await new Promise((resolve, reject) => {
      const timer = setTimeout(() => reject(new Error("CDP connect timeout")), 15000);
      this.ws.addEventListener("open", () => {
        clearTimeout(timer);
        resolve();
      });
      this.ws.addEventListener("error", (event) => {
        clearTimeout(timer);
        reject(new Error(`CDP error: ${event.message || "unknown"}`));
      });
    });
    this.ws.addEventListener("message", (event) => {
      const message = JSON.parse(typeof event.data === "string" ? event.data : "");
      if (message.id && this.pending.has(message.id)) {
        const { resolve, reject } = this.pending.get(message.id);
        this.pending.delete(message.id);
        if (message.error) reject(new Error(message.error.message));
        else resolve(message.result);
        return;
      }
      if (message.method === "Runtime.exceptionThrown") {
        const details = message.params?.exceptionDetails;
        log(`[browser] EXCEPTION ${details?.exception?.description || details?.text || "unknown"}`);
      }
      if (message.method === "Runtime.consoleAPICalled" && message.params?.type === "error") {
        const text = (message.params.args || [])
          .map((arg) => arg.value ?? arg.description ?? "")
          .join(" ");
        log(`[browser] CONSOLE ERROR ${text}`);
      }
    });
  }

  send(method, params = {}) {
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
      setTimeout(() => {
        if (this.pending.has(id)) {
          this.pending.delete(id);
          reject(new Error(`CDP timeout: ${method}`));
        }
      }, 20000);
    });
  }

  close() {
    this.ws?.close();
  }

  async evaluate(expression) {
    const result = await this.send("Runtime.evaluate", {
      expression,
      awaitPromise: true,
      returnByValue: true,
    });
    if (result.exceptionDetails) {
      throw new Error(
        `Page evaluation failed: ${
          result.exceptionDetails.exception?.description || result.exceptionDetails.text
        }`,
      );
    }
    return result.result?.value;
  }

  async waitFor(expression, label, timeoutMs = 20000) {
    const deadline = Date.now() + timeoutMs;
    while (Date.now() < deadline) {
      try {
        if (await this.evaluate(`Boolean(${expression})`)) return;
      } catch {
        // evaluation can race navigation
      }
      await wait(200);
    }
    const body = await this.evaluate("document.body ? document.body.innerText.slice(0, 1200) : ''");
    throw new Error(`Timed out waiting for ${label}. Page text: ${body}`);
  }

  async waitForUrl(fragment, label = fragment, timeoutMs = 20000) {
    await this.waitFor(
      `location.href.includes(${JSON.stringify(fragment)})`,
      label,
      timeoutMs,
    );
  }

  async navigate(url) {
    await this.send("Page.navigate", { url });
    await this.waitFor("document.readyState === 'complete'", `load ${url}`);
  }

  async elementRect(expression) {
    return await this.evaluate(`(async () => {
      const el = ${expression};
      if (!el) return null;
      el.scrollIntoView({ block: "center", inline: "nearest" });
      await new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(r)));
      const rect = el.getBoundingClientRect();
      if (rect.width < 1 || rect.height < 1) return null;
      return { x: rect.left + rect.width / 2, y: rect.top + rect.height / 2 };
    })()`);
  }

  async clickAt(point) {
    await this.send("Input.dispatchMouseEvent", {
      type: "mouseMoved",
      x: point.x,
      y: point.y,
      button: "none",
    });
    await this.send("Input.dispatchMouseEvent", {
      type: "mousePressed",
      x: point.x,
      y: point.y,
      button: "left",
      clickCount: 1,
    });
    await this.send("Input.dispatchMouseEvent", {
      type: "mouseReleased",
      x: point.x,
      y: point.y,
      button: "left",
      clickCount: 1,
    });
  }

  async click(selector) {
    const rect = await this.elementRect(`document.querySelector(${JSON.stringify(selector)})`);
    if (!rect) throw new Error(`Element not clickable: ${selector}`);
    await this.clickAt(rect);
  }

  async clickInRow(rowText, buttonText) {
    const expression = `(() => {
      const rows = [...document.querySelectorAll(".ant-table-tbody tr.ant-table-row")];
      const row = rows.find((candidate) =>
        candidate.innerText.replace(/\\s+/g, "").includes(${JSON.stringify(rowText.replace(/\s+/g, ""))}));
      if (!row) return null;
      return [...row.querySelectorAll("button")].find((button) =>
        button.innerText.replace(/\\s+/g, "").includes(${JSON.stringify(buttonText.replace(/\s+/g, ""))})) || null;
    })()`;
    await this.clickStableExpression(
      expression,
      `button "${buttonText}" in row "${rowText}"`,
    );
  }

  async clickText(selector, text) {
    const expression = `[...document.querySelectorAll(${JSON.stringify(selector)})]
      .find((el) => el.innerText.replace(/\\s+/g, "").includes(${JSON.stringify(text.replace(/\s+/g, ""))})) || null`;
    const rect = await this.elementRect(expression);
    if (!rect) throw new Error(`Cannot find ${selector} containing "${text}"`);
    await this.clickAt(rect);
  }

  /**
   * Clicks an element expression after its geometry has settled. Ant Design
   * modal and dropdown animations move buttons for ~200ms; clicking stale
   * coordinates can hit the mask (which closes the dialog) instead of the
   * button.
   */
  async clickStableExpression(expression, label, settleMs = 450) {
    await this.waitFor(expression, label);
    await wait(settleMs);
    let previous = await this.elementRect(expression);
    if (!previous) throw new Error(`Cannot click ${label}`);
    for (let attempt = 0; attempt < 8; attempt += 1) {
      await wait(120);
      const current = await this.elementRect(expression);
      if (
        current &&
        Math.abs(current.x - previous.x) < 0.5 &&
        Math.abs(current.y - previous.y) < 0.5
      ) {
        await this.clickAt(current);
        return;
      }
      previous = current || previous;
    }
    await this.clickAt(previous);
  }

  async clickTextStable(selector, text) {
    const expression = `[...document.querySelectorAll(${JSON.stringify(selector)})]
      .find((el) => el.innerText.replace(/\\s+/g, "").includes(${JSON.stringify(text.replace(/\s+/g, ""))})) || null`;
    await this.clickStableExpression(expression, `text "${text}"`);
  }

  async clickVisibleModalButton(titleText, buttonText) {
    const expression = `(() => {
      const modals = [...document.querySelectorAll(".ant-modal")]
        .filter((candidate) => {
          const rect = candidate.getBoundingClientRect();
          if (rect.width <= 0 || rect.height <= 0) return false;
          const title = candidate.querySelector(".ant-modal-title")?.innerText ?? "";
          return title.replace(/\\s+/g, "").includes(${JSON.stringify(titleText.replace(/\s+/g, ""))});
        })
        .reverse();
      for (const modal of modals) {
        const button = [...modal.querySelectorAll(".ant-modal-footer button")].find((candidate) =>
          candidate.innerText.replace(/\\s+/g, "").includes(${JSON.stringify(buttonText.replace(/\s+/g, ""))}));
        if (button && button.getBoundingClientRect().width > 0) return button;
      }
      return null;
    })()`;
    await this.clickStableExpression(
      expression,
      `visible modal "${titleText}" button "${buttonText}"`,
    );
  }

  async visibleModalTextareaExpression(titleText) {
    return `(() => {
      const modals = [...document.querySelectorAll(".ant-modal")]
        .filter((candidate) => {
          const rect = candidate.getBoundingClientRect();
          if (rect.width <= 0 || rect.height <= 0) return false;
          const title = candidate.querySelector(".ant-modal-title")?.innerText ?? "";
          return title.replace(/\\s+/g, "").includes(${JSON.stringify(titleText.replace(/\s+/g, ""))});
        })
        .reverse();
      for (const modal of modals) {
        const textarea = modal.querySelector("textarea");
        if (!textarea) continue;
        const rect = textarea.getBoundingClientRect();
        if (rect.width > 0 && rect.height > 0) return textarea;
      }
      return null;
    })()`;
  }

  async typeIntoVisibleModal(titleText, text) {
    const expression = await this.visibleModalTextareaExpression(titleText);
    await this.waitFor(expression, `visible modal "${titleText}" textarea`);
    await wait(300);
    const rect = await this.elementRect(expression);
    if (!rect) throw new Error(`Visible modal "${titleText}" textarea is not clickable`);
    await this.clickAt(rect);
    await this.send("Input.insertText", { text });
    // React controlled textareas occasionally ignore synthetic insertText in
    // headless runs; fall back to the native value setter + input event.
    const value = await this.evaluate(`(${expression})?.value ?? ""`);
    if (!String(value).includes(text)) {
      await this.evaluate(`(() => {
        const el = ${expression};
        if (!el) return;
        const setter = Object.getOwnPropertyDescriptor(
          HTMLTextAreaElement.prototype, "value").set;
        setter.call(el, ${JSON.stringify(text)});
        el.dispatchEvent(new Event("input", { bubbles: true }));
      })()`);
    }
  }

  async typeInto(selector, text, pressEnter = false) {
    await this.waitFor(`document.querySelector(${JSON.stringify(selector)})`, `input ${selector}`);
    await wait(300);
    await this.click(selector);
    await this.send("Input.insertText", { text });
    if (pressEnter) {
      const key = { key: "Enter", code: "Enter", windowsVirtualKeyCode: 13, nativeVirtualKeyCode: 13 };
      await this.send("Input.dispatchKeyEvent", { type: "rawKeyDown", ...key });
      await this.send("Input.dispatchKeyEvent", { type: "keyUp", ...key });
    }
  }

  async bodyText() {
    return await this.evaluate("document.body.innerText");
  }

  async screenshot(name) {
    const shot = await this.send("Page.captureScreenshot", { format: "png" });
    writeFileSync(path.join(ARTIFACT_DIR, `${name}.png`), Buffer.from(shot.data, "base64"));
  }

  async sessionCookies() {
    const result = await this.send("Network.getAllCookies");
    return (result.cookies || [])
      .filter((cookie) => cookie.name.startsWith("nomi_pa"))
      .map((cookie) => `${cookie.name}@${cookie.domain}${cookie.path}`);
  }

  async setViewport(width, height) {
    await this.send("Emulation.setDeviceMetricsOverride", {
      width,
      height,
      deviceScaleFactor: 1,
      mobile: false,
    });
  }
}

async function openChrome(chrome) {
  const profile = path.join(tmpdir(), `nomi-pa-e2e-${RUN}`);
  const chromeChild = startProcess(
    chrome,
    [
      "--headless=new",
      "--disable-gpu",
      "--no-first-run",
      "--no-default-browser-check",
      "--disable-dev-shm-usage",
      "--remote-allow-origins=*",
      `--remote-debugging-port=${CHROME_PORT}`,
      `--user-data-dir=${profile}`,
      "--window-size=1440,900",
      "about:blank",
    ],
    { stdio: ["ignore", "pipe", "pipe"] },
  );

  await waitForHttp(`http://127.0.0.1:${CHROME_PORT}/json/version`, 30000, "Chrome DevTools");
  const targetResponse = await fetch(
    `http://127.0.0.1:${CHROME_PORT}/json/new?${encodeURIComponent("about:blank")}`,
    { method: "PUT" },
  );
  if (!targetResponse.ok) {
    throw new Error(`Unable to create Chrome target (${targetResponse.status})`);
  }
  const target = await targetResponse.json();
  const client = new Cdp(target.webSocketDebuggerUrl);
  await client.connect();
  await client.send("Page.enable");
  await client.send("Runtime.enable");
  await client.send("Network.enable");
  await client.setViewport(1440, 900);

  return {
    client,
    profile,
    async dispose() {
      client.close();
      stopChild(chromeChild);
      try {
        rmSync(profile, { recursive: true, force: true });
      } catch {
        // best effort
      }
    },
  };
}

async function signInAs(client, identityKey) {
  await client.waitForUrl("/platform-admin/login", "login page");
  await client.waitFor("document.readyState === 'complete'", "login page load");
  await client.waitFor(
    `document.querySelector('[data-testid="platform-admin-sign-in"]')`,
    "sign-in button",
  );
  // The button is interactive only after hydration; retry a few times so a
  // click during hydration does not produce a false product failure.
  for (let attempt = 1; attempt <= 5; attempt += 1) {
    await client.click('[data-testid="platform-admin-sign-in"]');
    await wait(600);
    const href = await client.evaluate("location.href");
    if (href.includes(`${IDP}/authorize`)) break;
    if (attempt === 5) throw new Error("Sign-in click did not start the OIDC flow");
  }
  await client.waitForUrl(`${IDP}/authorize`, "identity provider authorize page");
  log(`[debug] at identity provider; cookies=${(await client.sessionCookies()).join(",")}`);
  await client.waitFor(`document.getElementById(${JSON.stringify(`idp-${identityKey}`)})`, "identity button");
  await client.click(`#idp-${identityKey}`);
  await wait(1500);
  log(
    `[debug] after identity click; url=${await client.evaluate("location.href")}; ` +
      `cookies=${(await client.sessionCookies()).join(",")}`,
  );
  await client.waitForUrl(BASE, "return from identity provider");
}

async function signOut(client) {
  const href = await client.evaluate("location.href");
  if (href.includes("/platform-admin/login")) return;
  if (await client.evaluate(`Boolean(document.querySelector('[aria-label="退出登录"]'))`)) {
    await client.click('[aria-label="退出登录"]');
  } else {
    await client.clickText("button", "退出登录");
  }
  await client.waitForUrl("/platform-admin/login", "logout redirect");
}

async function runScenario(name, action) {
  try {
    await action();
    record(name, true);
  } catch (error) {
    record(name, false, error.message);
    try {
      if (cdp) await cdp.screenshot(`FAIL-${name.replaceAll(/[^a-zA-Z0-9]+/g, "-")}`);
    } catch {
      // ignore screenshot failure
    }
  }
}

async function main() {
  if (typeof WebSocket === "undefined") {
    failPrecondition("Node.js >= 22 is required (global WebSocket for Chrome DevTools)");
  }
  if (!existsSync(PYTHON)) failPrecondition(`Python venv not found: ${PYTHON}`);
  const chrome = chromePath();
  if (!chrome) failPrecondition("Chrome/Chromium not found; set CHROME_PATH");
  if (!existsSync(path.join(FRONTEND_DIR, ".next", "BUILD_ID"))) {
    failPrecondition("Run `npm run build` in frontend/ before `npm run e2e`");
  }
  for (const port of [FRONTEND_PORT, BACKEND_PORT, IDP_PORT, CHROME_PORT]) {
    if (!(await portFree(port))) failPrecondition(`Port ${port} is already in use`);
  }

  mkdirSync(ARTIFACT_DIR, { recursive: true });
  const storageRoot = path.join(tmpdir(), `nomi-pa-storage-${RUN}`);

  // 1. Test OIDC provider
  startProcess(process.execPath, [path.join(__dirname, "fake-idp.mjs")], {
    env: {
      ...process.env,
      IDP_PORT: String(IDP_PORT),
      IDP_ISSUER: IDP,
      IDP_CLIENT_ID: "nomi-platform-admin",
      IDP_REDIRECT_URI: `${BASE}/api/platform-admin/auth/callback`,
      IDP_RESOURCE: "nomi-platform-admin-api",
      IDP_IDENTITIES: JSON.stringify(IDENTITIES),
    },
  });
  await waitForHttp(`${IDP}/health`, 20000, "test identity provider");

  // 2. Real FastAPI backend against isolated development database
  startProcess(PYTHON, ["-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", String(BACKEND_PORT)], {
    cwd: BACKEND_DIR,
    env: {
      ...process.env,
      DATABASE_URL,
      APP_ENV: "development",
      OIDC_PROVIDER_ID: "nomi_oidc",
      OIDC_ISSUER: IDP,
      OIDC_AUDIENCE: "nomi-platform-admin-api",
      OIDC_JWKS_URL: `${IDP}/jwks`,
      CORS_ORIGINS: JSON.stringify([BASE]),
      PRIVATE_STORAGE_ROOT: storageRoot,
      SUPPLIER_SCANNER_PROVIDER_ID: "",
      TZ: "Asia/Shanghai",
    },
  });
  await waitForHttp(`${API}/api/v1/health`, 60000, "FastAPI backend");

  // 3. Seed isolated e2e identities/data (no production data)
  const seedProcess = spawnSync(
    PYTHON,
    [
      path.join("scripts", "seed_platform_admin_e2e.py"),
      "--admin-subject",
      IDENTITIES[0].sub,
      "--owner-subject",
      IDENTITIES[1].sub,
      "--enterprise-admin-subject",
      IDENTITIES[2].sub,
      "--suffix",
      RUN,
    ],
    {
      cwd: BACKEND_DIR,
      env: { ...process.env, DATABASE_URL },
      encoding: "utf8",
    },
  );
  if (seedProcess.status !== 0) {
    failPrecondition(`Seed script failed: ${seedProcess.stderr || seedProcess.stdout}`);
  }
  seed = JSON.parse(seedProcess.stdout.trim().split(/\r?\n/).at(-1));
  log(`Seeded enterprise ${seed.enterprise_id} / application ${seed.application_id}`);

  // 4. Production Next.js build (invoke the Next binary directly; no shell)
  const nextBin = path.join(FRONTEND_DIR, "node_modules", "next", "dist", "bin", "next");
  startProcess(process.execPath, [nextBin, "start"], {
    cwd: FRONTEND_DIR,
    env: {
      ...process.env,
      PORT: String(FRONTEND_PORT),
      NOMI_API_BASE_URL: API,
      NOMI_SESSION_COOKIE_SECURE: "false",
      NOMI_OIDC_ISSUER: IDP,
      NOMI_OIDC_AUTHORIZATION_ENDPOINT: `${IDP}/authorize`,
      NOMI_OIDC_TOKEN_ENDPOINT: `${IDP}/token`,
      NOMI_OIDC_CLIENT_ID: "nomi-platform-admin",
      NOMI_OIDC_REDIRECT_URI: `${BASE}/api/platform-admin/auth/callback`,
      NOMI_OIDC_RESOURCE: "nomi-platform-admin-api",
      NOMI_OIDC_SCOPE: "openid profile email",
    },
  });
  await waitForHttp(`${BASE}/platform-admin/login`, 90000, "Next.js console");

  const browser = await openChrome(chrome);
  cdp = browser.client;

  await runScenario("S1 platform admin signs in and sees real overview data", async () => {
    await cdp.navigate(`${BASE}/platform-admin/overview`);
    await signInAs(cdp, "platform-admin");
    await cdp.waitForUrl(`${BASE}/platform-admin/overview`, "overview page");
    await cdp.waitFor(
      `document.querySelector('[data-testid="stat-enterprise_total"]')`,
      "overview statistics",
    );
    const enterpriseTotal = Number(
      await cdp.evaluate(
        `document.querySelector('[data-testid="stat-enterprise_total"]').innerText`,
      ),
    );
    if (!(enterpriseTotal >= 1)) throw new Error(`Expected enterprise_total >= 1, got ${enterpriseTotal}`);
    const body = await cdp.bodyText();
    if (!body.includes("平台总览")) throw new Error("overview title missing");
    await cdp.screenshot("S1-overview-desktop");
  });

  await runScenario("S2 navigation lists read real seeded data", async () => {
    await cdp.click('a[href="/platform-admin/enterprises"]');
    await cdp.waitForUrl("/platform-admin/enterprises", "enterprise list");
    await cdp.waitFor(
      `document.body.innerText.includes(${JSON.stringify(`平台后台 E2E 企业 ${RUN}`)})`,
      "seeded enterprise row",
    );

    await cdp.click('a[href="/platform-admin/users"]');
    await cdp.waitForUrl("/platform-admin/users", "user list");
    await cdp.waitFor(
      `document.body.innerText.includes(${JSON.stringify(`pa-admin-${RUN}@example.test`)})`,
      "seeded admin account row",
    );
    await cdp.waitFor(
      `document.body.innerText.includes("platform_admin")`,
      "platform role column",
    );
  });

  await runScenario("S3 platform admin completes a review action", async () => {
    await cdp.click('a[href="/platform-admin/reviews"]');
    await cdp.waitForUrl("/platform-admin/reviews", "review center");
    const applicationPrefix = seed.application_id.slice(0, 8);
    await cdp.waitFor(
      `document.body.innerText.includes(${JSON.stringify(applicationPrefix)})`,
      "seeded pending application",
    );

    await cdp.clickInRow(applicationPrefix, "开始审核");
    await cdp.waitFor(`document.querySelector(".ant-modal-footer button")`, "review modal");
    await cdp.clickVisibleModalButton("开始审核", "确认");
    await cdp.waitFor(
      `document.body.innerText.includes("开始审核成功")`,
      "review start confirmation",
    );

    await cdp.waitFor(
      `(() => {
        const rows = [...document.querySelectorAll(".ant-table-tbody tr.ant-table-row")];
        const row = rows.find((candidate) => candidate.innerText.includes(${JSON.stringify(applicationPrefix)}));
        return row && row.innerText.includes("审核中");
      })()`,
      "application moved to under_review",
    );
    await cdp.waitFor(
      `![...document.querySelectorAll(".ant-modal")].some((modal) => {
        const rect = modal.getBoundingClientRect();
        return rect.width > 0 && rect.height > 0;
      })`,
      "review modal closed",
    );

    await cdp.clickInRow(applicationPrefix, "通过");
    const textarea = await cdp.visibleModalTextareaExpression("通过");
    await cdp.waitFor(textarea, "approval modal");
    await cdp.typeIntoVisibleModal("通过", "E2E 审核通过：资料完整");
    await cdp.waitFor(
      `(() => {
        const modal = [...document.querySelectorAll(".ant-modal")].find((candidate) => {
          const rect = candidate.getBoundingClientRect();
          if (rect.width <= 0 || rect.height <= 0) return false;
          const title = candidate.querySelector(".ant-modal-title")?.innerText ?? "";
          return title.replace(/\\s+/g, "").includes("通过");
        });
        if (!modal) return false;
        const button = [...modal.querySelectorAll(".ant-modal-footer button")].find((candidate) =>
          candidate.innerText.replace(/\\s+/g, "").includes("确认"));
        return button && !button.disabled;
      })()`,
      "approval confirmation enabled",
    );
    await cdp.clickVisibleModalButton("通过", "确认");
    await cdp.waitFor(`document.body.innerText.includes("通过成功")`, "approval confirmation");

    await cdp.waitFor(
      `fetch('/api/platform-admin/backend/platform/supplier-applications/${seed.application_id}')
         .then((response) => response.json())
         .then((body) => body.status === 'approved' && body.review_events.length >= 2)`,
      "approved application persisted by FastAPI",
    );
    await cdp.screenshot("S3-review-approved");
  });

  await runScenario("S4 audit trail is queryable and immutable", async () => {
    await cdp.click('a[href="/platform-admin/audit"]');
    await cdp.waitForUrl("/platform-admin/audit", "audit page");
    await cdp.waitFor(`document.body.innerText.includes("只读 · 不可删除")`, "audit read-only banner");

    await cdp.typeInto('input[placeholder="操作代码（模糊匹配）"]', "supplier_application.approve", true);
    await cdp.waitFor(
      `document.body.innerText.includes("supplier_application.approve")`,
      "approval audit event row",
    );
    const audit = await cdp.evaluate(
      `fetch('/api/platform-admin/backend/platform/admin/audit-events?action=supplier_application.approve')
         .then((response) => response.json())`,
    );
    if (!audit.items?.some((item) => item.resource_id === seed.application_id)) {
      throw new Error("approval audit event not returned by the API");
    }

    const deleteStatus = await cdp.evaluate(
      `fetch('/api/platform-admin/backend/platform/admin/audit-events', { method: 'DELETE' })
         .then((response) => response.status)`,
    );
    if (deleteStatus !== 405) {
      throw new Error(`Audit DELETE must be rejected with 405, got ${deleteStatus}`);
    }
    const deleteControls = await cdp.evaluate(
      `[...document.querySelectorAll("button")].filter((button) =>
         button.innerText.trim().includes("删除")).length`,
    );
    if (deleteControls !== 0) {
      throw new Error("audit delete affordance must not exist in the UI");
    }
    await cdp.screenshot("S4-audit-query");
  });

  await runScenario("S5 enterprise Owner is denied by UI and API", async () => {
    await signOut(cdp);
    await signInAs(cdp, "enterprise-owner");
    await cdp.waitFor(
      `document.body.innerText.includes("无权访问平台管理后台")`,
      "owner denial screen",
    );
    const status = await cdp.evaluate(
      `fetch('/api/platform-admin/backend/platform/admin/overview').then((response) => response.status)`,
    );
    if (status !== 403) throw new Error(`Expected 403 for enterprise Owner, got ${status}`);
    const writeStatus = await cdp.evaluate(
      `fetch('/api/platform-admin/backend/platform/admin/enterprises/${seed.enterprise_id}/status', {
         method: 'POST',
         headers: { 'Content-Type': 'application/json' },
         body: JSON.stringify({ record_status: 'archived', reason: 'E2E unauthorized attempt' })
       }).then((response) => response.status)`,
    );
    if (writeStatus !== 403) {
      throw new Error(`Expected 403 for enterprise Owner write, got ${writeStatus}`);
    }
    await cdp.screenshot("S5-owner-denied");
  });

  await runScenario("S6 enterprise Admin is denied by UI and API", async () => {
    await signOut(cdp);
    await signInAs(cdp, "enterprise-admin");
    await cdp.waitFor(
      `document.body.innerText.includes("无权访问平台管理后台")`,
      "enterprise admin denial screen",
    );
    const status = await cdp.evaluate(
      `fetch('/api/platform-admin/backend/platform/admin/users').then((response) => response.status)`,
    );
    if (status !== 403) throw new Error(`Expected 403 for enterprise Admin, got ${status}`);
  });

  await runScenario("S7 mobile viewport has no horizontal overflow", async () => {
    await signOut(cdp);
    await signInAs(cdp, "platform-admin");
    await cdp.waitForUrl("/platform-admin/overview", "overview after re-login");
    await cdp.setViewport(390, 844);
    await wait(400);
    const overflow = await cdp.evaluate(
      "({ width: innerWidth, scroll: document.documentElement.scrollWidth })",
    );
    if (overflow.scroll > overflow.width + 1) {
      throw new Error(
        `Horizontal overflow at mobile viewport: scrollWidth ${overflow.scroll} > ${overflow.width}`,
      );
    }
    const body = await cdp.bodyText();
    if (!body.includes("平台总览")) throw new Error("overview content missing on mobile");
    await cdp.screenshot("S7-overview-mobile");
    await cdp.setViewport(1440, 900);
  });

  const failed = results.filter((result) => !result.ok);
  const report = {
    run: RUN,
    base: BASE,
    api: API,
    idp: IDP,
    seed,
    results,
    artifacts: ARTIFACT_DIR,
  };
  writeFileSync(path.join(__dirname, "last-report.json"), JSON.stringify(report, null, 2));

  console.log("\nSUMMARY");
  for (const result of results) {
    console.log(`${result.ok ? "PASS" : "FAIL"}  ${result.name}`);
  }
  console.log(`Artifacts: ${ARTIFACT_DIR}`);
  console.log(`${results.length - failed.length}/${results.length} passed`);

  await browser.dispose();
  cleanup();
  rmSync(storageRoot, { recursive: true, force: true });
  process.exit(failed.length ? 1 : 0);
}

try {
  await main();
} catch (error) {
  console.error(`E2E ABORTED: ${error.stack || error.message}`);
  console.error(logs.slice(-30).join("\n"));
  cleanup();
  process.exit(2);
}

for (const signal of ["SIGINT", "SIGTERM"]) {
  process.on(signal, () => {
    cleanup();
    process.exit(130);
  });
}
