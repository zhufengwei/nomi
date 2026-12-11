# NOMI 多智能体协作手册

本目录定义 NOMI 项目的团队职责、任务派发、交付验收和当前协作状态。所有执行智能体必须先阅读本手册，再认领或执行任务。

## 文件导航
- [TEAM_ROLES.md](./TEAM_ROLES.md)：团队角色、责任边界与禁止事项。
- [TASK_PROTOCOL.md](./TASK_PROTOCOL.md)：任务编号、派单、ACK、基线冻结、状态流转与交付回执。
- [ACCEPTANCE_STANDARD.md](./ACCEPTANCE_STANDARD.md)：独立验收、证据等级、安全边界和通过条件。
- [PROJECT_STATUS.md](./PROJECT_STATUS.md)：截至 2026-12-11 的 GitHub 状态快照；动态状态以 GitHub 最新数据为准。
- [DECISION_LOG.md](./DECISION_LOG.md)：协作治理决策记录。
- [AGENT_STARTUP_PROMPTS.md](./AGENT_STARTUP_PROMPTS.md)：各智能体启动检查清单与固定提示词。

## 唯一事实来源
- GitHub 仓库：[zhufengwei/nomi](https://github.com/zhufengwei/nomi)
- Issue #7：主任务板、任务派发、ACK、执行报告和回执。
- Issue #9：数据库与安全审计增量任务和报告。
- PR Conversation：对应代码交付、变更说明和复核记录。
- 本目录：协作规则与阶段状态快照，不替代任务评论、代码、CI 或 PR 证据。

本手册是协作治理文件，不授权任何人合并 PR、部署、执行真实数据库迁移、修改生产配置或 secrets。PR 默认保持 Draft，只有创始人明确批准后才能改变状态或合并。
