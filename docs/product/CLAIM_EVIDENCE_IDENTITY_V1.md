# 企业工厂认领证据链完整性 V1.0

- 迁移：`backend/alembic/versions/0020_claim_evidence.py`
- 预检脚本：`backend/scripts/audit_claim_evidence.sql`
- 涉及表：enterprise_claim_request、factory_claim_revision、claim_attachment、factory_claim_review_event

## 1. 当前开放状态

- 当前代码库没有 enterprise claim 的路由/API 入口；本功能应视为**未开放、不可写**。
- 数据库约束是为未来实现或直接 SQL/后台任务准备的保护，不代表认领流程已可用。
- 前端/产品文档不得把认领描述为已上线能力。

## 2. 数据库约束

- `factory_claim_revision` 增加 `(id, claim_request_id)` 唯一键。
- `claim_attachment`、`factory_claim_review_event` 通过 `(revision_id, claim_request_id)` 复合 FK 引用 revision；附件 revision 为空时允许草稿，非空时必须属于同一 claim request。
- `enterprise_claim_request` 增加：
  - `approved_enterprise_factory_relation_id`：审批通过时实际建立/引用的 enterprise_factory_relation 身份；
  - `approved_by_account_id`、`approved_at`。
- 复合 FK `(approved_enterprise_factory_relation_id, enterprise_id, factory_profile_id)` → enterprise_factory_relation，保证审批关系与企业/工厂一致。
- CHECK：approved 必须有 enterprise 和 approved relation；非 approved 不得带 approved relation。
- 审批触发器：approved 时 relation 必须属于同一 enterprise/factory、relation_type 必须等于 requested_relation_type、且审批时 relation_status 必须为 active。
- revision 与 review event 为 append-only；UPDATE/DELETE 默认拒绝。受控测试/运维可通过 `nomi.allow_claim_revision_mutation` / `nomi.allow_claim_revision_removal` 绕过。

## 3. 业务语义待确认

- `enterprise_id` 目前允许 NULL，但 approved 时必须非空；这意味着“无企业归属的草稿/待审认领”可以存在，审批通过前必须补齐企业。
- `factory_profile_id` 必填。
- `new_supplier` 与 `existing_factory` 的认领组合：当前 claim 表没有 application_kind，仍以 requested_relation_type 与企业/工厂关系为准；若未来接入供应商申请，需要补充更明确的关联模型。
- 审批通过后的关系类型/状态审计由 approved relation 身份和 review event 共同保存；不通过临时查询重建。

## 4. 历史对账

- `backend/scripts/audit_claim_evidence.sql` 检查：
  - 附件跨 claim request revision；
  - 审核事件跨 claim request revision；
  - approved claim 无匹配关系身份；
  - approved claim 无 enterprise；
  - 无 revision 的 claim（提示项）。
- 任一 blocker 非零时迁移明确失败，不静默改写历史。
