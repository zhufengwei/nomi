# 产品中心 UI E2E（可复现，无第三方依赖）

真实浏览器 + 真实生产构建 + 本地 mock 后端的端到端回归。目的是让**其他审查者**能在自己机器上原样复跑，而不是依赖提交者的口头结论。

**边界**：这是 mock E2E，验证前端发出的请求形状、路径与页面交互；**不是**真实后端联调，不连数据库、不需要凭证。

## 前置条件

| 项 | 要求 | 说明 |
|---|---|---|
| Node | **>= 22** | 脚本用 Node 内置全局 `WebSocket` 连 CDP，**不引入任何 npm 依赖**；Node 20 会以退出码 2 明确报错而不是假失败 |
| Chrome/Chromium | 本机已安装 | 可用 `CHROME_PATH` 指定；脚本依次尝试 Windows/macOS/Linux 常见路径，也接受 Edge |
| 生产构建 | 已执行 `npm run build` | 脚本不自带 build（避免把构建问题混进 E2E 结论）；缺 `.next/BUILD_ID` 时以退出码 2 提示 |
| 端口 | 默认 3113（服务）、18091（mock） | 均绑 `127.0.0.1`；可用 `E2E_PORT` / `E2E_MOCK_PORT` 覆盖，避免与他人服务撞车 |

## 运行

```bash
cd frontend
npm run build      # 首次或代码变更后
npm run e2e
```

退出码：`0` 全部通过；`1` 有 FAIL；`2` 前置条件不满足（环境问题，不是产品缺陷）。

可选环境变量：

- `E2E_PORT` / `E2E_MOCK_PORT`：端口覆盖
- `E2E_VERBOSE=1`：打印子进程日志与每项断言明细
- `E2E_KEEP=1`：保留临时目录（含 Chrome profile、测试 PNG）便于排查

运行结果同时打印到 stdout 并写入 `frontend/e2e/last-report.json`（已 gitignore）。

## 覆盖项

| # | 用例 | 断言要点 |
|---|---|---|
| S1 | 分类树选择 → 属性模板切换 | 选「洗衣篮」出现「可叠放」且无「面料成分」；选「T 恤」相反；两者不串台 |
| S2 | 同名企业自定义分类不被静默覆盖 | 输入「洗衣篮」后出现同名提示、「系统不会自动改写」、显式「采用建议分类」按钮，且主分类选择器**不被自动改写** |
| S3 | 工艺路线工序上移 | 列表顺序由 `[裁剪,缝制,质检]` 变为 `[裁剪,质检,缝制]`，显示顺序与数据顺序一致 |
| S4 | 能力声明与产品创建请求隔离 | 先在能力面板添加声明，再创建产品；`POST /workbench/products` 请求体键集合精确等于 7 个基础字段，**不含**任何能力/属性/工序字段 |
| S5 | 入库分类快照 | `PUT /supplier-applications/app-1/steps/products` 的 `payload.products[0]` 含 `category_code=N06-02-01`、`category_version=v1`、`category_name=家居与收纳用品 / 洗衣收纳 / 洗衣篮` |
| S6 | 图片上传协议 | 三段链路：`POST .../images/upload-intents`（字段 `application_id/enterprise_id/filename/mime_type/size_bytes`）→ 二进制上传携带 `X-Upload-Token` 且含 PNG 签名 → `POST .../images` 绑定含 `file_asset_id` / `file_asset_version_id` |

## mock 后端做了什么

`e2e/mock-server.mjs`（`node:http`，固定数据）：

- 分类接口按 PR #19 契约真实形状返回：**扁平列表 + `parent_id`，故意不带 `parent_code`**，因此 S1 同时验证了「客户端自行建树」这条契约
- 捕获所有写请求（创建/更新产品、入库步骤、图片三段链路），通过 `/__requests` 提供给 driver 断言；`/__reset` 清空
- 未实现的路径统一返 404，**不会伪造成功**

## NOT RUN（本脚本不覆盖）

- 真实后端联调、真实数据库、权限/租户隔离
- 分类写入接口 `PUT /workbench/products/{id}/classification`（前端尚未接入，界面常驻「分类代码未写入档案」提示）
- 属性模板、材料、工艺路线、能力声明的**服务端持久化**（当前均为本页草稿，界面已显式标注接口未就绪）
- 上传后的安全扫描状态机、大文件与异常 MIME
