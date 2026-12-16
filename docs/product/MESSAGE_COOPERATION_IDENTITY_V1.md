# 消息与合作关系身份完整性 V1.0

- 迁移：`backend/alembic/versions/0016_message_identity.py`
- 预检脚本：`backend/scripts/audit_message_cooperation_identity.sql`
- 涉及表：enterprise_membership、platform_conversation、platform_conversation_participant、platform_message、platform_conversation_read_state、enterprise_cooperation_relationship

## 1. 持久化身份

- `enterprise_membership` 增加可引用的唯一键 `(id, user_account_id, enterprise_id)`。
- `platform_conversation.initiator_membership_id`：非系统通知必须指向发起账号在发起企业的成员记录。
- `platform_conversation_participant`：会话参与企业台账，`(conversation_id, enterprise_id)` 唯一；新会话由触发器自动写入发起方/接收方，触发器同时拒绝非会话参与方写入。
- `platform_message.sender_membership_id`：用户消息必须指向发送账号在发送企业的成员记录；复合外键同时校验账号、企业。
- `platform_message(conversation_id, sender_enterprise_id)` → participant：用户消息的发送企业必须是会话参与方。
- `platform_conversation_read_state` 增加 `enterprise_id`、`membership_id`；复合外键要求账号属于该企业，且该企业是会话参与方。
- `enterprise_cooperation_relationship.accepted_by_membership_id`：接受人必须是接收企业的成员。
- `enterprise_cooperation_relationship(source_conversation_id, initiator_enterprise_id, recipient_enterprise_id)` → conversation：合作关系双方必须与源会话双方一致。

## 2. 写入入口矩阵

| 入口 | 服务层校验 | 数据库保障 |
|---|---|---|
| 创建会话 | active membership + 接收企业 platform 可见 | initiator membership FK；participant 自动种子触发器 |
| 回复消息 | active writer membership + 会话参与方 | sender membership FK；sender enterprise participant FK |
| 标记已读 | active membership + 会话参与方 | read_state membership FK；conversation participant FK |
| 接受/拒绝 | active writer membership + 接收企业 | cooperation acceptor membership FK；源会话双方复合 FK |

## 3. 身份与状态的边界

- 外键保证“成员记录存在且账号/企业匹配”，不保证该成员当前仍是 `active`。API 在每次写入时另行校验 `membership_status='active'`；直接 SQL/后台任务必须自行执行同等校验。
- 成员被撤销后，历史消息、已读状态、合作关系仍保留原成员身份，不做级联删除。
- 外键只保证会话双方身份一致，不保证会话类型与 `relationship_type` 的业务映射；该映射仍由 API 校验。
- 预检脚本必须在迁移前运行；任何非零计数都应先人工对账，不能静默删除或改写历史。
