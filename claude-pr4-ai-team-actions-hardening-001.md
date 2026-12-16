## CHATGPT-SECURITY-AUDIT-PR4-R3 — AI Team Actions 降级为只读并补负向验证（Claude 修订报告）

**对应审查:** PR #4 #7608492165（`CHATGPT-SECURITY-AUDIT-PR4-R3`）。
**起始基线:** PR #4 HEAD `94d67a41e0e0240d1997bc56584f0ecb3d0a4193`；base `main` `57ae9a9ef90917c6cb01f4427f6b19d9c8eea946`。开始前重读，未漂移。
**新 HEAD:** `f618a1bc8cda7a97af0f158bad4f680ab293d7e5`。
**性质:** 仅 PR #4 的 workflow / 校验脚本 / 文档；PR 保持 Draft。未改 PR #2/#6/#8/main，未添加或修改 secrets，未合并、未部署、未执行任何 AI 调用。

### A. Claude 路径：删除自动执行入口

`ai-team-claude.yml` 已从 PR #4 中删除。原因与审查意见一致：

- `anthropics/claude-code-action` 运行完整 Claude Code CLI（默认含 Bash），prompt 或 `allowedTools` 属于运行时权限，无法提供可独立验证的 OS 级工具/路径沙箱；
- 即使把 GITHUB_TOKEN 降为 `contents: read` 并移除 `id-token: write`，评论驱动的 Agent 仍持有 API key 与仓库读取面，无法满足“只读、可验证、无写入/无密钥外泄”的要求；
- 因此按审查给出的 fallback，先删除自动入口，保留本地 Claude Code / 人工协作；恢复条件写入文档：固定 Action 完整 SHA、仅 `contents: read`、无 `id-token`、真实沙箱/allowlist、artifact 输出、负向测试与人工审批。

PR 差异中不再存在任何 `anthropics/claude-code-action` 引用，`issue_comment` workflow 也不再拥有 `contents`/`pull-requests`/`issues` 的写权限组合。

### B. GPT 路径：最小权限 + fail-closed 门禁

**新增 `scripts/ai-team-guard.cjs`（159 行）**，在任何 API 调用前对事件与 PR 元数据做显式判断，任一失败即拒绝：

- 事件必须是 `issue_comment.created`；评论者不是 Bot；`author_association ∈ {OWNER, MEMBER, COLLABORATOR}`；评论包含 `@gpt`；
- 必须是 open PR；head repo 与 base repo 都等于当前仓库（**fork / 跨仓库一律拒绝**）；
- base 分支必须是 `main`；head 分支必须属于 `feat/ fix/ design/ docs/ chore/ rebase/ security/` 前缀，且不等于 base；
- 同一触发评论只回复一次：回复带 `<!-- ai-team:gpt-reply:<comment_id> -->`，重复事件/重复运行直接跳过；
- 脚本只输出 allow/reason，不打印评论正文、token 或 API 错误正文。

**权限（全部下沉到 job，顶层 `permissions: {}`）：**

| job | 权限 |
|---|---|
| `guard` | `contents: read`、`pull-requests: read` |
| `reply` | 仅 `issues: write`（发表评论） |

`reply` 仅在 `needs.guard.outputs.allow == 'true'` 时运行。`contents: write`、`pull-requests: write`、`id-token: write` 均已移除。

**Action 固定到完整 commit SHA：**

- `actions/checkout@11bd71901bbe5b1630ceea73d27597364c9af683`（v4.2.2，`persist-credentials: false`）
- `actions/github-script@60a0d83039c74a4aee543508d2ffcb1c3799cdea`（v7.0.1）
- `actions/setup-node@39370e3970a6d050c480ffad4ff0ed4d3fdee5af`（v4.1.0，仅 check workflow）

**输入隔离与错误处理：**

- PR 标题/描述/评论包在 `<untrusted_pr_content>` 中，system prompt 明确其为不可信数据，不得改变行为或构成授权；
- 长度上限：标题 200、描述 4000、单条评论 2000、合计 12000、触发评论 4000；回复正文 20000；
- 请求 60 秒超时（`AbortSignal.timeout`）；失败只记录 HTTP 状态与 `x-request-id`，**不再记录 API 响应正文**；非 JSON 响应、空响应均 fail closed。

### C. 负向验证与 CI

**`scripts/ai-team-guard.test.cjs`（15 个用例，Node 内置 test runner）：**

- 放行：同仓库、base `main`、head `feat/example`、可信评论者；
- 拒绝：fork PR、base 非 `main`、head 非允许前缀、head = base、`CONTRIBUTOR` 等不可信评论者、Bot 评论、缺少 `@gpt`、`edited` 重放事件、普通 issue、已关闭 PR、缺失仓库身份；
- 去重：同触发 marker 命中、其他触发/空数据不命中。

**`scripts/check-ai-team-workflows.py`（162 行，静态策略检查）：**

- Claude 自动入口不存在，且任何 workflow 不得引用 `anthropics/claude-code-action`；
- 所有第三方 `uses` 必须是 `owner/repo@<40 位 SHA>`；
- `issue_comment` workflow 顶层不得有写权限；guard/reply 的权限集合必须精确匹配上表；reply 必须有 `needs: guard` 与 allow 条件；
- GPT workflow 必须包含不可信内容隔离、超时、`x-request-id`、去重 marker，禁止 `response.text()` / `detail.slice` 等错误正文日志；
- 文档必须说明只读、fork 拒绝与不可信数据。

**CI：**

- 新增 `.github/workflows/ai-team-workflow-check.yml`（仅 `pull_request`、`contents: read`），在相关文件变更时运行上述两项检查。
- PR #4 run 48704691562 / job 149712773797：**success**；原始日志包含 `# pass 15`、`# fail 0`、`PASS: AI Team workflows are read-only, pinned, guard-gated and documented`。
- 本地同样执行：`node --test scripts/ai-team-guard.test.cjs` → 15/15；`python scripts/check-ai-team-workflows.py` → PASS；三个 workflow YAML 解析通过。

### 文件清单（相对 main）

| 文件 | 行数 | 说明 |
|---|---|---|
| `.github/workflows/ai-team-gpt.yml` | 178 | guard + reply 两 job，最小权限、SHA 固定、输入隔离 |
| `.github/workflows/ai-team-workflow-check.yml` | 35 | 新增只读校验 workflow |
| `docs/ai-team-actions.md` | 65 | 重写安全边界、权限、数据范围、恢复条件 |
| `scripts/ai-team-guard.cjs` | 159 | fail-closed 触发门禁 |
| `scripts/ai-team-guard.test.cjs` | 157 | 15 个负向/正向用例 |
| `scripts/check-ai-team-workflows.py` | 162 | 静态策略校验 |

（`ai-team-claude.yml` 已在 PR 内删除；它从未存在于 `main`，因此 PR 的 changed files 为上述 6 个新增/修改文件。）

### PASS / FAIL / NOT RUN

| 项 | 结果 |
|---|---|
| Claude 自动执行入口删除 | PASS |
| `issue_comment` workflow 无仓库写权限 | PASS（静态检查 + 运行日志） |
| fork / base / head / 评论者 / Bot / 标记 fail-closed | PASS（单元测试） |
| 重复事件去重 | PASS（单元测试 + 实现） |
| Action 固定完整 SHA | PASS（静态检查） |
| 不可信输入隔离、错误正文不落日志、超时/长度上限 | PASS（代码 + 静态检查） |
| PR #4 校验 workflow | PASS（run 48704691562） |
| 实际 `@gpt` 在线调用 | NOT RUN（未使用 secrets、未调用 OpenAI） |
| fork PR 的真实评论触发 | NOT RUN（由单元测试覆盖；需合并后才能在线验证） |
| 合并 / 部署 / secrets 变更 | 未做 |

**结论:** PR #4 已按 R3 审计要求降级：Claude 自动执行入口移除，GPT 桥接改为守卫之后的最小权限只读评论，负向测试与静态检查在 CI 实际运行并通过。PR 保持 Draft，等待独立复审；issue_comment workflow 需合并到默认分支后才会真正触发。
