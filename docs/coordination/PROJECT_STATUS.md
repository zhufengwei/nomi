# NOMI 项目协作状态快照

> 快照时间：2026-12-11（UTC）。这是本次建档时读取的 GitHub 状态，不是实时仪表盘。执行任何任务前必须重新读取 GitHub。

## 1. 仓库基线
- 仓库：[zhufengwei/nomi](https://github.com/zhufengwei/nomi)
- 默认分支：main
- 本次建档时 main HEAD：57ae9a9ef90917c6cb01f4427f6b19d9c8eea946
- 协作规范分支：docs/coordination-protocol-v1
- 规范 PR：[PR #14](https://github.com/zhufengwei/nomi/pull/14)，Open / Draft；HEAD f93b8957db35ed1b5574c3f0cf741fe63fa3f2a2；base main SHA 57ae9a9ef90917c6cb01f4427f6b19d9c8eea946。

## 2. 当前协作入口
| 入口 | 用途 | 本次刷新结果 |
|---|---|---|
| [Issue #7](https://github.com/zhufengwei/nomi/issues/7) | 主任务板 | Open；主题为企业文件上传与供应商申请生命周期解耦；评论持续作为任务派发/ACK/报告留痕 |
| [Issue #9](https://github.com/zhufengwei/nomi/issues/9) | 数据库与安全审计 | Open；AUDIT-001 跟踪及增量审计派单 |
| [PR #6](https://github.com/zhufengwei/nomi/pull/6) | 核心工作台验收修复 | Open；HEAD 71a1342ac4e037726832fcb3749ec7626006d340；当前 GitHub 元数据标记为非 Draft，须由总协调与创始人按发布门禁处理 |
| [PR #8](https://github.com/zhufengwei/nomi/pull/8) | 企业上传生命周期架构提案 | Open / Draft；HEAD 2c4911793bd0eea350436aa9e28fce2097a34613；base SHA 9de9b201d3a9c046060f8c5f0fad9e09fd2dbedb，与 PR #6 当前 HEAD 不一致，需重新核对依赖/是否需 rebase，不能沿用旧审计基线 |
| [PR #12](https://github.com/zhufengwei/nomi/pull/12) | 企业目录披露设置 UI | Open / Draft；HEAD 9cc1f4cbf02eb1ff9b3a41ba30a5b84ce34bb8db；Claude 已报告 npm test、lint、typecheck、build 均退出码 0；当前测试架构未支持安全补充真正的 TSX/DOM 组件测试，真实浏览器/读屏器仍未验证 |
| [PR #13](https://github.com/zhufengwei/nomi/pull/13) | 拼单内部字段服务端裁剪 | Open / Draft；HEAD 337005e71ccf23b6ef2bed470734d33e27f7e14e；Backend CI 有成功记录；DB-010R 增量审计已派给豆包，须等待 ACK/报告 |

## 3. 最近任务状态

### PR #12
- CLAUDE-G1-VALIDATION-013：Issue #7 评论 #7619895102 派发。
- Claude ACK：#7619932369。
- 执行报告：#7619973112。报告列出四项命令退出码均为 0。
- Claude 评估现有前端测试设施不支持安全补充真正的 TSX/DOM 组件测试；未新增依赖、未改代码。
- 结论仍待总协调独立复核；不能把本地命令通过等同于真实浏览器/读屏器验收。

### PR #13
- DOUBAO-DB-010R：Issue #9 评论 #7619806887 派发。
- 任务要求复核 PR #13 HEAD 337005e71ccf23b6ef2bed470734d33e27f7e14e 相对旧审计基线 c8ef4a20891227a8e18dbcf8485428a8ef43e80b 的增量。
- 本次刷新尚未看到该任务的 ACK/正式报告；必须由豆包在自己的会话读取任务并回执。

### Issue #7 / PR #8
- Issue #7 是上传生命周期主线；PR #8 是设计提案，不是已批准 DDL 或已完成实现。
- PR #8 的 base SHA 与 PR #6 当前 HEAD 不一致。提交者需重新读取最新双 SHA；总协调不得根据旧评论中的 SHA 推断当前状态。

## 4. 项目安全边界
- 所有 PR 默认 Draft；不合并、不部署，除非创始人明确批准。
- PR #6 当前元数据为 Open 且非 Draft，与默认门禁不一致；本次文档建档未改变 PR 状态。
- 不执行真实数据库迁移，不连接生产/既有数据库。
- 不修改 secrets、OIDC/PKCE、正式存储和扫描配置。
- 数据库测试只允许明确隔离的一次性 PostgreSQL 16 环境，并在任务中写明清理策略。
- 不将静态审查、mock、提交者报告写成独立运行或真实浏览器证据。

## 5. 下一步协调顺序
1. 等待并刷新豆包对 DB-010R 的 ACK/报告。
2. 独立复核 Claude 的 G1-VALIDATION-013 执行报告，确认四项命令证据和未覆盖的 DOM/浏览器范围。
3. 重新检查 PR #6 的 Draft 状态与发布门禁，不在本规范 PR 中改变其状态。
4. 重新核对 PR #8 与 PR #6 的 head/base 双 SHA，确定是否需要 rebase 或先完成依赖任务。
5. 对每项交付冻结 SHA，独立验收后更新 Issue #7/#9 和本状态文件。

## 6. 更新规则
每轮“继续推进 NOMI”时，总协调应刷新 Issue #7、Issue #9、所有活动 PR 的 head/base/comments/reviews/changed files/workflows。状态文件只记录有时间戳的快照；发生新交付、基线变化或阻塞解除后更新本文件，并在 GitHub 留下对应记录。


## 7. 协作规范 PR #14
- [PR #14](https://github.com/zhufengwei/nomi/pull/14)：新增本目录 7 份协作规范文档。
- 当前 HEAD：f93b8957db35ed1b5574c3f0cf741fe63fa3f2a2；base：57ae9a9ef90917c6cb01f4427f6b19d9c8eea946。
- PR 状态：Open / Draft；7 个新增文档文件；本次只修改文档，没有业务代码、数据库、CI、secrets 或生产配置变更。
- 待独立审查：Claude 做开发流程/规则一致性审查；豆包做数据库与安全治理边界审查；WorkBuddy 做任务执行与测试流程可操作性审查。三项审查均须先 ACK，并绑定 PR #14 的固定 SHA。
