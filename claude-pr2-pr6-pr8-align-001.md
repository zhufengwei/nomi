## CLAUDE-PR2-PR6-PR8-ALIGN-001 — 分支对齐报告

**Task ID:** CLAUDE-PR2-PR6-PR8-ALIGN-001
**负责人:** Claude（唯一负责人）
**完成日期:** 2026-12-11（UTC 2026-12-10）
**性质:** 仅分支同步与文档事实源对齐。未合并 PR、未部署、未执行迁移、未运行真实 scanner、未增加应用功能。

### 1. 起始与新 HEAD

| 分支 / PR | 起始 HEAD | 新 HEAD | base |
|---|---|---|---|
| PR #2 `design/page-inventory-v1` | `73a11537af5bb1ea42d2f62781b1b8b7e2d6a24e` | `a58d424637d867a5e0cc77ff6b8e08c51d610390` | `main` |
| PR #6 `fix/nomi-core-acceptance-v1` | `569ea27a267a26bc0af42a4d52124cdba8fc2c9a` | `4795a90a783e02c904fee89bb071ff18cf98f3b9` | `design/page-inventory-v1` |
| PR #8 `design/enterprise-upload-lifecycle-v1` | `f2dcd179c14d720f191568cfb6d421b1119e2625` | `b236df2b5a712e5615caf6d4cbf86e7cce8a664c` | `fix/nomi-core-acceptance-v1` @ `4795a90` |

备份 ref（均已推送并校验）：

- `backup/pr6-before-pr2-align-569ea27` → `569ea27a267a26bc0af42a4d52124cdba8fc2c9a`
- `backup/pr8-before-align-4795a90-f2dcd17` → `f2dcd179c14d720f191568cfb6d421b1119e2625`
- 既有 PR #8 备份 ref 保留：`backup/pr8-before-p1-repair-002-52d1a2a`、`backup/pr8-before-rev4-rebase-23d32a1`

### 2. 分支关系与冲突面

起始状态：

```text
PR #2 head   = 73a1153（V2 矩阵刷新）
PR #6 head   = 569ea27，base 旧 PR #2 2e40d62
merge-base   = 2e40d62；PR #6 ahead 14 / behind 1
```

冲突面只有 `docs/product/PAGE_API_DATA_MATRIX_V1.md`：PR #6 的 `87c4a02` 把 WB-05 的 `expected_updated_at` 改为 `configuration_version`，PR #2 的 V2 刷新重写了同一行/同一文档。PR #6 其余改动（代码、测试、workflow、两份 API 契约文档）与 PR #2 不重叠。

### 3. 文档事实源处理

先以 PR #2 的 V2 矩阵为事实源，把 PR #6 的代码事实补回 V2：

- PR #2 新提交 `a58d424 docs: preserve PR #6 configuration_version fact in matrix`；
- WB-05 说明改为“分阶段保存；使用单调递增 `configuration_version` 防止覆盖，版本冲突返回 409（PR #6）”；
- 随后 PR #6 合并 PR #2 时以 V2 文件为准解决冲突，PR #6 不再保留旧矩阵文本。

校验：

```text
$ git diff origin/design/page-inventory-v1..4795a90 -- docs/product/PAGE_API_DATA_MATRIX_V1.md
（空）
```

即 PR #6 与 PR #2 的矩阵完全一致，没有覆盖 V2，也没有丢失 `configuration_version` 事实。

### 4. PR #6 同步方式与结果

**选择 merge，不 rebase。** 理由：PR #6 是代码 PR，已有 14 个提交和独立审查记录；rebase 会重写全部提交并需要 force-push，风险高于收益。`git merge origin/design/page-inventory-v1 --no-ff` 保留两端历史，冲突只在矩阵文档，按 V2 解决。

```text
$ git merge origin/design/page-inventory-v1 --no-ff
CONFLICT (content): docs/product/PAGE_API_DATA_MATRIX_V1.md
$ git checkout --theirs docs/product/PAGE_API_DATA_MATRIX_V1.md
$ git commit
4795a90 merge: sync PR #6 with PR #2 V2 page/API matrix
  parents: 569ea27 a58d424
```

- PR #6 代码/测试/迁移文件未被改写；`git diff --name-only origin/design/page-inventory-v1..HEAD` 只列 PR #6 自身代码与两份 API 契约文档。
- 新 merge-base（PR #2/PR #6）= `a58d424`，PR #6 不再 behind。
- 推送：`569ea27..4795a90`（fast-forward，无 force）。

### 5. PR #8 对齐方式与结果

**选择 rebase，不用 merge。** 理由：PR #8 只含两份设计文档，是 stacked 分支；rebase 到新 PR #6 HEAD 保持线性、PR diff 仍只显示两份文档，不引入 merge commit。按任务要求先建备份 ref，再使用 `--force-with-lease`。

```text
$ git rebase origin/fix/nomi-core-acceptance-v1
Successfully rebased and updated refs/heads/design/enterprise-upload-lifecycle-v1.
（12/12 提交应用，无冲突）
$ git push --force-with-lease=design/enterprise-upload-lifecycle-v1:f2dcd17 origin design/enterprise-upload-lifecycle-v1
+ f2dcd17...b236df2 (forced update)
```

校验：

```text
$ git merge-base HEAD origin/fix/nomi-core-acceptance-v1
4795a90a783e02c904fee89bb071ff18cf98f3b9
$ git diff --name-only 4795a90..b236df2
docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1.md
docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1_DDL_DRAFT.sql
```

设计语义未改变：rebase 只重放既有 12 个提交（含 backfill repair 与 P1/P2 repair），没有新增或删除设计内容。

### 6. CI 状态

| PR | SHA | 结果 |
|---|---|---|
| PR #2 | `a58d424` | Backend **success** `48612145218`（47s）；Frontend **success** `48612145391`（1m20s）；database-schema **success** `48612145168`（28s）；Compose **success** `48612145404`（42s） |
| PR #6 | `4795a90` | Backend **success** `48612201547`（51s）；Frontend **success** `48612201435`（46s）；database-schema **success** `48612202306`（31s） |
| PR #8 | `b236df2` | no checks reported（docs-only，paths 未命中）；不是失败 |

### 7. 自检清单

| 检查项 | 结果 |
|---|---|
| 执行前重读 PR #2/#6/#8 HEAD 与 base | **PASS** |
| 备份 ref 创建、推送、校验 | **PASS**（PR #6、PR #8） |
| PR #6 保留全部代码改动，不回退 V2 | **PASS** |
| 冲突只涉及矩阵文档，解决后无冲突标记 | **PASS** |
| PR #6 与 PR #2 矩阵 diff 为空 | **PASS** |
| PR #8 rebase 无冲突，diff 仅两份设计文档 | **PASS** |
| force-with-lease 使用且旧 SHA 校验 | **PASS** |
| 未合并 PR、未部署、未迁移、未运行 scanner | **PASS** |
| PR #8 仍 Draft/BLOCKED | **PASS** |

### 8. 未解决风险

- PR #8 的 Workbuddy/豆包复审仍基于旧 SHA；需要基于 `b236df2` 重新 ACK/复审。
- PR #6 合并 PR #2 后 CI 需重新确认；若失败，属于集成问题，需另派修复，不在本任务自行改代码。
- 合并提交会改变 PR #6 的 compare 历史；审查者应使用新 HEAD `4795a90`。
- PR #8 的 PG16/HTTP/并发测试仍全部 NOT RUN。

### 9. 结论

PR #2 的 V2 矩阵已作为唯一文档事实源同步进 PR #6（merge，无代码回退），PR #8 已 rebase 到新 PR #6 HEAD `4795a90`，新 HEAD `b236df2`，diff 仍只有两份设计文档。备份 ref 完整，未合并 PR、未部署、未执行迁移。
