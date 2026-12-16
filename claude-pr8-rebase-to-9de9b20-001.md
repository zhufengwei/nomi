## CLAUDE-PR8-REBASE-TO-PR6-F49C3E3 — PR #8 已 rebase 到 PR #6 `9de9b20`（Claude 交付报告）

**对应任务:** PR #8 #7608150362；HOLD 报告 #7608207830；人工确认目标 SHA = `9de9b20`。
**执行前重读（2026-12-11T03:00Z 左右）:** PR #6 HEAD `9de9b201d3a9c046060f8c5f0fad9e09fd2dbedb`；PR #8 HEAD `7db897f687b78efb75870aa50031f89231002009`；PR #2 HEAD `4610327fa8f9c47b57696e0370f18be96603bfa2`。与确认的目标一致，无进一步漂移。
**新 HEAD / base:** PR #8 HEAD `8dcc548338c578c7bddd27e03b9002ed6c2e8ca8`；base 分支 `fix/nomi-core-acceptance-v1` @ `9de9b20`；PR #2 `4610327`；PR #8 保持 Draft。
**性质:** 仅 PR #8 设计文档/DDL 草案及 rebase。未改 PR #6/#2/main；未执行 SQL/PG16/Alembic/API/E2E；未合并、未部署。

### 1. 提交图与冲突

```text
9de9b20 (PR #6 HEAD)
  └─ eed0b01 … 02f59b7   （24 个设计提交，原顺序 replay，不 squash / 不 merge）
       └─ 8dcc548       docs(pr8): rebase the design baseline onto PR #6 9de9b20
```

- `git cherry-pick f5d6c63..7db897f`：**rc=0，无冲突，无提交丢弃**。24 个提交逐一 replay，消息与顺序保持不变。
- `git diff --quiet 7db897f 02f59b7 -- docs/architecture` **PASS**：replay 后设计树与 rebase 前完全一致。
- `git diff --name-only 9de9b20..8dcc548`：仅
  - `docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1.md`（1502 行）
  - `docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1_DDL_DRAFT.sql`（4848 行）
- `git diff --stat 9de9b20..8dcc548`：2 files changed, 6350 insertions(+), 0 deletions（相对新 base 只新增两份设计文档）。

### 2. SHA 映射（旧 → 新）

| # | 旧 SHA | 新 SHA | # | 旧 SHA | 新 SHA |
|---|---|---|---|---|---|
| 1 | `534c49c` | `eed0b01` | 13 | `c416609` | `daff4e4` |
| 2 | `a4b9631` | `e37c4ac` | 14 | `c5b3a9a` | `1187148` |
| 3 | `e67e1c0` | `f78b96a` | 15 | `277cf58` | `e68690f` |
| 4 | `48a8458` | `83ed1b3` | 16 | `7169107` | `146f13f` |
| 5 | `d2fd1ed` | `c73560c` | 17 | `4ac2304` | `91e8555` |
| 6 | `90fd398` | `83a6161` | 18 | `03e9ceb` | `1699511` |
| 7 | `071e87c` | `ade67fa` | 19 | `afca5a2` | `24b1177` |
| 8 | `2f428d5` | `2b1d02c` | 20 | `1ce0449` | `cb38f5c` |
| 9 | `245378e` | `3c8722d` | 21 | `0b68696` | `0c15702` |
| 10 | `3fe37fb` | `60baea1` | 22 | `3c0de0f` | `66b16d6` |
| 11 | `85308aa` | `ad0f9be` | 23 | `87614bd` | `673f866` |
| 12 | `de4f43b` | `f163dbb` | 24 | `7db897f` | `02f59b7` |

基线提交：`8dcc548`（仅有本节所述的文档基线更新）。

### 3. 文档/DDL 基线更新

- `ENTERPRISE_UPLOAD_LIFECYCLE_V1.md` 头部（第 4–5 行）与 `ENTERPRISE_UPLOAD_LIFECYCLE_V1_DDL_DRAFT.sql` 头部（第 4–16 行）：
  - Reviewed design baseline 保持 OWN-034 的审查快照：PR #8 `3c0de0f` on PR #6 `f5d6c63`；
  - OWN-034 文档提交后的 pre-rebase tip 记为 `7db897f`；
  - 本次 rebase 后 base = PR #6 `9de9b20`，PR #2 = `4610327`，迁移链仍止于 `0024_file_visibility_shared`；
  - 旧 PR #6 `f5d6c63`、PR #8 `3c0de0f`/`87614bd`/`7db897f`、PR #2 `a58d424` 只作为历史；
  - 明确“rebase 后精确 tip 见 PR 评论，不在文件内再声明固定 HEAD”，避免提交后立即过期；
  - OWN-029 addendum 标注 `f5d6c63` 为历史 base，并说明四函数 switch 与 fixture gate 在 `9de9b20` 仍然存在；
  - §11.27 的 PR #6 依赖更新为 “APPLIED at `f5d6c63`; still present at `9de9b20`”，并补充 OWN-033 的角色属性收敛/授权前 catalog 自检不改变 E.11 契约。
- 证据有效性：实测 `git diff --stat 569ea27 9de9b20 -- backend/app backend/alembic backend/tests` 为空，文档中的 “byte-identical between `569ea27` and `9de9b20`” 成立，证据行号继续有效。
- 保持 `DESIGN ONLY / NOT EXECUTED / NOT ALEMBIC-MANAGED / DO NOT RUN`；未改任何 DDL 语义、函数契约或测试矩阵。PR #8 CI 不执行该 DDL。

### 4. 与最新 PR #6 grant/fixture 的一致性重检

- E.11 四函数签名仍完整存在于 PR #6 `grant_runtime_role.sql`：`nomi_invite_enterprise_member(uuid,uuid,uuid,varchar)`、`nomi_respond_membership_invitation(uuid,uuid,boolean)`、`nomi_revoke_membership_invitation(uuid,uuid,uuid)`、`nomi_update_enterprise_member(uuid,uuid,uuid,varchar,varchar)`；F.4b/F.5b 的 complete-set 契约未变。
- Fixture 漂移门禁：
  - 本地以 PR #6 `upload_session_acl_fixture.sql`、SOURCE_SHA `d945733` 的 C.1、rebase 后 tip 的 C.1 运行 `check_upload_session_fixture.py`：`PASS: fixture C.1 is identical … at d945733… and at the branch tip`，rc=0。
  - rebase 后 PR #8 触发的 `postgres16-schema` run 48702651018 中该 step 实际执行并通过（step 日志：同一条 PASS）。
- OWN-022 replay/application gate、OWN-024 membership authorization、canonical lock order（enterprise → membership；session → membership/enterprise `FOR SHARE`）均随 replay 原样保留；本次未改设计语义，未发现需要登记的新问题。
- 注意（仅登记，未改 PR #6）：fixture 的 `SOURCE_SHA` 仍指向 rebase 前的 `d945733`，该提交已不在任何分支 tip 上；按既有行为 GitHub 仍可按 SHA 获取，上述本地与 CI 校验均已证明可获取且内容一致。若未来该对象被回收，需要由 PR #6 侧重新同步 fixture（不在本任务边界内）。

### 5. CI 结果（新 HEAD `8dcc548`）

| 工作流 | 运行 | 结果 |
|---|---|---|
| Backend CI | https://github.com/zhufengwei/nomi/actions/runs/48702651025 | success |
| Compose Configuration CI | https://github.com/zhufengwei/nomi/actions/runs/48702651027 | success |
| database-schema（含 fixture 漂移门禁） | https://github.com/zhufengwei/nomi/actions/runs/48702651018 | success |
| Frontend CI | 未触发（PR 变更集仅 docs） | — |

PR #8 仍为 Draft；这些 CI 运行 PR #6 的后端/Compose/schema 回归与 fixture 门禁，不执行 PR #8 设计 DDL。

### 6. PASS / FAIL / NOT RUN

| 项 | 结果 |
|---|---|
| 执行前重读 base，无进一步漂移 | PASS |
| 24 个设计提交按原顺序 replay，无冲突/丢弃 | PASS |
| replay 后设计树与 `7db897f` 完全一致 | PASS |
| 文档/DDL 基线、父 SHA、PR #2、迁移链更新 | PASS |
| 旧 SHA 仅作为历史 | PASS |
| 与 PR #6 四函数/fixture 一致性 | PASS（本地 + CI） |
| PR #8 保持 DESIGN ONLY / Draft | PASS |
| PR #8 三条 CI | PASS |
| SQL/PG16/Alembic/API/E2E、真实迁移/部署 | NOT RUN |
| 修改 PR #6/#2/main | 未做 |

**结论:** PR #8 已按确认的 `9de9b20` 完成 rebase，新 HEAD `8dcc548`，base `9de9b20`，无冲突；设计语义未变，基线/父 SHA/PR #2/PR #6 状态与 fixture 一致性已更新并验证。等待 ChatGPT 独立复审。
