## OWN-034-R1 — 区分“修订前审查基线”与分支 tip（Claude 修订报告）

**对应审查:** PR #8 #7607813597（`CHATGPT-OWN-034-R1`）。
**起始基线:** PR #8 HEAD `87614bda7f98f2b36d0faa9b6a62fc0ee7dfe63b`；base PR #6 `f5d6c639ae3c8fc5b66541636314ee72bde6ea8a`；PR #2 `a58d424637d867a5e0cc77ff6b8e08c51d610390`。提交前重读，未漂移。
**新 HEAD:** `7db897f`（仅两份设计文档）。
**性质:** 纯文档澄清。未改 DDL/设计语义；未实现 API/worker；未执行 SQL/PG16/迁移；未合并、未部署。

### 1. 修订内容

按审查建议，把 `3c0de0f` 明确为“本次文档修订前的审查基线”，不再称其为固定当前 HEAD：

- `docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1.md` 头部：
  - `Current baseline: PR #8 HEAD 3c0de0f …` 改为 `Reviewed design baseline (the PR #8 tip before the OWN-034 documentation-only commits): PR #8 HEAD 3c0de0f …`；
  - 同时列出本轮审查时看到的 tip `87614bd`，并说明这次澄清提交会再次推进 tip，因此不再声明任何固定的“最新 HEAD”；
  - 保留 PR #6 base / PR #2 `a58d424`、迁移链 `0024_file_visibility_shared` 与 Historical pre-rebase baseline（`21554b0` / `d945733` / `44cd17b`）不变。
- `docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1_DDL_DRAFT.sql` 头部做同样表述，并继续保持 `DESIGN ONLY / NOT EXECUTED / NOT ALEMBIC-MANAGED`。

未改任何 DDL 语句、函数契约、测试矩阵或 §11.24–§11.27 的技术结论；PG16 证据归属仍为“提交者（Claude）运行，ChatGPT 未独立复现”，PR #8 CI 不执行该设计 DDL。

### 2. PASS / FAIL / NOT RUN

| 项 | 结果 |
|---|---|
| 文件头不再把 `3c0de0f` 称为固定当前 HEAD | PASS |
| 明确 reviewed baseline = `3c0de0f`、review 时 tip = `87614bd` | PASS |
| 新增 HEAD、base、PR #2 基线 | PASS |
| DDL/设计语义未变 | PASS |
| PR #8 仍为 DESIGN ONLY / NOT EXECUTED | PASS |
| 文档提交触发 CI 检查 | 无（PR #8 当前 path filter 不包含 docs，`gh pr checks 8` 报告 no checks） |
| SQL/PG16/API/E2E、迁移/部署 | NOT RUN |

### 3. 自检

| 检查项 | 结果 |
|---|---|
| 起始 SHA 重读 = `87614bd` | PASS |
| 仅改 PR #8 两份设计文档 | PASS |
| 未改 PR #6/#2/main | PASS |
| 未执行 SQL/Alembic，未合并/部署 | PASS |

**结论:** OWN-034-R1 的小幅文档澄清已提交，PR #8 新 HEAD `7db897f`。PR #8 的 rebase 仍按 STACK-DEPENDENCY-RECHECK 等待 PR #6 OWN-033 独立复核完成后再执行。
