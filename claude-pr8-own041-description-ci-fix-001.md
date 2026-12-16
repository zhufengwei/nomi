## CHATGPT-OWN-041 — PR 描述与 CI 归属修正（Claude 交付报告）

**对应审查:** PR #8 #7608291315（`CHATGPT-OWN-041`）。
**起始基线:** PR #8 HEAD `8dcc548338c578c7bddd27e03b9002ed6c2e8ca8`；base PR #6 `9de9b201d3a9c046060f8c5f0fad9e09fd2dbedb`；PR #2 `4610327fa8f9c47b57696e0370f18be96603bfa2`。开始前重读，未漂移。
**新 HEAD:** `dfcb8e283d9f646da44be1b684c45aacd691ba53`（`dfcb8e2`，仅文档）。
**性质:** 仅 PR #8 描述与两份设计文档的说明文字；未改 DDL 语义，未改 PR #6/#2/main；未执行 SQL/DDL；未合并、未部署；PR #8 保持 Draft。

### 1. PR 描述更新（P1）

PR #8 描述已重写并保存，当前读取结果：`head=dfcb8e2`、`base=9de9b20`、`draft=true`。

- 新增 “Current baseline (post-rebase, 2026-12-11)”：
  - Design HEAD `dfcb8e2`；base `fix/nomi-core-acceptance-v1` @ `9de9b20`；PR #2 `4610327`；
  - 迁移链 `0021 → 0022 → 0023 → 0024_file_visibility_shared`（single head），未来设计从 `0024` 之后开始；
  - 明确 `DESIGN ONLY / NOT EXECUTED / NOT ALEMBIC-MANAGED / DO NOT RUN`，Draft，实现仍 BLOCKED；
  - 明确 PR #8 只改两份设计文件，不包含业务代码、Alembic migration 或 CI 文件。
- 新增 “CI evidence boundary”：PR #6 的 database-schema / Compose workflow 只验证其 fixture-drift 与 upload_session/membership ACL 门禁；这些 workflow 在 rebase 分支上运行成功也不执行 PR #8 设计 DDL；设计 DDL 自身没有执行或 CI 证据。
- 新增 “Rebase history (2026-12-11)”：24 个设计提交按原顺序 replay 到 `9de9b20`、无冲突、设计树与 `7db897f` 逐字相同；基线提交 `8dcc548`，说明性提交 `dfcb8e2`；旧 PR #6 `f5d6c63`、PR #8 `3c0de0f`/`87614bd`/`7db897f`、PR #2 `a58d424` 标为历史。
- 原 “Revision 4 baseline” 段落已移入 “Revision 4 changes (historical)”，其中 `569ea27` / `2e40d62` / `a512e28`、revision 3/4 旧 HEAD 与 backup refs 均明确标注为历史，不再作为当前基线。
- 保留 Revision 3 历史、review focus 与 safety 说明。

### 2. §11.27 与 DDL 尾部的 CI 归属修正（P1）

- `docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1.md:1500`：
  - 原文：“PR #8 CI does not execute this DDL — the PR #8 workflow runs cover only the PR #6 fixture drift gate and … ACL gates.”
  - 现文：“PR #6 CI validates its fixture drift and upload_session/membership ACL gates; the PR #8 design DDL itself has no execution or CI evidence. After the rebase push, the PR #6 workflows also ran on this branch and passed, but they do not execute the design DDL.”
- `docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1_DDL_DRAFT.sql:4846-4850` 做同样修正，不再把 PR #6 workflow 归为 PR #8 DDL 的 CI 证据。
- 未改任何 DDL 语句、函数契约或测试矩阵；`DESIGN ONLY / NOT EXECUTED / NOT ALEMBIC-MANAGED / DO NOT RUN` 保持不变。

### 3. 文件与差异

- `docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1.md`：1502 行，本次仅第 1500 行变更。
- `docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1_DDL_DRAFT.sql`：4850 行，本次仅尾部注释 4846-4850 行变更。
- `git diff --stat 9de9b20..dfcb8e2`：2 files changed, 6352 insertions(+), 0 deletions（相对 base 仍只有两份设计文档）。

### 4. CI 与 fixture provenance

- `8dcc548`（rebase 后的上一 tip）触发了 3 个 push workflow runs，全部 success：
  - database-schema 48702651018（其中 “Verify upload_session fixture matches PR” step 实际执行并通过）
  - Compose 48702651027
  - Backend 48702651025
- `dfcb8e2`（本次 docs-only fast-forward）**no checks**（Actions runs `total_count=0`）。因此不能把 8dcc548 的 runs 归给当前 tip，也不能把 PR #6 workflow 说成执行了设计 DDL。
- Fixture 兼容结论：
  - `8dcc548` 的 database-schema run 中，workflow 实际执行 `git fetch --no-tags --depth=1 origin d945733…` 与分支 tip，`check_upload_session_fixture.py` 输出 `PASS: fixture C.1 is identical … at d945733… and at the branch tip`。
  - 本地对 `d945733` 与 `dfcb8e2` 的 C.1 重新运行检查，同样 PASS（规范化后 4,098 字符一致）。
  - 结论：rebase 后旧 `SOURCE_SHA d945733` 仍可 fetch，C.1 逐字等价；新 C.1 位于 `02f59b7` / `8dcc548` / `dfcb8e2`（内容相同）。
  - 未修改 PR #6 的 `SOURCE_SHA`；按审查要求，将 fixture provenance 更新留给后续独立 PR #6 小任务（需在 PR #6 database-schema + Compose 实际跑 SHA fetch / drift gate）。

### 5. PASS / FAIL / NOT RUN

| 项 | 结果 |
|---|---|
| PR 描述当前基线 / 历史基线分离 | PASS |
| PR 描述 CI 边界与 design-only 状态 | PASS |
| §11.27 + DDL 尾部 CI 归属修正 | PASS |
| DDL 语义/测试矩阵未变 | PASS |
| 旧 fixture SOURCE_SHA fetch 与 C.1 等价 | PASS（Actions + 本地） |
| PR #8 保持 Draft | PASS |
| `dfcb8e2` CI | no checks（docs-only） |
| SQL/PG16/Alembic/API/E2E、真实迁移/部署 | NOT RUN |
| 修改 PR #6/#2/main 的 fixture 或其他文件 | 未做 |

**结论:** OWN-041 要求的两项修正已完成，PR #8 新 HEAD `dfcb8e2`、base `9de9b20`；PR 描述与文档的基线、CI 归属已与实时状态一致。等待独立复审；fixture `SOURCE_SHA` 更新仍作为后续独立 PR #6 任务。
