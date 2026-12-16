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
npm run e2e        # 一轮跑完 S1c/S1/S2-S8 + S13(真实 API 接线) + S11(5 个视口) + S15/S16 + S12(5 个视口) + S14(3 个视口) + S9(empty/error 两遍)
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
- `E2E_ONLY=S11,S13` / `E2E_VIEWPORT=320x568`：只跑指定场景/视口，缩短「改断言 → 复跑」回路。
  侧栏/移动导航用例单独复跑：`E2E_ONLY=S12`、`E2E_ONLY=S14`，可再配 `E2E_VIEWPORT=375x667`
  （S14 可选视口 `375x667` / `390x844` / `768x1024`；S12 的视口标签带说明后缀，按前缀匹配）。
  此时 SUMMARY 前会打印一行「只跑了过滤后的用例」，**不能**用过滤结果代替完整回归结论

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
| S6 | 图片上传协议 | 三段链路：`POST .../images/upload-intents`（通用上传会话，字段 `enterprise_id/filename/mime_type/model_id/size_bytes/variant_id`，不含 `application_id`）→ 二进制上传携带 `X-Upload-Token` 且含 PNG 签名 → `POST .../images` 绑定含 `file_asset_id` / `file_asset_version_id` |
| S7 | 切换企业不串台（UI-RV-01） | 企业 A 先填「分类 + 工厂 + 备注 + 添加一条声明」，再切到企业 B：**声明清单、备注、工厂、分类四处全部回到初值**，产品目录为空，页面不残留「未提交」；断言在「企业 B 清单稳定为空」之后再做，避免加载未完成就误判 |
| S8a | 取消确认 = 零请求（UI-RV-02） | 编辑基本资料 → 选「洗衣篮」→ 保存 → 出现「确认设为平台主分类」（含企业原分类「企业自有分类：塑料收纳」）→ **确认前 0 条** `product-update`/`product-classification` → 点「取消，保留原分类」→ 仍然 0 条、确认框已隐藏、详情仍显示原分类 |
| S8b | 确认后：基本资料与平台分类分两条通道写入 | 再次保存并确认：**恰好 1 条** `PUT /workbench/products/prod-1`（`category_name` 为 `null`，不含 `category_code`）+ **恰好 1 条** `PUT /workbench/products/prod-1/classification`（`primary_category_id=cat-N06-02-01`、`enterprise_id=ent-1`）；确认框**不得**再出现「新增或复用企业分类字典」的旧副作用文案，且必须写明「企业自定义分类不会被删除」；保存后详情出现「平台主分类」 |
| S13a | 平台分类与属性真实写入（PR #21 契约，mock 承载） | 编辑基本资料选「洗衣篮」→ 属性模板来自 `GET /product-categories/{id}/attributes`（字段 `#attr-N06-02-01-*`）→ 保存并确认：`product-classification` 1 条（`primary_category_id=cat-N06-02-01`）、`product-attributes` 1 条且 `expected_configuration_version` 等于分类写入返回的新版本号（不是旧值）、值含 `material=pp`/`forming=injection`/`volume=40`；`product-update` 1 条且 `category_name` 仍是企业自定义文本、不含 `/` 路径；详情出现「已关联平台主分类」 |
| S13b | 材料明细整批替换 | 抽屉内添加一条「PP 再生料」→「保存材料明细」：`PUT /workbench/products/prod-1/materials` 请求体含**完整列表**（1 条，`material_role=main`）与 `expected_configuration_version`；保存后出现「整批替换」提示 |
| S13c | 能力声明 CRUD | 分类选「洗衣篮」→「提交能力声明」：`POST /enterprise-product-capabilities` 带 `category_id=cat-N06-02-01`、`enterprise_id=ent-1`、`capability_scope`、`factory_ids` 数组；列表出现「已提交」；「撤回」发 `DELETE`（不是本地移除） |
| S13d | 结构整批替换失败路径 | 「编辑型号与规格」删除被引用的 `model-1` → 保存：mock 返回 409 `A model referenced ... cannot be removed`，页面必须显示「服务端原因」+ 原文；**弹窗保持打开且用户草稿仍在**（`model-editor` 数为 0 说明删除意图被保留，没有被自动回滚覆盖） |
| S11a | 多视口：抽屉与分类下拉 | 逐个视口（320×568、375×667、414×896、768×1024、667×375 横屏）：抽屉矩形完全在视口内、`ant-drawer-body` 无横向溢出；分类下拉展开时 rect 在视口内且与 trigger 的 `overlapPx = 0`；真实鼠标能选中「洗衣篮」。`openTree` 只在「trigger 不在视口内」或「下方空间不足放下下拉」时滚动，并等几何连续两次一致再点，避免把脚本滚动问题记成 UI 缺陷。**320px 曾实测控件本身溢出**（`selectRoot [22,-8,328,38]` vs 弹窗 304：`.invite-field` 隐式 auto 轨道按 max-content 撑到 328px），已在 `globals.css` 用 `grid-template-columns: minmax(0,1fr)` 收敛；该断言现在同时守住「控件不越界」 |
| S11b | 多视口：覆盖确认弹窗按钮可达性 | 确认弹窗横向不出视口；按钮判定区分**初始可见**与**滚动可达**：若初始在视口外，则在 `.ant-modal-wrap` 内滚动后要求按钮完整进入视口（`scrollDelta > 0`），否则判 FAIL。320×568 与 667×375 属「需滚动但可达」的降级情形（见下节），不作为功能不可用；点取消后 0 条 PUT |
| S9a | `empty`（分类未发布）：只禁分类写入，不阻断建档案（D-8） | 分类接口返回 `items: []` → 选择器 `ant-select-disabled`、占位「平台分类未发布，暂不可选择」、红色 Alert 说明原因、数据源行显示 `taxonomy not published`；**不出现**「采用建议分类」入口；名称与工厂填好后点「创建产品」→ **允许创建**（`POST /workbench/products` 恰好 1 条），但 `category_name` 为 `null`、`product-classification` **0 条**，即不把样例/空分类写成正式分类 |
| S9b | `empty`：入库快照清洗 + 自定义文本保留 | 入库产品步骤分类控件同样禁用；保存草稿后 `payload.products[0]` 的 `category_code`/`category_version` 为 `null`，且**企业自定义文本「家居与收纳用品」（与一级分类同名）原样保留** |
| S9a | `error`（接口 503 → 契约样例）：入口 fail-closed | 与前一条同组断言（含「允许创建但不写平台分类」），另外「采用建议分类」入口**存在但被禁用**——它是绕过禁用状态的显式路径，必须与提交门禁一致 |
| S9b | `error`：入库快照清洗 + 自定义文本保留 | 同上 |
| S12 | 侧栏底部导航与 footer 布局 | 桌面 4 个视口（1440×1000 / 1280×675 / 1280×600 首页、1280×675 长内容页）：末项（当前主导航为第 10 项「组织成员」）底边不得越过 footer 顶边（`overlapPx = 0`），footer 必须完整落在侧栏矩形内，菜单项数等于当前主导航项数。历史缺陷是 footer `position:absolute;bottom:18px` 压住末项 14px，修复后 footer 回到文档流、菜单承担滚动，**不允许用隐藏文字/缩小字号/删导航项规避**。375×667 移动断点走单独分支：≤900px 已不渲染桌面侧栏，故改断言「无桌面侧栏/无 footer/无零宽触发器 + 顶栏为带 aria-label 的 `<button>` + 抽屉内菜单项数与末项仍与主导航一致」 |
| S14 桌面对照 | 移动改造不得损伤桌面 | >900px（1440×1000）：`.app-sider` 常驻 228px、菜单 10 项文字与字号记录为对照，`hasMobileTrigger=false`；移动抽屉的标签数组与字号必须与此完全一致（证明没有删项、缩字号、隐藏模块） |
| S14a | 移动入口可访问性与抽屉交互 | 375×667 / 390×844 / 768×1024：`<button class="mobile-nav-trigger">` 有 `aria-label` / `aria-expanded` / `aria-controls`，尺寸 ≥44×44、在视口内；无桌面侧栏、无 `span.ant-layout-sider-zero-width-trigger`；顶栏无横向溢出、内容铺满可用宽度（`documentElement.clientWidth`，容许 15px 滚动条）。`focus()` 后 `activeElement` 命中（headless 窗口 `hasFocus()` 为 false，`:focus` 伪类不匹配属驱动伪影，不作断言）；Enter 打开、Esc 关闭且焦点回到触发器、点遮罩关闭；抽屉有 `.ant-drawer-mask` 且矩形在视口内，全部菜单项在视口内、`aria-controls` 目标存在 |
| S14b | 三视口 × 全部一级模块真实可达 | 逐个视口用**真实坐标点击**抽屉菜单项 → `location.pathname` 匹配 → `.page-heading` 标题匹配 → 无 Next error boundary → 抽屉自动收起（`aria-expanded=false`）→ 内容恢复满宽。不是「URL 能手输」：全部由菜单点击产生，走客户端路由、不整页 reload。当前主导航 10 项：工作台概览 / 企业档案 / 产品中心 / 文件中心 / 工作台搜索 / 工厂档案 / 生产拼单 / 合作消息 / 客户与合作伙伴 / 组织成员 |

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
- `GET /api/v1/workbench/summary` 返回工作台概览所需的最小汇总字段，避免首页退化成错误页；`FACTORIES.items` 补齐列所需的最小字段（含 `facilities: []`）：工厂档案页的「生产地点」列直接对 `facilities` 做 `.map()`，夹具缺字段会让整条路由变成 Next error boundary，S14b 的「工厂档案可达」就无从验证。这是**修测试夹具**，不是放宽产品断言，也不代表真实后端一定返回这些字段
- 捕获所有写请求（创建/更新产品、入库步骤、图片三段链路、分类写入、属性、材料、能力声明、结构），通过 `/__requests` 提供给 driver 断言；`/__reset` 清空记录**并**把可写状态复位（配置版本回到 3、平台分类/属性/材料/能力清空）
- PR #21 契约的可写端点都有最小实现：分类写入校验分类必须存在于 NOMI v1 列表、属性写入要求先有平台主分类且必填项非空、材料拒绝重复项、能力声明校验工厂关系、结构在「删除被引用的 model-1」时返回 409 并给出真实原因。这些是**mock 行为**，不代表后端已实现或已验收
- 未实现的路径统一返 404，**不会伪造成功**；`supplier-applications/app-1` 下的未知子路径同样 404（不做前缀兜底）
- `TAXONOMY_MODE` 支持三种分类数据源形态：默认（正常返回）、`empty`（`items: []` → 前端 `not_published`）、`error`（503 → 前端回退 `contract_fixture`）。S9 阶段会在同一轮里**重启 mock** 切到后两种各跑一遍，切换后脚本会直接读分类端点确认形态真的生效（拿到 401/旧数据都会报错退出，不静默继续）

## NOT RUN（本脚本不覆盖）

- 真实后端联调、真实数据库、权限/租户隔离
- 真实读屏器（NVDA / VoiceOver / TalkBack）与真实移动设备；S14 只验 DOM 语义、键盘事件与几何，不等价于 AT 实际朗读结果
- 正式后端返回的分类数据下的层级一致性（S1c 只验 mock 树）
- Firefox / Safari / WebKit（脚本走 Chromium CDP）；Node 20 下跑本脚本
- 真实后端联调下的分类/属性/材料/能力声明持久化（S13 只证明前端请求形状与页面行为，mock 不校验数据库约束、租户隔离、审计）
- 属性模板在**正式分类数据**下的继承与版本（mock 只给 `N06-02-01` 配了一份模板）
- 工艺路线持久化：PR #19/#21/#22 均无工序字段或端点，界面显式标注「暂不支持」并禁用编辑，本轮不伪造保存
- 上传后的安全扫描状态机、大文件与异常 MIME

---

## 真实链路：OIDC → Next.js BFF → FastAPI → PostgreSQL 产品工作台媒体 UI E2E

脚本：`e2e/oidc-bff-integration.mjs`（CI job：`.github/workflows/oidc-browser-integration.yml` 的 `oidc-browser`）。它连接真实的生产构建 Next.js、真实 FastAPI、真实 PostgreSQL 16 与真实 Chromium，不是 mock E2E。

- 自动化真实产品工作台页面：DOM 点击「上传图片」→ 打开渲染的「上传产品图片」弹窗 → Ant Design Select 选择供应商草稿申请 → CDP `DOM.setFileInputFiles` 向真实 `<input type="file">` 设置图片 → 点击「上传并绑定」。
- UI 自身调用 `/api/backend/...` 的 `upload-intents`、通用上传会话 `upload-sessions/.../content` 与 `images` 绑定请求；测试不直接调用这些 BFF API 作为主要动作。测试使用 CDP DevTools Fetch 拦截**暂停 UI 发出的 `POST .../images` 绑定请求**，在暂停期间通过 `backend/scripts/dispatch_browser_e2e_scan.py` 执行生产 `claim_scan_jobs` 并向真实生产扫描回调路由发送签名回调；之后才放行 UI 绑定请求，以确定性验证「clean 图片仅在签名扫描回调成功后出现」。
- 断言：clean 路径上传前/回调后但绑定放行前 UI 均不显示图片，绑定 201 后渲染 `<img>` 且 naturalWidth>0；页面读取的图片内容 SHA-256 与上传文件、后端 `product_image.checksum_sha256`/`file_asset_version.sha256` 一致。error 与 malicious 路径均经 UI 文件选择器上传，经真实生产回调后绑定返回 409、弹窗保留、UI 不渲染任何负向图片、只保留 clean 图片且页面显示对应扫描失败提示。保留并扩展跨企业 viewer 拒绝断言（产品图片 list/content/upload-intent）。
- 隔离数据准备仅通过 `PSQL_URL` 插入测试企业/工厂/账号成员与一份 `draft` 供应商申请；所有上传、扫描、绑定、`product_image`、checksum 状态均由生产 API/回调产生，测试仅用 `psql` 做只读断言，**不作任何 SQL 状态伪造**。

本地复跑所需环境变量（CI 中由 workflow 提供）：

```bash
# FastAPI 需使用隔离 PG16 并开启 test-only scanner provider：
OIDC_ISSUER=http://127.0.0.1:19090/issuer \
OIDC_AUDIENCE=nomi-browser-e2e-client \
OIDC_JWKS_URL=http://127.0.0.1:19090/.well-known/jwks.json \
OIDC_PROVIDER_ID=nomi_browser_ci \
SUPPLIER_SCANNER_PROVIDER_ID=nomi_browser_ci_scanner \
SUPPLIER_SCANNER_WEBHOOK_SECRET=<32+字节本地测试 secret> \
DATABASE_URL=postgresql+asyncpg://... \
uvicorn app.main:app --host 127.0.0.1 --port 8000
```

```bash
PSQL_URL=postgresql://... API_DATABASE_URL=postgresql+asyncpg://... \
SUPPLIER_SCANNER_PROVIDER_ID=nomi_browser_ci_scanner \
SUPPLIER_SCANNER_WEBHOOK_SECRET=<同一测试 secret> \
NOMI_SCANNER_CALLBACK_BASE_URL=http://127.0.0.1:8000/api/v1/internal/scanner \
OIDC_TEST_PORT=19090 NOMI_TEST_FRONTEND_URL=http://localhost:3000 \
CHROME_PATH=<chromium/chrome> node frontend/e2e/oidc-bff-integration.mjs
```

测试脚本只接受本地 loopback 地址与显式 `NOMI_E2E_SCANNER_TEST_ONLY=1`（Node 调用 dispatcher 时自动设置），不会连接生产或打印 cookie/token/secret。
