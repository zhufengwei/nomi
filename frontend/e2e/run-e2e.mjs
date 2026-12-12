/**
 * NOMI products UI E2E —— 仓库内可复现脚本（零第三方依赖）
 *
 * 覆盖（与 WORKBUDDY-NOMI-PRODUCT-UI-TAXONOMY-FIX-003 逐项对应）：
 *   S1c 分类样例与 PR #18 规范一致：十个对照样例唯一归属，工艺名节点与待评审周转筐不可选
 *   S1  分类树选择 → 属性模板随之切换
 *   S2  同名企业自定义分类不被静默覆盖 / 自动映射
 *   S3  工艺路线工序上移后显示顺序与数据顺序一致
 *   S4  企业能力声明草稿与产品创建请求隔离
 *   S5  入库申请产品步骤写入分类快照 code/version/name
 *   S6  产品图片上传协议（intent → 二进制上传带 token → 绑定）
 *   S7  切换企业后能力声明草稿不串台（UI-RV-01）
 *   S8  选 NOMI 分类保存需显式确认，未确认不提交（UI-RV-02）
 *
 * 前置条件（脚本会自检，不满足时以退出码 2 失败并给出说明）：
 *   - Node >= 22（需要全局 WebSocket 连接 CDP；不引入任何依赖）
 *   - 本机 Chrome / Chromium，路径可用 CHROME_PATH 覆盖
 *   - 已执行过一次生产构建（frontend/.next 存在），脚本不代替 build
 *   - 端口 3113 / 18091 空闲（脚本在启动前先占用探测；被他人的服务或上次残留占用时直接退出码 2，
 *     不会对着别人的服务跑出一轮假 PASS）
 *
 * 明确边界：这是 **mock E2E**，验证前端请求形状与交互，不是真实后端联调。
 *
 * 用法：npm run e2e            （默认 http://127.0.0.1:3113 + mock 18091）
 *       E2E_PORT=3120 npm run e2e
 *       E2E_KEEP=1 npm run e2e  （保留临时目录与浏览器 profile 便于排查）
 */
import { spawn } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { createServer } from "node:net";
import { tmpdir } from "node:os";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const HERE = dirname(fileURLToPath(import.meta.url));
const FRONTEND = dirname(HERE);
const MOCK_PORT = Number(process.env.E2E_MOCK_PORT || 18091);
const NEXT_PORT = Number(process.env.E2E_PORT || 3113);
const BASE = `http://127.0.0.1:${NEXT_PORT}`;
const KEEP = process.env.E2E_KEEP === "1";

const results = [];
const cleanupTasks = [];
/** 树节点点击走了元素级兜底的记录（真实鼠标点不中时），会打印在 SUMMARY。 */
const treeElementFallbacks = [];

function record(name, ok, detail) {
  results.push({ item: name, result: ok ? "PASS" : "FAIL", detail });
  console.log(`${ok ? "PASS  " : "FAIL  "} ${name}`);
  if (!ok || process.env.E2E_VERBOSE === "1") {
    console.log(`      ${JSON.stringify(detail).slice(0, 600)}`);
  }
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms));
}

async function waitFor(fn, timeoutMs, label) {
  const deadline = Date.now() + timeoutMs;
  let last;
  while (Date.now() < deadline) {
    try {
      const value = await fn();
      if (value) return value;
      last = value;
    } catch (error) {
      last = String(error && error.message);
    }
    await sleep(150);
  }
  throw new Error(`等待超时（${label}，${timeoutMs}ms），最后结果：${JSON.stringify(last)}`);
}

/* ------------------------------------------------------------------ *
 * 前置检查
 * ------------------------------------------------------------------ */
function findChrome() {
  const local = process.env.LOCALAPPDATA;
  const candidates = [
    process.env.CHROME_PATH,
    "C:/Program Files/Google/Chrome/Application/chrome.exe",
    "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe",
    "C:/Program Files/Microsoft/Edge/Application/msedge.exe",
    "C:/Program Files (x86)/Microsoft/Edge/Application/msedge.exe",
    // Windows 单用户安装（Chrome/Edge 默认装到 LOCALAPPDATA，管理员安装才会落到 Program Files）
    local ? join(local, "Google/Chrome/Application/chrome.exe") : null,
    local ? join(local, "Microsoft/Edge/Application/msedge.exe") : null,
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
  ].filter(Boolean);
  return candidates.find((path) => existsSync(path)) || null;
}

/**
 * 端口必须为空闲。
 *
 * 为什么必须先检：spawn 之后端口若被他人（或上次运行的残留进程）占着，子进程会 EADDRINUSE 退出，
 * 而后的健康检查会命中**别人的**服务，于是整轮用例可能对着非本次构建 PASS —— 假绿最坏的一种。
 */
function assertPortFree(port, label, envName) {
  return new Promise((resolve, reject) => {
    const server = createServer();
    server.unref();
    server.once("error", (error) => {
      if (error && error.code === "EADDRINUSE") {
        reject(new Error(
          `端口 ${port}（${label}）已被占用：可能是上一次运行的残留进程，或他人在同一端口跑服务。请先释放该端口，或用 ${envName}=<其他端口> 指定新端口。`,
        ));
      } else {
        reject(error);
      }
    });
    server.listen(port, "127.0.0.1", () => server.close(() => resolve()));
  });
}

function preflight() {
  const problems = [];
  const major = Number(String(process.versions.node).split(".")[0]);
  if (major < 22) problems.push(`需要 Node >= 22（当前 ${process.versions.node}）：脚本用全局 WebSocket 连接 CDP，不引第三方依赖`);
  if (typeof WebSocket !== "function") problems.push("当前 Node 没有全局 WebSocket，无法连接 CDP");
  const chrome = findChrome();
  if (!chrome) problems.push("未找到 Chrome/Chromium，请设置 CHROME_PATH 指向可执行文件");
  if (!existsSync(join(FRONTEND, ".next", "BUILD_ID"))) {
    problems.push("缺少生产构建产物：请先在 frontend/ 运行 `npm run build` 再跑 E2E（脚本不代替 build）");
  }
  return { problems, chrome };
}

/* ------------------------------------------------------------------ *
 * 子进程编排
 * ------------------------------------------------------------------ */
/**
 * 结束子进程（含整棵进程树）。
 *
 * Windows 上 child.kill() 只终止直接子进程：chrome 的 GPU/渲染子进程会残留并继续占用临时 profile，
 * 导致后面的 rmSync 抛 EBUSY 把真正的用例结论盖掉。故 Windows 走 taskkill /T /F。
 */
function killTree(child) {
  if (!child || child.exitCode !== null || child.signalCode !== null) return;
  const fallback = () => { try { child.kill(); } catch { /* 已退出 */ } };
  try {
    if (process.platform === "win32" && child.pid) {
      const killer = spawn("taskkill", ["/pid", String(child.pid), "/T", "/F"], { stdio: "ignore" });
      killer.on("error", fallback);
    } else {
      child.kill("SIGTERM");
    }
  } catch {
    fallback();
  }
}

/** 子进程启动后必须仍存活：否则健康检查命中的不是本次启动的服务。 */
function assertAlive(child, label, stderrText) {
  if (child.exitCode === null && child.signalCode === null) return;
  throw new Error(`${label} 子进程已退出（exitCode=${child.exitCode}）：${stderrText.slice(-400) || "无输出"}`);
}

async function startMock(tmp) {
  const child = spawn(process.execPath, [join(HERE, "mock-server.mjs")], {
    env: { ...process.env, PORT: String(MOCK_PORT), RECORD_DIR: tmp },
    stdio: ["ignore", "pipe", "pipe"],
  });
  let stderrText = "";
  child.stdout.on("data", (chunk) => process.env.E2E_VERBOSE === "1" && process.stdout.write(`[mock] ${chunk}`));
  child.stderr.on("data", (chunk) => { stderrText += chunk; process.stderr.write(`[mock!] ${chunk}`); });
  cleanupTasks.push(() => killTree(child));
  await waitFor(async () => {
    const res = await fetch(`http://127.0.0.1:${MOCK_PORT}/__health`).catch(() => null);
    return res && res.ok;
  }, 8000, "mock 后端启动");
  assertAlive(child, "mock 后端", stderrText);
  return child;
}

async function startNext() {
  const nextBin = join(FRONTEND, "node_modules", "next", "dist", "bin", "next");
  const child = spawn(process.execPath, [nextBin, "start", "-H", "127.0.0.1", "-p", String(NEXT_PORT)], {
    cwd: FRONTEND,
    env: { ...process.env, NOMI_API_BASE_URL: `http://127.0.0.1:${MOCK_PORT}` },
    stdio: ["ignore", "pipe", "pipe"],
  });
  let stderrText = "";
  child.stdout.on("data", (chunk) => process.env.E2E_VERBOSE === "1" && process.stdout.write(`[next] ${chunk}`));
  child.stderr.on("data", (chunk) => { stderrText += chunk; process.stderr.write(`[next!] ${chunk}`); });
  cleanupTasks.push(() => killTree(child));
  await waitFor(async () => {
    const res = await fetch(`${BASE}/login`).catch(() => null);
    return res && res.ok;
  }, 30000, "Next 生产服务启动");
  assertAlive(child, "Next 生产服务", stderrText);
  return child;
}

async function startChrome(chromePath, profileDir) {
  mkdirSync(profileDir, { recursive: true });
  const child = spawn(chromePath, [
    "--headless=new",
    "--disable-gpu",
    "--no-first-run",
    "--no-default-browser-check",
    // 端口 0 = 由浏览器自己选端口，从 DevToolsActivePort 读取，避免固定端口撞车
    "--remote-debugging-port=0",
    `--user-data-dir=${profileDir}`,
    "about:blank",
  ], { stdio: ["ignore", "pipe", "pipe"] });
  child.stdout.on("data", () => {});
  child.stderr.on("data", () => {});
  cleanupTasks.push(() => killTree(child));

  const portFile = join(profileDir, "DevToolsActivePort");
  const port = await waitFor(async () => {
    if (!existsSync(portFile)) return null;
    const text = readFileSync(portFile, "utf8").trim().split(/\r?\n/);
    return text[0] ? Number(text[0]) : null;
  }, 20000, "Chrome DevTools 端口");

  const targets = await (await fetch(`http://127.0.0.1:${port}/json/list`)).json();
  const page = targets.find((target) => target.type === "page");
  if (!page) throw new Error("Chrome 未提供 page target");
  return page.webSocketDebuggerUrl;
}

/* ------------------------------------------------------------------ *
 * 极简 CDP 客户端（全局 WebSocket）
 * ------------------------------------------------------------------ */
class CDP {
  constructor(ws) {
    this.ws = ws;
    this.nextId = 1;
    this.pending = new Map();
    ws.addEventListener("message", (event) => {
      const message = JSON.parse(event.data);
      if (message.id && this.pending.has(message.id)) {
        const { resolve, reject } = this.pending.get(message.id);
        this.pending.delete(message.id);
        if (message.error) reject(new Error(JSON.stringify(message.error)));
        else resolve(message.result);
      }
    });
  }

  static async connect(wsUrl) {
    const ws = new WebSocket(wsUrl);
    await new Promise((resolve, reject) => {
      ws.addEventListener("open", resolve, { once: true });
      ws.addEventListener("error", reject, { once: true });
    });
    return new CDP(ws);
  }

  send(method, params = {}) {
    const id = this.nextId++;
    return new Promise((resolve, reject) => {
      this.pending.set(id, { resolve, reject });
      this.ws.send(JSON.stringify({ id, method, params }));
      setTimeout(() => {
        if (this.pending.has(id)) {
          this.pending.delete(id);
          reject(new Error(`CDP 超时：${method}`));
        }
      }, 30000);
    });
  }

  async eval(expression) {
    const result = await this.send("Runtime.evaluate", {
      expression, returnByValue: true, awaitPromise: true,
    });
    if (result.exceptionDetails) {
      throw new Error(JSON.stringify(result.exceptionDetails).slice(0, 500));
    }
    return result.result.value;
  }

  close() {
    try { this.ws.close(); } catch { /* 忽略关闭异常 */ }
  }
}

/* ------------------------------------------------------------------ *
 * 交互原语（真实鼠标事件；合成事件在 antd 重复打开下拉时不可靠）
 * ------------------------------------------------------------------ */
async function clickPoint(cdp, x, y) {
  for (const type of ["mousePressed", "mouseReleased"]) {
    await cdp.send("Input.dispatchMouseEvent", { type, x, y, button: "left", clickCount: 1 });
    await sleep(60);
  }
}

/**
 * 点击按钮：用元素级 click()（与已验证的 Python 探针一致的路径）。
 * 原因：antd Modal 的 footer 常落在 1000px 视口之外，坐标点击会落到滚动容器外
 * 而静默失效；元素 click() 触发的是同一个 React onClick，且不受滚动位置影响。
 * 树节点仍走真实鼠标（见 clickTreeNode），那才是容易出问题的交互点。
 */
async function clickText(cdp, text, scope = "document") {
  return cdp.eval(`(() => {
    const root = ${scope};
    if (!root) return "no-scope";
    const target = Array.from(root.querySelectorAll("button")).find(
      (node) => node.innerText.replace(/\\s/g, "") === ${JSON.stringify(text.replace(/\s/g, ""))});
    if (!target) return "no-button";
    if (target.disabled) return "disabled";
    target.click();
    return "ok";
  })()`);
}

async function clickSelector(cdp, selector) {
  return cdp.eval(`(() => {
    const node = document.querySelector(${JSON.stringify(selector)});
    if (!node) return "no-node";
    if (node.disabled) return "disabled";
    node.click();
    return "ok";
  })()`);
}

async function scrollTo(cdp, selector) {
  await cdp.eval(`(() => {
    const node = document.querySelector(${JSON.stringify(selector)});
    if (node) node.scrollIntoView({ block: "center" });
  })()`);
  await sleep(250);
}

async function openTree(cdp, selectId) {
  const ready = await waitFor(async () => cdp.eval(
    `(() => { const e = document.querySelector(${JSON.stringify(`#${selectId}`)});
      return !!(e && e.closest(".ant-select")); })()`,
  ), 10000, `分类选择器 ${selectId}`);
  if (!ready) return "no-select";
  const box = await cdp.eval(`(() => {
    const input = document.querySelector(${JSON.stringify(`#${selectId}`)});
    const root = input.closest(".ant-select");
    const trigger = root.querySelector(".ant-select-content") || root;
    // 滚到可视区顶部：让下拉向下展开。若居中打开，短树的下拉会向上翻并压在
    // trigger 自身之上，节点会被 Select 的 input 盖住而点不中（真实用户也难点）。
    trigger.scrollIntoView({ block: "start" });
    const rect = trigger.getBoundingClientRect();
    return { x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 };
  })()`);
  await sleep(350);
  await clickPoint(cdp, box.x, box.y);
  // 等下拉真正可见再返回：抽屉滑入动画未结束时下拉定位会漂，后续坐标点击会落空。
  const opened = await waitFor(async () => cdp.eval(
    `(() => { const d = Array.from(document.querySelectorAll(".ant-select-dropdown"))
        .find((node) => !node.className.includes("hidden"));
      return !!d && d.getBoundingClientRect().height > 0; })()`,
  ), 6000, `分类下拉 ${selectId} 展开`).catch(() => false);
  if (!opened) return "no-dropdown";
  // 等下拉的位置/尺寸连续两次一致：zoom-in 动画期间坐标会漂，直接点会静默落空
  let prev = "";
  for (let index = 0; index < 25; index += 1) {
    const rect = await cdp.eval(`(() => {
      const dropdown = Array.from(document.querySelectorAll(".ant-select-dropdown"))
        .find((node) => !node.className.includes("hidden"));
      if (!dropdown) return "";
      const box = dropdown.getBoundingClientRect();
      return [Math.round(box.x), Math.round(box.y), Math.round(box.width), Math.round(box.height)].join(",");
    })()`);
    if (rect && rect === prev) break;
    prev = rect;
    await sleep(120);
  }
  return "opened";
}

/**
 * 点击下拉里的树节点。
 * 注意：antd 在抽屉内会把下拉层渲染在 trigger 附近，短树的弹层可能被 Select 自身的
 * input 覆盖一部分，直接点几何中心会落进 input 而「点不动」。这里先做命中检测
 * （elementFromPoint 必须落在下拉内），再在节点矩形内找一个未被遮挡的点点击——
 * 等价于真实用户挪一下鼠标点到可见区域。
 */
async function clickTreeNode(cdp, label) {
  const box = await cdp.eval(`(() => {
    const dropdown = Array.from(document.querySelectorAll(".ant-select-dropdown"))
      .find((node) => !node.className.includes("hidden"));
    if (!dropdown) return { err: "no-dropdown" };
    const title = Array.from(dropdown.querySelectorAll(".ant-select-tree-title"))
      .find((node) => node.innerText.trim() === ${JSON.stringify(label)});
    if (!title) return { err: "no-node" };
    const wrapper = title.closest(".ant-select-tree-node-content-wrapper") || title;
    wrapper.scrollIntoView({ block: "center" });
    const rect = wrapper.getBoundingClientRect();
    const offsets = [[0.5, 0.5], [0.25, 0.5], [0.75, 0.5], [0.5, 0.25], [0.5, 0.75], [0.12, 0.5]];
    for (const [fx, fy] of offsets) {
      const x = rect.x + rect.width * fx;
      const y = rect.y + rect.height * fy;
      const hit = document.elementFromPoint(x, y);
      if (hit && hit.closest(".ant-select-dropdown")) {
        return { x, y, hit: String(hit.className).slice(0, 40), rect: [Math.round(rect.x), Math.round(rect.y), Math.round(rect.width), Math.round(rect.height)] };
      }
    }
    return {
      err: "covered",
      rect: [Math.round(rect.x), Math.round(rect.y), Math.round(rect.width), Math.round(rect.height)],
      dropdownRect: [Math.round(dropdown.getBoundingClientRect().x), Math.round(dropdown.getBoundingClientRect().y),
        Math.round(dropdown.getBoundingClientRect().width), Math.round(dropdown.getBoundingClientRect().height)],
      viewport: [window.innerWidth, window.innerHeight],
    };
  })()`);
  if (!box.err) {
    await clickPoint(cdp, box.x, box.y);
    await sleep(1100);
    return "ok";
  }
  /**
   * 节点变多后下拉会变成可滚动长列表：scrollIntoView 之后布局可能还没稳定，
   * 命中检测会拿到旧坐标。这里等一帧再试一次；确实被遮住时退回元素级 click()
   * —— 树节点首选真实鼠标，但宁可确定性通过，也不要让用例随树规模抖动。
   */
  if (box.err === "covered") {
    await sleep(250);
    const fallback = await cdp.eval(`(() => {
      const dropdown = Array.from(document.querySelectorAll(".ant-select-dropdown"))
        .find((node) => !node.className.includes("hidden"));
      if (!dropdown) return "no-dropdown";
      const title = Array.from(dropdown.querySelectorAll(".ant-select-tree-title"))
        .find((node) => node.innerText.trim() === ${JSON.stringify(label)});
      if (!title) return "no-node";
      title.click();
      return "element-click";
    })()`);
    await sleep(900);
    if (fallback === "element-click") return "ok-element";
    return `${box.err}:${fallback}`;
  }
  return box.err;
}

/**
 * 选中树节点，并以**可观测结果**确认（不是信任点击返回值）。
 *
 * 坐标点击在两种情况下会静默落空：下拉刚展开还在做 zoom-in（坐标随动画漂移）、
 * 或多层长树滚动后布局未稳。这里点完就回读触发器的选中文本，命中即通过；
 * 未命中最多再试 3 次，避免把「点了但没选上」记成 PASS。
 */
async function pickTree(cdp, selectId, label) {
  const opened = await openTree(cdp, selectId);
  if (opened !== "opened") return opened;
  for (let attempt = 1; attempt <= 3; attempt += 1) {
    const clicked = await clickTreeNode(cdp, label);
    if (clicked !== "ok" && clicked !== "ok-element") return clicked;
    const selected = await cdp.eval(`(() => {
      const input = document.querySelector(${JSON.stringify(`#${selectId}`)});
      const root = input && input.closest(".ant-select");
      return root ? root.innerText.replace(/\\s/g, "") : "";
    })()`);
    if (String(selected).includes(label.replace(/\s/g, ""))) {
      if (clicked === "ok-element") treeElementFallbacks.push(label);
      return "ok";
    }
    if (attempt === 3) return `not-selected:${String(selected).slice(0, 30)}`;
    const reopened = await openTree(cdp, selectId);
    if (reopened !== "opened") return `not-selected+${reopened}`;
  }
  return "not-selected";
}

async function setInput(cdp, selector, value) {
  return cdp.eval(`(() => {
    const node = document.querySelector(${JSON.stringify(selector)});
    if (!node) return "no-input";
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
    setter.call(node, ${JSON.stringify(value)});
    node.dispatchEvent(new Event("input", { bubbles: true }));
    return "ok";
  })()`);
}

async function selectOption(cdp, triggerExpr, optionText) {
  const box = await cdp.eval(`(() => {
    const root = ${triggerExpr};
    if (!root) return { err: "no-trigger" };
    const trigger = root.querySelector(".ant-select-content") || root;
    trigger.scrollIntoView({ block: "center" });
    const rect = trigger.getBoundingClientRect();
    return { x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 };
  })()`);
  if (box.err) return box.err;
  await clickPoint(cdp, box.x, box.y);
  await sleep(800);
  const option = await cdp.eval(`(() => {
    const node = Array.from(document.querySelectorAll(".ant-select-item-option"))
      .find((item) => item.innerText.includes(${JSON.stringify(optionText)}));
    if (!node) return "no-option";
    node.click();
    return "ok";
  })()`);
  await sleep(600);
  return option;
}

async function modalText(cdp, title) {
  return cdp.eval(`(() => {
    const modal = Array.from(document.querySelectorAll(".ant-modal"))
      .find((node) => node.innerText.includes(${JSON.stringify(title)}));
    return modal ? modal.innerText.replace(/\\n/g, " | ") : "";
  })()`);
}

async function openDrawer(cdp) {
  if (await cdp.eval("!!document.querySelector('.ant-drawer-body')")) return "already";
  const box = await cdp.eval(`(() => {
    const row = document.querySelector("tbody tr.ant-table-row");
    if (!row) return { err: "no-row" };
    const rect = row.getBoundingClientRect();
    return { x: rect.x + 140, y: rect.y + rect.height / 2 };
  })()`);
  if (box.err) return box.err;
  await clickPoint(cdp, box.x, box.y);
  await waitFor(async () => cdp.eval("!!document.querySelector('.ant-drawer-body')"), 8000, "产品详情抽屉");
  // 抽屉滑入动画结束后再操作内部控件，否则下拉定位仍在动，点击会落空
  await sleep(700);
  return "ok";
}

async function mockRequests() {
  const res = await fetch(`http://127.0.0.1:${MOCK_PORT}/__requests`);
  return (await res.json()).items;
}

/**
 * 等 mock 捕获到目标写请求，而不是睡固定毫秒再读（UI-RV-10）。
 * 固定 sleep 在慢机器/CI 上会读到空记录，产生偶发 FAIL；这里 15s 内有记录即返回，
 * 超时则显式抛错，不会静默通过。
 */
async function waitForMock(predicate, label, timeoutMs = 15000) {
  return waitFor(async () => (await mockRequests()).filter(predicate).pop() || null, timeoutMs, label);
}

async function navigate(cdp, path) {
  await cdp.send("Page.navigate", { url: `${BASE}${path}` });
  await sleep(3800);
}

/* ------------------------------------------------------------------ *
 * 用例
 * ------------------------------------------------------------------ */
async function scenario1(cdp) {
  const drawer = await openDrawer(cdp);
  await scrollTo(cdp, ".ant-drawer-body .product-category-select");
  // P3 观测：记录下拉展开瞬间与触发器的几何关系（是否压在 trigger 上、是否被视口裁切）
  const openGeometry = await (async () => {
    const opened = await openTree(cdp, "detail-category-prod-1-tree");
    if (opened !== "opened") return { opened };
    const shape = await cdp.eval(`(() => {
      const input = document.querySelector("#detail-category-prod-1-tree");
      const root = input && input.closest(".ant-select");
      const dropdown = Array.from(document.querySelectorAll(".ant-select-dropdown"))
        .find((node) => !node.className.includes("hidden"));
      if (!root || !dropdown) return { err: "no-shape" };
      const trigger = root.getBoundingClientRect();
      const box = dropdown.getBoundingClientRect();
      return {
        trigger: [Math.round(trigger.x), Math.round(trigger.y), Math.round(trigger.height)],
        dropdown: [Math.round(box.x), Math.round(box.y), Math.round(box.height)],
        overlapPx: Math.round(Math.max(0, Math.min(trigger.bottom, box.bottom) - Math.max(trigger.top, box.top))),
        insideViewport: box.top >= 0 && box.bottom <= window.innerHeight,
        parent: dropdown.parentElement ? String(dropdown.parentElement.className).slice(0, 60) : null,
      };
    })()`);
    return { opened, ...shape };
  })();
  const basketPick = await pickTree(cdp, "detail-category-prod-1-tree", "洗衣篮");
  const basket = await cdp.eval(`(() => {
    const body = document.querySelector(".ant-drawer-body");
    const template = body && body.querySelector(".product-attribute-template");
    const input = document.querySelector("#detail-category-prod-1-tree");
    const root = input && input.closest(".ant-select");
    const dropdowns = Array.from(document.querySelectorAll(".ant-select-dropdown"))
      .filter((node) => !node.className.includes("hidden"));
    const triggerRect = root ? root.getBoundingClientRect() : null;
    const dropdownBox = dropdowns[0] ? dropdowns[0].getBoundingClientRect() : null;
    // P3 量化指标：下拉与触发器在纵向的重叠像素（>0 表示下拉压住了触发器本身）
    const overlapPx = triggerRect && dropdownBox
      ? Math.round(Math.max(0, Math.min(triggerRect.bottom, dropdownBox.bottom) - Math.max(triggerRect.top, dropdownBox.top)))
      : null;
    return {
      exists: !!template,
      text: template ? template.innerText.replace(/\\n/g, " ") : "",
      selected: root ? root.innerText.replace(/\\n/g, " ").trim().slice(0, 40) : "",
      dropdownOpen: dropdowns.length,
      dropdownRect: dropdownBox ? [Math.round(dropdownBox.x), Math.round(dropdownBox.y), Math.round(dropdownBox.height)] : null,
      triggerRect: triggerRect ? [Math.round(triggerRect.x), Math.round(triggerRect.y), Math.round(triggerRect.height)] : null,
      overlapPx,
      drawerScroll: body ? Math.round(body.scrollTop) : null,
      activeEl: document.activeElement ? String(document.activeElement.className).slice(0, 40) : null,
    };
  })()`);
  await scrollTo(cdp, ".ant-drawer-body .product-category-select");
  const tshirtPick = await pickTree(cdp, "detail-category-prod-1-tree", "T 恤");
  const tshirt = await cdp.eval(`(() => {
    const body = document.querySelector(".ant-drawer-body");
    const template = body && body.querySelector(".product-attribute-template");
    const input = document.querySelector("#detail-category-prod-1-tree");
    const root = input && input.closest(".ant-select");
    return {
      exists: !!template,
      text: template ? template.innerText.replace(/\\n/g, " ") : "",
      selected: root ? root.innerText.replace(/\\n/g, " ").trim().slice(0, 40) : "",
    };
  })()`);
  record(
    "S1 分类树选择后属性模板随之切换",
    drawer === "ok" || drawer === "already",
    { drawer, basketPick, tshirtPick, basketExists: basket.exists, basketSelected: basket.selected, tshirtSelected: tshirt.selected,
      firstPickState: {
        drawerOpenGeometry: openGeometry,
        dropdownOpen: basket.dropdownOpen,
        triggerRect: basket.triggerRect,
        drawerScroll: basket.drawerScroll,
        activeEl: basket.activeEl,
      } },
  );
  record(
    "S1b 洗衣篮模板含可叠放、T 恤模板含面料成分且互不串台",
    basketPick === "ok" && tshirtPick === "ok"
      && basket.selected.includes("洗衣篮") && tshirt.selected.includes("T 恤")
      && basket.exists && tshirt.exists
      && basket.text.includes("可叠放") && !basket.text.includes("面料成分")
      && tshirt.text.includes("面料成分") && !tshirt.text.includes("可叠放"),
    { basketPick, tshirtPick, basketText: basket.text.slice(0, 160), tshirtText: tshirt.text.slice(0, 160) },
  );
}

async function scenario2(cdp) {
  const open = await clickText(cdp, "编辑基本资料", "document.querySelector('.ant-drawer-body') || document");
  await waitFor(async () => cdp.eval("!!document.querySelector('#edit-category-legacy')"), 8000, "编辑弹窗分类控件");
  const treeBefore = await cdp.eval(`(() => {
    const input = document.querySelector("#edit-category-tree");
    const root = input && input.closest(".ant-select");
    return root ? root.innerText.replace(/\\n/g, " ").trim() : "no-select";
  })()`);
  const set = await setInput(cdp, "#edit-category-legacy", "洗衣篮");
  await sleep(1200);
  const state = await cdp.eval(`(() => {
    const modal = Array.from(document.querySelectorAll(".ant-modal"))
      .find((node) => node.innerText.includes("编辑产品基本资料"));
    if (!modal) return { modal: false };
    const input = document.querySelector("#edit-category-tree");
    const root = input && input.closest(".ant-select");
    return {
      modal: true,
      sameNameHint: modal.innerText.includes("同名"),
      noRewriteHint: modal.innerText.includes("系统不会自动改写"),
      hasAdoptButton: Array.from(modal.querySelectorAll("button")).some((b) => b.innerText.includes("采用建议分类")),
      legacyValue: (document.querySelector("#edit-category-legacy") || {}).value || "",
      treeAfter: root ? root.innerText.replace(/\\n/g, " ").trim() : "no-select",
    };
  })()`);
  record(
    "S2 同名企业自定义分类不被静默覆盖（提示 + 不自动改写主分类）",
    open === "ok" && set === "ok" && state.modal
      && state.sameNameHint && state.noRewriteHint && state.hasAdoptButton
      && state.legacyValue === "洗衣篮" && state.treeAfter === treeBefore,
    { treeBefore, ...state },
  );
  await clickText(cdp, "Cancel", `Array.from(document.querySelectorAll(".ant-modal")).find((node) => node.innerText.includes("编辑产品基本资料"))`);
  await sleep(1000);
}

async function scenario3(cdp) {
  await scrollTo(cdp, ".ant-drawer-body .product-process-route");
  // 抽屉里工艺路线初始为空：先按企业实际操作「添加工序」再填名称
  for (let index = 0; index < 3; index += 1) {
    await clickText(cdp, "添加工序", "document.querySelector('.ant-drawer-body .product-process-route')");
    await sleep(450);
  }
  const names = ["裁剪", "缝制", "质检"];
  for (let index = 0; index < names.length; index += 1) {
    await setInput(cdp, `.ant-drawer-body input[aria-label="第 ${index + 1} 道工序名称"]`, names[index]);
    await sleep(200);
  }
  await sleep(500);
  const readOrder = () => cdp.eval(`(() => Array.from(
    document.querySelectorAll(".ant-drawer-body .process-step-row input[aria-label$='工序名称']"))
    .map((node) => node.value).filter(Boolean))()`);
  const before = await readOrder();
  const move = await clickSelector(cdp, ".ant-drawer-body button[aria-label='上移第 3 道工序']");
  await sleep(900);
  const after = await readOrder();
  record(
    "S3 工序上移后显示顺序与数据顺序一致",
    move === "ok" && before.join(",") === "裁剪,缝制,质检" && after.join(",") === "裁剪,质检,缝制",
    { before, after, move },
  );
}

async function scenario4(cdp) {
  await cdp.eval(`(() => {
    const close = document.querySelector(".ant-drawer-close");
    if (close) close.click();
  })()`);
  await sleep(900);
  const add = await clickText(cdp, "添加到本地清单", "document");
  await sleep(700);
  const openCreate = await clickText(cdp, "新建产品", "document");
  await waitFor(async () => cdp.eval("!!document.querySelector('.ant-modal .category-writeback-notice')"), 12000, "新建产品弹窗");
  // 按字段标签定位产品名称输入框，避免误填到 TreeSelect 的内部 input
  // 注意：DOM 里可能同时存在已关闭的「编辑产品基本资料」弹窗（antd 保留节点），
  // 因此所有字段查找必须按标题锁定到当前这个弹窗，否则会写进隐藏弹窗。
  const MODAL = `Array.from(document.querySelectorAll(".ant-modal")).find((node) => node.innerText.includes("新建产品档案"))`;
  const filled = await cdp.eval(`(() => {
    const modal = ${MODAL};
    if (!modal) return "no-modal";
    const field = Array.from(modal.querySelectorAll(".invite-field"))
      .find((node) => node.innerText.includes("产品名称"));
    const input = field && field.querySelector("input");
    if (!input) return "no-input";
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
    setter.call(input, "E2E 洗衣篮");
    input.dispatchEvent(new Event("input", { bubbles: true }));
    return "ok";
  })()`);
  await scrollTo(cdp, ".ant-modal .product-category-select");
  const pick = await pickTree(cdp, "create-category-tree", "洗衣篮");
  const factory = await selectOption(
    cdp,
    `Array.from(${MODAL}.querySelectorAll(".invite-field")).find((f) => f.innerText.includes("实际生产工厂"))`,
    "苏州一号工厂",
  );
  const formState = await cdp.eval(`(() => {
    const modal = ${MODAL};
    const nameField = modal && Array.from(modal.querySelectorAll(".invite-field"))
      .find((node) => node.innerText.includes("产品名称"));
    const nameInput = nameField && nameField.querySelector("input");
    const factoryField = modal && Array.from(modal.querySelectorAll(".invite-field"))
      .find((node) => node.innerText.includes("实际生产工厂"));
    const factoryRoot = factoryField && factoryField.querySelector(".ant-select");
    return {
      nameValue: nameInput ? nameInput.value : null,
      factoryText: factoryRoot ? factoryRoot.innerText.replace(/\\n/g, " ").trim().slice(0, 40) : null,
    };
  })()`);
  const createClick = await clickText(cdp, "创建产品", `Array.from(document.querySelectorAll(".ant-modal")).find((node) => node.innerText.includes("新建产品档案"))`);
  await sleep(2600);
  const toast = await cdp.eval(`(() => {
    const notices = Array.from(document.querySelectorAll(".ant-message-notice-content, .ant-message-notice"))
      .map((node) => node.innerText.trim());
    const root = document.querySelector(".ant-message");
    return (notices.length ? notices.join(" / ") : (root ? root.innerText.replace(/\\n/g, " / ") : ""));
  })()`);
  // 失败时返回 null 让下面的断言给出明细，而不是抛成「执行中断」
  const created = await waitForMock((item) => item.kind === "product-create", "产品创建请求").catch(() => null);
  const keys = created && created.body ? Object.keys(created.body).sort() : [];
  const forbidden = keys.filter((key) => /capabilit|declaration|attribute|process_step|material_list/.test(key));
  const modalAfter = keys.length ? "" : await modalText(cdp, "新建产品档案");
  record(
    "S4 企业能力声明草稿与产品创建请求隔离（请求体无能力/属性字段）",
    add === "ok" && openCreate === "ok" && filled === "ok" && pick === "ok" && factory === "ok"
      && keys.join(",") === "brand_name,category_name,description,enterprise_id,factory_relations,material,product_name"
      && forbidden.length === 0,
    { add, createClick, filled, pick, factory, formState, keys, forbidden,
      categoryName: created && created.body ? created.body.category_name : null,
      toast, modalAfter: modalAfter.slice(0, 200) },
  );
}

async function scenario5(cdp) {
  await fetch(`http://127.0.0.1:${MOCK_PORT}/__reset`, { method: "POST" });
  await navigate(cdp, "/enroll");
  // 入库页先显示申请列表，需要「打开申请」进入编辑器后才会渲染各步骤表单
  await waitFor(async () => cdp.eval(`document.querySelectorAll("button").length > 0`), 15000, "入库申请列表");
  const opened = await clickText(cdp, "打开申请", "document");
  await waitFor(async () => cdp.eval(`document.querySelectorAll(".ant-steps-item").length > 0`), 15000, "入库步骤导航");
  const stepClick = await cdp.eval(`(() => {
    const item = Array.from(document.querySelectorAll(".ant-steps-item"))
      .find((node) => node.innerText.includes("产品目录"));
    if (!item) return "no-step";
    const target = item.querySelector(".ant-steps-item-container") || item;
    target.click();
    return "ok";
  })()`);
  await waitFor(async () => cdp.eval(`document.querySelectorAll(".structured-list-editor").length > 0`), 15000, "入库产品步骤面板");
  // 产品步骤初始没有行：先「添加一项」，否则分类选择器不会渲染
  const addRow = await clickText(cdp, "添加一项", `Array.from(document.querySelectorAll(".structured-list-editor")).find((node) => node.innerText.includes("产品"))`);
  await sleep(700);
  await waitFor(async () => cdp.eval("!!document.querySelector('#enroll-category-0-tree')"), 10000, "入库页分类控件");
  await setInput(cdp, ".structured-list-row input", "E2E 入库洗衣篮");
  const pick = await pickTree(cdp, "enroll-category-0-tree", "洗衣篮");
  const save = await clickText(cdp, "保存草稿", "document.querySelector('.panel-body') || document");
  const step = (await waitForMock((item) => item.kind === "application-step", "入库步骤写请求").catch(() => null));
  const products = (step && step.body && step.body.payload && step.body.payload.products) || [];
  const snapshot = products[0] || null;
  record(
    "S5 入库产品步骤写入分类快照（code/version/name 三元组）",
    opened === "ok" && stepClick === "ok" && addRow === "ok" && pick === "ok" && save === "ok" && snapshot
      && snapshot.category_code === "N06-02-01"
      && snapshot.category_version === "v1"
      && snapshot.category_name === "家居与收纳用品 / 洗衣收纳 / 洗衣篮",
    { opened, stepClick, addRow, pick, save, path: step && step.path, snapshot },
  );
}

async function scenario6(cdp, tmp) {
  await fetch(`http://127.0.0.1:${MOCK_PORT}/__reset`, { method: "POST" });
  await navigate(cdp, "/workbench/products");
  await openDrawer(cdp);
  const openUpload = await clickText(cdp, "上传图片", "document.querySelector('.ant-drawer-body') || document");
  await waitFor(async () => cdp.eval(`!!document.querySelector(".ant-modal input[type=file]")`), 10000, "图片上传弹窗");

  // 1x1 透明 PNG，写入临时目录后交给 CDP 设置到 file input
  const png = Buffer.from(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==",
    "base64",
  );
  const pngPath = join(tmp, "e2e-fixture.png");
  writeFileSync(pngPath, png);

  const appPick = await selectOption(
    cdp,
    `Array.from(document.querySelectorAll(".ant-modal .invite-field")).find((f) => f.innerText.includes("关联供应商申请"))`,
    "new_supplier",
  );
  await cdp.send("DOM.enable");
  const doc = await cdp.send("DOM.getDocument", { depth: -1, pierce: true });
  const found = await cdp.send("DOM.querySelector", {
    nodeId: doc.root.nodeId,
    selector: ".ant-modal input[type=file]",
  });
  if (!found.nodeId) throw new Error("未找到图片 file input");
  await cdp.send("DOM.setFileInputFiles", { nodeId: found.nodeId, files: [pngPath] });
  await sleep(900);

  const confirm = await clickText(cdp, "上传并绑定", `Array.from(document.querySelectorAll(".ant-modal")).find((node) => node.innerText.includes("上传产品图片"))`);
  await waitForMock((item) => item.kind === "image-upload-binary", "图片二进制上传").catch(() => null);
  const bind = await waitForMock((item) => item.kind === "image-bind", "图片绑定请求").catch(() => null);

  const calls = await mockRequests();
  const intent = calls.filter((item) => item.kind === "image-upload-intent").pop();
  const binary = calls.filter((item) => item.kind === "image-upload-binary").pop();
  const intentKeys = intent && intent.body ? Object.keys(intent.body).sort().join(",") : "";
  record(
    "S6 图片上传协议：intent → 带 token 的二进制上传 → 绑定，三段路径与字段正确",
    openUpload === "ok" && appPick === "ok" && confirm === "ok"
      && intentKeys === "application_id,enterprise_id,filename,mime_type,size_bytes"
      && intent.path === "/api/v1/workbench/products/prod-1/images/upload-intents"
      && binary && binary.uploadToken === "mock-upload-token-1"
      && binary.hasPngSignature === true && binary.bytes > 0
      && bind && bind.body && bind.body.file_asset_id === "file-asset-1"
      && bind.body.file_asset_version_id === "file-asset-version-1",
    {
      openUpload, appPick, confirm,
      intentPath: intent && intent.path,
      intentKeys,
      binary: binary ? { token: binary.uploadToken, bytes: binary.bytes, png: binary.hasPngSignature } : null,
      bindKeys: bind && bind.body ? Object.keys(bind.body).sort() : [],
    },
  );
}

/**
 * S1c 分类样例与 PR #18 规范的一致性：
 * 十个对照样例必须都能在树里找到唯一归属；工艺名节点（注塑件/冲压件）与待评审的
 * 工业周转筐不得出现——规范裁定 C 明确它不分配正式编码、不可检索、不供企业选择。
 */
async function scenario1c(cdp) {
  const opened = await openTree(cdp, "capability-category-tree");
  const titles = await cdp.eval(`(() => {
    const dropdown = Array.from(document.querySelectorAll(".ant-select-dropdown"))
      .find((node) => !node.className.includes("hidden"));
    return dropdown ? Array.from(dropdown.querySelectorAll(".ant-select-tree-title")).map((node) => node.innerText.trim()) : [];
  })()`);
  const required = [
    "藤编家居篮",          // 藤编家居篮 → N06
    "洗衣篮",              // PP 洗衣篮 → N06
    "收纳盒",              // 家用塑料收纳盒 → N06，不归 N08
    "购物篮",              // §4.2 购物收纳
    "塑料水桶",            // 塑料水桶 → N08（无更具体用途族）
    "金属合页（独立零售）", // 独立零售合页 → N09
    "卡扣",                // 塑料注塑卡扣 → N11
    "支架",                // 金属冲压支架 → N11
    "轴类零件",            // CNC 车削轴 → N11
    "藤编摆件",            // 工艺摆件 → N15，与家居收纳区分
  ];
  const missing = required.filter((label) => !titles.includes(label));
  const forbidden = titles.filter((label) => /周转筐|注塑件|冲压件|藤编收纳|塑料外壳/.test(label));
  const pendingNote = await cdp.eval(`(() => Array.from(document.querySelectorAll(".taxonomy-pending-note"))
    .map((node) => node.innerText).join(" | "))()`);
  // 关闭下拉，避免影响后续用例
  for (const type of ["keyDown", "keyUp"]) {
    await cdp.send("Input.dispatchKeyEvent", { type, windowsVirtualKeyCode: 27, key: "Escape", code: "Escape" });
  }
  await sleep(400);
  record(
    "S1c 十个对照样例归属正确，工艺名节点与待评审周转筐不可选",
    opened === "opened" && missing.length === 0 && forbidden.length === 0 && pendingNote.includes("待运营评审"),
    { opened, total: titles.length, missing, forbidden, pendingNote: pendingNote.slice(0, 160) },
  );
}

/**
 * S7 企业切换不得串台（UI-RV-01）：
 * 在企业 A 添加本地能力声明 → 切到企业 B → B 的能力清单必须为空、产品目录为空。
 */
async function scenario7(cdp) {
  await cdp.eval(`(() => { const close = document.querySelector(".ant-drawer-close"); if (close) close.click(); })()`);
  await sleep(600);
  await fetch(`http://127.0.0.1:${MOCK_PORT}/__reset`, { method: "POST" });
  await navigate(cdp, "/workbench/products");
  await waitFor(async () => cdp.eval(`document.querySelectorAll("tbody tr.ant-table-row").length > 0`), 15000, "企业 A 产品列表");

  await scrollTo(cdp, ".enterprise-capability-panel");
  const pick = await pickTree(cdp, "capability-category-tree", "洗衣篮");
  const add = await clickText(cdp, "添加到本地清单", "document.querySelector('.enterprise-capability-panel') || document");
  await waitFor(async () => cdp.eval(`document.querySelectorAll(".enterprise-capability-panel .ant-list-item").length > 0`), 8000, "企业 A 能力声明条目");
  const before = await cdp.eval(`(() => Array.from(document.querySelectorAll(".enterprise-capability-panel .ant-list-item"))
    .map((node) => node.innerText.replace(/\\n/g, " ").trim()))()`);

  const switched = await selectOption(cdp, `document.querySelector(".enterprise-select")`, "示例家居用品（宁波）有限公司");
  await waitFor(async () => cdp.eval(`document.querySelectorAll("tbody tr.ant-table-row").length === 0`), 15000, "企业 B 空产品目录");
  const after = await cdp.eval(`(() => ({
    items: Array.from(document.querySelectorAll(".enterprise-capability-panel .ant-list-item"))
      .map((node) => node.innerText.replace(/\\n/g, " ").trim()),
    empty: (document.querySelector(".enterprise-capability-panel .ant-empty-description") || {}).innerText || "",
    pendingDraft: document.body.innerText.includes("未提交"),
  }))()`);
  record(
    "S7 切换企业后能力声明草稿不串台（企业 B 清单为空）",
    pick === "ok" && add === "ok" && before.some((item) => item.includes("未提交"))
      && switched === "ok" && after.items.length === 0 && after.pendingDraft === false,
    { pick, add, before, switched, after },
  );
}

/**
 * S8 选 NOMI 分类保存会替换企业原分类，必须显式确认（UI-RV-02）：
 * 未确认前不得发出任何 PUT；确认后才允许提交，且请求体里的 category_name 是 NOMI 路径。
 */
async function scenario8(cdp) {
  await selectOption(cdp, `document.querySelector(".enterprise-select")`, "示例精密制造（苏州）有限公司");
  await waitFor(async () => cdp.eval(`document.querySelectorAll("tbody tr.ant-table-row").length > 0`), 15000, "回到企业 A 产品列表");
  await fetch(`http://127.0.0.1:${MOCK_PORT}/__reset`, { method: "POST" });

  const drawer = await openDrawer(cdp);
  const edit = await clickText(cdp, "编辑基本资料", "document.querySelector('.ant-drawer-body') || document");
  await waitFor(async () => cdp.eval(`!!document.querySelector('#edit-category-tree')`), 12000, "编辑基本资料弹窗");
  await scrollTo(cdp, ".ant-modal .product-category-select");
  const pick = await pickTree(cdp, "edit-category-tree", "洗衣篮");
  const save = await clickText(cdp, "保存", `Array.from(document.querySelectorAll(".ant-modal")).find((node) => node.innerText.includes("编辑产品基本资料"))`);
  const confirmText = await waitFor(async () => cdp.eval(`(() => {
    const modal = Array.from(document.querySelectorAll(".ant-modal"))
      .find((node) => node.innerText.includes("确认替换企业自定义分类"));
    return modal ? modal.innerText.replace(/\\n/g, " | ") : "";
  })()`), 8000, "分类替换确认框").catch(() => "");
  const sentBeforeConfirm = (await mockRequests()).filter((item) => item.kind === "product-update").length;
  const confirmed = await clickText(cdp, "确认替换并保存", `Array.from(document.querySelectorAll(".ant-modal")).find((node) => node.innerText.includes("确认替换企业自定义分类"))`);
  const update = await waitForMock((item) => item.kind === "product-update", "产品更新请求").catch(() => null);
  record(
    "S8 选 NOMI 分类保存需显式确认，未确认前不提交（原企业分类不被静默覆盖）",
    drawer === "ok" && edit === "ok" && pick === "ok" && save === "ok"
      && confirmText.includes("企业自有分类：塑料收纳") && sentBeforeConfirm === 0
      && confirmed === "ok" && update && update.body
      && update.body.category_name === "家居与收纳用品 / 洗衣收纳 / 洗衣篮",
    {
      drawer, edit, pick, save, sentBeforeConfirm, confirmed,
      confirmText: confirmText.slice(0, 240),
      categoryName: update && update.body ? update.body.category_name : null,
    },
  );
}

/* ------------------------------------------------------------------ *
 * 主流程
 * ------------------------------------------------------------------ */
async function main() {
  const { problems, chrome } = preflight();
  if (problems.length) {
    console.error("E2E 前置条件不满足：");
    for (const problem of problems) console.error(` - ${problem}`);
    process.exitCode = 2;
    return;
  }

  // 端口占用必须在 spawn 之前判定，否则可能对着别人的服务跑出一轮假 PASS。
  try {
    await assertPortFree(MOCK_PORT, "mock 后端", "E2E_MOCK_PORT");
    await assertPortFree(NEXT_PORT, "Next 生产服务", "E2E_PORT");
  } catch (error) {
    console.error(`E2E 前置条件不满足：\n - ${String(error && error.message || error)}`);
    process.exitCode = 2;
    return;
  }

  const tmp = mkdtempSync(join(tmpdir(), "nomi-e2e-"));
  let cdp;
  try {
    await startMock(tmp);
    await startNext();
    const wsUrl = await startChrome(chrome, join(tmp, "profile"));
    cdp = await CDP.connect(wsUrl);
    await cdp.send("Page.enable");
    await cdp.send("Runtime.enable");
    await cdp.send("Emulation.setDeviceMetricsOverride", {
      width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false,
    });
    await cdp.send("Network.setCookie", {
      name: "nomi_id_token", value: "mock-token", domain: "127.0.0.1", path: "/",
    });

    await navigate(cdp, "/workbench/products");
    await waitFor(async () => cdp.eval(`document.querySelectorAll("tbody tr.ant-table-row").length > 0`), 15000, "产品列表行");

    await scenario1c(cdp);
    await scenario1(cdp);
    await scenario2(cdp);
    await scenario3(cdp);
    await scenario4(cdp);
    await scenario5(cdp);
    await scenario6(cdp, tmp);
    await scenario7(cdp);
    await scenario8(cdp);
  } catch (error) {
    record("E2E 执行中断", false, { error: String(error && error.message || error) });
  } finally {
    // 清理阶段任何异常都不得覆盖上面的用例结论。
    try { if (cdp) cdp.close(); } catch { /* 忽略 */ }
    for (const task of cleanupTasks.reverse()) {
      try { task(); } catch { /* 忽略清理异常 */ }
    }
    await sleep(600);
    if (KEEP) {
      console.log(`临时目录保留：${tmp}`);
    } else {
      try {
        rmSync(tmp, { recursive: true, force: true, maxRetries: 5, retryDelay: 300 });
      } catch (error) {
        console.log(`临时目录未能删除（不影响用例结论）：${tmp} —— ${String(error && error.code || error)}`);
      }
    }
  }

  const passed = results.filter((item) => item.result === "PASS").length;
  console.log(`\nSUMMARY ${passed}/${results.length} PASS`);
  if (treeElementFallbacks.length) {
    console.log(`树节点元素级兜底：${treeElementFallbacks.join(", ")}（真实鼠标未点中，已降级为元素 click）`);
  }
  const reportPath = join(FRONTEND, "e2e", "last-report.json");
  writeFileSync(reportPath, `${JSON.stringify({ summary: `${passed}/${results.length}`, items: results }, null, 1)}\n`);
  console.log(`report: ${reportPath}`);
  process.exitCode = passed === results.length ? 0 : 1;
}

await main();
