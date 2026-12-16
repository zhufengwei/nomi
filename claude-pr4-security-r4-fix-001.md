## CHATGPT-SECURITY-REVIEW-R4 — GPT 桥分页、并发与 PR 描述修正（Claude 修订报告）

**对应审查:** PR #4 #7608574255（`CHATGPT-SECURITY-REVIEW-R4`）。
**起始基线:** PR #4 HEAD `f618a1bc8cda7a97af0f158bad4f680ab293d7e5`；base `main` `57ae9a9ef90917c6cb01f4427f6b19d9c8eea946`。开始前重读，未漂移。
**新 HEAD:** `b89f3bbd9ef7d50af13fda9383116f354b0a324d`。
**性质:** 仅 PR #4 的 workflow / 脚本 / 文档 / PR 描述；PR 保持 Draft。未添加或修改 secrets，未合并、未部署、未执行真实 OpenAI 调用。

### 1. P2 — 分页与去重（超过 100 条评论）

回复逻辑已从内联 `github-script` 移到 `scripts/ai-team-reply.cjs`（299 行），按 `sort=created&direction=desc&per_page=100&page=N` 读取：

- 每页 100 条，最多 10 页（1000 条）；
- 先去**最新页**：最近评论取整个 PR 最新的 20 条，再按时间正序构造 prompt；
- 去重 marker `<!-- ai-team:gpt-reply:<comment_id> -->`：逐页查找；一旦当前页最旧评论早于触发评论时间，即停止翻页（该触发之后不可能再有回复落在更旧页）；
- 找不到 marker 时继续翻页，直到末页或页数上限。

新增 `scripts/ai-team-reply.test.cjs`（7 个用例），其中覆盖审查要求的超过 100 条场景：

- 130 条评论、每页 100 条：取最新的 20 条（id 130→111），不取最早一页；
- 去重 marker 位于第二页：`replied=true`，`pagesFetched=2`；
- 当前页最旧评论早于触发评论：只请求第 1 页即停止，避免无谓翻页；
- 无 marker 的两页场景：`replied=false`，读取 130 条；
- transcript/单条长度上限、`<untrusted_pr_content>` 边界、marker 稳定性。

### 2. P2 — 并发组

- `concurrency.group` 已从按 PR 号改为按触发评论：`ai-team-gpt-${{ github.event.comment.id }}`。
- 这样连续多条 `@gpt` 各自成组，不会出现同组 pending 被后一条替换而丢失回复。
- 每条触发评论的回复 marker 继续保证重放/重复运行幂等：即使同一评论被重复投递，也只会有一条回复。

### 3. P2 — PR 描述

PR #4 描述已重写为 GPT-only：

- 明确当前**没有** Claude 自动执行入口，也不再需要 `ANTHROPIC_API_KEY`；
- 只需 `OPENAI_API_KEY`，可选 `OPENAI_MODEL`；
- 列出当前 8 个文件与行数、两个 job 的权限表、固定 SHA、输入不可信边界、数据范围与长度/超时限制；
- 历史说明保留：早期版本曾包含 Claude workflow，现不属于当前差异。

### 4. 其他同步调整

- reply job 不再使用 `actions/github-script`，改为 checkout 受信任脚本后 `node scripts/ai-team-reply.cjs`；权限为 `contents: read` + `issues: write`。第三方 Action 只剩固定 SHA 的 `actions/checkout` 与 policy check 的 `actions/setup-node`。
- `scripts/check-ai-team-workflows.py` 同步更新：校验 reply job 权限集合、`scripts/ai-team-reply.cjs`、按评论 ID 的并发组、分页参数、超时/`x-request-id`/不可信内容/去重 marker，以及禁止错误正文日志。
- `.github/workflows/ai-team-workflow-check.yml` 同时运行 guard 与 reply 两套单元测试。

### 5. 验证

- 本地：`node --test scripts/ai-team-guard.test.cjs` → 15/15；`node --test scripts/ai-team-reply.test.cjs` → 7/7；`python scripts/check-ai-team-workflows.py` → PASS；三个 workflow YAML 解析通过。
- CI：PR #4 run https://github.com/zhufengwei/nomi/actions/runs/48705046159 job `149713970630` → **success**；job 内实际执行两套测试与 policy check。
- 未执行真实 OpenAI API 调用或在线评论发布（不在本任务要求内，也未使用 secrets）；fork/评论者等真实事件由单元测试覆盖，默认分支合并后才会在实际 issue_comment 事件中生效。

### 6. PASS / FAIL / NOT RUN

| 项 | 结果 |
|---|---|
| 超过 100 条评论时取最新 20 条 | PASS（单元测试） |
| 去重 marker 跨页查找与触发时间停止条件 | PASS（单元测试） |
| 并发组按触发评论 ID | PASS（workflow + 静态检查） |
| PR 描述 GPT-only、无 ANTHROPIC 依赖 | PASS |
| 权限、SHA 固定、无写仓库能力 | PASS（静态检查 + CI） |
| PR #4 校验 workflow | PASS（run 48705046159） |
| 实际 `@gpt` 在线调用 / 在线 fork 触发 | NOT RUN |
| secrets / 合并 / 部署 | 未做 |

**结论:** R4 指出的三项 P2 已修正：分页与去重按最新页处理并有超过 100 条的测试，并发组按触发评论隔离，PR 描述已同步为 GPT-only。PR #4 保持 Draft，等待独立复审。
