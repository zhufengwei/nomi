# NOMI 任务派发与协作协议

## 1. 任务唯一事实来源
- Issue #7：主任务板，记录需求、任务派发、ACK、执行报告、协调决策和回执。
- Issue #9：数据库/安全审计专项任务、审计报告和增量复核。
- 对应 PR：实现交付、代码评论、review、CI 和文件变更证据。
- 不以聊天窗口、口头转述或本地临时文件替代 GitHub 正式留痕。

Issue #7 的标题与正文是首个产品任务（企业上传与供应商申请解耦），其评论时间线同时作为全局主任务板。`README.md` 是长期导航入口；GitHub 评论不支持置顶，不得要求“置顶导航评论”。查找任务时，以最新且 `OWNER` 与当前智能体匹配的 `TASK-ID` 派单为准；同名或他人的 `TASK-ID` 不得误认领。

GitHub Issue/PR 评论是平铺时间线，不存在“回复某条评论”的嵌套线程。ACK、报告和验收评论均以新评论发布，并在正文引用原派单评论编号。

GitHub 评论不保证实时唤醒 Claude Code、豆包或 WorkBuddy 会话。派单后必须由执行者在其自己的会话读取任务并 ACK；没有 ACK 就是未认领。不得宣称评论已自动送达。

## 2. 派单格式：固定头字段 + 最小必填字段

### 2.1 固定头字段（每份派单的前四行，不可省略）

~~~text
TASK-ID:
OWNER:
REVIEWER:
状态:
~~~

- `TASK-ID` 全局唯一；ACK、报告和验收必须原样引用。
- `OWNER` 是唯一主要负责人。
- `REVIEWER` 是独立验收人，不得与 `OWNER` 相同。默认 `REVIEWER: ChatGPT`；若派单未显式指定，必须写出该默认值（不得留空），并由 ACK 确认。若 `OWNER` 为 ChatGPT，则由创始人或另一名非实现者验收。
- `状态` 使用 §3 的枚举值；派单时默认 `READY`。

### 2.2 最小必填字段

~~~text
任务标题:
任务目标:
任务来源 / 关联 Issue / PR:
固定基线:
  - repository:
  - branch:
  - head SHA（完整 40 位）:
  - base branch / base SHA（完整 40 位）:
允许修改范围:
禁止修改范围:
交付位置:
验收标准:
安全边界:
~~~

### 2.3 按需字段与默认值

- `执行工作树`：如适用；只读审计或无工作树的任务写 `N/A`。
- `依赖任务`：无则写 `N/A`。
- `预计交付内容/时间`：可选。
- 涉及多个 PR 或多个基线时，逐个列出完整 SHA，不得只写短 SHA；无 PR 的审计任务写“被审对象 + 固定 SHA”。

固定头字段缺失、`OWNER`/`REVIEWER` 相同或无明确允许范围的任务，执行者应在 ACK 中报告并等待补齐，不得自行推断。

### 2.4 最小派单示例

~~~text
TASK-ID: CLAUDE-EXAMPLE-001
OWNER: Claude
REVIEWER: ChatGPT
状态: READY

任务标题: 示例：更新协作文档链接
任务目标: 修正 README 中的失效链接
任务来源 / 关联 Issue / PR: Issue #7 评论 #<comment-id>；PR #<number>
固定基线:
  - repository: zhufengwei/nomi
  - branch: docs/example
  - head SHA（完整 40 位）: 57ae9a9ef90917c6cb01f4427f6b19d9c8eea946
  - base branch / base SHA（完整 40 位）: main / 57ae9a9ef90917c6cb01f4427f6b19d9c8eea946
允许修改范围: docs/coordination/README.md
禁止修改范围: 应用代码、数据库、CI、secrets；不得合并或部署
交付位置: PR Conversation + Issue #7 回执
验收标准: 链接可解析；无其他文件变更
安全边界: 只读事实来源；不改生产配置
执行工作树: D:\nomi-example（只读/无工作树填 N/A）
依赖任务: N/A
~~~

## 3. 状态机

1. **READY / 已派发**：任务完整写入 GitHub，尚未收到有效 ACK。
2. **ACKNOWLEDGED / 已认领**：执行者确认 TASK-ID、OWNER、REVIEWER、工作树（如适用）、HEAD/base SHA 和边界。
3. **IN_PROGRESS / 执行中**：已认领并开始工作。
4. **WAITING_REVIEW / 等待独立验收**：执行者已提交交付物和报告，SHA 已冻结，等待 `REVIEWER` 复核。进入条件：报告已贴出；有 PR 的任务提供完整新 HEAD/base SHA，无 PR 的只读审计任务提供被审对象与固定 SHA。退出条件：`REVIEWER` 给出 ACCEPTED、ACCEPTED WITH FOLLOW-UPS、REJECTED 或 BLOCKED。
5. **ACCEPTED / 已验收**：独立验收人根据证据明确通过，且无登记后续项。
6. **ACCEPTED WITH FOLLOW-UPS / 带后续项验收**：核心范围通过，存在明确登记、不阻断当前范围的后续项；后续项必须另行派单或登记。
7. **REJECTED / 退回**：存在必须修复的问题，回到原负责人处理。
8. **BLOCKED / 阻塞**：依赖、授权、环境或证据缺失，暂不能推进；必须写明阻塞原因和解除条件。

**唯一状态载体**：ACK、报告和验收评论必须包含独立的 `状态: <上述枚举值>` 行（半角冒号）；同一任务以时间最新的带 `状态:` 字段的评论为准。状态字段只能取上述正式枚举值；`SUBMITTED` 仅可作为报告叙述性标签，不得作为状态字段值。旧版 `REVIEW` 等同于 `WAITING_REVIEW`。状态行允许前置列表符号（`-`、`*`）和 Markdown 强调：解析时先删除该行内全部 `*` 字符，再去掉行首列表符号与空白，要求剩余内容**恰好**为 `状态: <枚举值>`（冒号后一个空格加枚举值，行尾无其他内容）。状态不得与 `OWNER`、`REVIEWER` 等字段写在同一行，也不得从普通正文中识别状态：只有整行（剥离列表符号与 `*` 后）恰好等于 `状态: <枚举值>` 才算状态行。允许的样例（解析结果一致）：`状态: ACKNOWLEDGED`、`- 状态: WAITING_REVIEW`、`- **状态:** WAITING_REVIEW`、`**状态: ACCEPTED WITH FOLLOW-UPS**`（整行加粗允许，剥离后等于 `状态: ACCEPTED WITH FOLLOW-UPS`）。必须拒绝的样例：`- **OWNER:** Claude  **状态: ACKNOWLEDGED**`（状态未独占一行）以及任何含其他文字的正文行。

没有 ACK 不得写成 IN_PROGRESS；没有正式报告不得写成 WAITING_REVIEW；没有独立验收不得写成 ACCEPTED 或 ACCEPTED WITH FOLLOW-UPS。状态字段缺失的评论不改变任务状态。

## 4. ACK 格式

ACK 以任务所在 Issue/PR 的**新评论**发布，不得写成“在派单评论下回复”。

~~~text
ACK — <TASK-ID>
引用派单: <原派单评论 ID 或 URL>
OWNER:
REVIEWER:
执行工作树: <绝对路径；只读/无工作树写 N/A>
分支: <branch；无 PR 写 N/A>
当前 HEAD SHA: <完整 40 位；无 PR 写被审对象与固定 SHA>
PR base branch / SHA: <完整 SHA；无 PR 写 N/A>
与派单基线是否一致:
工作范围确认:
禁止事项确认:
状态: ACKNOWLEDGED
预计交付内容:
~~~

- 只读审计任务必须写“被审对象 + 固定 SHA”，不能为了填满模板而虚构 PR/工作树。
- 如果 SHA 漂移、任务范围内工作树不干净、分支不匹配或文件范围冲突，必须停止并报告；与本任务无关的既有改动应报告并避让，不得覆盖。
- 不能在旧基线上继续提交。

## 5. 并行与文件隔离
- 一个开发任务对应一个负责人、一个独立分支/工作树。
- 一个审计任务对应一个独立审计人，原则上只读。
- 一个测试任务明确环境、数据隔离、命令、执行权限和清理责任。
- 不同开发者不得并行写同一分支。
- 不同任务如需修改同一文件，先由总协调排序，不能靠最后覆盖解决冲突。
- 工作树存在与本任务无关的既有改动时，报告并避让，不得覆盖；仅当任务范围内文件存在冲突改动时停止。
- PR 提交后记录新的完整 HEAD SHA；该 SHA 是本轮交付的冻结基线。
- 基线变化后，旧审计结论不自动延伸到新 SHA。实现、契约或测试断言的变更必须重新 ACK 并做增量复核；仅补充证据、注释或无行为变化的文案时，可发补充回执并注明新 SHA，由验收人决定是否需要重新 ACK。

## 6. 交付报告格式

~~~text
TASK-ID:
OWNER:
REVIEWER:
状态: WAITING_REVIEW
任务类型:
执行人:
PR / 分支: <无 PR 写 N/A>
HEAD SHA: <完整 40 位；无 PR 写被审对象与固定 SHA>
base branch / SHA: <完整 SHA；无 PR 写 N/A>
实际变更文件:
执行命令:
每条命令退出码:
测试数量与结果:
CI workflow / run / job: <链接；该 SHA 无 workflow run 时写 NO RUN>
证据等级：按 ACCEPTANCE_STANDARD.md §2，并列出任务类型对应的最低证据
未运行项目（NOT RUN）:
已知问题与残余风险:
超出范围事项（如有）:
安全边界确认:
~~~

报告必须贴到任务指定 Issue 或 PR Conversation。若没有发现问题，也必须列出实际检查范围和证据；不能只写“完成”。

模板的状态行是单一枚举值，可直接复制；任务被阻塞时把该行整行替换为 `状态: BLOCKED`，不要写成 `WAITING_REVIEW / BLOCKED` 组合。

## 7. 基线变化与任务转派
- 每次开始、提交前、验收前重新读取 GitHub 最新 SHA。
- PR base 更新或 head 漂移，必须更新任务基线；实现/契约/测试断言变化需重新 ACK，仅证据补充可发补充回执（见 §5）。
- 任务转派必须留下原负责人停止工作的回执、新负责人 ACK 和新的基线。
- 审计发现的问题回交原实现负责人；除非总协调明确拆分新任务，不允许审计者直接改代码。

## 8. 启动检查与每轮刷新

每个智能体的 canonical 启动检查清单见 `AGENT_STARTUP_PROMPTS.md`「所有智能体通用启动检查」，本节不再重复维护。

### 总协调每轮
1. 刷新 Issue #7、Issue #9。
2. 刷新所有活动 PR 的 head/base、评论、review、changed files 和 CI。
3. 检查 ACK、报告、阻塞和 SHA 漂移。
4. 独立验收已交付任务。
5. 更新项目状态并派发下一轮任务。
6. 不得把 GitHub 通知机制描述成保证实时送达智能体会话的推送系统。

## 9. 不允许默认执行的操作
不合并 PR、不部署、不执行真实数据库迁移、不连接生产数据库、不修改 production secrets/OIDC/正式云资源、不产生付费资源、不对正式客户数据执行变更/删除/覆盖、不做不可逆数据处理。任何例外都需要创始人单独明确授权。
