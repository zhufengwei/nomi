# 产品中心 UI E2E（可复现，无第三方依赖）

真实浏览器 + 真实生产构建 + 本地 mock 后端的端到端回归。目的是让**其他审查者**能在自己机器上原样复跑，而不是依赖提交者的口头结论。

**边界**：这是 mock E2E，验证前端发出的请求形状、路径与页面交互；**不是**真实后端联调，不连数据库、不需要凭证。

## 前置条件

| 项 | 要求 | 说明 |
|---|---|---|
| Node | **>= 22** | 脚本用 Node 内置全局 `WebSocket` 连 CDP，**不引入任何 npm 依赖**；Node 20 会以退出码 2 明确报错而不是假失败。注意：应用本身 `package.json` 的 `engines` 是 `>=20.9.0`，Node 22 只是**本脚本**的前置条件，两者不是一回事 |
| Chrome/Chromium | 本机已安装 | 可用 `CHROME_PATH` 指定；脚本依次尝试 Windows/macOS/Linux 常见路径，也接受 Edge |
| 生产构建 | 已执行 `npm run build` | 脚本不自带 build（避免把构建问题混进 E2E 结论）；缺 `.next/BUILD_ID` 时以退出码 2 提示 |
| 端口 | 默认 3113（服务）、18091（mock） | 均绑 `127.0.0.1`；**启动前先探测占用**：若端口被他人服务或上次残留占用，直接以退出码 2 失败并提示改端口，而不是对着别的服务跑出一轮假 PASS |

## 运行

```bash
cd frontend
npm run build      # 首次或代码变更后
npm run e2e        # 一轮跑完 S1c/S1/S1b/S2-S8 + S11(5 个视口) + S12(5 个视口) + S14(3 个视口) + S9(empty/error 两遍)
```

S9 阶段会重启 mock（同一端口、不同分类形态）。脚本会等旧进程真正退出、端口释放后再起新进程，
并在切换后直读分类端点校验形态；**不会**出现「以为切了其实没切」。

退出码：`0` 全部通过；`1` 有 FAIL；`2` 前置条件不满足（环境问题，不是产品缺陷）。

可选环境变量：

- `E2E_PORT` / `E2E_MOCK_PORT`：端口覆盖
- `TAXONOMY_MODE`：由脚本在 S9 阶段自动设置（`empty` / `error`），一般不需要手动传；
  手动传可用于单独复现某一种数据源形态
- `E2E_VERBOSE=1`：打印子进程日志与每项断言明细
- `E2E_KEEP=1`：保留临时目录（含 Chrome profile、测试 PNG）便于排查
- `E2E_ONLY=S14`：只跑移动导航用例（用于单点复现），SUMMARY 前会打印「不代表完整回归」；
  `E2E_VIEWPORT=375x667` 可再限定单个视口（可选值 `375x667` / `390x844` / `768x1024`）

运行结果同时打印到 stdout 并写入 `frontend/e2e/last-report.json`（已 gitignore）。

## 进程与清理

- 子进程（mock / Next / Chrome）在退出时统一回收：Windows 走 `taskkill /T /F` 终止**整棵进程树**（否则 chrome 的 GPU/渲染子进程会残留并占用临时 profile），其他平台发 `SIGTERM`。
- 清理阶段（关 CDP、杀子进程、删临时目录）的任何异常都只打印提示，**不会覆盖用例结论**；临时目录删不掉时保留路径便于排查。
- 每轮开始前探测端口占用，占用即退出码 2，避免复用到非本次启动的服务。
- 树节点点击后用**回读选中文本**确认结果，未命中最多重试 3 次；确实需要元素级 `click()` 兜底时会在 SUMMARY 打印是哪几个节点，不把兜底说成真实鼠标。

## 覆盖项

| # | 用例 | 断言要点 |
|---|---|---|
| S1c | 分类样例在树里的落点与层级 | 十个对照样例的**落点节点**都存在于可选树：`洗衣篮`（藤编/PP 共用）、`收纳盒`、`购物篮`、`塑料水桶`、`金属合页（独立零售）`、`连接与固定件`、`卡扣`、`支架`、`轴类零件`、`藤编摆件`；层级断言按缩进还原路径 —— `洗衣篮` 必须是 `家居与收纳用品 / 洗衣收纳 / 洗衣篮`（不是「家居篮」），`连接与固定件` 必须是 `机械零部件 / 连接与固定件` 且 `卡扣` 挂在它下面（证明它是父级），`机械零部件` 下不得出现「合页」末级节点；`注塑件`/`冲压件`/`藤编收纳`/`塑料外壳` 等工艺名节点不存在；工业周转筐不在可选树内且有「待运营评审」说明。**边界**：这里验的是 mock 树的渲染与层级，`tests/product-taxonomy-spec.test.mts` 验的是正式 fixture 数据，两者是两份数据，不互相替代 |
| S1 | 分类树选择 → 属性模板切换 | 选「洗衣篮」出现「可叠放」且无「面料成分」；选「T 恤」相反；两者不串台 |
| S1b | 模板互斥校验 | 与 S1 同一轮读取，确认两个模板的字段集合互不串台（洗衣篮无面料成分、T 恤无可叠放） |
| S2 | 同名企业自定义分类不被静默覆盖 | 输入「洗衣篮」后出现同名提示、「系统不会自动改写」、显式「采用建议分类」按钮，且主分类选择器**不被自动改写** |
| S3 | 工艺路线工序上移 | 列表顺序由 `[裁剪,缝制,质检]` 变为 `[裁剪,质检,缝制]`，显示顺序与数据顺序一致 |
| S4 | 能力声明与产品创建请求隔离 | 先在能力面板添加声明，再创建产品；`POST /workbench/products` 请求体键集合精确等于 7 个基础字段，**不含**任何能力/属性/工序字段 |
| S5 | 入库分类快照 | `PUT /supplier-applications/app-1/steps/products` 的 `payload.products[0]` 含 `category_code=N06-02-01`、`category_version=v1`、`category_name=家居与收纳用品 / 洗衣收纳 / 洗衣篮` |
| S6 | 图片上传协议 | 三段链路：`POST .../images/upload-intents`（字段 `application_id/enterprise_id/filename/mime_type/size_bytes`）→ 二进制上传携带 `X-Upload-Token` 且含 PNG 签名 → `POST .../images` 绑定含 `file_asset_id` / `file_asset_version_id` |
| S7 | 切换企业不串台（UI-RV-01） | 企业 A 先填「分类 + 工厂 + 备注 + 添加一条声明」，再切到企业 B：**声明清单、备注、工厂、分类四处全部回到初值**，产品目录为空，页面不残留「未提交」；断言在「企业 B 清单稳定为空」之后再做，避免加载未完成就误判 |
| S8a | 取消替换 = 零请求（UI-RV-02） | 编辑基本资料 → 选 NOMI「洗衣篮」→ 保存 → 出现确认框（含被替换的「企业自有分类：塑料收纳」）→ **确认前 0 条 PUT** → 点「取消，保留原分类」→ 仍然 0 条 PUT、确认框已隐藏、详情仍显示原分类 |
| S8b | 确认替换 = 一次 PUT + 副作用披露 | 再次保存并确认：**恰好 1 条** `PUT /workbench/products/prod-1`，`category_name` 为 NOMI 路径且请求体**不含** `category_code`；确认框文案含「企业分类字典」「新增或复用」，即披露了兼容 PUT 会往企业分类字典写一条路径名称 |
| S11a | 多视口：抽屉与分类下拉 | 逐个视口（320×568、375×667、414×896、768×1024、667×375 横屏）：抽屉矩形完全在视口内、`ant-drawer-body` 无横向溢出；分类下拉展开时 rect 在视口内且与 trigger 的 `overlapPx = 0`；真实鼠标能选中「洗衣篮」。`openTree` 只在「trigger 不在视口内」或「下方空间不足放下下拉」时滚动，并等几何连续两次一致再点，避免把脚本滚动问题记成 UI 缺陷 |
| S11b | 多视口：覆盖确认弹窗按钮可达性 | 确认弹窗横向不出视口；按钮判定区分**初始可见**与**滚动可达**：若初始在视口外，则在 `.ant-modal-wrap` 内滚动后要求按钮完整进入视口（`scrollDelta > 0`），否则判 FAIL。320×568 与 667×375 属「需滚动但可达」的降级情形（见下节），不作为功能不可用；点取消后 0 条 PUT |
| S9a | `empty`（分类未发布）：入口 fail-closed | 分类接口返回 `items: []` → 产品中心选择器 `ant-select-disabled`、占位「平台分类未发布，暂不可选择」、红色 Alert 说明原因、数据源行显示 `taxonomy not published`；**不出现**「采用建议分类」入口；名称与工厂都填好后点「创建产品」→ 被「请选择 NOMI 主分类」拦下，`POST /workbench/products` **0 条** |
| S9b | `empty`：入库快照清洗 + 自定义文本保留 | 入库产品步骤分类控件同样禁用；保存草稿后 `payload.products[0]` 的 `category_code`/`category_version` 为 `null`，且**企业自定义文本「家居与收纳用品」（与一级分类同名）原样保留** |
| S9a | `error`（接口 503 → 契约样例）：入口 fail-closed | 与前一条同组断言，另外「采用建议分类」入口**存在但被禁用**——它是绕过禁用状态的显式路径，必须与提交门禁一致 |
| S9b | `error`：入库快照清洗 + 自定义文本保留 | 同上 |
| S12 | 侧栏底部导航与 footer 布局 | 桌面 4 个视口（1440×1000 / 1280×675 / 1280×600 首页、1280×675 长内容页）：末项「企业文件」底边不得越过 footer 顶边（`overlapPx = 0`），footer 必须完整落在侧栏矩形内。历史缺陷是 footer `position:absolute;bottom:18px` 压住末项 14px，修复后 footer 回到文档流、菜单承担滚动。375×667 移动断点走单独分支：≤900px 已不渲染桌面侧栏，故改断言「无桌面侧栏/无 footer/无零宽触发器 + 顶栏为带 aria-label 的 `<button>` + 抽屉内 9 项且末项仍为「企业文件」」，**不允许用隐藏文字/缩小字号/删导航项规避** |
| S14 桌面对照 | 移动改造不得损伤桌面 | >900px（1440×1000）：`.app-sider` 常驻 228px、菜单 9 项文字与字号记录为对照，`hasMobileTrigger=false`；移动抽屉的标签数组与字号必须与此完全一致（证明没有删项、缩字号、隐藏模块） |
| S14a | 移动入口可访问性与抽屉交互 | 375×667 / 390×844 / 768×1024：`<button class="mobile-nav-trigger">` 有 `aria-label` / `aria-expanded` / `aria-controls`，尺寸 ≥44×44、在视口内；无桌面侧栏、无 `span.ant-layout-sider-zero-width-trigger`；顶栏无横向溢出、内容铺满可用宽度（`documentElement.clientWidth`，容许 15px 滚动条）。`focus()` 后 `activeElement` 命中（headless 窗口 `hasFocus()` 为 false，`:focus` 伪类不匹配属驱动伪影，不作断言）；Enter 打开、Esc 关闭且焦点回到触发器、点遮罩关闭；抽屉有 `.ant-drawer-mask` 且矩形在视口内，9 项全在视口内、`aria-controls` 目标存在 |
| S14b | 三视口 × 9 个一级模块真实可达 | 逐个视口用**真实坐标点击**抽屉菜单项 → `location.pathname` 匹配 → `.page-heading` 标题匹配 → 无 Next error boundary → 抽屉自动收起（`aria-expanded=false`）→ 内容恢复满宽。不是「URL 能手输」：全部由菜单点击产生，走客户端路由、不整页 reload |

## 多视口矩阵与降级边界

S11 对 5 个视口逐个跑。每轮先 `POST /__reset` 再重新导航，避免上一轮的滚动位置与草稿状态串场；单个视口异常不阻断其余视口。

| 视口 | 抽屉 / 分类下拉 | 覆盖确认弹窗 |
|---|---|---|
| 320×568 | 需先在抽屉内滚动，下拉才完整展开（`spaceBelow < 300` 触发滚动） | 按钮初始在视口外；`.ant-modal-wrap` 可滚约 90px 到达 |
| 375×667 | 无需滚动 | 按钮初始可见 |
| 414×896 | 无需滚动 | 按钮初始可见 |
| 768×1024 | 无需滚动 | 按钮初始可见 |
| 667×375 横屏 | 需滚动（视口矮） | 按钮初始在视口外；可滚约 69px 到达 |

`320×568` 与横屏下确认弹窗按钮初始不可见，是**真实 UX 降级**，不是脚本问题：弹窗内容高 550 / 336，加顶部 108px 后超出视口；但 `.ant-modal-wrap` 是 `overflow-y: auto`，用户滚动即可到达，所以判为「可达」而非「不可用」。

最小改进方案（**未实施，等产品确认**）：给 `.ant-modal-body` 加 `max-height: calc(100vh - 220px)` + `overflow-y: auto`，让 footer 常驻可见。这会改变弹窗视觉与滚动条行为，属产品决策，不在测试改动里擅自实施。

断言口径：S11b 仅在「初始可见」或「滚动后完整可见且 `scrollDelta > 0`」时 PASS；被遮挡、滚动后仍不可见、或横向出视口一律 FAIL。

## mock 后端做了什么

`e2e/mock-server.mjs`（`node:http`，固定数据）：

- 分类接口按 PR #19 契约真实形状返回：**扁平列表 + `parent_id`，故意不带 `parent_code`**，因此 S1 同时验证了「客户端自行建树」这条契约
- 分类节点集合与 PR #18 规范核对过的样例一致（见 `tests/product-taxonomy-spec.test.mts`）；**工业周转筐故意不在列表里**，S1c 据此断言它不可选——mock 不替规范「补造」编码。注意 mock 树与 `tests` 里的 fixture 是**两份数据**：单测验 fixture 的编码/父级身份，S1c 验 mock 契约形状下的渲染与层级，二者互补但不能互相代替，也不构成本地数据等于正式后端数据的结论
- 两家企业（`ent-1` 有产品、`ent-2` 为空），用于 S7 的企业切换与目录隔离
- `FACTORIES.items` 补齐列所需的最小字段（含 `facilities: []`）：工厂档案页的「生产地点」列直接对 `facilities` 做 `.map()`，夹具缺字段会让整条路由变成 Next error boundary，S14b 的「工厂档案可达」就无从验证。这是**修测试夹具**，不是放宽产品断言，也不代表真实后端一定返回这些字段
- 捕获所有写请求（创建/更新产品、入库步骤、图片三段链路），通过 `/__requests` 提供给 driver 断言；`/__reset` 清空
- 未实现的路径统一返 404，**不会伪造成功**；`supplier-applications/app-1` 下的未知子路径同样 404（不做前缀兜底）
- `TAXONOMY_MODE` 支持三种分类数据源形态：默认（正常返回）、`empty`（`items: []` → 前端 `not_published`）、`error`（503 → 前端回退 `contract_fixture`）。S9 阶段会在同一轮里**重启 mock** 切到后两种各跑一遍，切换后脚本会直接读分类端点确认形态真的生效（拿到 401/旧数据都会报错退出，不静默继续）

## S14 的驱动层口径（避免把工具伪影写成产品缺陷）

- CDP 的 `Input.dispatchKeyEvent` 对 `<button>` 的 Enter 默认动作需要 `type:"keyDown"` 且带 `text:"\r"`：实测 `keyDown` 裸发、`rawKeyDown` 都不会触发 click，只有带 `text` 才会。真实浏览器按 Enter 带文本，因此这条属驱动细节，不是可访问性缺陷。
- headless 窗口 `document.hasFocus()` 为 `false`，`:focus` 伪类因此不匹配；键盘可聚焦性只以 `document.activeElement === trigger` 判定。
- antd Drawer/Modal 关闭后节点仍留在 DOM，用 `.ant-drawer-open #workbench-nav-mobile` 判定打开态，不用 `querySelector` 判存在。
- 长内容页有 15px 滚动条，「内容恢复满宽」的正确口径是 `contentWidth >= documentElement.clientWidth - 1`，不是等于 `window.innerWidth`。

## NOT RUN（本脚本不覆盖）

- 真实后端联调、真实数据库、权限/租户隔离
- 真实读屏器（NVDA / VoiceOver / TalkBack）与真实移动设备；S14 只验 DOM 语义、键盘事件与几何，不等价于 AT 实际朗读结果
- 正式后端返回的分类数据下的层级一致性（S1c 只验 mock 树）
- Firefox / Safari / WebKit（脚本走 Chromium CDP）；Node 20 下跑本脚本
- 分类写入接口 `PUT /workbench/products/{id}/classification`（前端尚未接入，界面常驻「分类代码未写入档案」提示）
- 属性模板、材料、工艺路线、能力声明的**服务端持久化**（当前均为本页草稿，界面已显式标注接口未就绪）
- 上传后的安全扫描状态机、大文件与异常 MIME
