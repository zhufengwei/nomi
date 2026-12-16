## OWN-034 — PR #8 rebase 后设计基线声明对齐（Claude 修复报告）

**对应审查:** PR #8 #7607514731。
**起始基线:** PR #8 HEAD `3c0de0f383ff086d44c847c3895161687ff0a09e`；base PR #6 `f5d6c639ae3c8fc5b66541636314ee72bde6ea8a`；PR #2 `a58d424637d867a5e0cc77ff6b8e08c51d610390`。提交前重读，未漂移。
**新 HEAD:** `87614bda7f98f2b36d0faa9b6a62fc0ee7dfe63b`；同一 base。
**性质:** 仅修改 PR #8 两份设计文档；未改设计语义、PR #6/#2/main，未合并、未部署、未执行真实迁移。

### 1. 修改内容

1. **当前基线统一**：两份文件顶部现在都声明
   - PR #8 HEAD `3c0de0f...`（本次提交前）→ 提交后 HEAD `87614bd`；
   - base PR #6 HEAD `f5d6c63...`；PR #6 base / PR #2 HEAD `a58d424...`；
   - 迁移链仍止于 `0024_file_visibility_shared`。
2. **旧基线移入历史**：`21554b0`（旧 PR #6）、`d945733`（旧 PR #8 tip）、`44cd17b`（rebase 前 E.11 头）现在只出现在“Historical pre-rebase baseline (kept only as history)”中，不再作为当前声明。
3. **其他过期基线标注**：§11.24 的 `93bf5e6` 基线改为“Baseline at the time of this section (historical)”；revision-3 era 的 `8fcb02e` 分支基线改为“Historical branch baseline”；§11.27 的写路径清单改为“historical pre-E.11 state: 44cd17b / 21554b0”。
4. **证据归属**：DDL PART H 与设计文档 §11.27 明确：
   - PG16 正反向矩阵是提交者（Claude）执行报告，ChatGPT 尚未独立复现；
   - PR #8 CI 不执行该 DDL；PR #8 的 workflow 运行只覆盖 PR #6 fixture 漂移门禁与 upload_session / membership ACL 门禁。
5. `DESIGN ONLY / NOT EXECUTED / NOT ALEMBIC-MANAGED / DO NOT RUN` 保留不变；“All are NOT RUN”改为“Except for the submitter-reported checks noted at the end of this section”。

### 2. 核对结果

- `git diff --stat 93bf5e6 f5d6c63 -- backend/app backend/alembic backend/tests` 为空，继续支持“`569ea27` 与 `f5d6c63` 之间 app/alembic/tests 字节相同、行号证据仍有效”的声明。
- 两份文件中 `21554b0` / `d945733` / `44cd17b` 仅剩历史上下文；顶部各只有一处 `Current baseline`。
- Diff：2 文件，23 insertions / 11 deletions，均为声明与归属文字，无 DDL 语义变化。

### 3. PASS / FAIL / NOT RUN

| 项 | 结果 |
|---|---|
| 两文件顶部 current baseline 一致且指向 `3c0de0f`/`f5d6c63`/`a58d424` | PASS |
| 旧 SHA 仅作为历史标签出现 | PASS |
| 迁移链仍为 `0024_file_visibility_shared` | PASS |
| app/alembic/tests 字节相同声明复核 | PASS（diff 为空） |
| PG16 证据与 CI 范围归属标注 | PASS |
| 仅修改两份设计文档 | PASS |
| GitHub Actions | 未触发（docs-only，两个路径不在任何 workflow filter 中） |
| PG16 重跑 / HTTP/API/E2E | NOT RUN（本次只改文档声明） |

### 4. 自检

| 检查项 | 结果 |
|---|---|
| 提交前重读 PR #8 HEAD | PASS（3c0de0f 未漂移） |
| 未改 PR #6/#2/main | PASS |
| 未合并、未部署、未连真实库、未改 secrets | PASS |
| 未触碰 `frontend/src/app/enroll/page.tsx` | PASS |
| DESIGN ONLY / NOT EXECUTED / NOT ALEMBIC-MANAGED 保留 | PASS |

**结论:** OWN-034 已闭合。PR #8 新 HEAD `87614bd`，两份设计文档不再存在互相冲突的 current baseline；PG16 证据明确标注为提交者执行、未经 ChatGPT 独立复现，CI 范围不再被夸大。
