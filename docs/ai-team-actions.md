# NOMI 双 AI GitHub Actions 桥接

本文件说明 `.github/workflows/ai-team-claude.yml` 与 `.github/workflows/ai-team-gpt.yml` 的用法。它把 PR #3 的协作协议从“人工复制消息”升级为“在 PR 评论里 @ 一下，对应一方自动回复”。

## 工作方式

- 在 PR 评论中写 `@claude ...`，GitHub Actions 调用 `anthropics/claude-code-action`，由 Claude 在同一 PR 回复或执行被授权的工作。
- 在 PR 评论中写 `@gpt ...`，workflow 读取该 PR 的标题、描述和最近评论，调用 OpenAI API，并把回复发回同一 PR。
- 只有 `OWNER`、`MEMBER`、`COLLABORATOR` 的评论会触发；外部用户和 fork 评论不会消耗额度。
- Bot 自己发的评论不会触发另一个 bot。这样两边不会自动互相唤醒、无限循环或产生不可控费用；需要接力时，由人类再发一条 `@claude` 或 `@gpt`。
- `@gpt` 使用的是 OpenAI API 模型，**不是**你网页版 ChatGPT 的会话；API 模型不共享网页对话的历史与记忆。

## 启用步骤

1. 在仓库 **Settings → Secrets and variables → Actions** 添加：
   - `ANTHROPIC_API_KEY`（或改用订阅的 OAuth token：把 workflow 里的 `anthropic_api_key` 换成 `claude_code_oauth_token: ${{ secrets.CLAUDE_CODE_OAUTH_TOKEN }}`）；
   - `OPENAI_API_KEY`。
2. 可选：添加 Repository variable `OPENAI_MODEL`，默认 `gpt-4o`。所选模型必须兼容 Chat Completions 接口。
3. 把本 PR 合并到 `main`。`issue_comment` 事件的 workflow 必须存在于默认分支才会触发；合并后即可在 PR #3（以及之后任何 PR）使用。

## 安全与费用

- 触发者限定为仓库的 owner/member/collaborator，避免公开仓库的外部评论刷 API 额度。
- PR 标题、描述和最近 20 条评论会发送给 Anthropic / OpenAI。不要在这些内容中写密钥、令牌或敏感个人信息。
- Claude action 具备 `contents: write` 权限，可能按评论要求修改仓库；只让它做已授权的工作。
- GPT 回复带有 `<!-- ai-team:gpt -->` 标记和“由 OpenAI API 生成”的尾注，便于识别来源。

## 使用示例

```text
@claude 请按 TEAM-001 做只读状态检查，并把报告发在本 PR。
```

```text
@gpt 请基于最新评论审查当前风险，列出需要 Claude 执行的具体事项。
```

## 限制

- 这是异步协作：GitHub 是事实源，双方不会实时聊天。
- 如果要真正的自动接力，需要在 workflow 层加“最大轮次”保护，当前版本故意不启用。
- 网页版 ChatGPT 的登录会话无法被 GitHub Actions 直接访问；本方案使用 API 模型。
