# CLAUDE-WORKBENCH-G5-001 — 拼单内部字段披露边界修复方案（只读设计）

- 任务：Issue #7 `CLAUDE-WORKBENCH-G5-001`（2026-12-11T06:41Z）
- 基线：PR #6 实时 HEAD `71a1342ac4e037726832fcb3749ec7626006d340`（复核无漂移）
- 性质：**DESIGN ONLY**；未改代码/数据库/配置/secrets，未提交 PR，未合并/部署
- 关联：PRODUCT-GAP-001 报告 G5（Issue #7 #7612134969）
- 结论等级：STATIC CONFIRMED（静态确认）/ NEEDS RUNTIME TEST（需运行测试）/ NEEDS PRODUCT DECISION（需产品决策）

## 1. 结论摘要

`group_production.notes` 与 `created_by_account_id` 确实通过两条主读取路径泄露给非发起企业：

1. `GET /workbench/group-productions`（列表）对 platform 可见拼单返回 `notes`；
2. `GET /workbench/group-productions/{id}`（详情）对参与方与非参与 platform 读者返回 `notes` 与 `created_by_account_id`。

另有一条相关旁路：详情内嵌的 `progress` 数组与 `GET /{id}/progress` 会把生产进度 `note` 返回给非参与 platform 读者；该字段不属于本任务点名的两个字段，但属于同一“内部备注”边界，建议一并决策。

前端类型从未使用这两个字段（`GroupRow`/`GroupDetail` 不含 `notes`、`created_by_account_id`），但原始 JSON 仍会返回；因此**不能只靠前端隐藏**。最小修复应在服务端 SQL/响应构造层按“发起企业 vs 其他读者”裁剪。

**最小结论**：在 `_get_visible_group()` 和 `list_group_productions()` 的 SELECT 中用 `CASE WHEN gp.enterprise_id = :enterprise_id` 将 `notes`、`created_by_account_id` 对非发起企业置 NULL；发起企业保留。进度 `note` 建议对非发起企业置 NULL，或由产品明确“参与方可见进度备注”。无需 schema/DDL/migration。

## 2. 读取路径全量定位（STATIC CONFIRMED）

### 2.1 列表 `GET /workbench/group-productions`

- 路由/函数：`backend/app/api/workbench_group_productions.py:335` `list_group_productions`。
- 权限：`:345` `_membership_role`，任意 active membership（含 viewer）。
- SQL：`:351` 明确 `SELECT ... gp.notes`。
- 可见范围：`:366–381`
  - `gp.enterprise_id = :enterprise_id`（发起企业）；
  - `gp.visibility_scope='platform'` 且状态 ∈ `open/target_reached/confirmed/in_production/completed`（任意企业）；
  - 或本企业为参与方。
- 返回：`:383` 直接 `{"items": [dict(row) ...]}`，无响应模型/序列化裁剪。
- **泄露**：参与方企业、非参与 platform 读者（任意角色，包括 viewer）均可读 `notes`；`created_by_account_id` 不在列表 SELECT 中，故列表不泄露该字段。

### 2.2 详情 `GET /workbench/group-productions/{group_id}`

- 路由/函数：`:456` `get_group_production`。
- 权限：`:462` `_membership_role`。
- 可见性：`:463` `_get_visible_group()`（见 2.3）。
- 返回：`:465–490` 在 group dict 上追加 `my_participation` 与 `progress`，然后直接返回。
- 进度数组：`:481–490` `SELECT progress_code, quantity_completed, quantity_unit, note, created_at`，对**所有能看详情的人**返回进度 `note`。
- **泄露**：`notes`、`created_by_account_id`、进度 `note`。

### 2.3 核心可见性/读取助手 `_get_visible_group()`

- `backend/app/api/workbench_group_productions.py:177–226`。
- SQL SELECT：`:195–196`
  ```sql
  gp.cutoff_at, gp.expected_delivery_date, gp.status, gp.notes,
  gp.created_by_account_id::text AS created_by_account_id,
  ```
- 可见条件：`:199–220`
  ```sql
  gp.enterprise_id = :enterprise_id
  OR (gp.visibility_scope = 'platform' AND gp.status IN (...))
  OR EXISTS (participant WHERE buyer_enterprise_id = :enterprise_id)
  ```
- 调用者：
  - 详情 `:463`（直接返回 group）；
  - 订单列表 `:1204`（仅用访问校验，不返回 group）；
  - 进度列表 `:1301`（仅用访问校验，不返回 group）；
  - 参与/确认/拒绝/退出等操作（只返回 participant/order/status，不返回 group）。
- **泄露面**：详情是主要出口；其他调用者不直接返回 group，但共享同一可见性语义。

### 2.4 进度 `GET /workbench/group-productions/{group_id}/progress`

- 路由/函数：`:1295` `list_group_progress`。
- 权限：`:1301` `_membership_role`；`:1302` `_get_visible_group`。
- SQL：`:1307` `SELECT ... note ...`。
- 返回：`:1315` 直接返回 items。
- **泄露**：非参与 platform 读者、参与方均可读进度 `note`。
- 前端确实展示该字段：`frontend/src/app/workbench/group-productions/page.tsx:647` 在进度列表渲染 `item.note`。

### 2.5 参与方列表 `GET /{group_id}/participants`

- 路由/函数：`:863` `list_group_participants`。
- 权限：`:870` `_require_owner_writer`（发起企业 owner/admin/editor）。
- SQL：`:876` 返回 `p.note`（参与方给发起方的备注）。
- 判断：**不是跨企业泄露**；参与方备注只给发起企业写权限角色。保留。
- 注：`p.created_by_account_id` 在插入时写入（`:678`），但该 SELECT 未返回。

### 2.6 订单 `GET /{group_id}/orders`

- 路由/函数：`:1200` `list_group_orders`。
- 权限：`:1204` `_membership_role` + `_get_visible_group` 访问校验。
- SQL：`:1215–1225` 只返回 `terms_snapshot` 等订单字段，**不返回 notes/created_by**；查询限制为发起企业或订单买方企业。
- 判断：无本任务字段泄露；`terms_snapshot` 是履约条款，保留。

### 2.7 创建/编辑/状态流转

- 创建 `:387`、编辑 `:493` 返回 `notes`，但均先 `_require_writer`（发起企业 writer），不跨企业泄露。
- 发布/取消/确认/开工/完结只返回 `group_production_id/status/updated_at`，无 notes/created_by。
- `_require_owner_writer` 内部查询 `:230–250` 虽 SELECT `notes`，但不作为响应返回；仅用于 owner 操作。
- **判断**：不构成跨企业泄露。

### 2.8 响应 schema / 序列化层 / 前端

- 后端：这些路由没有 Pydantic response model，直接返回 `dict` / `list[dict]`；无序列化层裁剪点。
- 前端类型：
  - `GroupRow`（`page.tsx:22–40`）不含 `notes`、`created_by_account_id`；
  - `GroupDetail`（`:51–55`）不含；
  - UI 不展示 group notes / creator ID。
- 前端进度：`ProgressRow.note`（`:45`）与展示 `:647` 存在。
- **判断**：字段存在于 JSON，前端只是未声明/未显示；不能依赖前端隐藏。

### 2.9 其他 endpoint / 绕过检查

- 搜索 `workbench.py` 无拼单 notes/creator 字段。
- 消息 `workbench_messages.py` 无拼单字段。
- 无导出/报表 endpoint。
- 列表无分页参数（一次返回全部可见项），不存在“翻页绕过”或“分页截断”问题；裁剪必须在 SELECT/响应层一次完成。
- 详情内嵌 `progress` 是 `GET /progress` 之外的第二条进度备注通道，必须同时处理（见 §5）。

## 3. 角色/字段披露矩阵（建议）

| 读者 | 列表 notes | 详情 notes | 详情 created_by_account_id | 进度 note（详情/列表） | 合法保留字段 |
| --- | --- | --- | --- | --- | --- |
| 发起企业 active member（含 viewer） | 保留 | 保留 | 保留（或全局移除） | 保留 | title、产品/型号快照、目标/最小数量、状态、截止/交期、确认数量、参与状态 |
| 发起企业 writer（owner/admin/editor） | 保留 | 保留 | 保留 | 保留 | 同上 |
| 参与企业 active member（含 viewer） | **NULL** | **NULL** | **NULL** | **建议 NULL**（或产品明确保留） | 同上 + 自己的 `my_participation` |
| 非参与 platform reader（任意企业 active member） | **NULL** | **NULL** | **NULL** | **NULL** | 公开履约字段：title、目标数量、状态、截止/交期、确认数量 |
| 跨租户/无 membership | 403 | 403 | 403 | 403 | — |
| 匿名 | 401 | 401 | 401 | 401 | — |

说明：
- `created_by_account_id` 是内部账号 UUID，不是履约必需字段；本仓库前端未使用。最小方案对非发起企业置 NULL；若产品确认无外部消费者，可直接从所有响应移除。
- 发起企业 viewer 是否应看 notes：当前矩阵按“企业内部可见”保留；若 notes 属于管理敏感信息，需产品决定是否仅 writer 可见。该点标记 **NEEDS PRODUCT DECISION**。
- 参与方是否需要进度 note：进度数量/状态是履约必需；note 可能是内部说明。建议默认对参与方保留、对非参与 platform reader 隐藏；若 note 含内部工艺/客户信息，则仅发起企业可见。该点标记 **NEEDS PRODUCT DECISION**。

## 4. 最小后端修复方案（推荐）

### 4.1 改动点 A：`_get_visible_group()` 的 SELECT

`backend/app/api/workbench_group_productions.py:195–196`：

```sql
-- before
gp.status, gp.notes,
gp.created_by_account_id::text AS created_by_account_id,

-- after (owner-only)
gp.status,
CASE WHEN gp.enterprise_id = :enterprise_id THEN gp.notes ELSE NULL END AS notes,
CASE WHEN gp.enterprise_id = :enterprise_id
     THEN gp.created_by_account_id::text ELSE NULL END AS created_by_account_id,
```

- 参数已存在 `:enterprise_id`，无需新增绑定。
- 发起企业保留；参与方/平台读者得到 `NULL`。
- 详情直接返回 group，自动生效。

### 4.2 改动点 B：`list_group_productions()` 的 SELECT

`backend/app/api/workbench_group_productions.py:351`：

```sql
-- before
gp.cutoff_at, gp.expected_delivery_date, gp.status, gp.notes,

-- after
gp.cutoff_at, gp.expected_delivery_date, gp.status,
CASE WHEN gp.enterprise_id = :enterprise_id THEN gp.notes ELSE NULL END AS notes,
```

- 列表对参与方/平台读者返回 `notes: null`。
- 不需要新增字段；`created_by_account_id` 本来不在列表 SELECT。

### 4.3 改动点 C（相关旁路）：进度 note

`get_group_production()` 的进度查询 `:481–490` 与 `list_group_progress()` 的 `:1307`：

```sql
-- 方案 C1（推荐，最小）：非发起企业不返回进度备注
CASE WHEN EXISTS (
    SELECT 1 FROM group_production gp
    WHERE gp.id = :group_id AND gp.enterprise_id = :enterprise_id
) THEN note ELSE NULL END AS note
```

- 如果产品确认“参与方需要进度备注”，改为：
  ```sql
  CASE WHEN EXISTS (owner) OR EXISTS (participant WHERE buyer_enterprise_id = :enterprise_id)
       THEN note ELSE NULL END AS note
  ```
- 该改动不涉及本任务点名的 `notes`/`created_by_account_id`，但对“内部备注不泄露给普通 platform reader”是必要的旁路闭环；建议与 A/B 同批做，或由总协调明确接受风险。

### 4.4 不改的部分

- 不新增列/表/索引/migration。
- 不修改 `p.note`（参与方备注）与 `terms_snapshot`（履约条款）。
- 不修改可见性条件、状态机、数量校验。
- 不在前端做过滤；前端类型本就不含字段，保持现状。

### 4.5 备选方案（不推荐）

- 响应层 `dict.pop()`：需要判断 owner 并对列表逐行处理，代码更分散，容易漏路径。
- 新增 Pydantic response model：改动面更大，且会改变所有字段的序列化行为。
- 前端隐藏：不满足“不能只依赖 UI”的要求，原始 JSON 仍泄露。

## 5. 绕过路径检查（STATIC CONFIRMED）

| 路径 | 是否泄露 notes/creator | 说明 |
| --- | --- | --- |
| `GET /group-productions` | notes 是；creator 否 | 需改 SELECT |
| `GET /group-productions/{id}` | 两者是；进度 note 是 | 需改 `_get_visible_group` + 进度查询 |
| `GET /{id}/progress` | 进度 note 是 | 与详情同一策略 |
| `GET /{id}/participants` | 否（owner-only） | 参与方备注只给发起企业 writer |
| `GET /{id}/orders` | 否 | 仅 owner/buyer 可见订单，无 notes |
| `POST /{id}/participants` 等 | 否 | 只返回 participant/status |
| 搜索/消息/导出 | 否 | 无拼单 notes 字段 |
| 分页 | 无分页 | 无翻页绕过；裁剪一次完成 |

**残余风险**：若未来新增列表分页/导出/报表，必须复用同一响应裁剪逻辑；建议把 owner-only 规则封装成 SQL 片段或响应助手，避免复制。

## 6. 测试矩阵（建议新增/修改）

基线测试：`backend/tests/test_workbench_group_productions_api.py:11` `test_group_production_end_to_end_lifecycle`（现有生命周期，未断言 notes/creator）。测试使用真实 PG（`create_engine(get_settings().database_url...)`），CI 已执行 127 passed。

建议新增 `test_workbench_group_production_disclosure.py`（或扩展现有 E2E），至少创建 4 个身份：

| 用例 | 身份 | 请求 | 断言 |
| --- | --- | --- | --- |
| T1 owner 列表/详情 | 发起企业 owner | `GET /group-productions`、`/{id}` | `notes == "内部备注"`；`created_by_account_id` 为创建账号 |
| T2 participant 列表/详情 | 参与企业 owner（或 viewer） | 同上 | `notes is None`；`created_by_account_id is None`；title/数量/状态/交期仍在 |
| T3 非参与 platform reader 列表/详情 | 第三企业 owner（或 viewer） | 同上 | `notes is None`；creator None；公开字段仍在 |
| T4 进度列表/详情 | participant / 非参与 reader | `GET /{id}/progress`、详情 progress | 按 §4.3 选定策略断言 note：非发起 NULL；参与方按产品决策 |
| T5 跨租户/无 membership | 未加入该企业的账号 | 列表/详情/进度 | 403（或 404，按现有行为） |
| T6 匿名 | 无 Authorization | 列表/详情/进度 | 401 |
| T7 viewer 角色 | 参与企业 viewer | 列表/详情 | 与参与企业 owner 相同的裁剪结果 |
| T8 反向保护 | owner | 详情 | notes/creator 仍可用（防过度裁剪） |

测试实现要点：
- 复用现有 E2E 的 `fake_verify` 与真实 PG 建企业/成员模式。
- 第三企业需要独立 `user_account` + `enterprise_membership`。
- 拼单需 `publish` 后 platform 可见；参与方需 `participants` + `confirm`（确认后仍可读详情；若状态限制，选择 `open`/`target_reached` 可读状态）。
- 断言原始 JSON key 的值，不依赖前端类型。
- 若要断言字段“不存在”而非 `null`，需在响应层 pop；当前推荐方案返回 `null`，测试断言 `is None`。

**证据等级**：上述为测试定义（NEEDS RUNTIME TEST）。本设计任务未运行任何测试；是否通过需在隔离 PG16 中执行后由 CI/运行日志证明。

## 7. PII / 业务机密与最小化评估

- `notes`：用户自由文本（`Field(max_length=2000)`），可能含产能、价格、交期、客户要求、内部协调信息；属于业务机密，非 platform 公开信息。对非发起企业隐藏符合最小化原则。
- `created_by_account_id`：内部账号 UUID，可关联到个人；对合作履约无必要，属于内部标识。建议 owner-only 或移除。
- 进度 `note`：可能含生产细节/异常说明；对非参与 platform reader 无履约必要；建议隐藏或按产品决策限制。
- 参与方 `p.note`：参与方主动给发起方的备注，owner-only 已合理。
- 订单 `terms_snapshot`：履约条款，owner/buyer 可见，保留。
- 不提出全量权限重构；仅做字段级响应裁剪。

## 8. 最小 patch 清单

1. `backend/app/api/workbench_group_productions.py:195–196`：owner-only `notes`、`created_by_account_id`（CASE WHEN）。
2. `backend/app/api/workbench_group_productions.py:351`：owner-only `notes`（CASE WHEN）。
3. `backend/app/api/workbench_group_productions.py:481–490` 与 `:1307`：进度 `note` 按 §4.3 策略裁剪（建议同批）。
4. 新增/扩展后端测试：§6 的 T1–T8。
5. 不新增 migration；现有 `0013_group_production.py` 列定义不变。

## 9. 风险与待决策

| 项 | 等级 | 说明 |
| --- | --- | --- |
| 发起企业 viewer 是否可见 notes | NEEDS PRODUCT DECISION | 当前按企业内部保留；若 notes 管理敏感，改为 owner/admin/editor |
| 参与方是否可见进度 note | NEEDS PRODUCT DECISION | 影响履约沟通；建议至少对非参与 platform reader 隐藏 |
| 外部 API 消费者是否依赖 created_by | NEEDS PRODUCT DECISION / 兼容性 | 本仓库无消费者；如外部有，需版本化 |
| 未来新增导出/分页 | 设计约束 | 必须复用 owner-only 裁剪 |
| 测试执行 | NEEDS RUNTIME TEST | 本设计未运行；需隔离 PG16 与 CI |

## 10. 结论

- G5 的泄露面不止列表：详情与进度是主要出口；`created_by_account_id` 仅在详情 `_get_visible_group` SELECT 中。
- 最小、可验证的修复是服务端 SQL `CASE WHEN` 裁剪，无需 schema/DDL/migration，也不改变合法履约字段。
- 建议同批处理进度 `note` 旁路，避免“修了 group notes、仍能从 progress 读到内部备注”。
- 本报告为 DESIGN ONLY；未改代码、未跑测试、未提交 PR。最终接受/退回由总协调复核。

— 报告结束 —
