# NOMI 生产拼单 API 契约草案 V1.0

- 依据：`backend/alembic/versions/0013_group_production.py`
- 当前状态：初版 API 已实现；PostgreSQL 16 集成测试与 CI 验收中
- 核心原则：复用既有四张表，不新增重复表；严格遵守数据库 check constraint。

## 1. 数据对象边界

| 对象 | 数据表 | 含义 |
|---|---|---|
| 拼单 | group_production | 发起企业发布的同款产品联合生产需求 |
| 参与意向 | group_production_participant | 买方企业提交的数量意向，尚非订单 |
| 订单 | group_production_order | 双方显式确认后独立保存的订单记录 |
| 生产进度 | group_production_progress | 企业更新的生产阶段记录 |

不将聊天消息、参与意向、订单和生产进度混为一个对象。

## 2. 状态机（数据库约束为准）

### 拼单状态
`draft → open → target_reached → confirmed → in_production → completed`
可取消状态：draft/open/target_reached/confirmed（具体是否允许在 in_production 后取消，需产品规则和并发测试确认）。
超时：open 可转 expired。不得写入数据库未允许的 published、closed 等状态。

### 参与意向状态
- 初始 pending。
- 发起企业处理：pending → confirmed 或 rejected。
- 买方企业撤回：pending → withdrawn。
- 其他终态不可随意重开；如需重提，按唯一约束处理（明确恢复旧行还是允许新增历史行，当前唯一约束不允许同一 buyer 对同一 group 多条记录）。

### 订单状态
- 初始 pending_confirmation。
- 双方确认后 confirmed。
- 按业务规则可 cancelled、completed。
- 一个 participant 最多关联一个 order（数据库 unique）。

### 进度状态
`planning`、`material_preparation`、`production`、`quality_check`、`ready_to_ship`、`shipped`、`completed`。
这是企业填报进度，不代表平台或第三方检验结论。

## 3. API 草案

所有端点均需登录，并从服务端验证 active enterprise membership。具体路由可挂在 `/workbench/group-productions`。

| 方法 | 路径 | 角色 | 说明 |
|---|---|---|---|
| GET | `/workbench/group-productions` | active member | 列表：本企业发起、本企业参与、公开可见 |
| POST | `/workbench/group-productions` | owner/admin/editor | 创建 draft |
| GET | `/workbench/group-productions/{id}` | 可见范围内成员 | 详情 |
| PATCH | `/workbench/group-productions/{id}` | 发起企业 writer | 仅 draft 可编辑 |
| POST | `/workbench/group-productions/{id}/publish` | 发起企业 writer | draft → open |
| POST | `/workbench/group-productions/{id}/cancel` | 发起企业 owner/admin/editor | 仅无订单记录时允许取消 |
| POST | `/workbench/group-productions/{id}/confirm` | 发起企业 writer | target_reached → confirmed |
| POST | `/workbench/group-productions/{id}/start-production` | 发起企业 writer | confirmed → in_production |
| POST | `/workbench/group-productions/{id}/complete` | 发起企业 writer | in_production → completed |
| POST | `/workbench/group-productions/{id}/participants` | 买方企业 writer | 提交参与意向 |
| POST | `/workbench/group-productions/{id}/participants/{participant_id}/confirm` | 发起企业 writer | pending → confirmed |
| POST | `/workbench/group-productions/{id}/participants/{participant_id}/reject` | 发起企业 writer | pending → rejected |
| POST | `/workbench/group-productions/{id}/participants/{participant_id}/withdraw` | 参与买方 writer | pending → withdrawn |
| GET | `/workbench/group-productions/{id}/participants` | 发起企业 writer | 查看参与企业及意向 |
| POST | `/workbench/group-productions/{id}/participants/{participant_id}/orders` | 发起企业 writer | 显式创建订单记录 |
| GET | `/workbench/group-productions/{id}/orders` | 发起企业或对应买方 | 只返回本企业可见订单 |
| POST | `/workbench/group-productions/{id}/orders/{order_id}/confirm` | 买方企业 writer | pending_confirmation → confirmed |
| POST | `/workbench/group-productions/{id}/orders/{order_id}/cancel` | 买方或发起企业 writer | 仅取消 pending_confirmation |
| POST | `/workbench/group-productions/{id}/orders/{order_id}/complete` | 发起企业 writer | confirmed → completed，需生产中/已完成 |
| POST | `/workbench/group-productions/{id}/progress` | 发起企业 writer | 新增进度 |
| GET | `/workbench/group-productions/{id}/progress` | 可见范围内成员 | 查看授权范围内进度 |

实际权限还需按项目现有 permission code 机制落地；以上 writer 指 owner/admin/editor，不等于可跨企业访问。

## 4. 请求字段草案

### 创建拼单
- enterprise_id：必填，但必须与当前 active membership 匹配。
- factory_profile_id：必填，必须是当前企业 active factory relation。
- product_id：必填，必须属于当前企业。
- model_id / variant_id：可空；若填写，必须按数据库复合外键属于该 product/model。
- title：必填，1–240 字符。
- target_quantity：必填，大于 0。
- minimum_quantity：必填，大于 0 且不大于 target。
- quantity_unit：必填，最长 48 字符。
- visibility_scope：private/platform。
- cutoff_at、expected_delivery_date、notes：可选。

创建时服务端生成产品/型号/规格展示快照，确保后续目录修改不会悄悄改变已发布拼单的展示含义。当前 migration 已有 product_name_snapshot、model_code_snapshot、variant_name_snapshot；规格快照如需完整保留，需评估是否需要扩展 JSONB 字段，不能默默丢失规格组合信息。

### 参与意向
- buyer_enterprise_id：服务端从当前企业上下文解析，不信任客户端。
- requested_quantity：大于 0。
- quantity_unit：必须与拼单单位一致（如允许换算，必须单独定义换算规则；一期建议严格一致）。
- note：最多 1000 字符。
- 同一买方企业同一拼单只有一条 participant 记录；撤回后再次参与需定义复用/恢复规则。

### 创建订单
- participant_id：路径参数。
- order_quantity：大于 0，且不超过已确认意向数量。
- quantity_unit：与 participant 一致。
- terms_snapshot：服务端生成并保存 JSON object；明确保存数量、交付约定、双方企业和关键产品快照。不得让客户端覆盖他人企业字段。
- 订单创建需锁定 participant，确保一个 participant 不会重复生成订单。

### 生产进度
- progress_code：严格使用 DB 允许值。
- quantity_completed：可空且不得小于 0。
- quantity_unit：可空；填写时必须与拼单单位一致。
- note：最多 2000 字符。

## 5. 事务与并发要求

1. 发布、参与意向确认/拒绝、取消、订单创建必须在事务内完成。
2. 对 group_production 主记录使用行锁或等效乐观并发控制，防止目标数量同时被多个请求超额处理。
3. 检查截止时间 cutoff_at；服务端时间为准。
4. 目标数量计算口径必须明确：只汇总 confirmed participant 的 requested_quantity，不汇总 pending/rejected/withdrawn。
5. 达到目标数量后的状态更新与意向确认必须在同一事务内。
6. participant 到 order 的唯一约束冲突返回明确 conflict，不返回成功。
7. 创建订单与 participant 状态变化的顺序要定义清楚；不得产生已拒绝 participant 的订单。
8. 每次状态迁移写入审计事件/业务事件，记录 actor、enterprise、from/to、reason、request_id。

### 5.1 数据库强制归属完整性（migration `0022_group_order_integrity`）

服务层校验不能替代数据库最终约束。`0022_group_order_integrity` 在保留现有单列外键与 `participant_id` 唯一约束的前提下，新增：

- `group_production_participant` 候选键：
  `UNIQUE (id, group_production_id, buyer_enterprise_id)`，约束名 `uq_group_production_participant_order_identity`。
- `group_production_order` 复合外键：
  `(participant_id, group_production_id, buyer_enterprise_id)`
  → `group_production_participant(id, group_production_id, buyer_enterprise_id)`，
  约束名 `fk_group_production_order_participant_identity`，`ON DELETE RESTRICT`。

因此数据库保证：订单引用的 participant 必须属于同一拼单、同一买方企业。以下写入即使绕过 API 也会被数据库拒绝：

- participant 属于拼单 B，订单写入拼单 A（即使两者 buyer 相同）；
- participant 属于买方 A，订单写入买方 B（即使同一拼单）；
- participant、group、buyer 任意一项错配。

迁移在创建约束前执行历史数据预检：若存在 `group_production_order` 与 `group_production_participant` 的 group 或 buyer 不一致，迁移 fail closed，输出冲突的 `order_id`、`participant_id`、两侧 `group_production_id` 与两侧 `buyer_enterprise_id`，不会自动猜测修复。API 仍应返回清晰的 409/422 提示，但数据库约束是最终事实来源。

## 6. 租户与披露安全

- 发起企业只能管理自己创建的拼单。
- 买方企业只能管理自己的参与意向与订单。
- platform visibility 只表示可在平台目录中发现，不表示全部企业内部字段公开。
- private 拼单只对发起企业和已获授权参与企业可见；当前一期参与意向入口只允许加入 platform 可见的 open 拼单，private 拼单需另行实现明确邀请授权，不能通过猜测 ID 加入。
- 参与企业列表仅发起企业可见；其他买方不可读取竞争对手意向。
- 不暴露私有价格、联系人、工厂精确地址或企业未授权资料。
- 生产进度的作者身份、所属企业和时间戳必须由服务端写入。

## 7. 错误响应建议

| 场景 | HTTP | 处理 |
|---|---:|---|
| 未登录 | 401 | 引导登录 |
| 无 active membership | 403 | 不泄露资源是否存在 |
| 不可见/不存在的拼单 | 404 | 统一安全响应 |
| 状态不允许操作 | 409 | 返回当前状态与可执行动作 |
| 数量/单位不符合约束 | 422 | 字段级错误 |
| 重复参与/重复订单 | 409 | 幂等或冲突响应 |
| 截止时间已过 | 409 | 不接受新参与意向 |

## 8. 必须编写的测试

- 未登录与 viewer 写操作拒绝。
- 企业 A 不能修改企业 B 拼单。
- 买方 A 不能查看买方 B 的参与意向/订单。
- product/model/variant/factory 跨企业引用拒绝。
- 数量边界、单位不匹配、截止时间验证。
- participant 只能 pending → confirmed/rejected/withdrawn。
- 同一 participant 并发创建订单只成功一次。
- 并发确认多个参与意向时目标数量与状态准确。
- private/platform 可见范围验证。
- 订单 terms_snapshot 不被后续产品目录编辑覆盖。
- progress 只允许合法 progress_code，且不产生平台认证措辞。

**交付门槛：API schema、服务逻辑、租户/权限测试、PostgreSQL 16 migration 回归、OpenAPI 契约和浏览器端 E2E 全部通过后，才能把拼单页面标记为可用。**


## 9. 当前代码落地状态（2026-12-10）

已在 `design/page-inventory-v1` 分支新增 `backend/app/api/workbench_group_productions.py` 并注册到 FastAPI：
- 已实现拼单列表、创建草稿、详情、草稿更新、发布、取消。
- 已实现买方提交参与意向、发起企业确认/拒绝、买方撤回、发起企业查看参与方。
- 已实现独立订单创建与按企业隔离的订单列表。
- 已实现拼单确认、开始生产、完成状态迁移，以及生产进度新增/读取。
- 已加入企业 active membership 与 owner/admin/editor 写权限检查；product/model/variant/factory 归属校验；状态、数量、单位、截止时间校验。
- 取消存在订单记录的拼单会被拒绝；订单只允许从已确认参与意向创建，且拼单必须达到目标并进入 target_reached/confirmed。
- private 拼单当前不会被新买方通过目录入口加入；后续需单独设计邀请授权。

测试已新增 schema/路由契约单元测试；PostgreSQL 16 端到端业务流程、并发竞争、租户越权测试仍待 CI 和集成测试补齐。**当前不应标记为生产可用。**


## 10. 订单确认闭环补充

初版实现补齐了订单状态流转：
- 发起企业从 confirmed participant 显式创建订单，状态为 pending_confirmation。
- 买方企业 owner/admin/editor 可确认订单；只有该订单的 buyer_enterprise_id 匹配当前企业才可操作。
- 买方或发起企业可取消尚未确认的 pending_confirmation 订单；已确认订单不支持单方取消，避免没有协商机制时被单边改写。
- 发起企业可在拼单进入 in_production/completed 后将 confirmed 订单标记 completed。
- 所有订单状态变更在事务中锁定 group_production 与 order 行，避免与拼单取消/状态迁移并发冲突。
- 参与意向创建/撤回也要求 owner/admin/editor；viewer 只能查看，不能提交业务意向。
- 拼单详情返回 confirmed_quantity 与当前企业自己的 participant_id/status，供前端展示和撤回。

## 11. 关系身份与场地边界（0015）

- `product_factory_relation` 现在持久化 `enterprise_id` 与 `enterprise_factory_relation_id`。数据库复合外键要求产品属于该企业、且引用的企业—工厂关系属于同一企业和同一工厂；不能只靠服务层临时 JOIN。
- `group_production` 现在持久化创建时使用的 `product_factory_relation_id`。数据库复合外键要求拼单的 enterprise/product/factory 三元组与该产品生产关系完全一致，历史拼单可追溯到具体关系身份。
- 写入时仍由服务层检查关系为 `active`；外键只保证身份一致，不会在关系后续 ended/disputed 时自动改写历史。历史业务引用使用 `ON DELETE RESTRICT`。
- 关系表当前 UNIQUE 包含 `relation_type`，同一组合只保留一行。若未来需要“结束—重建—保留多个历史期间”，必须新增 episode/事件模型；不得覆盖旧行。
- `factory_profile_facility` 表示工厂档案与实际场地的关系；`enterprise_facility_relation` 表示企业与场地的关系。两者相互独立，不能仅凭地址相同推断同一工厂或同一企业。共享场地可由多个工厂/企业关联，设备与产能的编辑权限仍按企业关系和数据归属判断。
