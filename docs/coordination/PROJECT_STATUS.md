# NOMI 项目协作状态快照

> 快照时间：**2026-12-11T14:22Z**。这是本次刷新读取的 GitHub 状态，不是实时仪表盘。执行任何任务前必须重新读取 GitHub；本文件与实时数据冲突时以 GitHub 为准。早于本时间的快照（含 13:04Z、13:18Z、14:06Z 三版）均为历史快照，不得当作当前状态引用。

## 1. 仓库基线

- 仓库：[zhufengwei/nomi](https://github.com/zhufengwei/nomi)
- 默认分支：main
- 本次快照 main HEAD：`57ae9a9ef90917c6cb01f4427f6b19d9c8eea946`
- 协作规范分支：`docs/coordination-protocol-v1`
- 规范 PR：[PR #14](https://github.com/zhufengwei/nomi/pull/14)，Open / Draft；base main `57ae9a9ef90917c6cb01f4427f6b19d9c8eea946`。

## 2. 当前协作入口

| 入口 | 用途 | 本次刷新结果（2026-12-11T14:22Z） |
|---|---|---|
| [Issue #7](https://github.com/zhufengwei/nomi/issues/7) | 主任务板 | Open；标题/正文是首个产品任务，评论时间线同时作为全局任务板；README 为导航入口，GitHub 评论不支持置顶 |
| [Issue #9](https://github.com/zhufengwei/nomi/issues/9) | 数据库与安全审计 | Open；AUDIT-001、DB-010R 跟进与协作规范 DB/安全审查 |
| [PR #6](https://github.com/zhufengwei/nomi/pull/6) | 核心工作台验收修复 | Open / Draft；HEAD `71a1342ac4e037726832fcb3749ec7626006d340` |
| [PR #8](https://github.com/zhufengwei/nomi/pull/8) | 企业上传生命周期架构提案 | Open / Draft；HEAD `2c4911793bd0eea350436aa9e28fce2097a34613`；base `9de9b201d3a9c046060f8c5f0fad9e09fd2dbedb`，与 PR #6 HEAD 不一致 |
| [PR #12](https://github.com/zhufengwei/nomi/pull/12) | 企业目录披露设置 UI | Open / Draft；HEAD `b5efb5b5b0f48ed35bf75d653b6e743309c38971`；D-03/D-06 已交付；WorkBuddy 复测报告 13:24Z 提交，总协调 13:46Z **ACCEPTED**（仅限该窄范围复测）；该 base 无 Frontend CI run |
| [PR #13](https://github.com/zhufengwei/nomi/pull/13) | 拼单内部字段服务端裁剪 | Open / Draft；HEAD `aad93472ab4866d2a20a4d8b1d6ae4d6ce25f959`；P3 加固已交付，Backend CI 双绿，待豆包增量审计；workflow 修改授权已事后补记 |
| [PR #14](https://github.com/zhufengwei/nomi/pull/14) | 协作规范 v1 | Open / Draft；最近交付与验收状态见 §7 |

## 3. 最近任务状态

### PR #12

- CLAUDE-G1-VALIDATION-013：已 ACCEPTED（仅验证交付与 G1 修订范围）。
- WORKBUDDY-G1-ACCESSIBILITY-014：已 ACCEPTED（仅独立浏览器/响应式/键盘任务）；读屏器、真实后端/DB/OIDC、真实 200%/400% 缩放 NOT RUN。
- CLAUDE-G1-A11Y-FOLLOWUP-015：12:56Z 交付；D-03 说明文字改为 `#595959`（白底 7:1），D-06 403 文案修正。
- WORKBUDDY-G1-A11Y-RETEST-016：13:24Z 提交复测报告，D-03/D-06 在真实渲染 DOM + mock API 下均 PASS；13:46Z 总协调验收 **ACCEPTED**（仅该指定 SHA 的窄范围只读复测，不代表 PR #12 整体通过）。读屏器、真实后端/DB/OIDC、缩放/深色模式 NOT RUN。
- 仍缺：目标 SHA 的 CI run、真实读屏器证据；既有观察项（403 description 文案、200+null body 健壮性）未纳入本任务，未修复；PR #12 整体不作发布验收。

### PR #13

- DB-010R 增量验收：ACCEPTED WITH FOLLOW-UPS（仅测试隔离与清理增量）。
- CLAUDE-DB-010R-FOLLOWUP-001：已交付；清理测试明确为 subject/provider 清理键回归；新增 `NOMI_TEST_DATABASE_DISPOSABLE`（值须等于测试数据库名）与 GitHub Actions 组合信号；目标 5 passed、全量 130 passed。
- DOUBAO-DB-010R-FOLLOWUP-REVIEW-002：豆包报告已提交；总协调 13:15Z 独立验收 **ACCEPTED WITH FOLLOW-UPS**，并派发 `CLAUDE-DB-010R-P3-HARDENING-002` 处理 P3。
- CLAUDE-DB-010R-P3-HARDENING-002：13:34Z 首版交付 `9a60c6f2ef59dfb9928768fbb6e786e8080d7cbd`；13:58Z 按总协调静态观察补全直连写库回查，交付 `aad93472ab4866d2a20a4d8b1d6ae4d6ce25f959`（5/5 写块回查），Backend CI 双绿；待豆包增量审计。
- 流程偏差：workflow 修改先实施后补记录（授权来自 founder 会话批准，13:55Z 在 PR #13 事后补记 `#7622693001`）；定性为记录滞后，非无授权实施。
- Backend CI：当前 HEAD `aad93472ab4866d2a20a4d8b1d6ae4d6ce25f959` 的 PR/push 两个 run 均 pass。

### PR #14

- `CLAUDE-COORD-DOC-004` 已交付并进入 WAITING_REVIEW；该 PR 的交付 SHA 时间线仅在 §7 维护，本段不重复记录。
- 第三轮只读复核（对象 `49f25c2287d3a9c4aa731c8264b5bae656178857`，时间线见 §7）：P2-1/P2-2/P2-3 确认闭合；另列 5 条 P3——快照自洽与当前交付缺失、模板状态行为组合值、状态行写法未规范化、README 快照描述不符、Issue #7 任务措辞不一致。
- 14:21Z ChatGPT 对 R4（`ad26cb6ba135a906388e510d1f532560142c389d`）独立验收 **ACCEPTED WITH FOLLOW-UPS**：5 项 P3 修正通过，仅保留状态行 Markdown 解析 1 项 P3 follow-up；补充观察同时给出 4 条 P4（§3 交叉引用、时间戳取整、短 SHA、快照滞后定位方式）。
- 本修订处理该 follow-up 与 4 条 P4；对 R4 SHA 的验收结论不外推到本修订。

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

1. 豆包对 PR #13 `aad93472ab4866d2a20a4d8b1d6ae4d6ce25f959` 做增量安全审计；ChatGPT 独立验收 `CLAUDE-DB-010R-P3-HARDENING-002`。
2. ChatGPT 对 PR #14 本轮修订做独立验收（状态机 P2 已闭合，本轮修 P3）。
3. PR #12 的 D-03/D-06 窄范围复测已 ACCEPTED；PR #12 整体验收与既有观察项是否另行派单，由总协调决定。
4. 重新核对 PR #8 与 PR #6 的 head/base 双 SHA，确定是否需要 rebase。
5. 对每项交付冻结 SHA，独立验收后更新 Issue #7/#9 与本状态文件。

## 6. 更新规则

每轮“继续推进 NOMI”时，总协调应刷新 Issue #7、Issue #9、所有活动 PR 的 head/base/comments/reviews/changed files/workflows。本文件只记录带 UTC 时间戳的快照；发生新交付、基线变化或阻塞解除后更新，并在 GitHub 留下对应记录。

快照无法在提交内容中写入自身 SHA：每次交付时，新 SHA 与交付时间必须写进该 PR 的交付评论；本文件 §7 在下一次修订时回填该 SHA，并把上一版降为历史。任何读者以 PR 最新交付评论的 SHA 为当前交付，而不是按快照文字猜测。

## 7. 协作规范 PR #14

- [PR #14](https://github.com/zhufengwei/nomi/pull/14)：新增本目录 7 份协作规范文档；Open / Draft，仅文档变更。
- 历史交付（由旧到新）：
  - `52c2427f5575ec8b434dbfd6ccd52a090ead9f47`：2026-12-11T12:36Z 交付并进入 WAITING_REVIEW，12:56Z 被 REJECTED。
  - `64dac982c0706225182d41655e3ce519dd750ee3`：13:05Z 交付并进入 WAITING_REVIEW，13:15Z 第二轮 REJECTED（状态枚举/模板冲突）。
  - `49f25c2287d3a9c4aa731c8264b5bae656178857`：13:18Z 交付并进入 WAITING_REVIEW；第三轮只读复核确认 P2 闭合、列 5 条 P3。
  - `ad26cb6ba135a906388e510d1f532560142c389d`：14:07Z 交付（P3 修正）；14:20Z 补充静态观察判 4 项 CLOSED、状态行解析 PARTIAL；14:21Z ChatGPT 独立验收 **ACCEPTED WITH FOLLOW-UPS**（仅状态行解析 1 项 P3）。
- 当前交付：本修订（状态行解析 follow-up 与 P4 修正）的 SHA 与交付时间以 PR #14 最新交付评论为准，按 §6 规则在下一次修订时回填至本列表。
- 定位当前交付的方法：读取 PR #14 Conversation 中最新一条带独立 `状态:` 行、且 `OWNER` 为 `Claude` 的交付报告评论，以其 `新 HEAD`/`HEAD SHA` 字段为准；不要按本文件文字猜测。
- 本文件仅在 §7 记录该 PR 的交付 SHA 时间线，其他段落不重复维护，避免 SHA 漂移。
