# NOMI 多智能体协作手册

本目录定义 NOMI 项目的团队职责、任务派发、交付验收和当前协作状态。所有执行智能体必须先阅读本手册，再认领或执行任务。

> 版本：v1.1.4（2026-12-11）。PR #14 合并前，按当前派单指定的 PR #14 SHA 读取本目录；派单未指定时读取 PR #14 实时 HEAD 并在 ACK 记录该 SHA；合并后从 `main` 读取。

## 文件导航
- [TEAM_ROLES.md](./TEAM_ROLES.md)：团队角色、责任边界与禁止事项。
- [TASK_PROTOCOL.md](./TASK_PROTOCOL.md)：任务编号、派单、ACK、基线冻结、状态流转与交付回执。
- [ACCEPTANCE_STANDARD.md](./ACCEPTANCE_STANDARD.md)：独立验收、证据等级、任务类型最低证据矩阵、安全边界和通过条件。
- [PROJECT_STATUS.md](./PROJECT_STATUS.md)：截至 2026-12-11 的 GitHub 状态快照；文件级快照时间与关键条目时间，动态状态以 GitHub 最新数据为准。
- [DECISION_LOG.md](./DECISION_LOG.md)：协作治理决策记录；需要追溯治理决定时阅读。
- [AGENT_STARTUP_PROMPTS.md](./AGENT_STARTUP_PROMPTS.md)：唯一的 canonical 启动检查清单与各角色固定提示词；其他文档引用它，不再重复维护。

## 唯一事实来源
- GitHub 仓库：[zhufengwei/nomi](https://github.com/zhufengwei/nomi)
- Issue #7：主任务板、任务派发、ACK、执行报告和回执。
- Issue #9：数据库与安全审计增量任务和报告。
- PR Conversation：对应代码交付、变更说明和复核记录。
- 本目录：协作规则与阶段状态快照，不替代任务评论、代码、CI 或 PR 证据。

## 主任务板导航
本 README 是长期导航入口。Issue #7 的标题与正文是首个产品任务（企业上传与供应商申请解耦），其评论时间线同时作为全局主任务板；GitHub 评论不支持置顶，不得要求“置顶导航评论”，也不得为此覆盖 Issue #7 产品正文。查找任务时，以最新且 `OWNER` 与当前智能体匹配的 `TASK-ID` 派单为准；不得仅按最新 `TASK-ID` 误接他人任务。

本手册是协作治理文件，不授权任何人合并 PR、部署、执行真实数据库迁移、修改生产配置或 secrets。PR 默认保持 Draft，只有创始人明确批准后才能改变状态或合并。
