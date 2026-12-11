# NOMI 项目协作状态快照

> 快照时间：**2026-12-11T13:18Z**。这是本次刷新读取的 GitHub 状态，不是实时仪表盘。执行任何任务前必须重新读取 GitHub；本文件与实时数据冲突时以 GitHub 为准。

## 1. 仓库基线

- 仓库：[zhufengwei/nomi](https://github.com/zhufengwei/nomi)
- 默认分支：main
- 本次快照 main HEAD：`57ae9a9ef90917c6cb01f4427f6b19d9c8eea946`
- 协作规范分支：`docs/coordination-protocol-v1`
- 规范 PR：[PR #14](https://github.com/zhufengwei/nomi/pull/14)，Open / Draft；base main `57ae9a9ef90917c6cb01f4427f6b19d9c8eea946`。

## 2. 当前协作入口

| 入口 | 用途 | 本次刷新结果（2026-12-11T13:04Z） |
|---|---|---|
| [Issue #7](https://github.com/zhufengwei/nomi/issues/7) | 主任务板 | Open；标题/正文是首个产品任务，评论时间线同时作为全局任务板；README 为导航入口，GitHub 评论不支持置顶 |
| [Issue #9](https://github.com/zhufengwei/nomi/issues/9) | 数据库与安全审计 | Open；AUDIT-001、DB-010R 跟进与协作规范 DB/安全审查 |
| [PR #6](https://github.com/zhufengwei/nomi/pull/6) | 核心工作台验收修复 | Open / Draft；HEAD `71a1342ac4e037726832fcb3749ec7626006d340` |
| [PR #8](https://github.com/zhufengwei/nomi/pull/8) | 企业上传生命周期架构提案 | Open / Draft；HEAD `2c4911793bd0eea350436aa9e28fce2097a34613`；base `9de9b201d3a9c046060f8c5f0fad9e09fd2dbedb`，与 PR #6 HEAD 不一致 |
| [PR #12](https://github.com/zhufengwei/nomi/pull/12) | 企业目录披露设置 UI | Open / Draft；HEAD `b5efb5b5b0f48ed35bf75d653b6e743309c38971`；D-03/D-06 已交付，待 WorkBuddy 窄范围复测；该 base 无 Frontend CI run |
| [PR #13](https://github.com/zhufengwei/nomi/pull/13) | 拼单内部字段服务端裁剪 | Open / Draft；HEAD `e6d8ab300a047463844c5e665abb4a82864b15fc`；DB-010R follow-up 已交付，Backend CI 通过，待豆包增量复核 |
| [PR #14](https://github.com/zhufengwei/nomi/pull/14) | 协作规范 v1 | Open / Draft；最近交付与验收状态见 §7 |

## 3. 最近任务状态

### PR #12

- CLAUDE-G1-VALIDATION-013：已 ACCEPTED（仅验证交付与 G1 修订范围）。
- WORKBUDDY-G1-ACCESSIBILITY-014：已 ACCEPTED（仅独立浏览器/响应式/键盘任务）；读屏器、真实后端/DB/OIDC、真实 200%/400% 缩放 NOT RUN。
- CLAUDE-G1-A11Y-FOLLOWUP-015：12:56Z 交付；D-03 说明文字改为 `#595959`（白底 7:1），D-06 403 文案修正；等待 WorkBuddy 窄范围复测。
- 仍缺：目标 SHA 的 CI run、真实读屏器证据；PR #12 整体不作发布验收。

### PR #13

- DB-010R 增量验收：ACCEPTED WITH FOLLOW-UPS（仅测试隔离与清理增量）。
- CLAUDE-DB-010R-FOLLOWUP-001：已交付；清理测试明确为 subject/provider 清理键回归；新增 `NOMI_TEST_DATABASE_DISPOSABLE`（值须等于测试数据库名）与 GitHub Actions 组合信号；目标 5 passed、全量 130 passed。
- DOUBAO-DB-010R-FOLLOWUP-REVIEW-002：豆包报告已提交；总协调 13:15Z 独立验收 **ACCEPTED WITH FOLLOW-UPS**，并派发 `CLAUDE-DB-010R-P3-HARDENING-002` 处理 P3。
- Backend CI：当前 HEAD 两个 backend check 均 pass。

### PR #14

- 13:05Z 交付 `64dac982...` 并进入 WAITING_REVIEW；13:15Z 总协调第二轮独立验收 **REJECTED — 请求小修**：状态机枚举遗漏 `ACCEPTED WITH FOLLOW-UPS`，报告模板状态字段与枚举冲突；另需刷新本快照。
- `CLAUDE-COORD-DOC-004` 已派发，Claude 正在修正状态枚举/模板并更新快照。
- WorkBuddy 与豆包已对上一 SHA 做只读复核；其结论不外推到新 SHA。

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

1. 完成 CLAUDE-COORD-DOC-004（状态枚举/模板修正与本快照刷新），提交新 SHA；WorkBuddy 对新 SHA 做 P2/P3 只读增量复核。
2. 完成 CLAUDE-DB-010R-P3-HARDENING-002；豆包对新 SHA 做增量安全复核。
3. 等待 WorkBuddy 对 PR #12 新 SHA 的 D-03/D-06 窄范围复测。
4. 重新核对 PR #8 与 PR #6 的 head/base 双 SHA，确定是否需要 rebase。
5. 对每项交付冻结 SHA，独立验收后更新 Issue #7/#9 与本状态文件。

## 6. 更新规则

每轮“继续推进 NOMI”时，总协调应刷新 Issue #7、Issue #9、所有活动 PR 的 head/base/comments/reviews/changed files/workflows。本文件只记录带 UTC 时间戳的快照；发生新交付、基线变化或阻塞解除后更新，并在 GitHub 留下对应记录。

## 7. 协作规范 PR #14

- [PR #14](https://github.com/zhufengwei/nomi/pull/14)：新增本目录 7 份协作规范文档；Open / Draft，仅文档变更。
- 历史交付：`52c2427f5575ec8b434dbfd6ccd52a090ead9f47` 于 2026-12-11T12:36Z 交付并进入 WAITING_REVIEW，12:56Z 被 REJECTED。
- 当前交付 SHA：`64dac982c0706225182d41655e3ce519dd750ee3`，于 **2026-12-11T13:05Z** 提交并进入 WAITING_REVIEW；13:15Z 第二轮验收 REJECTED（状态枚举/模板冲突）。
- `CLAUDE-COORD-DOC-004` 整改进行中；新 SHA 产生后需重新独立验收。
- 本文件仅在 §7 记录该 PR 的交付 SHA 时间线，其他段落不重复维护，避免 SHA 漂移。
