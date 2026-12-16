import { spawn } from "node:child_process";
import { existsSync, mkdtempSync, readFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { setTimeout as sleep } from "node:timers/promises";

const chromePath = process.env.CHROME_PATH || "C:/Program Files/Google/Chrome/Application/chrome.exe";
const adminUsername = process.env.LOGTO_ADMIN_USERNAME || "admin";
const adminPassword = process.env.LOGTO_ADMIN_PASSWORD;
const adminEndpoint = (process.env.LOGTO_ADMIN_ENDPOINT || "http://localhost:3302").replace(/\/+$/, "");
if (!adminPassword) throw new Error("LOGTO_ADMIN_PASSWORD is required");
const profile = mkdtempSync(join(tmpdir(), "logto-setup-"));
const chrome = spawn(chromePath, [
  "--headless=new",
  "--disable-gpu",
  "--no-first-run",
  "--no-default-browser-check",
  "--remote-debugging-port=0",
  `--user-data-dir=${profile}`,
], { stdio: "ignore" });

class CDP {
  constructor(url) { this.ws = new WebSocket(url); this.id = 0; this.pending = new Map(); }
  async open() {
    await new Promise((resolve, reject) => { this.ws.onopen = resolve; this.ws.onerror = reject; });
    this.ws.onmessage = (event) => {
      const msg = JSON.parse(event.data);
      if (!msg.id) return;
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

async function waitFor(fn, label, timeoutMs = 20000) {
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
  const expression = `(() => {
    const input = document.querySelector(${JSON.stringify(selector)});
    if (!input) return false;
    Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, "value").set.call(input, ${JSON.stringify(value)});
    input.dispatchEvent(new Event("input", {bubbles:true}));
    input.dispatchEvent(new Event("change", {bubbles:true}));
    return true;
  })()`;
  return expression;
}

try {
  let devtoolsPort;
  for (let i = 0; i < 100; i++) {
    const file = join(profile, "DevToolsActivePort");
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
  await cdp.send("Network.enable");
  await cdp.send("Page.navigate", { url: `${adminEndpoint}/console/welcome` });
  await waitFor(() => cdp.evaluate("document.body.innerText.includes('Create account')"), "welcome page");
  await cdp.evaluate("(() => { const b = Array.from(document.querySelectorAll('button,a')).find((item) => item.innerText.includes('Create account')); b?.click(); return true; })()");
  await waitFor(() => cdp.evaluate("location.pathname.includes('/register')"), "register page");
  await waitFor(() => cdp.evaluate("Boolean(document.querySelector('input[name=identifier]'))"), "identifier field");
  await cdp.evaluate(setInput("input[name=identifier]", adminUsername));
  await cdp.evaluate("(() => { const b = Array.from(document.querySelectorAll('button')).find((item) => item.innerText.trim() === '注册'); b?.click(); return true; })()");
  await waitFor(() => cdp.evaluate("Boolean(document.querySelector('input[name=newPassword]'))"), "password fields");
  await cdp.evaluate(setInput("input[name=newPassword]", adminPassword));
  await cdp.evaluate(setInput("input[name=confirmPassword]", adminPassword));
  await sleep(300);
  await cdp.evaluate("(() => { const b = Array.from(document.querySelectorAll('button')).find((item) => item.innerText.trim() === '注册' || item.type === 'submit'); b?.click(); return true; })()");
  // Never print tokens, cookies or storage contents: the browser session is
  // authenticated and those values are live credentials.
  for (let i = 0; i < 40; i++) {
    if ((await cdp.evaluate("location.pathname")).startsWith("/console")) break;
    await sleep(250);
  }
  console.log("Admin console ready:", await cdp.evaluate("location.href"));
  cdp.ws.close();
} finally {
  chrome.kill("SIGKILL");
}
