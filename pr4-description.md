## Summary

Adds a hardened, GPT-only AI Team comment bridge. A trusted comment containing `@gpt` on a same-repository pull request targeting `main` triggers a guarded, read-only-until-comment workflow that asks the OpenAI API and posts one reply.

**No Claude auto-execution entry exists in this PR.** It was removed during the security review: `anthropics/claude-code-action` runs the full Claude Code CLI (including Bash), and prompt-level read-only cannot be independently verified. Claude continues to participate through local Claude Code / human review, not GitHub comments.

## Current state

- Head: `b89f3bbd9ef7d50af13fda9383116f354b0a324d` (`b89f3bb`)
- Base: `main`
- Draft; not merged, no secrets added, no deployment.

## What the GPT bridge does

- Trigger: `issue_comment.created`, body contains `@gpt`.
- `scripts/ai-team-guard.cjs` fails closed unless: the commenter is not a Bot and is `OWNER`/`MEMBER`/`COLLABORATOR`; the target is an open PR; the head and base repositories both equal this repository (**fork PRs rejected**); the base branch is `main`; the head branch is one of `feat/ fix/ design/ docs/ chore/ rebase/ security/` and differs from base.
- `scripts/ai-team-reply.cjs` reads comments newest-first (`sort=created&direction=desc`, 100 per page, up to 10 pages), pages until it finds the per-trigger marker `<!-- ai-team:gpt-reply:<comment_id> -->` or passes the trigger time, skips duplicates, and builds the prompt from the actual newest 20 comments.
- Concurrency is keyed by `github.event.comment.id`, so consecutive `@gpt` comments do not replace each other's pending run; the reply marker makes replays idempotent.

## Permissions

| Job | Permissions |
|---|---|
| guard | `contents: read`, `pull-requests: read` |
| reply | `contents: read`, `issues: write` (comment only) |

Top level is `permissions: {}`. There is no `contents: write`, no `pull-requests: write`, and no `id-token: write`.

## Security properties

- Third-party actions are pinned to full commit SHAs (`actions/checkout@11bd719…` v4.2.2, `actions/setup-node@39370e3…` v4.1.0 for the policy check).
- PR title, body and comments are wrapped in `<untrusted_pr_content>`; the system prompt marks them as data that cannot change behavior or grant authorization.
- API error bodies are never logged; failures record only HTTP status and `x-request-id`.
- Bounds: title 200 chars, body 4000, per-comment 2000, transcript 12000, trigger 4000, reply 20000, request timeout 60s.
- Data sent to OpenAI is limited to those PR fields; no repository code, CI logs or secrets.

## Files

| File | Lines | Purpose |
|---|---|---|
| `.github/workflows/ai-team-gpt.yml` | 69 | Guard + reply jobs, minimal permissions, pinned actions |
| `.github/workflows/ai-team-workflow-check.yml` | 39 | Read-only policy check on relevant PRs |
| `docs/ai-team-actions.md` | 69 | Usage, security boundary, data scope, restore conditions |
| `scripts/ai-team-guard.cjs` | 159 | Fail-closed trigger gate |
| `scripts/ai-team-guard.test.cjs` | 157 | 15 guard cases (fork/base/head/commenter/bot/marker/replay) |
| `scripts/ai-team-reply.cjs` | 299 | Pagination, dedup, prompt, OpenAI request, one comment |
| `scripts/ai-team-reply.test.cjs` | 135 | Pagination/dedup/length/untrusted-content tests |
| `scripts/check-ai-team-workflows.py` | 175 | Static policy checks (permissions, SHA pinning, structure) |

## Enabling

1. Add `OPENAI_API_KEY` in repository Actions secrets; optionally set `OPENAI_MODEL` (default `gpt-4o`). No `ANTHROPIC_API_KEY` is needed.
2. Merge to the default branch; `issue_comment` workflows only trigger from the default branch.

## Validation

```powershell
node --test scripts/ai-team-guard.test.cjs
node --test scripts/ai-team-reply.test.cjs
python scripts/check-ai-team-workflows.py
```

Local result: 15/15 guard tests, 7/7 reply tests, policy check PASS. CI run `48705046159` (job `149713970630`) is green. No live OpenAI call or live fork-comment trigger was performed; those require the default-branch workflow and are intentionally out of scope here.

## History

Earlier commits in this PR proposed both `@claude` and `@gpt` entries. The Claude workflow and its `ANTHROPIC_API_KEY` requirement were removed after the security review; they are not part of the current diff.
