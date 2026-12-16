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
/**
 * 只跑指定场景（例：`E2E_ONLY=S11 npm run e2e` 做窄屏矩阵单点复现）。
 * 完整回归仍是不带该变量的默认行为；这里只是缩短「改一处断言 → 复跑」的回路，
 * 不改变任何用例内容，也不允许用它跑出「全绿」结论（SUMMARY 行会标出过滤状态）。
 */
const ONLY = (process.env.E2E_ONLY || "").split(",").map((item) => item.trim()).filter(Boolean);
/** 只跑指定视口标签（例：`E2E_VIEWPORT=320x568`）。 */
const VIEWPORT_FILTER = (process.env.E2E_VIEWPORT || "").trim();
const runs = (tag) => ONLY.length === 0 || ONLY.includes(tag);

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

/** 当前 mock 子进程，供 fail-closed 阶段重启成 empty / error 形态。 */
let mockChild = null;

async function startMock(tmp, taxonomyMode = "") {
  const child = spawn(process.execPath, [join(HERE, "mock-server.mjs")], {
    env: { ...process.env, PORT: String(MOCK_PORT), RECORD_DIR: tmp, TAXONOMY_MODE: taxonomyMode },
    stdio: ["ignore", "pipe", "pipe"],
  });
  mockChild = child;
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

/** 把分类数据源切到另一种形态：必须等旧进程真正退出、端口释放后再起，否则会连到旧服务。 */
async function restartMockWithTaxonomy(tmp, mode) {
  if (mockChild) killTree(mockChild);
  const freed = await waitFor(async () => {
    try {
      await fetch(`http://127.0.0.1:${MOCK_PORT}/__health`, { signal: AbortSignal.timeout(800) });
      return false;
    } catch {
      return true;
    }
  }, 15000, "旧 mock 退出与端口释放");
  if (!freed) throw new Error(`旧 mock 未能释放端口 ${MOCK_PORT}，无法切换分类数据源为 ${mode}`);
  await startMock(tmp, mode);
  // 确认切换真的生效：直接读分类端点（mock 要求 Bearer 头，否则回 401），
  // 形态不符就报错，避免「以为切了其实没切」
  const res = await fetch(`http://127.0.0.1:${MOCK_PORT}/api/v1/workbench/product-categories`, {
    headers: { authorization: "Bearer mock-token" },
  });
  if (mode === "error") {
    if (res.status !== 503) throw new Error(`期望分类端点返回 503，实际 ${res.status}`);
    return;
  }
  const body = await res.json();
  if (!Array.isArray(body.items) || body.items.length !== 0) {
    throw new Error(`期望分类端点返回空 items，实际 ${JSON.stringify(body).slice(0, 120)}`);
  }
}

async function startNext() {
  const nextBin = join(FRONTEND, "node_modules", "next", "dist", "bin", "next");
  const child = spawn(process.execPath, [nextBin, "start", "-H", "127.0.0.1", "-p", String(NEXT_PORT)], {
    cwd: FRONTEND,
    // BFF 的公开来源白名单：未配置时 /api/backend 一律 503（public_origin_not_configured），
    // e2e 的 Next 服务只监听 HTTP 回环地址，故显式把 BASE 设为唯一可信来源。
    env: { ...process.env, NOMI_API_BASE_URL: `http://127.0.0.1:${MOCK_PORT}`, NOMI_PUBLIC_ORIGINS: process.env.NOMI_PUBLIC_ORIGINS || BASE },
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

/** 按选择器取元素矩形中心做真实坐标点击；找不到或不可见时返回 false。 */
async function clickSelector(cdp, selector) {
  const point = await cdp.eval(`(() => {
    const node = document.querySelector(${JSON.stringify(selector)});
    if (!node) return null;
    const r = node.getBoundingClientRect();
    if (r.width === 0 || r.height === 0) return null;
    return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) };
  })()`);
  if (!point) return false;
  await clickPoint(cdp, point.x, point.y);
  return true;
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
  // 只在必要时滚动：trigger 不在视口内，或下方剩的空间放不下下拉（约 256px）。
  // 无条件 scrollIntoView({block:"start"}) 会在「编辑模态高于视口」时把 trigger 顶到
  // 视口边缘，随后的坐标点击落空 —— 那是脚本自身的滚动问题，不能记成 UI 缺陷。
  // 反向也要顾到：320×568 / 667×375 下若停在原地，下拉会超出视口并与 trigger 重叠。
  const scrolled = await cdp.eval(`(() => {
    const input = document.querySelector(${JSON.stringify(`#${selectId}`)});
    const root = input.closest(".ant-select");
    const trigger = root.querySelector(".ant-select-content") || root;
    const rect = trigger.getBoundingClientRect();
    const inView = rect.top >= 0 && rect.bottom <= window.innerHeight && rect.width > 0;
    const spaceBelow = window.innerHeight - rect.bottom;
    const needScroll = !inView || spaceBelow < 300;
    if (needScroll) trigger.scrollIntoView({ block: "start" });
    return needScroll;
  })()`);
  if (scrolled) await sleep(200);
  // 等 trigger 几何连续两次一致再点：抽屉滑入、滚动落定都会让坐标漂。
  let stable = "";
  for (let index = 0; index < 25; index += 1) {
    const rect = await cdp.eval(`(() => {
      const input = document.querySelector(${JSON.stringify(`#${selectId}`)});
      const root = input.closest(".ant-select");
      const trigger = root.querySelector(".ant-select-content") || root;
      const box = trigger.getBoundingClientRect();
      return [Math.round(box.x), Math.round(box.y), Math.round(box.width), Math.round(box.height)].join(",");
    })()`);
    if (rect && rect === stable) break;
    stable = rect;
    await sleep(100);
  }
  const point = await cdp.eval(`(() => {
    const input = document.querySelector(${JSON.stringify(`#${selectId}`)});
    const root = input.closest(".ant-select");
    const trigger = root.querySelector(".ant-select-content") || root;
    const box = trigger.getBoundingClientRect();
    return {
      x: box.x + box.width / 2,
      y: box.y + box.height / 2,
      rect: [Math.round(box.x), Math.round(box.y), Math.round(box.width), Math.round(box.height)],
      inViewport: box.top >= 0 && box.bottom <= window.innerHeight,
    };
  })()`);
  if (!point.inViewport) return "out-of-viewport";
  await clickPoint(cdp, point.x, point.y);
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
    // 受控组件必须走原型 setter；textarea（antd Input.TextArea）与 input 的原型不同，
    // 混用会抛 TypeError: Illegal invocation。
    const proto = node.tagName === "TEXTAREA" ? window.HTMLTextAreaElement.prototype : window.HTMLInputElement.prototype;
    const setter = Object.getOwnPropertyDescriptor(proto, "value").set;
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

/**
 * 页面内「真的可见」判定片段（可以直接嵌进 cdp.eval 的模板里当函数用）。
 *
 * antd 关闭 Modal/Drawer 后节点仍留在 DOM，`.ant-modal` / `.ant-drawer-body` 这类
 * 选择器命中的可能是上一轮已经关掉的残影。只用 querySelector 判断「有没有」会
 * 把「已关闭」当成「已打开」，进而点到隐藏节点、读到上一条文案 —— 必须按几何 +
 * 计算样式判定。
 */
const VISIBLE_FN = `(node) => {
  if (!node) return false;
  const rect = node.getBoundingClientRect();
  if (!(rect.width > 0 && rect.height > 0)) return false;
  const host = node.closest(".ant-modal-wrap") || node.closest(".ant-drawer");
  const style = host ? window.getComputedStyle(host) : null;
  if (style && style.display === "none") return false;
  if (style && (style.visibility === "hidden" || style.opacity === "0")) return false;
  return rect.right > 0 && rect.bottom > 0
    && rect.left < window.innerWidth && rect.top < window.innerHeight;
}`;

/** 抽屉是否真的打开：关掉的抽屉仍留着 `.ant-drawer-body`，必须量 wrapper 几何。 */
async function drawerIsOpen(cdp) {
  return cdp.eval(`(() => {
    const visible = ${VISIBLE_FN};
    const wrapper = document.querySelector(".ant-drawer-content-wrapper")
      || document.querySelector(".ant-drawer-content");
    if (!wrapper) return false;
    if (!visible(wrapper)) return false;
    const body = document.querySelector(".ant-drawer-body");
    return visible(body);
  })()`);
}

async function openDrawer(cdp) {
  if (await drawerIsOpen(cdp)) return "already";
  const box = await cdp.eval(`(() => {
    const row = document.querySelector("tbody tr.ant-table-row");
    if (!row) return { err: "no-row" };
    const rect = row.getBoundingClientRect();
    return { x: rect.x + 140, y: rect.y + rect.height / 2 };
  })()`);
  if (box.err) return box.err;
  await clickPoint(cdp, box.x, box.y);
  const opened = await waitFor(async () => drawerIsOpen(cdp), 8000, "产品详情抽屉").catch(() => false);
  if (!opened) return "no-drawer";
  // 抽屉滑入动画结束后再操作内部控件，否则下拉定位仍在动，点击会落空
  await sleep(700);
  return "ok";
}

/** 关掉当前打开的抽屉（只点真的可见的那个关闭按钮）。 */
async function closeDrawer(cdp) {
  const clicked = await cdp.eval(`(() => {
    const visible = ${VISIBLE_FN};
    const close = Array.from(document.querySelectorAll(".ant-drawer-close")).find(visible);
    if (!close) return "no-close";
    close.click();
    return "ok";
  })()`);
  if (clicked === "ok") {
    await waitFor(async () => (await drawerIsOpen(cdp)) === false, 6000, "抽屉关闭").catch(() => false);
    await sleep(300);
  }
  return clicked;
}

/** 取「当前可见」的那个 Modal 的文案；needle 用于区分同页多个弹窗。 */
async function visibleModalText(cdp, needle) {
  return cdp.eval(`(() => {
    const visible = ${VISIBLE_FN};
    const modal = Array.from(document.querySelectorAll(".ant-modal"))
      .find((node) => visible(node) && node.innerText.includes(${JSON.stringify(needle)}));
    return modal ? modal.innerText.replace(/\\s+/g, " ") : "";
  })()`);
}

/** 点「当前可见」弹窗里的按钮：隐藏残影里的同名按钮点下去不会产生任何真实交互。 */
async function clickVisibleButton(cdp, text, needle) {
  return cdp.eval(`(() => {
    const visible = ${VISIBLE_FN};
    const modal = Array.from(document.querySelectorAll(".ant-modal"))
      .find((node) => visible(node) && node.innerText.includes(${JSON.stringify(needle)}));
    if (!modal) return "no-modal";
    const target = Array.from(modal.querySelectorAll("button"))
      .find((node) => node.innerText.replace(/\\s/g, "") === ${JSON.stringify(text.replace(/\s/g, ""))});
    if (!target) return "no-button";
    if (target.disabled) return "disabled";
    target.click();
    return "ok";
  })()`);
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
  // 属性模板现在跟随「编辑基本资料」里的平台分类选择（详情区块只读展示已保存值），
  // 所以模板切换的用例搬进编辑弹窗，而不是在抽屉里点树。
  const edit = await clickText(cdp, "编辑基本资料", "document.querySelector('.ant-drawer-body') || document");
  await waitFor(async () => cdp.eval(`!!document.querySelector("#edit-category-tree")`), 12000, "编辑弹窗分类选择器");
  await sleep(300);

  const basketPick = await pickTree(cdp, "edit-category-tree", "洗衣篮");
  const basketTemplateReady = await waitFor(
    async () => cdp.eval(`!!document.querySelector("#attr-N06-02-01-stackable")`), 10000, "洗衣篮属性模板",
  ).then(() => true).catch(() => false);
  const basket = await cdp.eval(`(() => {
    const modal = Array.from(document.querySelectorAll(".ant-modal")).find((node) => node.innerText.includes("编辑产品基本资料"));
    const template = modal && modal.querySelector(".product-attribute-template");
    const input = document.querySelector("#edit-category-tree");
    const root = input && input.closest(".ant-select");
    const dropdowns = Array.from(document.querySelectorAll(".ant-select-dropdown")).filter((node) => !node.className.includes("hidden"));
    return {
      exists: !!template,
      text: modal ? modal.innerText.replace(/\\s+/g, " ") : "",
      selected: root ? root.innerText.replace(/\\s+/g, " ").trim().slice(0, 40) : "",
      dropdownOpen: dropdowns.length,
    };
  })()`);

  const tshirtPick = await pickTree(cdp, "edit-category-tree", "T 恤");
  const tshirtTemplateSettled = await waitFor(
    async () => cdp.eval(`(() => {
      const modal = Array.from(document.querySelectorAll(".ant-modal")).find((node) => node.innerText.includes("编辑产品基本资料"));
      return !!modal && (!!modal.querySelector(".product-attribute-template") || modal.innerText.includes("该分类尚未配置属性模板"));
    })()`), 10000, "T 恤属性模板状态",
  ).then(() => true).catch(() => false);
  const tshirt = await cdp.eval(`(() => {
    const modal = Array.from(document.querySelectorAll(".ant-modal")).find((node) => node.innerText.includes("编辑产品基本资料"));
    const template = modal && modal.querySelector(".product-attribute-template");
    const input = document.querySelector("#edit-category-tree");
    const root = input && input.closest(".ant-select");
    return {
      templateExists: !!template,
      text: modal ? modal.innerText.replace(/\\s+/g, " ") : "",
      selected: root ? root.innerText.replace(/\\s+/g, " ").trim().slice(0, 40) : "",
    };
  })()`);

  record(
    "S1 编辑弹窗里选分类后属性模板随之切换（两棵分类读到不同模板）",
    (drawer === "ok" || drawer === "already") && edit === "ok"
      && basketPick === "ok" && tshirtPick === "ok" && tshirtTemplateSettled === true
      && basket.selected.includes("洗衣篮") && tshirt.selected.includes("T 恤")
      && basket.text !== tshirt.text,
    { drawer, edit, basketPick, tshirtPick, basketTemplateReady, tshirtTemplateSettled,
      basketSelected: basket.selected, tshirtSelected: tshirt.selected,
      basketText: basket.text.slice(0, 160), tshirtText: tshirt.text.slice(0, 160) },
  );
  record(
    "S1b 洗衣篮模板含「可叠放」；平台未配置模板的分类显示未配置，不回退契约样例字段",
    basketPick === "ok" && tshirtPick === "ok" && basketTemplateReady === true
      && basket.exists === true
      && basket.text.includes("可叠放") && !basket.text.includes("面料成分")
      // T 恤在平台侧没有已发布模板：必须明确说未配置，不得把 fixture 的面料成分当成平台配置
      && tshirt.templateExists === false
      && tshirt.text.includes("该分类尚未配置属性模板")
      && !tshirt.text.includes("面料成分"),
    { basketPick, tshirtPick, basketText: basket.text.slice(0, 200), tshirtText: tshirt.text.slice(0, 200), tshirtTemplateExists: tshirt.templateExists },
  );

  await cdp.eval(`(() => {
    const modal = Array.from(document.querySelectorAll(".ant-modal")).find((node) => node.innerText.includes("编辑产品基本资料"));
    const cancel = modal && Array.from(modal.querySelectorAll("button")).find((b) => b.innerText.includes("取消"));
    if (cancel) cancel.click();
  })()`);
  await sleep(500);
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
  // 工艺路线在 PR #19/#21/#22 都没有字段或端点：界面必须显式「暂不支持」并禁用编辑，
  // 而不是让用户以为填了会保存。这里断言的是这条状态，不是工序排序交互。
  const state = await cdp.eval(`(() => {
    const root = document.querySelector(".ant-drawer-body .product-process-route");
    if (!root) return { err: "no-route" };
    const alert = root.querySelector(".process-route-unsupported");
    const add = Array.from(root.querySelectorAll("button")).find((b) => b.innerText.includes("添加工序"));
    return {
      alertText: alert ? alert.innerText.replace(/\\s+/g, " ") : "",
      addExists: !!add,
      addDisabled: add ? add.disabled : null,
      hasSteps: root.querySelectorAll(".process-step-row").length,
    };
  })()`);
  const requests = await mockRequests();
  const wroteProcess = requests.filter((item) => /process/.test(String(item.path)));

  record(
    "S3 工艺路线：无后端字段/端点时显示「暂不支持」并禁用编辑，不发写入请求",
    state.err === undefined
      && state.alertText.includes("暂不支持")
      && state.alertText.includes("工艺路线无法保存")
      && state.addDisabled === true
      && state.hasSteps === 0
      && wroteProcess.length === 0,
    { ...state, wroteProcess: wroteProcess.length },
  );
}

async function scenario4(cdp) {
  await cdp.eval(`(() => {
    const close = document.querySelector(".ant-drawer-close");
    if (close) close.click();
  })()`);
  await sleep(900);
  const capabilityPick = await pickTree(cdp, "capability-category-tree", "洗衣篮");
  const add = await clickText(cdp, "提交能力声明", "document.querySelector('.enterprise-capability-panel') || document");
  const capabilityRequest = await waitForMock((item) => item.kind === "capability-create", "能力声明提交").catch(() => null);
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
  // F-01：生产关系必须用户明确选择，不再由 UI 默认写 self_manufactured。
  const relation = await selectOption(
    cdp,
    `Array.from(${MODAL}.querySelectorAll(".invite-field")).find((f) => f.innerText.includes("产品生产关系"))`,
    "企业自行生产",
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
  const capabilityBody = capabilityRequest && capabilityRequest.body ? capabilityRequest.body : {};
  // 反向检查：能力声明请求里也不得混入产品档案字段（两边是独立事实）
  const capabilityLeaks = Object.keys(capabilityBody).filter((key) => /product|model|variant|moq|image/.test(key));
  const modalAfter = keys.length ? "" : await modalText(cdp, "新建产品档案");
  record(
    "S4 能力声明（独立端点）与产品创建请求互不夹带字段",
    add === "ok" && !!capabilityRequest && capabilityPick === "ok"
      && openCreate === "ok" && filled === "ok" && pick === "ok" && factory === "ok" && relation === "ok"
      && keys.join(",") === "brand_name,category_name,description,enterprise_id,factory_relations,material,product_name"
      && created.body.factory_relations?.[0]?.production_relation_type === "self_manufactured"
      && forbidden.length === 0
      && capabilityLeaks.length === 0
      && capabilityBody.category_id === "cat-N06-02-01",
    { add, capabilityPick, capabilityBody, capabilityLeaks,
      createClick, filled, pick, factory, formState, keys, forbidden,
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

  const hasApplicationField = await cdp.eval(
    `Array.from(document.querySelectorAll(".ant-modal .invite-field")).some((f) => f.innerText.includes("关联供应商申请"))`,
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
    openUpload === "ok" && hasApplicationField === false && confirm === "ok"
      && intentKeys === "enterprise_id,filename,mime_type,model_id,size_bytes,variant_id"
      && !("application_id" in (intent && intent.body ? intent.body : {}))
      && intent.path === "/api/v1/workbench/products/prod-1/images/upload-intents"
      && binary && binary.uploadToken === "mock-upload-token-1"
      && binary.hasPngSignature === true && binary.bytes > 0
      && bind && bind.body && bind.body.file_asset_id === "file-asset-1"
      && bind.body.file_asset_version_id === "file-asset-version-1",
    {
      openUpload, hasApplicationField, confirm,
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
  // 用缩进单元数还原层级：antd Tree 的层级体现在 .ant-select-tree-indent-unit 数量上，
  // 不依赖 aria-* 属性是否存在。按出现顺序维护栈，即可得到「父 / 子」路径，
  // 从而抓住「洗衣篮被判成家居篮」这类族内错挂（单测在 fixture 层断言，这里验渲染层）。
  const nodes = await cdp.eval(`(() => {
    const dropdown = Array.from(document.querySelectorAll(".ant-select-dropdown"))
      .find((node) => !node.className.includes("hidden"));
    if (!dropdown) return null;
    return Array.from(dropdown.querySelectorAll(".ant-select-tree-treenode")).map((node) => {
      const title = node.querySelector(".ant-select-tree-title");
      return {
        title: title ? title.innerText.trim() : "",
        level: node.querySelectorAll(".ant-select-tree-indent-unit").length + 1,
      };
    });
  })()`);

  const paths = {};
  const stack = [];
  for (const node of nodes || []) {
    stack[node.level - 1] = node.title;
    stack.length = node.level;
    paths[node.title] = stack.filter(Boolean).join(" / ");
  }

  // 十个样例的**落点节点**，与 tests/product-taxonomy-spec.test.mts 的 name 一一对应。
  // 「藤编家居篮」仍是 mock 树里的合法节点，但它不是任何样例的落点，故不在此列。
  const required = [
    "洗衣篮",              // 藤编/PP 洗衣篮 → N06-02-01
    "收纳盒",              // 家用塑料收纳盒 → N06-03-02
    "购物篮",              // 购物收纳 → N06-04-01
    "塑料水桶",            // → N08-01-01
    "金属合页（独立零售）", // → N09-01-01
    "连接与固定件",        // 装配金属合页 → N11-01（父级，规范只批准到这一级）
    "卡扣",                // → N11-01-01
    "支架",                // → N11-02-01
    "轴类零件",            // → N11-03-01
    "藤编摆件",            // → N15-01-01
  ];
  const titles = nodes ? nodes.map((node) => node.title) : [];
  const missing = required.filter((label) => !Object.prototype.hasOwnProperty.call(paths, label));
  const forbidden = titles.filter((label) => /周转筐|注塑件|冲压件|藤编收纳|塑料外壳/.test(label));
  const pendingNote = await cdp.eval(`(() => Array.from(document.querySelectorAll(".taxonomy-pending-note"))
    .map((node) => node.innerText).join(" | "))()`);

  // 层级断言：洗衣篮必须挂在「洗衣收纳」下（而非「家居篮」）；装配合页落父级
  const expectedPaths = {
    "洗衣篮": "家居与收纳用品 / 洗衣收纳 / 洗衣篮",
    "连接与固定件": "机械零部件 / 连接与固定件",
  };
  const wrongPaths = Object.entries(expectedPaths)
    .filter(([title, expected]) => paths[title] !== expected)
    .map(([title, expected]) => `${title} 实际「${paths[title] || "缺失"}」，期望「${expected}」`);
  // 「连接与固定件」必须是父级：卡扣挂在它下面；且 N11 下不得存在「合页」末级节点
  const childUnderConnection = String(paths["卡扣"] || "").startsWith("机械零部件 / 连接与固定件 / ");
  const hingeUnderN11 = titles.filter((label) => /合页/.test(label) && String(paths[label] || "").includes("机械零部件"));

  // 关闭下拉，避免影响后续用例
  for (const type of ["keyDown", "keyUp"]) {
    await cdp.send("Input.dispatchKeyEvent", { type, windowsVirtualKeyCode: 27, key: "Escape", code: "Escape" });
  }
  await sleep(400);
  record(
    "S1c 十个样例落点存在且层级正确（洗衣篮在洗衣收纳下、装配合页落连接与固定件父级），工艺名与周转筐不可选",
    opened === "opened" && !!nodes && missing.length === 0 && forbidden.length === 0
      && wrongPaths.length === 0 && hingeUnderN11.length === 0 && childUnderConnection === true
      && pendingNote.includes("待运营评审"),
    {
      opened,
      total: titles.length,
      missing,
      forbidden,
      wrongPaths,
      hingeUnderN11,
      childUnderConnection,
      samplePaths: { "洗衣篮": paths["洗衣篮"], "连接与固定件": paths["连接与固定件"], "卡扣": paths["卡扣"] },
      pendingNote: pendingNote.slice(0, 160),
    },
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
  const add = await clickText(cdp, "提交能力声明", "document.querySelector('.enterprise-capability-panel') || document");
  await waitFor(async () => cdp.eval(`document.querySelectorAll(".enterprise-capability-panel .ant-list-item").length > 0`), 8000, "企业 A 能力声明条目");
  const before = await cdp.eval(`(() => Array.from(document.querySelectorAll(".enterprise-capability-panel .ant-list-item"))
    .map((node) => node.innerText.replace(/\\n/g, " ").trim()))()`);

  // 先把表单四个输入都填上，切换企业后才能逐项验证「确实被清空」而不是「本来就没填」
  const noteFilled = await setInput(cdp, "#capability-note", "企业 A 的备注：不得到企业 B");
  const factoryPicked = await selectOption(cdp, `document.querySelector("#capability-factory")`, "苏州一号工厂");
  const filled = await cdp.eval(`(() => ({
    note: (document.querySelector("#capability-note") || {}).value || "",
    factory: (() => { const root = document.querySelector("#capability-factory");
      return root && root.closest(".ant-select") ? root.closest(".ant-select").innerText.replace(/\\s+/g, " ").trim() : ""; })(),
    category: (() => { const root = document.querySelector("#capability-category-tree");
      return root && root.closest(".ant-select") ? root.closest(".ant-select").innerText.replace(/\\s+/g, " ").trim() : ""; })(),
  }))()`);

  const switched = await selectOption(cdp, `document.querySelector(".enterprise-select")`, "示例家居用品（宁波）有限公司");
  await waitFor(async () => cdp.eval(`document.querySelectorAll("tbody tr.ant-table-row").length === 0`), 15000, "企业 B 空产品目录");
  // 列表加载完之后再取证：否则可能在企业 B 数据还没回来时就断言「空」而误判通过
  const settled = await waitFor(async () => cdp.eval(`(() => {
    const root = document.querySelector(".enterprise-capability-panel");
    return !!root && root.querySelectorAll(".ant-list-item").length === 0;
  })()`), 10000, "企业 B 能力面板稳定为空");
  await sleep(400);
  const after = await cdp.eval(`(() => ({
    items: Array.from(document.querySelectorAll(".enterprise-capability-panel .ant-list-item"))
      .map((node) => node.innerText.replace(/\\n/g, " ").trim()),
    note: (document.querySelector("#capability-note") || {}).value || "",
    noteExists: !!document.querySelector("#capability-note"),
    factory: (() => { const root = document.querySelector("#capability-factory");
      return root && root.closest(".ant-select") ? root.closest(".ant-select").innerText.replace(/\\s+/g, " ").trim() : ""; })(),
    category: (() => { const root = document.querySelector("#capability-category-tree");
      return root && root.closest(".ant-select") ? root.closest(".ant-select").innerText.replace(/\\s+/g, " ").trim() : ""; })(),
    pendingDraft: document.body.innerText.includes("未提交"),
  }))()`);
  record(
    "S7 切换企业后声明清单、备注、工厂、分类输入全部清空（无「未提交」残留）",
    pick === "ok" && add === "ok" && noteFilled === "ok" && factoryPicked === "ok"
      && filled.note.includes("企业 A 的备注") && filled.factory.includes("苏州一号工厂")
      && before.some((item) => item.includes("已提交"))
      && switched === "ok" && settled === true
      && after.items.length === 0 && after.pendingDraft === false
      // 备注控件必须仍在（只是被清空），否则「清空」可能是控件被卸载而不是重置
      && after.noteExists === true
      // antd 清空后显示的是 placeholder，不是空串：认这两种形态都算「已重置」
      && after.note === ""
      && (after.factory === "" || after.factory === "不指定具体工厂")
      && (after.category === "" || after.category === "按 NOMI 分类树选择"),
    { pick, add, noteFilled, factoryPicked, filled, before, switched, settled, after },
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
  const confirmText = await waitFor(
    async () => (await visibleModalText(cdp, "确认设为平台主分类")) || "",
    8000, "分类替换确认框",
  ).catch(() => "");
  const sentBeforeConfirm = (await mockRequests()).filter((item) => item.kind === "product-update" || item.kind === "product-classification").length;

  // 第一段：取消 → 必须零请求，且企业原分类不变
  const cancelled = await clickVisibleButton(cdp, "取消，保留原分类", "确认设为平台主分类");
  await sleep(1200);
  const afterCancel = (await mockRequests()).filter((item) => item.kind === "product-update" || item.kind === "product-classification").length;
  const cancelState = await cdp.eval(`(() => {
    const modal = Array.from(document.querySelectorAll(".ant-modal"))
      .find((node) => node.innerText.includes("确认设为平台主分类"));
    // antd 关闭后节点仍留在 DOM，判定必须看实际可见性而不是 class 名
    const visible = (node) => {
      if (!node) return false;
      const rect = node.getBoundingClientRect();
      const wrap = node.closest(".ant-modal-wrap");
      const style = wrap ? window.getComputedStyle(wrap) : null;
      return rect.width > 0 && rect.height > 0 && (!style || style.display !== "none") && (!style || style.visibility !== "hidden");
    };
    const drawerBody = document.querySelector(".ant-drawer-body");
    const detail = drawerBody ? drawerBody.innerText.replace(/\\s+/g, " ") : "";
    return {
      confirmVisible: visible(modal),
      detailKeepsOriginal: detail.includes("塑料收纳"),
    };
  })()`);

  // 第二段：再次保存并确认 → 只发一次 PUT，category_name 只带企业自定义文本（不带 NOMI 路径），
  // 平台主分类走 /classification，且确认框不再声称「会新增或复用企业分类字典」。
  const saveAgain = await clickText(cdp, "保存", `Array.from(document.querySelectorAll(".ant-modal")).find((node) => node.innerText.includes("编辑产品基本资料"))`);
  const confirmAgain = await waitFor(
    async () => (await visibleModalText(cdp, "确认设为平台主分类")) || "",
    8000, "二次确认框",
  ).catch(() => "");
  const inferred = await clickVisibleButton(cdp, "确认并保存平台分类", "确认设为平台主分类");
  const update = await waitForMock((item) => item.kind === "product-update", "产品更新请求").catch(() => null);
  const classification = await waitForMock((item) => item.kind === "product-classification", "分类写入请求").catch(() => null);
  await sleep(1200);
  const afterConfirm = (await mockRequests()).filter((item) => item.kind === "product-update");
  const classificationRequests = (await mockRequests()).filter((item) => item.kind === "product-classification");
  // category_name 通道只承载企业自定义文本（enterprise_only）。选了平台分类时它既不能变成
  // NOMI 路径（那会顺带新增企业分类字典项），也不能被清空（那会丢掉企业自己的分类）。
  const updateCategoryName = update && update.body ? update.body.category_name : undefined;
  const categoryNameIsEnterpriseOnly = updateCategoryName === "企业自有分类：塑料收纳"
    && !updateCategoryName.includes("/");
  record(
    "S8a 取消替换：零请求、原企业分类保留、确认框关闭",
    drawer === "ok" && edit === "ok" && pick === "ok" && save === "ok"
      && confirmText.includes("企业自有分类：塑料收纳") && sentBeforeConfirm === 0
      && cancelled === "ok" && afterCancel === 0
      && cancelState.confirmVisible === false && cancelState.detailKeepsOriginal === true,
    { drawer, edit, pick, save, sentBeforeConfirm, cancelled, afterCancel, ...cancelState },
  );
  record(
    "S8b 确认后：基本资料走 PUT、平台主分类走 /classification（primary_category_id），企业分类不被覆盖",
    saveAgain === "ok" && inferred === "ok" && !!update && update.body && !!classification && classification.body
      && afterConfirm.length === 1
      && classificationRequests.length === 1
      // 兼容分类名称通道只带企业自定义文本：不含 NOMI 路径（/），也不是平台分类名
      && categoryNameIsEnterpriseOnly
      && !Object.prototype.hasOwnProperty.call(update.body, "category_code")
      && classification.body.primary_category_id === "cat-N06-02-01"
      && classification.body.enterprise_id === "ent-1"
      // 旧文案「会覆盖企业分类 / 会在企业分类字典中新增或复用」在新契约下不成立；
      // 新文案必须显式否认（「也不会新增或复用」），而不是回避不提
      && !confirmAgain.includes("会在企业分类字典中新增或复用")
      && !confirmAgain.includes("覆盖企业自定义分类")
      && confirmAgain.includes("企业自定义分类不会被删除")
      && confirmAgain.includes("也不会新增或复用企业分类字典项")
      && confirmAgain.includes("平台主分类"),
    {
      saveAgain, inferred, updateCount: afterConfirm.length,
      categoryName: updateCategoryName === undefined ? null : updateCategoryName,
      categoryNameIsEnterpriseOnly,
      classificationCount: classificationRequests.length,
      primaryCategoryId: classification && classification.body ? classification.body.primary_category_id : null,
      claimsWillWriteDictionary: confirmAgain.includes("会在企业分类字典中新增或复用"),
      deniesDictionaryWrite: confirmAgain.includes("也不会新增或复用企业分类字典项"),
      confirmAgain: confirmAgain.slice(0, 260),
    },
  );
}

/**
 * 非 api 分类数据源下的 fail-closed 用例（FIX-004 #1/#3/#4）。
 *
 * 同一份脚本跑两种形态：`empty` → not_published，`error` → contract_fixture。
 * 断言四件事：
 *   1. 产品中心新建档案的分类选择器被禁用并给出原因；
 *   2. 「采用建议分类」这类显式绕过按钮也不可点（与提交门禁一致）；
 *   3. 点「创建产品」不会发出任何产品保存请求；
 *   4. 入库草稿快照不写 fixture code/version，且**企业自定义文本保留**（含与一级分类同名的文本）。
 */
async function scenario9(cdp, mode) {
  const sourceText = mode === "empty" ? "taxonomy not published" : "本地契约样例";
  const alertText = mode === "empty" ? "平台分类体系尚未发布" : "当前分类来自本地契约样例";
  const label = mode === "empty" ? "not_published" : "contract_fixture";

  await fetch(`http://127.0.0.1:${MOCK_PORT}/__reset`, { method: "POST" });
  await navigate(cdp, "/workbench/products");
  await waitFor(async () => cdp.eval(`document.querySelectorAll("tbody tr.ant-table-row").length > 0`), 20000, "产品列表");

  const openCreate = await clickText(cdp, "新建产品", "document");
  await waitFor(async () => cdp.eval(`Array.from(document.querySelectorAll(".ant-modal")).some((m) => m.innerText.includes("新建产品档案"))`), 12000, "新建产品弹窗");
  await sleep(500);

  const gate = await cdp.eval(`(() => {
    const modal = Array.from(document.querySelectorAll(".ant-modal")).find((m) => m.innerText.includes("新建产品档案"));
    if (!modal) return { err: "no-modal" };
    const input = modal.querySelector("#create-category-tree");
    const root = input && input.closest(".ant-select");
    const alert = modal.querySelector(".category-persist-blocked");
    const notes = Array.from(modal.querySelectorAll(".page-note")).map((n) => n.innerText.trim());
    return {
      disabledClass: root ? root.className.includes("ant-select-disabled") : null,
      selectorText: root ? root.innerText.replace(/\\s+/g, " ").trim() : "",
      alertText: alert ? alert.innerText.replace(/\\s+/g, " ").trim() : "",
      sourceNote: notes.find((t) => t.includes("分类数据源")) || "",
    };
  })()`);

  /**
   * 先验证「只缺分类时必须被拦」：名称与工厂都填好，唯一缺口是没有可用的 NOMI 分类。
   * 企业自定义文本框此时不填 —— 一旦填了，创建是合法的（自定义文本可写），
   * 就证明不了「分类门禁拦住了提交」。
   */
  await cdp.eval(`(() => {
    const modal = Array.from(document.querySelectorAll(".ant-modal")).find((m) => m.innerText.includes("新建产品档案"));
    const input = modal && modal.querySelector(".invite-field input");
    if (!input) return "no-input";
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
    setter.call(input, "未发布源不应落库");
    input.dispatchEvent(new Event("input", { bubbles: true }));
    return "ok";
  })()`);
  const factoryBox = await cdp.eval(`(() => {
    const modal = Array.from(document.querySelectorAll(".ant-modal")).find((m) => m.innerText.includes("新建产品档案"));
    const field = modal && Array.from(modal.querySelectorAll(".invite-field")).find((f) => f.innerText.includes("实际生产工厂"));
    const trigger = field && (field.querySelector(".ant-select-content") || field.querySelector(".ant-select"));
    if (!trigger) return { err: "no-trigger" };
    trigger.scrollIntoView({ block: "center" });
    const rect = trigger.getBoundingClientRect();
    return { x: rect.x + rect.width / 2, y: rect.y + rect.height / 2 };
  })()`);
  let factoryPick = factoryBox.err || "clicked";
  if (!factoryBox.err) {
    await clickPoint(cdp, factoryBox.x, factoryBox.y);
    await sleep(700);
    factoryPick = await cdp.eval(`(() => {
      const node = Array.from(document.querySelectorAll(".ant-select-item-option"))
        .find((item) => item.innerText.includes("苏州一号工厂"));
      if (!node) return "no-option";
      node.click();
      return "ok";
    })()`);
    await sleep(400);
  }

  // F-01：D-8 只豁免分类门禁，生产关系仍须用户明确选择才能建档案。
  const relationPick = await selectOption(
    cdp,
    `(() => {
      const modal = Array.from(document.querySelectorAll(".ant-modal")).find((m) => m.innerText.includes("新建产品档案"));
      return modal && Array.from(modal.querySelectorAll(".invite-field")).find((f) => f.innerText.includes("产品生产关系"));
    })()`,
    "企业自行生产",
  );
  const submitted = await clickText(cdp, "创建产品", `Array.from(document.querySelectorAll(".ant-modal")).find((m) => m.innerText.includes("新建产品档案"))`);
  await sleep(1600);
  const afterSubmit = await mockRequests();
  const createCount = afterSubmit.filter((item) => item.kind === "product-create").length;
  const messageText = await cdp.eval(`(() => {
    const host = document.querySelector(".ant-message");
    return host ? host.innerText.replace(/\\s+/g, " ").trim().slice(0, 200) : "";
  })()`);
  /**
   * D-8 裁定：分类不可用**不得阻断**企业维护。
   * 所以这里断言的不是「被拦住」，而是「能建、但绝不写平台分类」：
   * 请求里没有 product-classification，category_name 也不带 fixture 路径。
   */
  const createBody = afterSubmit.find((item) => item.kind === "product-create")?.body || null;
  const classificationCount = afterSubmit.filter((item) => item.kind === "product-classification").length;
  const createdAtAll = /产品已创建/.test(messageText);

  /**
   * 再验证「采用建议分类」这类显式绕过入口：
   * - `contract_fixture`：分类样例仍作为数据源，入口会出现 —— 按钮必须同样被禁用，
   *   否则用户能绕开禁用状态把样例编码塞进表单；
   * - `not_published`：分类列表为空，本就不该出现该入口 —— 断言「不存在」而不是等它。
   * legacyCategoryCompat 精确匹配**节点名**（不是路径），所以填「洗衣篮」。
   * 创建成功后弹窗已关闭，这里重新打开才能检查建议入口。
   */
  await clickText(cdp, "新建产品", "document");
  await waitFor(async () => cdp.eval(`Array.from(document.querySelectorAll(".ant-modal")).some((m) => m.innerText.includes("新建产品档案"))`), 10000, "重新打开新建弹窗");
  await sleep(400);
  await setInput(cdp, "#create-category-legacy", "洗衣篮");
  const suggestionShown = mode === "error"
    ? await waitFor(async () => cdp.eval(`(() => {
        const modal = Array.from(document.querySelectorAll(".ant-modal")).find((m) => m.innerText.includes("新建产品档案"));
        if (!modal) return false;
        return modal.innerText.includes("保留企业原始分类")
          && !!Array.from(modal.querySelectorAll("button")).find((b) => b.innerText.includes("采用建议分类"));
      })()`), 8000, "建议分类入口").catch(() => false)
    : false;
  await sleep(400);
  const suggestState = await cdp.eval(`(() => {
    const modal = Array.from(document.querySelectorAll(".ant-modal")).find((m) => m.innerText.includes("新建产品档案"));
    const btn = modal && Array.from(modal.querySelectorAll("button")).find((b) => b.innerText.includes("采用建议分类"));
    const root = modal && modal.querySelector("#create-category-tree");
    return {
      exists: !!btn,
      disabled: btn ? (btn.disabled || btn.className.includes("disabled")) : null,
      categoryDisabled: root ? root.closest(".ant-select").className.includes("ant-select-disabled") : null,
    };
  })()`);
  const suggestionGateOk = mode === "error"
    ? suggestionShown === true && suggestState.exists === true && suggestState.disabled === true
    : suggestState.exists === false;

  record(
    `S9a ${label}：分类选择器禁用 + 建档案不被阻断 + 零平台分类写入`,
    openCreate === "ok" && gate.disabledClass === true
      && gate.selectorText.includes("平台分类未发布，暂不可选择")
      && gate.alertText.includes("NOMI 分类暂不可写入正式档案")
      && gate.alertText.includes(alertText)
      && gate.sourceNote.includes(sourceText)
      && factoryPick === "ok" && relationPick === "ok" && suggestState.categoryDisabled === true
      && submitted === "ok" && createCount === 1 && createdAtAll === true
      && classificationCount === 0
      // fixture 路径不得以任何形式进入 category_name
      && createBody !== null && createBody.category_name === null
      && !Object.prototype.hasOwnProperty.call(createBody, "category_code")
      && suggestionGateOk === true,
    {
      openCreate, ...gate, factoryPick, submitted, createCount, classificationCount,
      messageText, createdAtAll, createBody, suggestState, suggestionGateOk,
    },
  );

  // 关掉弹窗再进入库流程（直接点右上角关闭，避免依赖按钮文案空格）
  await cdp.eval(`(() => {
    const modal = Array.from(document.querySelectorAll(".ant-modal")).find((m) => m.innerText.includes("新建产品档案"));
    const close = modal && modal.querySelector("button.ant-modal-close");
    if (close) close.click();
    return "ok";
  })()`);
  await sleep(700);

  // 入库侧：分类控件同样禁用，且企业自定义文本必须原样进入快照
  await fetch(`http://127.0.0.1:${MOCK_PORT}/__reset`, { method: "POST" });
  await navigate(cdp, "/enroll");
  await waitFor(async () => cdp.eval(`document.querySelectorAll("button").length > 0`), 20000, "入库申请列表");
  const opened = await clickText(cdp, "打开申请", "document");
  await waitFor(async () => cdp.eval(`document.querySelectorAll(".ant-steps-item").length > 0`), 20000, "入库步骤导航");
  const stepClick = await cdp.eval(`(() => {
    const item = Array.from(document.querySelectorAll(".ant-steps-item")).find((n) => n.innerText.includes("产品目录"));
    if (!item) return "no-step";
    (item.querySelector(".ant-steps-item-container") || item).click();
    return "ok";
  })()`);
  await waitFor(async () => cdp.eval(`document.querySelectorAll(".structured-list-editor").length > 0`), 20000, "入库产品步骤");
  const addRow = await cdp.eval(`(() => {
    const scope = Array.from(document.querySelectorAll(".structured-list-editor")).find((n) => n.innerText.includes("产品"));
    if (!scope) return "no-scope";
    const btn = Array.from(scope.querySelectorAll("button")).find((b) => b.innerText.includes("添加一项"));
    if (!btn) return "no-add";
    btn.click();
    return "ok";
  })()`);
  await waitFor(async () => cdp.eval(`!!document.querySelector("#enroll-category-0-tree")`), 12000, "入库分类控件");
  const enrollGate = await cdp.eval(`(() => {
    const input = document.querySelector("#enroll-category-0-tree");
    const root = input && input.closest(".ant-select");
    const panel = input && input.closest(".product-category-select");
    const alert = panel && panel.querySelector(".category-persist-blocked");
    return {
      disabledClass: root ? root.className.includes("ant-select-disabled") : null,
      selectorText: root ? root.innerText.replace(/\\s+/g, " ").trim() : "",
      alertText: alert ? alert.innerText.replace(/\\s+/g, " ").trim() : "",
    };
  })()`);
  await cdp.eval(`(() => {
    const row = document.querySelector(".structured-list-row");
    const input = row && row.querySelector("input");
    if (!input) return "no-input";
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
    setter.call(input, "企业自定义一级名产品");
    input.dispatchEvent(new Event("input", { bubbles: true }));
    return "ok";
  })()`);
  // 关键回归点：企业自定义文本恰好等于一级分类名，旧的黑名单实现会把它清掉
  await setInput(cdp, "#enroll-category-0-legacy", "家居与收纳用品");
  await sleep(400);
  const saved = await clickText(cdp, "保存草稿", "document.querySelector('.panel-body') || document");
  const step = await waitForMock((item) => item.kind === "application-step", "入库步骤写请求").catch(() => null);
  const snapshot = step && step.body && step.body.payload && step.body.payload.products && step.body.payload.products[0];

  record(
    `S9b ${label}：入库分类控件禁用，快照不写 code/version 且保留企业自定义文本`,
    opened === "ok" && stepClick === "ok" && addRow === "ok"
      && enrollGate.disabledClass === true
      && enrollGate.selectorText.includes("平台分类未发布，暂不可选择")
      && enrollGate.alertText.includes(alertText)
      && saved === "ok" && !!snapshot
      && snapshot.category_code === null && snapshot.category_version === null
      && snapshot.category_name === "家居与收纳用品",
    { opened, stepClick, addRow, ...enrollGate, saved, snapshot },
  );
}

/**
 * 窄视口可操作性（FIX-004 #2 / VIEWPORT-MATRIX-005 B）。
 *
 * 逐视口观测抽屉、分类下拉、覆盖确认弹窗的几何与可达性。三条纪律：
 * 1. 只做观测与断言，不为了通过而改业务样式；
 * 2. 「按钮初始在视口外」不等于不可用 —— 若 `.ant-modal-wrap` 可滚动且滚动后可见，
 *    判为「可达（需滚动）」，把降级事实记进证据，而不是误报功能缺陷；
 * 3. 几何不满足就如实 FAIL 并给出数值，由 reviewer 决定是否接受降级。
 */
async function scenario11(cdp, viewport) {
  const vp = viewport;
  await cdp.send("Emulation.setDeviceMetricsOverride", { width: vp.width, height: vp.height, deviceScaleFactor: 1, mobile: vp.mobile });
  await sleep(400);
  await fetch(`http://127.0.0.1:${MOCK_PORT}/__reset`, { method: "POST" });
  await navigate(cdp, "/workbench/products");
  await waitFor(async () => cdp.eval(`document.querySelectorAll("tbody tr.ant-table-row").length > 0`), 20000, `窄屏产品列表 ${vp.label}`);

  const drawer = await openDrawer(cdp);
  const drawerGeom = await cdp.eval(`(() => {
    const node = document.querySelector(".ant-drawer-content-wrapper") || document.querySelector(".ant-drawer-content");
    if (!node) return { err: "no-drawer" };
    const rect = node.getBoundingClientRect();
    const body = document.querySelector(".ant-drawer-body");
    return {
      rect: [Math.round(rect.x), Math.round(rect.y), Math.round(rect.width), Math.round(rect.height)],
      insideViewport: rect.x >= -1 && rect.right <= window.innerWidth + 1,
      viewport: [window.innerWidth, window.innerHeight],
      bodyScrollWidth: body ? body.scrollWidth : null,
      bodyClientWidth: body ? body.clientWidth : null,
      // 横向是否还需要滚动才能看到右侧内容：需要就是「被裁切」
      horizontalOverflow: body ? body.scrollWidth > body.clientWidth + 1 : null,
    };
  })()`);

  // 详情区块已改为只读（属性模板跟随「编辑基本资料」），下拉几何改在「新建产品」弹窗里量；
  // 抽屉仍单独断言不被视口裁切。
  const drawerClosed = await closeDrawer(cdp);
  const openCreate = await clickText(cdp, "新建产品", "document");
  await waitFor(async () => cdp.eval(`Array.from(document.querySelectorAll(".ant-modal")).some((m) => m.innerText.includes("新建产品档案"))`), 12000, `窄屏新建弹窗 ${vp.label}`);

  // 几何必须在**下拉展开时**取：选完节点 antd 会立即收起，事后再量只能得到 null
  // 展开前先量一次控件自身宽度：用于区分「控件本身就被撑开」与「下拉定位越界」。
  const selectBeforeOpen = await cdp.eval(`(() => {
    const input = document.querySelector("#create-category-tree");
    const root = input && input.closest(".ant-select");
    if (!root) return null;
    const r = root.getBoundingClientRect();
    const style = window.getComputedStyle(root);
    return {
      rect: [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)],
      width: style.width,
      minWidth: style.minWidth,
      maxWidth: style.maxWidth,
      inline: root.getAttribute("style"),
      dropdownAttached: document.querySelectorAll(".product-category-select .ant-select-dropdown").length,
    };
  })()`);
  const openedTree = await openTree(cdp, "create-category-tree");
  const pickGeom = await cdp.eval(`(() => {
    const input = document.querySelector("#create-category-tree");
    const root = input && input.closest(".ant-select");
    const dropdown = Array.from(document.querySelectorAll(".ant-select-dropdown"))
      .find((n) => !n.className.includes("hidden"));
    const trigger = root ? (root.querySelector(".ant-select-content") || root) : null;
    const modal = root ? root.closest(".ant-modal") : null;
    const content = modal ? (modal.querySelector(".ant-modal-content") || modal) : null;
    const box = (node) => {
      if (!node) return null;
      const r = node.getBoundingClientRect();
      return [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)];
    };
    const style = root ? window.getComputedStyle(root) : null;
    return {
      hasDropdown: !!dropdown,
      dropdown: box(dropdown),
      trigger: box(trigger),
      // 越界定位证据：先看控件本身是否已经超出视口，再判断下拉
      selectRoot: box(root),
      selectRootWidthStyle: style ? style.width : null,
      modal: box(modal),
      modalContent: box(content),
      documentScrollWidth: document.documentElement.scrollWidth,
      // 祖先链宽度：控件自身过宽（而非下拉定位）时，靠这条链定位是哪一层把宽度撑开
      ancestors: (() => {
        const chain = [];
        let node = root ? root.parentElement : null;
        for (let depth = 0; node && depth < 6; depth += 1) {
          const style = window.getComputedStyle(node);
          const r = node.getBoundingClientRect();
          chain.push({
            cls: String(node.className || node.tagName).slice(0, 60),
            w: Math.round(r.width),
            display: style.display,
            overflowX: style.overflowX,
            scrollW: node.scrollWidth,
          });
          if (node === modal) break;
          node = node.parentElement;
        }
        return chain;
      })(),
      overlapPx: (() => {
        if (!dropdown || !trigger) return null;
        const d = dropdown.getBoundingClientRect();
        const t = trigger.getBoundingClientRect();
        return Math.round(Math.max(0, Math.min(d.bottom, t.bottom) - Math.max(d.top, t.top)));
      })(),
      insideViewport: (() => {
        if (!dropdown) return false;
        const r = dropdown.getBoundingClientRect();
        return r.left >= -1 && r.right <= window.innerWidth + 1 && r.top >= -1 && r.bottom <= window.innerHeight + 1;
      })(),
      viewport: [window.innerWidth, window.innerHeight],
    };
  })()`);
  const picked = await clickTreeNode(cdp, "洗衣篮");
  const selectedText = await cdp.eval(`(() => {
    const input = document.querySelector("#create-category-tree");
    const root = input && input.closest(".ant-select");
    return root ? root.innerText.replace(/\\s+/g, " ").trim() : "";
  })()`);

  record(
    `S11a ${vp.width}×${vp.height}：抽屉不被视口裁切；新建弹窗的分类下拉可选中、不与 trigger 重叠、不出视口`,
    drawer === "ok" && drawerGeom.err === undefined && drawerGeom.insideViewport === true
      && drawerGeom.horizontalOverflow === false
      && openCreate === "ok" && drawerClosed === "ok" && openedTree === "opened" && pickGeom.hasDropdown === true
      && pickGeom.overlapPx === 0 && pickGeom.insideViewport === true
      && picked === "ok" && selectedText.includes("洗衣篮"),
    { viewport: vp.label, drawer, drawerClosed, drawerGeom, openCreate, openedTree, selectBeforeOpen, pickGeom, picked, selectedText },
  );

  // 关掉新建弹窗，重新打开抽屉做确认弹窗的窄屏可达性
  await cdp.eval(`(() => {
    const modal = Array.from(document.querySelectorAll(".ant-modal")).find((m) => m.innerText.includes("新建产品档案"));
    const close = modal && modal.querySelector("button.ant-modal-close");
    if (close) close.click();
  })()`);
  await sleep(600);
  const redrawer = await openDrawer(cdp);

  // 窄屏下的确认弹窗：按钮必须可点（这里用元素级点击，README 已注明该差异）
  const editEntry = redrawer === "ok"
    ? await clickText(cdp, "编辑基本资料", "document.querySelector('.ant-drawer-body') || document")
    : "drawer-not-open";
  await waitFor(async () => cdp.eval(`!!document.querySelector('#edit-category-tree')`), 12000, `窄屏编辑弹窗 ${vp.label}`);
  const pickEdit = await pickTree(cdp, "edit-category-tree", "洗衣篮");
  const saveEdit = await clickText(cdp, "保存", `Array.from(document.querySelectorAll(".ant-modal")).find((n) => n.innerText.includes("编辑产品基本资料"))`);
  const confirmGeom = await waitFor(async () => cdp.eval(`(() => {
    const visible = ${VISIBLE_FN};
    // 多视口连跑时上一轮关掉的弹窗仍留在 DOM，必须只取当前可见的那个
    const modal = Array.from(document.querySelectorAll(".ant-modal"))
      .find((n) => visible(n) && n.innerText.includes("确认设为平台主分类"));
    if (!modal) return null;
    const content = modal.querySelector(".ant-modal-content") || modal;
    const wrap = modal.closest(".ant-modal-wrap");
    const rect = content.getBoundingClientRect();
    const ok = Array.from(modal.querySelectorAll("button")).find((b) => b.innerText.includes("确认并保存平台分类"));
    const cancel = Array.from(modal.querySelectorAll("button")).find((b) => b.innerText.includes("取消"));
    const fullyVisible = (node) => {
      if (!node) return false;
      const box = node.getBoundingClientRect();
      return box.width > 0 && box.top >= -1 && box.bottom <= window.innerHeight + 1;
    };
    return {
      rect: [Math.round(rect.x), Math.round(rect.y), Math.round(rect.width), Math.round(rect.height)],
      // 「初始可见」只作证据；是否可用由下面的可达性判定
      okInitiallyVisible: fullyVisible(ok),
      cancelInitiallyVisible: fullyVisible(cancel),
      contentBottom: Math.round(rect.bottom),
      wrapScrollable: wrap ? wrap.scrollHeight > wrap.clientHeight + 1 : false,
      wrapScrollPx: wrap ? wrap.scrollHeight - wrap.clientHeight : null,
      viewport: [window.innerWidth, window.innerHeight],
    };
  })()`), 10000, `窄屏确认弹窗 ${vp.label}`).catch(() => null);

  // 可达性：初始不可见时，真实用户在弹窗容器内滚动即可到达。用元素级 scrollIntoView
  // 模拟这次滚动，再测按钮是否完整进入视口 —— 区分「需滚动但可达」与「不可达」。
  const reached = confirmGeom && !(confirmGeom.okInitiallyVisible && confirmGeom.cancelInitiallyVisible)
    ? await cdp.eval(`(() => {
        const visible = ${VISIBLE_FN};
        const modal = Array.from(document.querySelectorAll(".ant-modal"))
          .find((n) => visible(n) && n.innerText.includes("确认设为平台主分类"));
        if (!modal) return { err: "modal-gone" };
        const wrap = modal.closest(".ant-modal-wrap");
        const ok = Array.from(modal.querySelectorAll("button")).find((b) => b.innerText.includes("确认并保存平台分类"));
        const cancel = Array.from(modal.querySelectorAll("button")).find((b) => b.innerText.includes("取消"));
        const before = wrap ? wrap.scrollTop : 0;
        if (ok) ok.scrollIntoView({ block: "center" });
        const fullyVisible = (node) => {
          if (!node) return false;
          const box = node.getBoundingClientRect();
          return box.width > 0 && box.top >= -1 && box.bottom <= window.innerHeight + 1;
        };
        return {
          scrollDelta: wrap ? Math.round(wrap.scrollTop - before) : null,
          okVisibleAfterScroll: fullyVisible(ok),
          cancelVisibleAfterScroll: fullyVisible(cancel),
        };
      })()`)
    : null;

  const okReachable = !!confirmGeom && (confirmGeom.okInitiallyVisible === true
    || (!!reached && reached.okVisibleAfterScroll === true && reached.scrollDelta > 0));
  const cancelReachable = !!confirmGeom && (confirmGeom.cancelInitiallyVisible === true
    || (!!reached && reached.cancelVisibleAfterScroll === true));

  const beforeCancel = (await mockRequests()).filter((item) => item.kind === "product-update").length;
  const cancelled = await clickVisibleButton(cdp, "取消，保留原分类", "确认设为平台主分类");
  await sleep(1000);
  const afterCancel = (await mockRequests()).filter((item) => item.kind === "product-update" || item.kind === "product-classification").length;

  record(
    `S11b ${vp.width}×${vp.height}：确认弹窗横向不出视口、确认/取消按钮可达（初始可见或滚动可达），取消后零请求`,
    redrawer === "ok" && editEntry === "ok" && pickEdit === "ok" && saveEdit === "ok" && !!confirmGeom
      && confirmGeom.rect[0] >= -1 && confirmGeom.rect[0] + confirmGeom.rect[2] <= vp.width + 1
      && okReachable && cancelReachable
      && cancelled === "ok" && beforeCancel === 0 && afterCancel === 0,
    {
      viewport: vp.label,
      redrawer,
      editEntry,
      pickEdit,
      saveEdit,
      confirmGeom,
      reached,
      okReachable,
      cancelReachable,
      // 降级事实：初始不可见 + 需滚动多少像素才到达按钮
      degraded: !!confirmGeom && !confirmGeom.okInitiallyVisible,
      cancelled,
      beforeCancel,
      afterCancel,
    },
  );

  // 还原视口，避免影响后续清理与报告
  await cdp.send("Emulation.setDeviceMetricsOverride", { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false });
  await closeDrawer(cdp);
  await sleep(300);
}

/**
 * 侧栏底部导航与 footer 的布局（SIDEBAR-NAV-OVERLAP-FIX-001，从 PR #23 移植到当前主导航）。
 *
 * 历史缺陷：footer 用 `position:absolute;bottom:18px` 挂在侧栏里，菜单不是滚动容器。
 * 旧 9 项菜单止于 y=579，footer 顶边 = 侧栏高度−35，于是侧栏可用高度不足 614px 时
 * 末项被 footer 文字压住 14px（1440×1000 / 1280×675 / 1280×600 均复现）。当前主导航为
 * 10 项（多「企业档案 / 工作台搜索」，末项为「组织成员」），矮视口下更易触发。
 * 断言口径：末项底边不得越过 footer 顶边、footer 不得越出侧栏。不允许用隐藏文字、
 * 缩小字号或删导航项的方式"通过"。
 */
async function scenario12(cdp, vp) {
  await cdp.send("Emulation.setDeviceMetricsOverride", {
    width: vp.width, height: vp.height, deviceScaleFactor: 1, mobile: vp.mobile,
  });
  await sleep(350);
  await fetch(`http://127.0.0.1:${MOCK_PORT}/__reset`, { method: "POST" });
  await navigate(cdp, vp.path);
  if (vp.mobileNav) {
    // ≤900px 桌面侧栏不再渲染（改由顶栏可访问按钮 + Drawer 承载），
    // 「末项与 footer 不重叠」在该形态下不适用；改断言入口语义与菜单项不丢失。
    await waitFor(async () => cdp.eval(`!!document.querySelector(".mobile-nav-trigger")`), 20000, `移动入口 ${vp.label}`);
    const entry = await cdp.eval(`(() => {
      const t = document.querySelector(".mobile-nav-trigger");
      return {
        tag: t.tagName, ariaLabel: t.getAttribute("aria-label"),
        ariaExpanded: t.getAttribute("aria-expanded"),
        desktopSider: !!document.querySelector(".app-sider"),
        visibleFooter: !!document.querySelector(".sider-footer"),
        zeroWidthTrigger: !!document.querySelector(".ant-layout-sider-zero-width-trigger"),
      };
    })()`);
    await clickSelector(cdp, ".mobile-nav-trigger");
    await waitFor(() => mobileNavIsOpen(cdp), 8000, `移动抽屉 ${vp.label}`);
    const menu = await cdp.eval(`(() => {
      const items = Array.from(document.querySelectorAll("#workbench-nav-mobile .ant-menu-item"));
      return { itemCount: items.length, lastItem: items.length ? items[items.length - 1].innerText.trim() : null };
    })()`);
    record(
      `S12 ${vp.label}：≤900px 不渲染桌面侧栏/footer，导航由可访问入口承载且末项仍为「${vp.expectedLastItem}」`,
      entry.tag === "BUTTON" && !!entry.ariaLabel && entry.ariaExpanded === "false"
        && entry.desktopSider === false && entry.visibleFooter === false && entry.zeroWidthTrigger === false
        && menu.itemCount === vp.expectedItemCount && menu.lastItem === vp.expectedLastItem,
      { ...entry, ...menu },
    );
    await cdp.send("Emulation.setDeviceMetricsOverride", { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false });
    await sleep(250);
    return;
  }
  await waitFor(
    async () => cdp.eval(`!!document.querySelector(".workbench-menu .ant-menu-item")`),
    20000, `侧栏 ${vp.label}`,
  );
  await sleep(450);

  const geom = await cdp.eval(`(() => {
    const sider = document.querySelector(".app-sider .ant-layout-sider-children");
    const menu = document.querySelector(".workbench-menu");
    const footer = document.querySelector(".sider-footer");
    if (!sider || !menu || !footer) return { err: "missing", sider: !!sider, menu: !!menu, footer: !!footer };
    const items = Array.from(menu.querySelectorAll(".ant-menu-item"));
    const last = items[items.length - 1];
    if (!last) return { err: "no-items" };
    const lr = last.getBoundingClientRect();
    const fr = footer.getBoundingClientRect();
    const sr = sider.getBoundingClientRect();
    const fs = getComputedStyle(footer);
    const ms = getComputedStyle(menu);
    const hidden = fs.display === "none";
    return {
      path: location.pathname,
      viewport: [window.innerWidth, window.innerHeight],
      siderHeight: Math.round(sr.height),
      itemCount: items.length,
      lastItem: last.innerText.trim(),
      lastItemBottom: Math.round(lr.bottom),
      footerTop: Math.round(fr.top),
      footerBottom: Math.round(fr.bottom),
      footerPosition: fs.position,
      footerHidden: hidden,
      footerInsideSider: hidden ? true : (fr.top >= sr.top - 1 && fr.bottom <= sr.bottom + 1),
      menuOverflowY: ms.overflowY,
      menuScrollable: menu.scrollHeight > menu.clientHeight + 1,
      overlapPx: hidden ? 0 : Math.round(Math.max(0, Math.min(lr.bottom, fr.bottom) - Math.max(lr.top, fr.top))),
    };
  })()`);

  record(
    `S12 ${vp.label}：侧栏末项与 footer 不重叠、footer 不越出侧栏（${vp.path}）`,
    geom.err === undefined
      && geom.itemCount === vp.expectedItemCount
      && geom.lastItem === vp.expectedLastItem
      && geom.overlapPx === 0
      && (geom.footerHidden === true || geom.lastItemBottom <= geom.footerTop)
      && geom.footerInsideSider === true
      && geom.footerHidden === vp.expectFooterHidden,
    geom,
  );

  await cdp.send("Emulation.setDeviceMetricsOverride", { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false });
  await sleep(250);
}

/* ------------------------------------------------------------------ *
 * S14：移动端一级导航可达性（键盘 / aria / 遮罩 / 三视口 × 全部一级模块）
 * 从 PR #30 移植到当前主导航（10 项，按 workbench-shell navigation 的顺序与文案）。
 * ------------------------------------------------------------------ */
const MOBILE_NAV_VIEWPORTS = [
  { label: "375x667", width: 375, height: 667, mobile: true },
  { label: "390x844", width: 390, height: 844, mobile: true },
  { label: "768x1024", width: 768, height: 1024, mobile: false },
];
const NAV_ROUTES = [
  ["/workbench", "工作台概览"],
  ["/workbench/enterprise", "企业档案"],
  ["/workbench/products", "产品中心"],
  ["/workbench/files", "文件中心"],
  ["/workbench/search", "工作台搜索"],
  ["/workbench/factories", "工厂档案"],
  ["/workbench/group-productions", "生产拼单"],
  ["/workbench/messages", "合作消息"],
  ["/workbench/partners", "客户与合作伙伴"],
  ["/workbench/members", "组织成员"],
];

/** antd 关闭后节点仍留在 DOM，必须用「打开态类名」判定，不能只看 querySelector。 */
function mobileNavIsOpen(cdp) {
  return cdp.eval(`!!document.querySelector(".ant-drawer-open #workbench-nav-mobile")`);
}

/** 桌面形态的菜单文字与字号作为对照，证明移动端没有靠删项/缩字号来「达成可达」。 */
async function captureDesktopNav(cdp) {
  await cdp.send("Emulation.setDeviceMetricsOverride", {
    width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false,
  });
  await sleep(350);
  await navigate(cdp, "/workbench");
  await waitFor(
    async () => cdp.eval(`document.querySelectorAll(".app-sider .workbench-menu .ant-menu-item").length > 0`),
    20000, "桌面侧栏菜单",
  );
  return cdp.eval(`(() => {
    const items = Array.from(document.querySelectorAll(".app-sider .workbench-menu .ant-menu-item"));
    const sider = document.querySelector(".app-sider");
    return {
      labels: items.map((n) => n.innerText.trim()),
      fontSize: items[0] ? getComputedStyle(items[0]).fontSize : null,
      itemCount: items.length,
      siderWidth: sider ? Math.round(sider.getBoundingClientRect().width) : null,
      hasMobileTrigger: !!document.querySelector(".mobile-nav-trigger"),
    };
  })()`);
}

async function scenario14(cdp, vp, expected) {
  await cdp.send("Emulation.setDeviceMetricsOverride", {
    width: vp.width, height: vp.height, deviceScaleFactor: 1, mobile: vp.mobile,
  });
  await sleep(350);
  await fetch(`http://127.0.0.1:${MOCK_PORT}/__reset`, { method: "POST" });
  await navigate(cdp, "/workbench");
  await waitFor(async () => cdp.eval(`!!document.querySelector(".mobile-nav-trigger")`), 20000, `移动导航入口 ${vp.label}`);

  const initial = await cdp.eval(`(() => {
    const t = document.querySelector(".mobile-nav-trigger");
    const topbar = document.querySelector(".app-topbar");
    const content = document.querySelector(".app-content");
    const r = t.getBoundingClientRect();
    return {
      tag: t.tagName,
      ariaLabel: t.getAttribute("aria-label"),
      ariaExpanded: t.getAttribute("aria-expanded"),
      ariaControls: t.getAttribute("aria-controls"),
      rect: [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)],
      insideViewport: r.left >= -1 && r.right <= window.innerWidth + 1 && r.top >= -1 && r.bottom <= window.innerHeight + 1,
      desktopSider: !!document.querySelector(".app-sider"),
      zeroWidthTrigger: !!document.querySelector(".ant-layout-sider-zero-width-trigger"),
      drawerOpen: !!document.querySelector(".ant-drawer-open #workbench-nav-mobile"),
      topbarScrollWidth: topbar ? topbar.scrollWidth : null,
      topbarClientWidth: topbar ? topbar.clientWidth : null,
      contentWidth: content ? Math.round(content.getBoundingClientRect().width) : null,
      clientWidth: document.documentElement.clientWidth,
      viewport: [window.innerWidth, window.innerHeight],
    };
  })()`);

  // 键盘：Tab 序列里应能聚焦到这个 <button>（这里直接 focus 验证可聚焦性），Enter 打开抽屉。
  const focus = await cdp.eval(`(() => {
    const t = document.querySelector(".mobile-nav-trigger");
    t.focus();
    return { focusable: document.activeElement === t, matchesFocus: t.matches(":focus") };
  })()`);
  // CDP 的 keyDown 不带 text 时不会触发 <button> 的 Enter 默认动作（实测三种形态：
  // keyDown / rawKeyDown 都无 click，keyDown + text:"\\r" 才触发）。这是驱动层细节，
  // 真实浏览器按 Enter 会带文本，不属于产品缺陷。
  await cdp.send("Input.dispatchKeyEvent", { type: "keyDown", key: "Enter", code: "Enter", windowsVirtualKeyCode: 13, nativeVirtualKeyCode: 13, text: "\r" });
  await cdp.send("Input.dispatchKeyEvent", { type: "keyUp", key: "Enter", code: "Enter", windowsVirtualKeyCode: 13, nativeVirtualKeyCode: 13 });
  await waitFor(() => mobileNavIsOpen(cdp), 8000, `Enter 打开导航抽屉 ${vp.label}`);
  await sleep(450);

  const opened = await cdp.eval(`(() => {
    const nav = document.querySelector("#workbench-nav-mobile");
    const items = Array.from(nav.querySelectorAll(".ant-menu-item"));
    const mask = document.querySelector(".ant-drawer-mask");
    const drawer = document.querySelector(".ant-drawer.mobile-nav-drawer .ant-drawer-content-wrapper")
      || document.querySelector(".ant-drawer-open .ant-drawer-content-wrapper");
    const t = document.querySelector(".mobile-nav-trigger");
    const dr = drawer ? drawer.getBoundingClientRect() : null;
    return {
      hasMask: !!mask,
      maskOpacity: mask ? getComputedStyle(mask).opacity : null,
      drawerRect: dr ? [Math.round(dr.x), Math.round(dr.y), Math.round(dr.width), Math.round(dr.height)] : null,
      drawerInsideViewport: dr ? (dr.left >= -1 && dr.right <= window.innerWidth + 1 && dr.top >= -1 && dr.bottom <= window.innerHeight + 1) : false,
      labels: items.map((n) => n.innerText.trim()),
      fontSize: items[0] ? getComputedStyle(items[0]).fontSize : null,
      itemCount: items.length,
      itemsInViewport: items.filter((n) => { const r = n.getBoundingClientRect(); return r.left >= -1 && r.right <= window.innerWidth + 1 && r.top >= -1 && r.bottom <= window.innerHeight + 1; }).length,
      ariaExpanded: t ? t.getAttribute("aria-expanded") : null,
      ariaControlsTarget: !!document.getElementById(t ? t.getAttribute("aria-controls") : ""),
    };
  })()`);

  // Esc 关闭 + 焦点回到触发器
  await cdp.send("Input.dispatchKeyEvent", { type: "keyDown", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27, nativeVirtualKeyCode: 27 });
  await cdp.send("Input.dispatchKeyEvent", { type: "keyUp", key: "Escape", code: "Escape", windowsVirtualKeyCode: 27, nativeVirtualKeyCode: 27 });
  await sleep(800);
  const afterEsc = await cdp.eval(`(() => {
    const t = document.querySelector(".mobile-nav-trigger");
    return {
      drawerOpen: !!document.querySelector(".ant-drawer-open #workbench-nav-mobile"),
      ariaExpanded: t ? t.getAttribute("aria-expanded") : null,
      focusBack: document.activeElement === t,
    };
  })()`);

  // 点遮罩关闭（真实鼠标）
  await clickSelector(cdp, ".mobile-nav-trigger");
  await waitFor(() => mobileNavIsOpen(cdp), 8000, `再次打开抽屉 ${vp.label}`);
  await sleep(450);
  await clickPoint(cdp, vp.width - 20, Math.round(vp.height / 2));
  await sleep(800);
  const afterMask = await cdp.eval(`({ drawerOpen: !!document.querySelector(".ant-drawer-open #workbench-nav-mobile"), ariaExpanded: document.querySelector(".mobile-nav-trigger").getAttribute("aria-expanded") })`);

  record(
    `S14a ${vp.label}：移动入口为可聚焦 <button>、Enter 打开 / Esc 与遮罩关闭、菜单项与字号和桌面完全一致`,
    initial.tag === "BUTTON" && !!initial.ariaLabel && initial.ariaExpanded === "false"
      && initial.ariaControls === "workbench-nav-mobile" && initial.rect[2] >= 44 && initial.rect[3] >= 44
      && initial.insideViewport && initial.desktopSider === false && initial.zeroWidthTrigger === false
      && initial.drawerOpen === false
      && initial.topbarScrollWidth <= initial.topbarClientWidth + 1
      // 长内容页会有 15px 滚动条，正确口径是「铺满可用宽度」而不是「等于 window.innerWidth」。
      && initial.clientWidth >= vp.width - 20 && initial.contentWidth >= initial.clientWidth - 1
      // 只判 activeElement：headless 窗口 document.hasFocus() 为 false，
      // :focus 伪类因此不匹配（matchesFocus=false 是驱动伪影，不是元素不可聚焦）。
      && focus.focusable
      && opened.hasMask && opened.drawerInsideViewport
      && opened.itemCount === expected.itemCount
      && JSON.stringify(opened.labels) === JSON.stringify(expected.labels)
      && opened.fontSize === expected.fontSize
      && opened.itemsInViewport === opened.itemCount
      && opened.ariaExpanded === "true" && opened.ariaControlsTarget
      && afterEsc.drawerOpen === false && afterEsc.ariaExpanded === "false" && afterEsc.focusBack
      && afterMask.drawerOpen === false && afterMask.ariaExpanded === "false"
      && expected.hasMobileTrigger === false,
    { viewport: vp.label, initial, focus, opened, afterEsc, afterMask, expected },
  );

  // 逐个一级模块：真实坐标点击菜单项 → 客户端路由 → 页面标题 → 抽屉自动收起、内容恢复满宽
  const navResults = [];
  for (const [path, label] of NAV_ROUTES) {
    const openedAgain = await clickSelector(cdp, ".mobile-nav-trigger");
    await waitFor(() => mobileNavIsOpen(cdp), 8000, `打开抽屉准备点 ${label}`).catch(() => null);
    await sleep(250);
    const point = await cdp.eval(`(() => {
      const items = Array.from(document.querySelectorAll("#workbench-nav-mobile .ant-menu-item"));
      const t = items.find((n) => n.innerText.trim() === ${JSON.stringify(label)});
      if (!t) return null;
      const r = t.getBoundingClientRect();
      return { x: Math.round(r.x + r.width / 2), y: Math.round(r.y + r.height / 2) };
    })()`);
    if (!point) {
      navResults.push({ label, path, clicked: "no-item" });
      continue;
    }
    await clickPoint(cdp, point.x, point.y);
    await waitFor(async () => cdp.eval(`location.pathname === ${JSON.stringify(path)}`), 12000, `路由 ${label}`).catch(() => null);
    await sleep(1100);
    const state = await cdp.eval(`(() => {
      const h = document.querySelector(".page-heading h2, .page-heading h1");
      const content = document.querySelector(".app-content");
      const t = document.querySelector(".mobile-nav-trigger");
      return {
        pathname: location.pathname,
        heading: h ? h.innerText.trim() : null,
        contentWidth: content ? Math.round(content.getBoundingClientRect().width) : null,
        clientWidth: document.documentElement.clientWidth,
        drawerOpen: !!document.querySelector(".ant-drawer-open #workbench-nav-mobile"),
        ariaExpanded: t ? t.getAttribute("aria-expanded") : null,
        errorPage: document.body.innerText.includes("couldn't load") || document.body.innerText.includes("couldn’t load"),
      };
    })()`);
    navResults.push({ label, path, clicked: openedAgain, ...state });
  }

  const allOk = navResults.length === NAV_ROUTES.length && navResults.every((n) => (
    n.pathname === n.path && n.heading === n.label && !n.errorPage
    && n.drawerOpen === false && n.ariaExpanded === "false"
    && n.clientWidth >= vp.width - 20 && n.contentWidth >= n.clientWidth - 1
  ));
  record(
    `S14b ${vp.label}：${NAV_ROUTES.length} 个一级模块均可由菜单真实点击到达，选中即收起且内容恢复满宽`,
    allOk,
    { viewport: vp.label, allOk, navResults },
  );

  await cdp.send("Emulation.setDeviceMetricsOverride", { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false });
  await sleep(250);
}

/* ------------------------------------------------------------------ *
 * S13 真实 API 接线（PR #21 契约，mock 承载）
 *
 * 断言的是「前端到底发了什么」：分类写 /classification 且带 primary_category_id、
 * 属性值随分类一起写、材料整批替换、能力声明走独立 CRUD、结构删除被引用型号时
 * 服务端原因必须露出来且草稿不丢。mock 不是真实后端，证据等级在 README 注明。
 * ------------------------------------------------------------------ */
async function scenario13(cdp) {
  await cdp.send("Emulation.setDeviceMetricsOverride", { width: 1440, height: 1000, deviceScaleFactor: 1, mobile: false });
  await fetch(`http://127.0.0.1:${MOCK_PORT}/__reset`, { method: "POST" });
  await navigate(cdp, "/workbench/products");
  await waitFor(async () => cdp.eval(`document.querySelectorAll("tbody tr.ant-table-row").length > 0`), 20000, "产品列表");

  // ---- S13a：编辑基本资料 → 平台分类 + 属性 ----
  const drawer = await openDrawer(cdp);
  await clickText(cdp, "编辑基本资料", "document.querySelector('.ant-drawer-body') || document");
  await waitFor(async () => cdp.eval(`!!document.querySelector('#edit-category-tree')`), 12000, "编辑弹窗");
  const pick = await pickTree(cdp, "edit-category-tree", "洗衣篮");
  const templateReady = await waitFor(async () => cdp.eval(`!!document.querySelector("#attr-N06-02-01-material")`), 12000, "属性模板字段").then(() => true).catch(() => false);
  const materialPick = await selectOption(cdp, `document.querySelector("#attr-N06-02-01-material").closest(".ant-select")`, "PP");
  const formingPick = await selectOption(cdp, `document.querySelector("#attr-N06-02-01-forming").closest(".ant-select")`, "注塑");
  const volumeSet = await setInput(cdp, "#attr-N06-02-01-volume", "40");
  const saved = await clickText(cdp, "保存", `Array.from(document.querySelectorAll(".ant-modal")).find((node) => node.innerText.includes("编辑产品基本资料"))`);
  const confirmed = await clickVisibleButton(cdp, "确认并保存平台分类", "确认设为平台主分类");
  const attributesRequest = await waitForMock((item) => item.kind === "product-attributes", "属性写入请求").catch(() => null);
  await sleep(1200);
  const requests = await mockRequests();
  const classificationRequests = requests.filter((item) => item.kind === "product-classification");
  const updateRequests = requests.filter((item) => item.kind === "product-update");
  const attributeBody = attributesRequest && attributesRequest.body ? attributesRequest.body : null;
  const attributeValues = attributeBody ? (attributeBody.values || []) : [];
  const updateCategoryName = updateRequests[0] && updateRequests[0].body ? updateRequests[0].body.category_name : undefined;
  // 企业自定义文本通道保留，但不得携带 NOMI 路径（选平台分类 ≠ 改企业分类字典）
  const categoryNameIsEnterpriseOnly = typeof updateCategoryName === "string"
    && updateCategoryName.trim().length > 0 && !updateCategoryName.includes("/");
  const drawerText = await cdp.eval(`(() => {
    const body = document.querySelector(".ant-drawer-body");
    return body ? body.innerText.replace(/\\s+/g, " ") : "";
  })()`);

  record(
    "S13a 平台分类与属性：/classification 带 primary_category_id，属性值随分类一次写入，企业分类保留",
    drawer === "ok" && pick === "ok" && templateReady === true
      && materialPick === "ok" && formingPick === "ok" && volumeSet === "ok"
      && saved === "ok" && confirmed === "ok" && !!attributeBody
      && classificationRequests.length === 1
      && classificationRequests[0].body.primary_category_id === "cat-N06-02-01"
      && classificationRequests[0].body.enterprise_id === "ent-1"
      // 分类写入推进版本后，属性写入必须用新版本号，不能沿用旧值
      && typeof attributeBody.expected_configuration_version === "number"
      && attributeBody.expected_configuration_version === 5
      && attributeValues.some((item) => item.attribute_code === "material" && item.value === "pp")
      && attributeValues.some((item) => item.attribute_code === "forming" && item.value === "injection")
      && attributeValues.some((item) => item.attribute_code === "volume" && item.value === "40")
      // 企业自定义分类文本通道仍存在，且不带 NOMI 路径
      && updateRequests.length === 1 && categoryNameIsEnterpriseOnly
      && drawerText.includes("已关联平台主分类"),
    {
      drawer, pick, templateReady, materialPick, formingPick, volumeSet, saved, confirmed,
      classificationCount: classificationRequests.length,
      expectedVersion: attributeBody ? attributeBody.expected_configuration_version : null,
      attributeValues, updateCategoryName: updateCategoryName === undefined ? null : updateCategoryName,
      categoryNameIsEnterpriseOnly,
      drawerHasStatus: drawerText.includes("已关联平台主分类"),
    },
  );

  // ---- S13b：材料明细整批替换 ----
  await clickText(cdp, "添加材料", "document.querySelector('.ant-drawer-body') || document");
  await sleep(300);
  const materialName = await setInput(cdp, ".material-row input", "PP 再生料");
  const materialSave = await clickText(cdp, "保存材料明细", "document.querySelector('.ant-drawer-body') || document");
  const materialsRequest = await waitForMock((item) => item.kind === "product-materials", "材料写入请求").catch(() => null);
  await sleep(800);
  const materialsBody = materialsRequest && materialsRequest.body ? materialsRequest.body : null;
  const materialRows = materialsBody ? (materialsBody.materials || []) : [];
  const materialNote = await cdp.eval(`(() => {
    const node = document.querySelector(".materials-saved-note");
    return node ? node.innerText.replace(/\\s+/g, " ") : "";
  })()`);

  record(
    "S13b 材料明细：PUT /materials 整批替换（不是逐条增量），保存后回读服务端结果",
    materialName === "ok" && materialSave === "ok" && !!materialsBody
      && materialRows.length === 1
      && materialRows[0].material_name === "PP 再生料"
      && materialRows[0].material_role === "main"
      && typeof materialsBody.expected_configuration_version === "number"
      && materialNote.includes("整批替换"),
    { materialName, materialSave, materialRows, materialNote },
  );

  // 关闭抽屉，能力声明在页面上（不被抽屉遮罩挡住）
  const drawerClosed = await closeDrawer(cdp);

  // ---- S13c：企业能力声明 CRUD ----
  const capabilityPick = await pickTree(cdp, "capability-category-tree", "洗衣篮");
  const capabilitySubmit = await clickText(cdp, "提交能力声明", "document");
  const capabilityRequest = await waitForMock((item) => item.kind === "capability-create", "能力声明提交").catch(() => null);
  await waitFor(async () => cdp.eval(`(() => {
    const panel = document.querySelector(".enterprise-capability-panel");
    return !!panel && panel.innerText.includes("已提交");
  })()`), 8000, "能力声明列表").catch(() => false);
  const capabilityText = await cdp.eval(`(() => {
    const panel = document.querySelector(".enterprise-capability-panel");
    return panel ? panel.innerText.replace(/\\s+/g, " ") : "";
  })()`);
  const withdraw = await clickText(cdp, "撤回", "document.querySelector('.enterprise-capability-panel') || document");
  const withdrawRequest = await waitForMock((item) => item.kind === "capability-withdraw", "能力声明撤回").catch(() => null);
  await sleep(600);
  const capabilityBody = capabilityRequest && capabilityRequest.body ? capabilityRequest.body : null;

  record(
    "S13c 能力声明：POST 带 category_id + factory_ids，撤回走 DELETE 而不是本地移除",
    drawerClosed === "ok" && capabilityPick === "ok" && capabilitySubmit === "ok" && !!capabilityBody
      && capabilityBody.category_id === "cat-N06-02-01"
      && capabilityBody.enterprise_id === "ent-1"
      && capabilityBody.capability_scope === "self_performed"
      && Array.isArray(capabilityBody.factory_ids)
      && capabilityText.includes("已提交")
      && withdraw === "ok" && !!withdrawRequest,
    { drawerClosed, capabilityPick, capabilitySubmit, capabilityBody, capabilityText: capabilityText.slice(0, 160), withdraw, withdrew: !!withdrawRequest },
  );

  // ---- S13d：整批替换结构时删除被引用型号 → 服务端原因必须露出，草稿不丢 ----
  // 抽屉在 S13b 结束后已关闭，这里必须真的重新打开（关掉的抽屉仍留 DOM，只看
  // querySelector 会误判成「已打开」而点到隐藏按钮）。
  const redrawer = await openDrawer(cdp);
  const structureEntry = await waitFor(async () => cdp.eval(`(() => {
    const visible = ${VISIBLE_FN};
    const body = document.querySelector(".ant-drawer-body");
    if (!body || !visible(body)) return false;
    return Array.from(body.querySelectorAll("button"))
      .some((node) => node.innerText.replace(/\\s/g, "") === "编辑型号与规格");
  })()`), 10000, "编辑型号与规格按钮").catch(() => false);
  const entryClick = structureEntry
    ? await clickText(cdp, "编辑型号与规格", "document.querySelector('.ant-drawer-body') || document")
    : "no-button";
  const structureOpened = await waitFor(async () => cdp.eval(`!!document.querySelector(".model-editor")`), 12000, "结构编辑器").catch(() => false);
  const removed = await clickText(cdp, "删除型号", `Array.from(document.querySelectorAll(".ant-modal")).find((node) => node.innerText.includes("编辑型号与规格"))`);
  const structureSave = await clickText(cdp, "保存型号与规格", `Array.from(document.querySelectorAll(".ant-modal")).find((node) => node.innerText.includes("编辑型号与规格"))`);
  await sleep(1500);
  const structureMessage = await cdp.eval(`(() => {
    const host = document.querySelector(".ant-message");
    return host ? host.innerText.replace(/\\s+/g, " ") : "";
  })()`);
  const modalState = await cdp.eval(`(() => {
    const modal = Array.from(document.querySelectorAll(".ant-modal")).find((node) => node.innerText.includes("编辑型号与规格"));
    if (!modal) return { open: false };
    const wrap = modal.closest(".ant-modal-wrap");
    const style = wrap ? window.getComputedStyle(wrap) : null;
    const rect = modal.getBoundingClientRect();
    return {
      open: rect.width > 0 && (!style || style.display !== "none"),
      modelEditorCount: modal.querySelectorAll(".model-editor").length,
    };
  })()`);

  record(
    "S13d 结构整批替换：删除被引用型号时展示服务端原因，弹窗保留用户草稿（不自动覆盖/不自动关闭）",
    redrawer === "ok" && entryClick === "ok" && structureOpened === true
      && removed === "ok" && structureSave === "ok"
      && structureMessage.includes("服务端原因")
      && structureMessage.includes("cannot be removed")
      && modalState.open === true
      && modalState.modelEditorCount === 0,
    { redrawer, entryClick, structureOpened, removed, structureSave, structureMessage, modalState },
  );

  await cdp.eval(`(() => {
    const visible = ${VISIBLE_FN};
    const modal = Array.from(document.querySelectorAll(".ant-modal"))
      .find((node) => visible(node) && node.innerText.includes("编辑型号与规格"));
    const cancel = modal && Array.from(modal.querySelectorAll("button")).find((b) => b.innerText.includes("取消"));
    if (cancel) cancel.click();
  })()`);
  await closeDrawer(cdp);
  await sleep(400);
}

/**
 * F-01 / F-02 契约修复回归（WORKBUDDY-NOMI-PRODUCT-CONTRACT-FIXES-001）。
 *
 * 1. 选合作工厂（fac-2 · 合作工厂）但不选生产关系时，不得发出 product-create，
 *    也不得回退成 self_manufactured；
 * 2. 用户明确选择 ODM 后，请求里必须是 odm + fac-2；
 * 3. 产品详情页不得再出现「等待安全扫描 / 扫描完成后重试绑定」式假 pending 提示。
 */
async function scenario15(cdp) {
  await fetch(`http://127.0.0.1:${MOCK_PORT}/__reset`, { method: "POST" });
  await navigate(cdp, "/workbench/products");
  await waitFor(async () => cdp.eval(`document.querySelectorAll("tbody tr.ant-table-row").length > 0`), 20000, "产品列表");
  const MODAL = `Array.from(document.querySelectorAll(".ant-modal")).find((node) => node.innerText.includes("新建产品档案"))`;
  const openCreate = await clickText(cdp, "新建产品", "document");
  await waitFor(async () => cdp.eval(`!!document.querySelector('.ant-modal .category-writeback-notice')`), 12000, "新建产品弹窗");
  const filled = await cdp.eval(`(() => {
    const modal = ${MODAL};
    const field = modal && Array.from(modal.querySelectorAll(".invite-field"))
      .find((node) => node.innerText.includes("产品名称"));
    const input = field && field.querySelector("input");
    if (!input) return "no-input";
    const setter = Object.getOwnPropertyDescriptor(window.HTMLInputElement.prototype, "value").set;
    setter.call(input, "F01 合作工厂回归产品");
    input.dispatchEvent(new Event("input", { bubbles: true }));
    return "ok";
  })()`);
  const factoryField = `Array.from(${MODAL}.querySelectorAll(".invite-field")).find((f) => f.innerText.includes("实际生产工厂"))`;
  const relationField = `Array.from(${MODAL}.querySelectorAll(".invite-field")).find((f) => f.innerText.includes("产品生产关系"))`;
  // 打开弹窗后 GET /workbench/factories 是异步的；单次点击可能落在数据到达之前，
  // 这里按「打开 → 无选项 → 再打开」重试，避免把偶发时序当成产品缺陷。
  let factory = "no-option";
  for (let attempt = 0; attempt < 4 && factory !== "ok"; attempt++) {
    factory = await selectOption(cdp, factoryField, "越南协作工厂");
    if (factory !== "ok") await sleep(700);
  }
  const factoryText = await cdp.eval(`(() => {
    const field = ${factoryField};
    const root = field && field.querySelector(".ant-select");
    return root ? root.innerText.replace(/\\s+/g, " ").trim().slice(0, 80) : "";
  })()`);

  // 未选生产关系：必须被拦下，绝不落库成 self_manufactured。
  const blockedClick = await clickText(cdp, "创建产品", MODAL);
  await sleep(1800);
  const blockedRequests = await mockRequests();
  const blockedCreate = blockedRequests.filter((item) => item.kind === "product-create");
  const blockedToast = await cdp.eval(`(() => {
    const host = document.querySelector(".ant-message");
    return host ? host.innerText.replace(/\\s+/g, " ").trim().slice(0, 200) : "";
  })()`);

  // 用户明确选择 ODM 后再提交。
  const relation = await selectOption(cdp, relationField, "ODM");
  const relationText = await cdp.eval(`(() => {
    const field = ${relationField};
    const root = field && field.querySelector(".ant-select");
    return root ? root.innerText.replace(/\\s+/g, " ").trim().slice(0, 80) : "";
  })()`);
  const createClick = await clickText(cdp, "创建产品", MODAL);
  await sleep(2800);
  const requests = await mockRequests();
  const created = requests.find((item) => item.kind === "product-create");
  const relations = created && created.body ? created.body.factory_relations : [];
  const drawerText = await cdp.eval(`(() => {
    const drawer = document.querySelector(".ant-drawer");
    return drawer ? drawer.innerText.replace(/\\s+/g, " ").trim().slice(0, 800) : "";
  })()`);

  record(
    "S15 F-01 合作工厂须明确选择生产关系 + F-02 不假报等待安全扫描",
    openCreate === "ok" && filled === "ok" && factory === "ok"
      && factoryText.includes("合作工厂")
      && blockedClick === "ok" && blockedCreate.length === 0
      && blockedToast.includes("请明确选择本产品在该工厂的实际生产关系")
      && relation === "ok" && relationText.includes("ODM")
      && createClick === "ok" && !!created
      && relations.length === 1 && relations[0].factory_id === "fac-2"
      && relations[0].production_relation_type === "odm"
      && !/等待安全扫描|扫描完成后重试绑定/.test(drawerText),
    {
      openCreate, filled, factory, factoryText, blockedClick, blockedCreate: blockedCreate.length,
      blockedToast, relation, relationText, createClick,
      relations, created: !!created, drawerText: drawerText.slice(0, 300),
    },
  );
}

/**
 * F-06 真实调用链回归（返修 `#7666291219` / `#7666308894` §A.2）。
 *
 * 从企业搜索结果的产品行打开「目录产品详情」，页面必须实际调用
 * `GET /directory/products/{id}` 并渲染该响应的 `moqs`；
 * 不渲染任何价格字段，也不把 partner detail 的不存在字段当 MOQ。
 */
async function scenario16(cdp) {
  await fetch(`http://127.0.0.1:${MOCK_PORT}/__reset`, { method: "POST" });
  await navigate(cdp, "/workbench/search");
  await waitFor(async () => cdp.eval(`!!document.querySelector(".search-toolbar")`), 20000, "搜索页");
  const typed = await setInput(cdp, ".search-toolbar input", "洗衣篮");
  const searched = await clickText(cdp, "搜索", "document.querySelector('.search-toolbar')");
  await waitFor(async () => cdp.eval(`document.querySelectorAll("tbody tr.ant-table-row").length > 0`), 15000, "搜索结果行");
  const detailClick = await clickText(cdp, "产品详情", "document");
  await waitFor(async () => cdp.eval(`(() => {
    const wrapper = document.querySelector(".ant-drawer-content-wrapper");
    return !!wrapper && wrapper.innerText.includes("最小起订量（MOQ）");
  })()`), 15000, "目录产品详情抽屉");
  const drawerText = await cdp.eval(`(() => {
    const wrapper = document.querySelector(".ant-drawer-content-wrapper");
    return wrapper ? wrapper.innerText.replace(/\\s+/g, " ").trim().slice(0, 800) : "";
  })()`);
  const requests = await mockRequests();
  const detailRequests = requests.filter((item) => item.kind === "directory-product-detail");

  record(
    "S16 F-06 目录产品详情消费真实 moqs 字段且只展示 MOQ",
    typed === "ok" && searched === "ok" && detailClick === "ok"
      && detailRequests.length === 1
      && detailRequests[0].path === "/api/v1/directory/products/dir-prod-1"
      && drawerText.includes("最小起订量 500 pcs")
      && drawerText.includes("最小起订量 2000 sets")
      && drawerText.includes("只展示最小起订量（MOQ），不展示阶梯价格")
      && !/价格阶梯|price_amount|currency_code|12\.50/.test(drawerText),
    { typed, searched, detailClick, detailRequests, drawerText: drawerText.slice(0, 400) },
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
    // The BFF now treats the cookie as an OIDC access token and refreshes it
    // when its exp claim is missing or past. The mock backend does not verify
    // signatures, so a well-formed, unexpired JWT keeps the proxy path real.
    const mockAccessToken = [
      Buffer.from(JSON.stringify({ alg: "none", typ: "JWT" })).toString("base64url"),
      Buffer.from(JSON.stringify({
        sub: "mock-account",
        aud: "nomi-mock-api",
        exp: Math.floor(Date.now() / 1000) + 3600,
      })).toString("base64url"),
      "",
    ].join(".");
    await cdp.send("Network.setCookie", {
      name: "nomi_access_token", value: mockAccessToken, domain: "127.0.0.1", path: "/",
    });

    await navigate(cdp, "/workbench/products");
    await waitFor(async () => cdp.eval(`document.querySelectorAll("tbody tr.ant-table-row").length > 0`), 15000, "产品列表行");

    // 顺序有依赖：S13 依赖 S8 之后的可写状态；S9 依赖 restartMockWithTaxonomy，必须最后跑。
    const sequence = [
      ["S1c", () => scenario1c(cdp)],
      ["S1", () => scenario1(cdp)],
      ["S2", () => scenario2(cdp)],
      ["S3", () => scenario3(cdp)],
      ["S4", () => scenario4(cdp)],
      ["S5", () => scenario5(cdp)],
      ["S6", () => scenario6(cdp, tmp)],
      ["S7", () => scenario7(cdp)],
      ["S8", () => scenario8(cdp)],
      ["S11", async () => {
        // 多视口矩阵：320/375/414/768 竖屏 + 667×375 横屏。每轮独立 reset + navigate，
        // 避免上一轮的滚动位置与草稿状态串到下一轮；单轮异常不阻断其余视口。
        const VIEWPORTS = [
          { label: "320x568", width: 320, height: 568, mobile: true },
          { label: "375x667", width: 375, height: 667, mobile: true },
          { label: "414x896", width: 414, height: 896, mobile: true },
          { label: "768x1024", width: 768, height: 1024, mobile: false },
          { label: "667x375-landscape", width: 667, height: 375, mobile: false },
        ];
        for (const vp of VIEWPORTS) {
          if (VIEWPORT_FILTER && vp.label !== VIEWPORT_FILTER) continue;
          try {
            await scenario11(cdp, vp);
          } catch (error) {
            record(`S11 ${vp.label} 执行异常`, false, { error: String(error && error.message || error) });
          }
        }
      }],
      // 侧栏布局（PR #23 移植）：短内容页（首页）与长内容页（产品中心）+ 移动断点。
      // 首页必须用 mock 的 summary，否则会退化成错误页，测到的就不是真实首页高度。
      // 移动断点分支断言「可访问入口 + 抽屉内菜单项」，项数与末项文案以当前主导航（10 项）为准。
      ["S12", async () => {
        const expectedItemCount = NAV_ROUTES.length;
        const expectedLastItem = NAV_ROUTES[NAV_ROUTES.length - 1][1];
        const SIDEBAR_VIEWPORTS = [
          { label: "1440x1000 首页", width: 1440, height: 1000, mobile: false, path: "/workbench", expectFooterHidden: false, expectedItemCount, expectedLastItem },
          { label: "1280x675 首页", width: 1280, height: 675, mobile: false, path: "/workbench", expectFooterHidden: false, expectedItemCount, expectedLastItem },
          { label: "1280x600 首页", width: 1280, height: 600, mobile: false, path: "/workbench", expectFooterHidden: false, expectedItemCount, expectedLastItem },
          { label: "1280x675 长内容页", width: 1280, height: 675, mobile: false, path: "/workbench/products", expectFooterHidden: false, expectedItemCount, expectedLastItem },
          { label: "375x667 移动断点", width: 375, height: 667, mobile: true, path: "/workbench", expectFooterHidden: true, mobileNav: true, expectedItemCount, expectedLastItem },
        ];
        for (const vp of SIDEBAR_VIEWPORTS) {
          if (VIEWPORT_FILTER && vp.label !== VIEWPORT_FILTER && !vp.label.startsWith(`${VIEWPORT_FILTER} `)) continue;
          try {
            await scenario12(cdp, vp);
          } catch (error) {
            record(`S12 ${vp.label} 执行异常`, false, { error: String(error && error.message || error) });
          }
        }
      }],
      // S14 移动端导航可达性（PR #30 移植），必须在 S9 重启 mock 之前跑；
      // 放在 S13/S15/S16 之前，避免后续用例异常中断时 S12/S14 还没执行。
      ["S14", async () => {
        const expected = await captureDesktopNav(cdp);
        record(
          `S14 桌面对照：>900px 仍为 228px 常驻侧栏，${NAV_ROUTES.length} 项菜单与字号不变、不渲染移动触发器`,
          expected.itemCount === NAV_ROUTES.length
            && JSON.stringify(expected.labels) === JSON.stringify(NAV_ROUTES.map((item) => item[1]))
            && expected.siderWidth === 228
            && !!expected.fontSize && expected.hasMobileTrigger === false,
          expected,
        );
        for (const vp of MOBILE_NAV_VIEWPORTS) {
          if (VIEWPORT_FILTER && vp.label !== VIEWPORT_FILTER) continue;
          try {
            await scenario14(cdp, vp, expected);
          } catch (error) {
            record(`S14 ${vp.label} 执行异常`, false, { error: String(error && error.message || error) });
          }
        }
      }],
      ["S13", () => scenario13(cdp)],
      ["S15", () => scenario15(cdp)],
      ["S16", () => scenario16(cdp)],
      // 分类数据源失败/未发布的 fail-closed 用例：同一脚本切两种 mock 形态各跑一遍。
      ["S9", async () => {
        await restartMockWithTaxonomy(tmp, "empty");
        await scenario9(cdp, "empty");
        await restartMockWithTaxonomy(tmp, "error");
        await scenario9(cdp, "error");
      }],
    ];
    for (const [tag, run] of sequence) {
      if (runs(tag)) await run();
    }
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
  if (ONLY.length || VIEWPORT_FILTER) {
    console.log(`\n注意：本次只跑了过滤后的用例（E2E_ONLY=${ONLY.join(",") || "*"} E2E_VIEWPORT=${VIEWPORT_FILTER || "*"}），不代表完整回归。`);
  }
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
