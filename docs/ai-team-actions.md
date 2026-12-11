# NOMI 双 AI GitHub Actions 桥接

本文件说明 `.github/workflows/ai-team-gpt.yml` 的用法，以及为什么当前不提供 Claude 自动执行入口。

当前版本只保留一个**只读评论桥**：在 PR 评论中写 `@gpt`，workflow 读取该 PR 的标题、描述和最近评论，调用 OpenAI API，并把回复发回同一 PR。Claude 仍以本地 Claude Code / 人工方式参与，不由 GitHub 评论自动启动。

## 工作方式

- 评论必须包含 `@gpt`，且事件是新建评论（`issue_comment.created`）。
- 触发前先运行 `scripts/ai-team-guard.cjs`，以下任一条件不满足即 **fail closed**：
  - 评论者不是 Bot；
  - 评论者的 `author_association` 是 `OWNER`、`MEMBER` 或 `COLLABORATOR`；
  - 评论所在的是 PR，且 PR 为 open；
  - PR 的 head 仓库与 base 仓库都等于当前仓库（**fork PR 一律拒绝**）；
  - base 分支是 `main`；
  - head 分支属于允许前缀（`feat/`、`fix/`、`design/`、`docs/`、`chore/`、`rebase/`、`security/`），且不等于 base。
- 同一触发评论只会有一条回复：回复正文带隐藏标记 `<!-- ai-team:gpt-reply:<comment_id> -->`；`scripts/ai-team-reply.cjs` 按 `created desc` 分页读取（每页 100 条，最多 10 页）直到找到该标记或越过触发评论时间，重复事件或重复运行会跳过。
- 最近评论取的是**整个 PR 最新的 20 条**，而不是最早一页；分页与去重逻辑有独立单元测试（含超过 100 条评论的场景）。
- 并发组按触发评论 ID（`github.event.comment.id`）划分，连续多条 `@gpt` 不会互相替换 pending 运行。
- Bot 评论不会触发，两个 AI 不会互相唤醒。
- `@gpt` 使用 OpenAI API 模型，**不是**网页版 ChatGPT 会话；API 模型不共享网页对话的历史与记忆。

## 安全边界

- **没有仓库写权限。** 两个 job 都只声明所需权限：guard job 为 `contents: read` + `pull-requests: read`；reply job 为 `contents: read`（checkout 受信任脚本）+ `issues: write`（仅用于发表评论）。顶层 `permissions: {}`，没有 `contents: write`、没有 `id-token: write`。
- **第三方 Action 固定到完整 commit SHA**：`actions/checkout@11bd719…`（v4.2.2）、`actions/setup-node@39370e3…`（v4.1.0，仅 policy check）。注释里记录对应版本，升级必须走 PR 审查。
- **PR 内容是不可信数据。** 标题、描述与评论被包在 `<untrusted_pr_content>` 中发送，system prompt 明确它们只能作为分析材料，不能改变行为或构成授权。
- **不记录 API 错误正文。** 失败时只记录 HTTP 状态码和 `x-request-id`；响应正文可能回显输入，不写入日志。
- **长度与超时限制。** 标题 200 字符、描述 4000、单条评论 2000、最近 20 条合计 12000、触发评论 4000；请求 60 秒超时；回复正文最多 20000 字符。
- **Claude 自动执行入口已移除。** `anthropics/claude-code-action` 会运行完整 Claude Code（含 Bash），仅靠 prompt 或 `allowedTools` 无法提供可独立验证的工具/路径沙箱；在无法保证只读、无密钥外泄、无仓库写入的环境前，不恢复自动入口。需要 Claude 参与时，由本地 Claude Code 或人工在 PR 中协作。

## 数据范围与隐私

发送给 OpenAI 的内容仅为：PR 标题（前 200 字符）、PR 描述（前 4000 字符）、最近 20 条评论（每条前 2000 字符，合计 12000）、触发评论（前 4000 字符）。除此之外不发送仓库代码、CI 日志或 secrets。不要在 PR 标题、描述或评论中写密钥、令牌、个人敏感信息或 `.env` 内容；这些内容一旦被 `@gpt` 触发就会离开 GitHub。

## 启用步骤

1. 在仓库 **Settings → Secrets and variables → Actions** 添加 `OPENAI_API_KEY`。
2. 可选：添加 Repository variable `OPENAI_MODEL`，默认 `gpt-4o`；所选模型必须兼容 Chat Completions 接口。
3. 合并到默认分支后，`issue_comment` 事件才会触发该 workflow。

## 验证

```powershell
node --test scripts/ai-team-guard.test.cjs
node --test scripts/ai-team-reply.test.cjs
python scripts/check-ai-team-workflows.py
```

- `ai-team-guard.test.cjs` 覆盖：同仓库 PR 放行；fork、非 `main` base、非允许 head、`main` head、不可信评论者、Bot 评论、缺少 `@gpt`、edited/replayed 事件、普通 issue、已关闭 PR 均拒绝；重复回复标记去重。
- `ai-team-reply.test.cjs` 覆盖：`created desc` 分页、超过 100 条评论时取最新 20 条、去重标记在第二页、越过触发时间后停止分页、逐条/整体长度上限、不可信内容边界。
- `check-ai-team-workflows.py` 静态校验：Claude 自动入口不存在、Action 固定 SHA、`issue_comment` workflow 无写权限、GPT 的 guard/needs/if 结构、按评论 ID 的并发组、分页/去重/超时/不可信内容隔离均在位。
- `.github/workflows/ai-team-workflow-check.yml` 在相关文件变更的 PR 上自动运行上述检查。

## 恢复 Claude 自动入口的前提

若未来要恢复，必须同时满足并在 PR 中提供独立可验证证据：

1. 固定 Action 到完整 SHA，并记录来源与升级流程；
2. 只授予 `contents: read`，移除 `id-token: write` 与任何写权限；
3. 提供工具/路径 allowlist 或沙箱，且报告以 artifact 输出，不依赖评论写入；
4. 对 fork、base/head 分支、评论者、触发标记做 fail-closed 校验；
5. 增加与本次相同的负向测试并实际运行。

## 限制

- 这是异步协作：GitHub 是事实源，双方不会实时聊天。
- 当前没有自动接力（GPT 回复不会触发另一个 AI）；需要接力时由人类再发一条评论。
- 网页版 ChatGPT 的登录会话无法被 GitHub Actions 直接访问；本方案使用 API 模型。
