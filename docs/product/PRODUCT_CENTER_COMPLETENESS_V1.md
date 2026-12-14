# NOMI 产品中心完整性盘点 V1

- 基线：`integration/product-ui-contract-backend-20261213` @ `2d8063d`
- 开发分支：`claude/product-center-closure-001`
- 关联：Issue #7 `CLAUDE-NOMI-PRODUCT-CENTER-CLOSURE-001`、Draft PR #43
- 口径：PASS 表示当前分支有实现与可执行验证；PARTIAL 表示有实现但验证/边界未闭环；BLOCKED 表示产品政策未决，未擅自实现。

## 1. 能力矩阵

| 能力 | 后端 | 前端 | 验证 | 状态 |
|---|---|---|---|---|
| 产品创建（名称、材质、品牌、描述、工厂、生产关系） | `POST /workbench/products` | 新建产品弹窗 | Chromium E2E + API 回读 | PASS |
| 产品基本资料编辑（含未分类产品） | `PUT /workbench/products/{id}` | 编辑基本资料弹窗 | Chromium E2E + PUT 请求/响应断言 | PASS |
| 型号 / 规格组合 / 参数 | `PUT /workbench/products/{id}/structure` | 编辑型号与规格弹窗 | Chromium E2E + API 回读 | PASS |
| MOQ | `PUT /workbench/products/{id}/commercial-terms` | 编辑 MOQ 与价格弹窗 | 后端 API 测试；浏览器未覆盖 | PARTIAL |
| 价格阶梯 / 披露范围 | `PUT /workbench/products/{id}/commercial-terms` | 同上 | 后端 API 测试；浏览器未覆盖 | PARTIAL |
| 产品图片上传 / 扫描 / 绑定 / 读取 / 主图 / 排序 / 删除 | `workbench_product_media.py` | 产品详情图片区 | Chromium E2E + PostgreSQL 回读 | PASS |
| 企业切换与 Owner/Editor/Viewer 写权限 | membership + `_require_writer` | `canWrite` | Viewer 绑定 403；跨企业 403/404（本 PR） | PASS |
| 跨企业产品/资产隔离 | enterprise scope + 复合外键 | enterprise_id 由当前上下文传入 | Chromium E2E + API 回归 | PASS |
| 空数据 / 加载 / 错误 / 保存成功状态 | — | 列表、详情、弹窗 | 代码审查；E2E 覆盖保存/错误路径 | PARTIAL |
| 中英文文案 | — | 中文为主 | 代码审查；无 i18n 框架 | PARTIAL |
| 手机端布局 | — | 响应式样式 | 未做浏览器视口验收 | PARTIAL |
| NOMI 分类与属性模板 | taxonomy API | 分类选择器 + 属性模板 | 前端单测；分类未发布 | BLOCKED（发布规则未决） |
| 工艺路线持久化 | 未实现 | 明确标注暂不支持 | — | BLOCKED（产品政策未决） |
| 独立企业文件中心上传 | 复用申请附件通道 | 弹窗已说明限制 | 本 PR 图片链路 | BLOCKED（后续统一文件中心） |

## 2. 本 PR 修复的明确缺口

### 2.1 未分类产品无法编辑基本资料

- 现象：新建产品允许“未设置分类”，但编辑基本资料保存时要求必须选择 NOMI 主分类或保留企业自定义分类；未分类产品点击保存只弹 warning，`PUT` 从未发出，弹窗不关闭。
- 根因位置：`frontend/src/app/workbench/products/page.tsx::saveProductBasics` 的前置分类拦截。
- 修复：删除该拦截；保留“选择 NOMI 分类但 taxonomy 数据源不可持久化”的独立检查。
- 回归：Chromium E2E 断言编辑弹窗关闭、真实 `PUT` 请求 200（含 `enterprise_id` 与更新后的产品名）、认证 API 回读新名称，且型号/规格/参数未丢失。

### 2.2 产品图片浏览器闭环缺失

- 原状：媒体 API 已有单测，但没有真实 Chromium 上传/扫描/绑定/读取链路。
- 本 PR 增加：同企业草稿申请 fixture、真实 PNG 上传、扫描状态门禁、clean 后绑定、列表/内容/数据库回读、跨企业拒绝。
- 扫描状态仅由显式 CI scanner fixture 写入隔离测试库，不伪造生产扫描结果。

## 3. 仍未闭环（不作为本 PR 擅自实现）

1. **NOMI 分类发布规则**：当前 UI 明确提示分类尚未发布；发布/版本/审核规则属于产品政策，需负责人确认。
2. **工艺路线持久化**：现有产品政策与后端均无明确字段/端点；记录为缺口，不自行设计数据库语义。
3. **MOQ / 价格阶梯浏览器验收**：接口与前端已实现，但本 PR 的浏览器场景未覆盖；建议下一轮追加。
4. **手机端/多视口验收**：需要明确目标视口与交互基线后补浏览器测试。
5. **统一文件中心**：当前图片上传复用供应商申请附件；脱离申请的通用企业上传仍未实现。

## 4. 验证命令

```bash
# backend
ruff check app tests
pytest tests/test_workbench_product_media.py -q

# frontend
npm test
npx tsc --noEmit
npm run lint

# real browser (CI)
node frontend/e2e/oidc-bff-integration.mjs
```

## 5. 验证记录（2026-12-14）

- OIDC Browser Integration run `49211372866`：SUCCESS。真实 Chromium 完成 OIDC → BFF → FastAPI → PostgreSQL、产品创建、型号/规格、基本资料 PUT 200、图片上传 pending 拒绝、quarantined/error/rejected 拒绝、clean 绑定、重复绑定 409、图片列表/内容/数据库回读、跨企业拒绝，fixture 清理无告警。
- 前置 OIDC Browser Integration run `49211100369`：SUCCESS（同一场景首次全链路通过）。
- Backend CI run `49210532735`：SUCCESS。
- Frontend CI run `49210532824`：SUCCESS。
- 本地：`npm test` 73 passed；`tsc --noEmit`、`eslint .` 通过；`ruff check app tests` 通过；`test_workbench_product_media.py` 4 passed。
- 所有验证均使用隔离测试数据库；未执行生产迁移、部署或 PR 合并。

## 6. 测试环境 fail-closed 门禁（P1 复审修复）

复用 `test/db-guard-phase-a` 的 `backend/tests/db_guard.py`，并补充存储根隔离：

- `backend/tests/conftest.py` 在收集测试前调用 `db_guard.install()`；未配置 `NOMI_TEST_DATABASE_URL` + `NOMI_TEST_DATABASE_DISPOSABLE` 时拒绝创建任何数据库连接。
- 只允许 `nomi_*_test` 一次性数据库、本机/显式 allowlist host，且 `DATABASE_URL` 必须与测试 URL 的 host/port/database/user 一致。
- 维护库 `postgres` 与临时数据库只能通过 `admin_database_url` fixture 能力创建；迁移子进程通过 `run_db_subprocess` 校验后启动。
- 负向测试覆盖：生产样式 URL、默认 `gnb` 库、未知 host、缺失 opt-in、URL 不一致、绕过 `create_engine`、驱动直连与子进程环境篡改（`test_db_guard.py`、`test_db_guard_phase_b.py`）。
- `NOMI_TEST_STORAGE_ROOT` + `NOMI_TEST_STORAGE_DISPOSABLE=1` 必须与 `settings.private_storage_root` 完全一致；只接受本次运行用 `mktemp -d`/`tempfile.mkdtemp` 创建、以 `nomi-test-storage-` 开头且位于系统临时目录下的唯一目录，并且目录内 `.nomi-test-run-token` 必须等于 `NOMI_TEST_STORAGE_RUN_TOKEN`。拒绝仓库默认 `var/private-uploads`、任何非临时路径（即使目录名含 `.test-`/`test-storage`）、已存在/共享的临时目录、其他运行的目录以及指向持久化目录的 symlink（`test_storage_guard.py`）。
- 浏览器 E2E 要求 `NOMI_TEST_DATABASE_URL` 必填，并与 `PSQL_URL`/Docker 容器实际数据库身份严格一致；storage 使用与 Python 相同的临时目录规则。fixture 清理失败会直接使 E2E 失败，不再 warning 后继续 PASS。

本机示例（一次性数据库 `nomi_guard_test` / `nomi_oidc_e2e`）：

```bash
export DATABASE_URL="postgresql+psycopg://gnb:gnb_demo@127.0.0.1:54461/nomi_guard_test"
export NOMI_TEST_DATABASE_URL="$DATABASE_URL"
export NOMI_TEST_DATABASE_DISPOSABLE=nomi_guard_test
export PRIVATE_STORAGE_ROOT="$(mktemp -d "${TMPDIR:-/tmp}/nomi-test-storage-XXXXXX")"
export NOMI_TEST_STORAGE_ROOT="$PRIVATE_STORAGE_ROOT"
export NOMI_TEST_STORAGE_RUN_TOKEN="$(python -c 'import secrets; print(secrets.token_hex(16))')"
printf '%s' "$NOMI_TEST_STORAGE_RUN_TOKEN" > "$PRIVATE_STORAGE_ROOT/.nomi-test-run-token"
export NOMI_TEST_STORAGE_DISPOSABLE=1
pytest -q
```
