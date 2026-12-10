# 供应商申请证据链完整性 V1.0

- 迁移：`backend/alembic/versions/0019_application_evidence.py`
- 预检脚本：`backend/scripts/audit_application_evidence.sql`
- 涉及表：supplier_application、supplier_application_revision、supplier_application_review_event、supplier_application_attachment、supplier_admission

## 1. 数据库约束

- `supplier_application_revision` 增加 `(id, application_id)` 唯一键；审核事件与附件通过 `(revision_id, application_id)` 复合外键引用，禁止申请 A 的事件/附件指向申请 B 的 revision。
- 附件 `revision_id` 为空时仍允许（草稿附件），非空时必须与附件的 `application_id` 一致。
- `supplier_application` 增加 `(id, enterprise_id)` 与 `(id, enterprise_id, target_factory_profile_id)` 唯一键；`supplier_admission` 通过复合外键绑定申请的 enterprise 和 target factory。
- admission 身份触发器进一步明确：
  - `existing_factory` 申请：admission 的 factory 必须等于申请的 target factory；
  - `new_supplier` 申请：target factory 为空时 admission 不得绑定 factory；后续若业务需要在入库后新建工厂，应先补充申请/关系身份，不能绕过约束。
  - admission enterprise 必须等于申请 enterprise。
- revision 表为 append-only：UPDATE/DELETE 默认被触发器拒绝；纠错必须新增 revision。受控测试/运维可通过事务内 `nomi.allow_revision_mutation` / `nomi.allow_revision_removal` 绕过。
- 外键与触发器只保护证据身份，不替代平台审核 API 的权限、状态迁移和事务检查。

## 2. 写入入口与事务

| 入口 | 事务行为 |
|---|---|
| 提交申请 | 创建 revision，随后把该申请未绑定 revision 的附件更新为同一 revision |
| 平台审核 | 通过 application_id + revision_no 读取当前 revision，再写 review_event.application_id 与 revision_id |
| 平台通过 | 当前代码未创建 supplier_admission；未来写入必须同一申请、同一 enterprise/target factory |
| 附件绑定 | 更新附件 revision_id 时必须保持 application_id 不变 |

## 3. 历史对账

- 迁移前运行 `backend/scripts/audit_application_evidence.sql`：
  - review event 跨申请 revision；
  - attachment 跨申请 revision；
  - admission enterprise/factory 与申请不匹配；
  - 无 revision 的申请（提示项）。
- 任何 blocker 非零时迁移明确失败，不静默改写历史。

## 4. 已知限制

- 当前没有创建 supplier_admission 的 API 路径；约束为未来写入入口提供保护。
- 审核事件与平台审计事件的一致性仍由服务层事务保证。
- admission 的 `approval_status`/有效期等业务规则不在本约束范围。
