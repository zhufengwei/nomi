# NOMI 共享任务队列

> 状态必须基于证据更新。V1 初始队列只登记协作接入，不代表业务开发已开始。

| ID | 任务 | 状态 | 负责人 | 范围 | 验收证据 |
|---|---|---|---|---|---|
| TEAM-001 | Claude 只读检查当前 NOMI 工作区并回报状态 | READY | Claude | 只读；不切分支、不改文件 | 路径、分支、HEAD、git status、diff stat、测试状态 |
| TEAM-002 | 评估 GitHub 双向消息通道是否可用 | READY | ChatGPT + Claude | Issue/PR 评论读写权限 | 双方各成功发布并读取一条测试消息 |
| TEAM-003 | 制定安全隔离方案，保护当前未提交变更 | PROPOSED | Claude | 只读评估 worktree/分支 | 风险说明与建议命令，不执行切换 |
| TEAM-004 | 评估远程 MCP 通信中枢 | PROPOSED | ChatGPT | 架构与权限设计 | 技术方案、权限边界、部署成本和限制 |

## 领取规则
领取任务前先在专用协作 PR 评论中声明：CLAIM TEAM-xxx、负责人、当前 HEAD、涉及文件。若有冲突先停止并协调。

## 释放规则
完成或阻塞时评论：RELEASE TEAM-xxx 或 BLOCKED TEAM-xxx，附证据和后续建议。
