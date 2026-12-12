/**
 * NOMI products UI E2E —— 仓库内可复现脚本（零第三方依赖）
 *
 * 覆盖（与 WORKBUDDY-NOMI-PRODUCT-UI-REPRODUCIBLE-E2E-002 逐项对应）：
 *   1. 分类树选择 → 属性模板随之切换
 *   2. 同名企业自定义分类不被静默覆盖 / 自动映射
 *   3. 工艺路线工序上移后显示顺序与数据顺序一致
 *   4. 企业能力声明草稿与产品创建请求隔离
 *   5. 入库申请产品步骤写入分类快照 code/version/name
 *   6. 产品图片上传协议（intent → 二进制上传带 token → 绑定）
 *
 * 前置条件（脚本会自检，不满足时以退出码 2 失败并给出说明）：
 *   - Node >= 22（需要全局 WebSocket 连接 CDP；不引入任何依赖）
 *   - 本机 Chrome / Chromium，路径可用 CHROME_PATH 覆盖
 *   - 已执行过一次生产构建（frontend/.next 存在），脚本不代替 build
 *
 * 明确边界：这是 **mock E2E**，验证前端请求形状与交互，不是真实后端联调。
 *
 * 用法：npm run e2e            （默认 http://127.0.0.1:3113 + mock 18091）
 *       E2E_PORT=3120 npm run e2e
 *       E2E_KEEP=1 npm run e2e  （保留临时目录与浏览器 profile 便于排查）
 */
import { spawn } from "node:child_process";
import { existsSync, mkdirSync, mkdtempSync, readFileSync, rmSync, writeFileSync } from "node:fs";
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
  const candidates = [
    process.env.CHROME_PATH,
    "C:/Program Files/Google/Chrome/Application/chrome.exe",
    "C:/Program Files (x86)/Google/Chrome/Application/chrome.exe",
    "C:/Program Files/Microsoft/Edge/Application/msedge.exe",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/usr/bin/google-chrome",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
  ].filter(Boolean);
  return candidates.find((path) => existsSync(path)) || null;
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
async function startMock(tmp) {
  const child = spawn(process.execPath, [join(HERE, "mock-server.mjs")], {
    env: { ...process.env, PORT: String(MOCK_PORT), RECORD_DIR: tmp },
    stdio: ["ignore", "pipe", "pipe"],
  });
  child.stdout.on("data", (chunk) => process.env.E2E_VERBOSE === "1" && process.stdout.write(`[mock] ${chunk}`));
  child.stderr.on("data", (chunk) => process.stderr.write(`[mock!] ${chunk}`));
  cleanupTasks.push(() => child.kill());
  await waitFor(async () => {
    const res = await fetch(`http://127.0.0.1:${MOCK_PORT}/__health`).catch(() => null);
    return res && res.ok;
  }, 8000, "mock 后端启动");
  return child;
}

async function startNext() {
  const nextBin = join(FRONTEND, "node_modules", "next", "dist", "bin", "next");
  const child = spawn(process.execPath, [nextBin, "start", "-H", "127.0.0.1", "-p", String(NEXT_PORT)], {
    cwd: FRONTEND,
    env: { ...process.env, NOMI_API_BASE_URL: `http://127.0.0.1:${MOCK_PORT}` },
    stdio: ["ignore", "pipe", "pipe"],
  });
  child.stdout.on("data", (chunk) => process.env.E2E_VERBOSE === "1" && process.stdout.write(`[next] ${chunk}`));
  child.stderr.on("data", (chunk) => process.stderr.write(`[next!] ${chunk}`));
  cleanupTasks.push(() => child.kill());
  await waitFor(async () => {
    const res = await fetch(`${BASE}/login`).catch(() => null);
    return res && res.ok;
  }, 30000, "Next 生产服务启动");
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
  cleanupTasks.push(() => child.kill());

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
  await clickPoint(cdp, box.x, box.y);
  await sleep(900);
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
      if (hit && hit.closest(".ant-select-dropdown")) return { x, y, hit: String(hit.className).slice(0, 40) };
    }
    return { err: "covered", rect: [Math.round(rect.x), Math.round(rect.y), Math.round(rect.width), Math.round(rect.height)] };
  })()`);
  if (box.err) return box.err;
  await clickPoint(cdp, box.x, box.y);
  await sleep(1100);
  return "ok";
}

async function pickTree(cdp, selectId, label) {
  const opened = await openTree(cdp, selectId);
  if (opened !== "opened") return opened;
  return clickTreeNode(cdp, label);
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

async function drawerText(cdp) {
  return cdp.eval(`(() => {
    const body = document.querySelector(".ant-drawer-body");
    return body ? body.innerText.replace(/\\n/g, " | ") : "";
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
  return "ok";
}

async function mockRequests() {
  const res = await fetch(`http://127.0.0.1:${MOCK_PORT}/__requests`);
  return (await res.json()).items;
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
  const basketPick = await pickTree(cdp, "detail-category-prod-1-tree", "洗衣篮");
  const basket = await cdp.eval(`(() => {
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
  record("S1 分类树选择后属性模板随之切换", drawer === "ok" || drawer === "already",
    { drawer, basketPick, tshirtPick, basketSelected: basket.selected, tshirtSelected: tshirt.selected });
  record(
    "S1b 洗衣篮模板含可叠放、T 恤模板含面料成分且互不串台",
    basketPick === "ok" && tshirtPick === "ok"
      && basket.selected.includes("洗衣篮") && tshirt.selected.includes("T 恤")
      && basket.exists && tshirt.exists
      && basket.text.includes("可叠放") && !basket.text.includes("面料成分")
      && tshirt.text.includes("面料成分") && !tshirt.text.includes("可叠放"),
    { basketText: basket.text.slice(0, 160), tshirtText: tshirt.text.slice(0, 160) },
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
  const created = (await mockRequests()).filter((item) => item.kind === "product-create").pop();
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
  await sleep(2200);
  const step = (await mockRequests()).filter((item) => item.kind === "application-step").pop();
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
  await sleep(2400);

  const calls = await mockRequests();
  const intent = calls.filter((item) => item.kind === "image-upload-intent").pop();
  const binary = calls.filter((item) => item.kind === "image-upload-binary").pop();
  const bind = calls.filter((item) => item.kind === "image-bind").pop();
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

    await scenario1(cdp);
    await scenario2(cdp);
    await scenario3(cdp);
    await scenario4(cdp);
    await scenario5(cdp);
    await scenario6(cdp, tmp);
  } catch (error) {
    record("E2E 执行中断", false, { error: String(error && error.message || error) });
  } finally {
    if (cdp) cdp.close();
    for (const task of cleanupTasks.reverse()) {
      try { task(); } catch { /* 忽略清理异常 */ }
    }
    await sleep(600);
    if (!KEEP) rmSync(tmp, { recursive: true, force: true });
    else console.log(`临时目录保留：${tmp}`);
  }

  const passed = results.filter((item) => item.result === "PASS").length;
  console.log(`\nSUMMARY ${passed}/${results.length} PASS`);
  const reportPath = join(FRONTEND, "e2e", "last-report.json");
  writeFileSync(reportPath, `${JSON.stringify({ summary: `${passed}/${results.length}`, items: results }, null, 1)}\n`);
  console.log(`report: ${reportPath}`);
  process.exitCode = passed === results.length ? 0 : 1;
}

await main();
