# NOMI 项目协作状态快照

> 快照时间：**2026-12-11T12:33Z**。这是本次刷新读取的 GitHub 状态，不是实时仪表盘。执行任何任务前必须重新读取 GitHub；本文件与实时数据冲突时以 GitHub 为准。

## 1. 仓库基线

- 仓库：[zhufengwei/nomi](https://github.com/zhufengwei/nomi)
- 默认分支：main
- 本次快照 main HEAD：`57ae9a9ef90917c6cb01f4427f6b19d9c8eea946`
- 协作规范分支：`docs/coordination-protocol-v1`
- 规范 PR：[PR #14](https://github.com/zhufengwei/nomi/pull/14)，Open / Draft；审查基线 `54454c5e7bad239feaada43285a421617a0274c7`，base main `57ae9a9ef90917c6cb01f4427f6b19d9c8eea946`。

## 2. 当前协作入口

| 入口 | 用途 | 本次刷新结果（2026-12-11T12:33Z） |
|---|---|---|
| [Issue #7](https://github.com/zhufengwei/nomi/issues/7) | 主任务板 | Open；标题/正文是首个产品任务（企业文件上传与供应商申请解耦），评论时间线同时作为全局任务板；需置顶导航评论 |
| [Issue #9](https://github.com/zhufengwei/nomi/issues/9) | 数据库与安全审计 | Open；AUDIT-001 跟踪、DB-010R 验收与协作规范 DB/安全审查 |
| [PR #6](https://github.com/zhufengwei/nomi/pull/6) | 核心工作台验收修复 | Open / **Draft**（12:16Z 已由总协调转回 Draft）；HEAD `71a1342ac4e037726832fcb3749ec7626006d340` |
| [PR #8](https://github.com/zhufengwei/nomi/pull/8) | 企业上传生命周期架构提案 | Open / Draft；HEAD `2c4911793bd0eea350436aa9e28fce2097a34613`；base `9de9b201d3a9c046060f8c5f0fad9e09fd2dbedb`，与 PR #6 HEAD 不一致，不能沿用旧基线 |
| [PR #12](https://github.com/zhufengwei/nomi/pull/12) | 企业目录披露设置 UI | Open / Draft；HEAD `9cc1f4cbf02eb1ff9b3a41ba30a5b84ce34bb8db`；G1-VALIDATION-013 已 ACCEPTED（验证范围）；WorkBuddy 窄屏/键盘/可访问性验收进行中；该 base 无 Frontend CI run |
| [PR #13](https://github.com/zhufengwei/nomi/pull/13) | 拼单内部字段服务端裁剪 | Open / Draft；HEAD `337005e71ccf23b6ef2bed470734d33e27f7e14e`；DB-010R 增量验收 ACCEPTED WITH FOLLOW-UP；Backend CI 通过 |
| [PR #14](https://github.com/zhufengwei/nomi/pull/14) | 协作规范 v1 | Open / Draft；验收基线 `54454c5e...` 于 12:24Z 被 REJECTED（3 P1 + P2/P3）；CLAUDE-COORD-DOC-002 整改进行中，新 SHA 待生成 |

## 3. 最近任务状态

### PR #12

- CLAUDE-G1-VALIDATION-013：12:26Z 由总协调独立验收 **ACCEPTED（仅验证交付与 G1 修订范围）**；本地命令与 mock 浏览器证据按 SUBMITTER-REPORTED 采信，不升级为 CI/RUNTIME 独立证据。
- WORKBUDDY-G1-ACCESSIBILITY-014：12:27Z 派发，12:31Z ACK；WorkBuddy 正在独立执行桌面/窄屏/200% 缩放/键盘检查；读屏器若未安装标记 NOT RUN。
- 仍缺：目标 SHA 的 CI run、真实读屏器证据。PR #12 整体不作发布验收。

### PR #13

- CHATGPT-COORD-DB-010R：12:30Z 独立增量验收 **ACCEPTED WITH FOLLOW-UP**（仅测试隔离与清理增量）。
- 主要结论：清理已改为唯一 subject + provider；本地 `_test` 后缀不构成 disposable 证明；清理回归测试只证明 helper 删除键，不构成 API 级丢失响应窗口的完整复现。
- Follow-up（P2）：调整测试名称/说明或补充真实 API 失败窗口注入；本地执行增加更强的 disposable DB 显式标识。
- DOUBAO-DB-010R 不再重复执行；如豆包已开始，由总协调停止重复审查。

### PR #14

- 总协调静态验收：12:24Z **REJECTED（请求修改）**，见 PR #14 评论 #7620326138。
- 3 项 P1：任务类型最低证据矩阵；WAITING_REVIEW 状态与状态载体；TASK-ID/OWNER/REVIEWER 固定头字段与 ACK 引用派单 comment ID。
- P2/P3：最小必填字段与默认值、N/A 规则、CI NO RUN、安全边界与 Draft 例外、平铺评论 ACK、canonical 启动清单、Issue #7 导航等。
- CLAUDE-COORD-DOC-002：12:24Z 派发；Claude 已 ACK（工作树 `D:\nomi-coord-doc-14`），正在整改 7 份文档。
- WorkBuddy COORD-DOC-001：已交付只读审查报告；豆包 COORD-DOC-001：截至本次快照未见 ACK，仍待其独立审查。

### Issue #7 / PR #8

- Issue #7 是上传生命周期主线，同时作为主任务板；PR #8 是设计提案，不是已批准 DDL 或已完成实现。
- PR #8 的 base SHA 与 PR #6 当前 HEAD 不一致；提交者需重新读取最新双 SHA，不能沿用旧审计基线。

## 4. 项目安全边界

- 所有 PR 默认 Draft；未经创始人明确批准，不合并、不部署、不改变 Draft 状态。
- 不执行真实数据库迁移，不连接生产/既有数据库。
- 不修改 secrets、OIDC/PKCE、正式存储和扫描配置；不产生付费资源。
- 不对正式客户数据执行变更、删除或覆盖；不做不可逆数据处理。
- 数据库测试只允许明确隔离的一次性 PostgreSQL 16 环境，并写明清理策略。
- 不将静态审查、mock、提交者报告写成独立运行或真实浏览器证据。

## 5. 下一步协调顺序

1. 完成 CLAUDE-COORD-DOC-002 文档整改并提交新 SHA；WorkBuddy 按新 SHA 做 P1/P2 只读增量复核。
2. 等待豆包 COORD-DOC-001 的 ACK/报告；修订后的新 SHA 仍需其增量复核。
3. 等待 WorkBuddy G1-ACCESSIBILITY-014 的 PR #12 窄屏/键盘/可访问性证据。
4. 重新核对 PR #8 与 PR #6 的 head/base 双 SHA，确定是否需要 rebase。
5. 对每项交付冻结 SHA，独立验收后更新 Issue #7/#9 与本状态文件。

## 6. 更新规则

每轮“继续推进 NOMI”时，总协调应刷新 Issue #7、Issue #9、所有活动 PR 的 head/base/comments/reviews/changed files/workflows。本文件只记录带 UTC 时间戳的快照；发生新交付、基线变化或阻塞解除后更新，并在 GitHub 留下对应记录。

## 7. 协作规范 PR #14

- [PR #14](https://github.com/zhufengwei/nomi/pull/14)：新增本目录 7 份协作规范文档。
- 当前审查基线 HEAD：`54454c5e7bad239feaada43285a421617a0274c7`；base：`57ae9a9ef90917c6cb01f4427f6b19d9c8eea946`。
- PR 状态：Open / Draft；仅文档变更，无业务代码、数据库、CI、secrets 或生产配置变更。
- 审查进度：Claude（开发流程/规则一致性）已交付并被退回整改；WorkBuddy（执行与测试可操作性）已交付；豆包（DB/安全治理）待 ACK/报告。新提交必须形成新 SHA 并重新独立验收。
