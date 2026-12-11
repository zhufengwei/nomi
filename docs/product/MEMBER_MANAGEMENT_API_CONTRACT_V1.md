# NOMI 企业成员管理 API 契约 V1.0

- 代码：`backend/app/api/workbench_members.py`
- 状态：已实现初版；以 PostgreSQL 16 Backend CI 结果为准
- 数据模型：复用 `enterprise_membership`，不新增成员主表。

## 1. 账号邀请边界

一期只支持邀请**已注册 NOMI 且已验证邮箱**的账号：
- 邀请人提交目标邮箱和成员角色。
- 服务端按验证邮箱查找 user_account。
- 创建 membership_status='invited' 的成员关系记录，并记录 invited_by。
- 被邀请人登录后通过 GET /workbench/member-invitations 查看邀请。
- 接受/拒绝必须由同一 user_account_id 执行；其他账号拿到 membership_id 也不能代替接受。
- 当前不发送外部邮件，不生成 bearer token，不支持未注册邮箱邀请。产品页面必须明确提示被邀请人先注册并验证邮箱。

## 2. API

| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/workbench/members?enterprise_id=...` | 列表 |
| POST | `/workbench/members/invitations` | 邀请 |
| GET | `/workbench/member-invitations` | 当前账号待处理邀请 |
| POST | `/workbench/member-invitations/{membership_id}/accept` | 接受 |
| POST | `/workbench/member-invitations/{membership_id}/decline` | 拒绝 |
| PATCH | `/workbench/members/{membership_id}?enterprise_id=...` | 修改角色/状态 |
| POST | `/workbench/members/invitations/{membership_id}/revoke?enterprise_id=...` | 管理员撤销待处理邀请 |

## 3. 权限矩阵

| 操作者 | 邀请 | 管理 editor/viewer | 管理 admin/owner |
|---|---|---|---|
| owner | admin/editor/viewer | 是 | 是 |
| admin | editor/viewer | 是 | 否 |
| editor | 否 | 否 | 否 |
| viewer | 否 | 否 | 否 |

- 目标成员必须属于 enterprise_id 指定的企业。
- 所有成员管理操作都要求操作者拥有 active membership。
- owner 可在存在其他 active owner 时调整自己的角色；最后一个 active owner 不得降级、暂停或撤销。
- admin 不得修改自己的成员关系。
- revoked 成员不可直接恢复；必须重新邀请。
- pending invited 成员只能由被邀请账号接受或拒绝，不能通过通用 PATCH 绕过流程。

## 4. 数据安全与事务

- enterprise_id 和 membership_id 均由服务端做租户归属校验。
- 邀请账号必须通过验证邮箱匹配，不接受客户端提供 user_account_id。
- 同一账号同一企业不能重复拥有 active membership；重复待处理邀请返回 409。
- 邀请创建在事务内锁定目标 user_account 并再次检查 active/pending 状态，避免并发重复邀请。
- 企业成员修改/邀请/撤销在事务内先锁定 enterprise 行并重新校验操作者角色，再锁定 membership/user_account 行；避免并发降级造成零 owner 或过期管理员权限继续执行。
- 角色/状态修改锁定 membership 行；最后 owner 检查在同一事务内执行。
- 角色、状态和接受/拒绝结果由数据库现有 check constraints 限制。
- 数据库新增 invited 状态部分唯一索引，阻止同一账号/企业重复 pending 邀请。
- 数据库新增 `ck_enterprise_membership_status_times`：active 必须有 joined_at 且 ended_at 为空；invited 不得有 joined/ended/suspended/revoked 时间；suspended 必须有 suspended_at；revoked 必须有 revoked_at。`ended_at` 仅用于 revoked 的永久结束语义，suspended 使用 suspended_at。
- 数据库新增延迟约束触发器：任何 INSERT/UPDATE/DELETE 在事务提交前都必须保证企业至少有一个 active owner；并发降级/删除通过 enterprise 行锁串行化。受控数据清理可通过事务内 `nomi.allow_owner_removal` 绕过，仅限测试/运维脚本。
- 新增 append-only `enterprise_membership_event`：邀请、接受、拒绝、撤销、暂停、恢复、角色/状态变更均写事件；事件禁止 UPDATE/DELETE，保留 actor、目标账号、旧/新角色和状态。

## 5. 已知限制与后续

- 尚未实现外部邮件投递、未注册邮箱邀请、邀请过期时间和独立邀请 token。
- 成员变更事件表已建立；API 已写入邀请、接受、拒绝、撤销和角色/状态变更事件，但恢复/暂停的专用接口尚未拆分。
- 已新增成员列表、邀请、撤销待处理邀请、站内接受/拒绝邀请，以及角色/状态调整控件；浏览器 E2E 仍待实现。
- 后续若启用外部邀请，需新增一次性 token hash、expires_at、revoked_at、accepted_at，并对邮件服务做独立配置与安全评审。
