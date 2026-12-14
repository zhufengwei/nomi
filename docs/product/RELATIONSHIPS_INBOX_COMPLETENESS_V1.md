# NOMI 客户合作伙伴与业务消息中心完整性盘点 V1

- 基线：`integration/product-ui-contract-backend-20261213` @ `2d8063d`
- 堆叠依赖：`claude/product-center-closure-001`（PR #43）。共享的真实 OIDC 浏览器 E2E 依赖第一批对未分类产品编辑的修复，故本分支以第一批分支为直接基线；PR #43 合并后可将本 PR 改基到集成分支。
- 开发分支：`claude/relationships-inbox-closure-002`
- 关联：Issue #7 `CLAUDE-NOMI-RELATIONSHIPS-INBOX-CLOSURE-002`
- 口径：PASS 表示当前分支有实现与可执行验证；PARTIAL 表示有实现但验证/边界未闭环；BLOCKED 表示产品政策未决，未擅自实现。

## 1. 现有模型边界（未新增表）

- 客户/合作伙伴没有独立“客户主体”表。现有能力是：
  - `enterprise_partner_bookmark`：当前企业收藏目标企业，可写企业内备注。
  - `enterprise_cooperation_relationship`：会话被接受后形成的合作关系，状态为 `active` / `ended`。
  - `enterprise_directory_profile`：目标企业是否可被平台检索、披露哪些字段。
- 业务消息复用 `platform_conversation`、`platform_message`、`platform_conversation_read_state`、`platform_conversation_participant`。
- 会话类型限定为 `cooperation_request`、`purchase_inquiry`、`sourcing_request`、`group_production_invitation`、`system_notification`；本次不扩展类型。
- 写权限沿用 Owner/Admin/Editor；Viewer 只读。

## 2. 能力矩阵

| 能力 | 后端 | 前端 | 验证 | 状态 |
|---|---|---|---|---|
| 收藏企业 / 取消收藏 | `POST/DELETE /workbench/partners` | 企业搜索、合作伙伴页 | Chromium E2E + API 回读 | PASS |
| 企业内备注（最多 500 字） | 同收藏接口 | 编辑伙伴备注弹窗 | Chromium E2E + API 回读 | PASS |
| 按企业名称 / 备注筛选收藏 | `GET /workbench/partners?q=` | 合作伙伴页筛选框 | Chromium E2E（浏览器输入筛选） | PASS |
| 合作关系列表 / 进行中与已结束筛选 | `GET /workbench/partners?include_ended=` | 状态列 + 筛选 | Chromium E2E + API 回读 | PASS |
| 结束合作关系 | `POST /workbench/partners/relationships/{id}/end` | 结束合作弹窗 | Chromium E2E + API 回读 | PASS |
| 从伙伴发起合作消息 | `POST /workbench/messages` | 发起合作消息弹窗 | Chromium E2E + 已发送列表回读 | PASS |
| 收件箱 / 已发送、未读标记、分页 | `GET /workbench/messages?box=&limit=&offset=&unread_only=` | 收件箱/已发送分段、仅看未读、分页 | Chromium E2E + 后端测试 | PASS |
| 打开会话、标记已读、回复、刷新回读 | `GET /{id}`、`POST /{id}/read`、`POST /{id}/replies` | 会话抽屉 | Chromium E2E（刷新后回读回复） | PASS |
| 接受/拒绝合作请求并生成合作关系 | `POST /{id}/decision` | 接受/拒绝按钮 | Chromium E2E + API 状态回读 | PASS |
| Viewer 只读 | `_require_writer` | 隐藏回复/决策入口 + 只读提示 | Chromium E2E + API 403 | PASS |
| 跨企业会话隔离 | 参与者身份校验 | — | Chromium E2E 404 + 后端测试 | PASS |
| 独立客户主体、重复客户合并 | 无 | 无 | — | BLOCKED |
| 关系类型/关系生命周期扩展 | 仅 4 类会话与 active/ended | — | — | BLOCKED |
| 消息附件、富文本、实时推送 | 无 | 无 | — | BLOCKED |

## 3. 本 PR 的明确改动

### 3.1 合作伙伴

- `GET /workbench/partners` 增加 `q`（企业名称/备注）与 `include_ended`，关系响应增加 `relationship_status`、`ended_at`、`end_reason`。
- 新增 `POST /workbench/partners/relationships/{relationship_id}/end`：仅当前企业 Owner/Admin/Editor，仅能结束本企业参与且仍为 `active` 的关系；重复结束返回 404；保留历史记录。
- 前端合作伙伴页增加筛选、状态列、结束合作、从收藏或关系发起消息、Viewer 只读操作收敛。

### 3.2 业务消息中心

- 会话列表支持 `limit`/`offset` 分页、`unread_only`、`total`；打开会话后标记已读。
- 前端增加分页、仅看未读、刷新、状态标签、Viewer 只读提示；回复/决策后刷新列表与详情。
- 新增后端测试：两名企业的完整收藏/关系生命周期、Viewer 写拒绝、跨租户详情 404、会话分页/未读/只读/越权。

### 3.3 真实 Chromium E2E

`frontend/e2e/oidc-bff-integration.mjs` 在真实 OIDC → Next BFF → FastAPI → PostgreSQL 链路上新增：

1. 登录并切换企业；
2. 企业搜索中找到第二企业并收藏；
3. 编辑伙伴备注并通过 API 回读；
4. 浏览器筛选合作伙伴；
5. 从伙伴发起合作消息，并在“已发送”列表回读；
6. 打开会话回复，刷新页面后回读回复；
7. 打开种子入站会话，接受请求并确认生成合作关系；
8. 在合作伙伴页结束关系，回读 `ended`；
9. 以第二企业 Viewer 身份打开会话：无写控件，回复/决策 API 均 403；
10. 第三企业会话对当前企业返回 404。

脚本仅对隔离测试库写入扫描状态 fixture，不伪造生产扫描结果；新增 `PSQL_DOCKER_CONTAINER` 仅为本机 Docker PostgreSQL 提供等价入口，CI 仍使用 `psql` 与 `PSQL_URL`。

## 4. 政策阻塞（未实现）

- **独立客户主体 / 客户分类 / 重复客户合并**：仓库只有企业收藏与合作关系，没有客户实体、去重键或合并规则。新增会改变企业与客户的数据边界，需产品/法务确认。
- **关系类型扩展**：现有关系类型由会话类型决定；新增“供应商/渠道商/客户”等类型需要重新定义转换与权限规则。
- **消息附件与外部通知**：当前只承诺站内持久化，不承诺邮件/短信送达；附件需复用统一文件生命周期，属另一域。
- **实时消息推送**：无 WebSocket/SSE 契约，本次以轮询/刷新保证一致性。

## 5. 验证口径

- 后端：`pytest tests/test_workbench_partners.py tests/test_workbench_messages.py`，`ruff check`。
- 前端：`tsc --noEmit`、`eslint .`、`node --test`。
- 浏览器：真实 Chromium + 本地 OIDC stub + Docker PostgreSQL 16，输出 `result: PASS`；CI 使用同一脚本的 PostgreSQL 16 service 与 Chrome。
- 测试环境安全：本分支继承 PR #43 的 fail-closed 数据库/存储门禁。运行后端测试必须显式设置 `NOMI_TEST_DATABASE_URL`、`NOMI_TEST_DATABASE_DISPOSABLE`、`NOMI_TEST_STORAGE_ROOT`、`NOMI_TEST_STORAGE_RUN_TOKEN`、`NOMI_TEST_STORAGE_DISPOSABLE=1`；storage 只接受本次运行用 `mktemp -d`/`mkdtemp` 创建、以 `nomi-test-storage-` 开头且位于系统临时目录下的唯一目录，目录内 `.nomi-test-run-token` 必须与 `NOMI_TEST_STORAGE_RUN_TOKEN` 一致；已存在/共享的临时目录、其他运行的目录以及指向持久化目录的 symlink 均被拒绝。E2E 还必须让 `PSQL_URL`/`NOMI_TEST_DATABASE_URL` 指向 `nomi_*_test`/`nomi_*_e2e` 一次性库且 scheme/host/port/database/user 完全一致；Docker 路径验证容器与实际 `current_database()/current_user`。fixture 清理失败会使 E2E 失败，不再只打印 warning。
- 本文件不把 mock、单测或 CI 配置本身当作业务验收；业务验收以 Chromium E2E + 认证 API/数据库回读为准。
