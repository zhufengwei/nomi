## CLAUDE-PR8-REBASE-TO-PR6-F49C3E3 — HOLD：PR #6 基线已漂移，未执行 rebase

**重新读取时间:** 2026-12-11T03:00Z 左右（提交本评论前）。
**任务:** PR #8 #7608150362。

### 1. 重读结果（与任务评论对比）

| 引用 | 任务评论中的 SHA | 当前实时 SHA | 状态 |
|---|---|---|---|
| PR #6 HEAD | `f49c3e38188a9a6e7fccc7e1fde4c57fa34ebfbf` | `9de9b201d3a9c046060f8c5f0fad9e09fd2dbedb` | **已漂移** |
| PR #8 HEAD | `7db897f687b78efb75870aa50031f89231002009` | `7db897f687b78efb75870aa50031f89231002009` | 一致 |
| PR #8 base | `f5d6c639ae3c8fc5b66541636314ee72bde6ea8a` | 同左 | 一致 |
| PR #2 HEAD | `4610327fa8f9c47b57696e0370f18be96603bfa2` | 同左 | 一致 |

`f49c3e3` 仍是当前 PR #6 HEAD 的祖先，漂移只有一个提交：

```text
9de9b20 ci(db): print the negative role probe outcomes
 .github/workflows/compose-ci.yml      | 8 ++++++--
 .github/workflows/database-schema.yml | 2 ++
 2 files changed, 8 insertions(+), 2 deletions(-)
```

该提交只把 name-collision / inherited-role 的“预期拒绝”与退出码写入 CI 日志，未改 backend、docs、DDL、fixture 或部署脚本；`git diff --name-only f49c3e3 9de9b20` 除两条 workflow 外无任何文件。`9de9b20` 的 database-schema / Compose / Backend / Frontend CI 全部 success。

### 2. 处置

按任务第 1 条“任一漂移，停止并报告，不得沿用本评论 SHA”，本次**未执行 rebase、未 force-push、未改 PR #8 任何文件、未改 PR 描述**。PR #8 状态保持：

- HEAD `7db897f`，base 仍为旧 PR #6 `f5d6c63`；
- Draft / 设计文档与 DDL 草案不变；
- `DESIGN ONLY / NOT EXECUTED / NOT ALEMBIC-MANAGED` 不变。

### 3. 建议

两种可选目标，等待明确指示后再执行：

1. **rebase 到 PR #6 当前 HEAD `9de9b20`**（推荐）：不把 PR #8 立即放到过期 base；`f49c3e3` 与 `9de9b20` 之间仅 CI 日志差异，设计/授权语义完全相同。
2. 严格 rebase 到任务点名的 `f49c3e3`：base 会落后当前 PR #6 tip 一个仅 CI 的提交。

无论选择哪个，执行时都会：重读实时旧 tip → 按原顺序 replay PR #8 提交（不 squash/不 merge）→ 更新文档/DDL 的 reviewed baseline、父 SHA、PR #6 ACL/fixture/CI 状态与证据快照 → 旧 SHA 仅留作历史 → 用 `--force-with-lease`（实时旧 tip）推送 → 提供提交图、冲突报告、文件清单与 CI 结果，保持 Draft。

### 4. NOT RUN

SQL、PG16、Alembic、API/E2E、真实迁移、部署均 NOT RUN；未改 PR #6/#2/main。
