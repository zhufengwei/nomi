## OWN-028 / OWN-030 — PR #6 upload_session fixture 同步与防漂移门禁（Claude 修复报告）

**对应审查:** PR #6 #7606688736（OWN-030 修改边界）、#7606539628 / #7606788068（OWN-028）。
**起始基线:** PR #6 HEAD `6bf608eae731f65774df7bb57b599f53bd058693`；base / PR #2 `a58d424637d867a5e0cc77ff6b8e08c51d610390`。提交前重读，未漂移。
**新 HEAD:** `f5d6c639ae3c8fc5b66541636314ee72bde6ea8a`（`fix/nomi-core-acceptance-v1`）。
**PR #8 基线:** `d94573335ef9ca946016a63237f92c6f81f312c5`（未修改、未 rebase）。
**性质:** 仅修改 PR #6 fixture / 两条 workflow / 门禁脚本 / 部署文档；未改 PR #2、PR #8、main；未合并、未部署、未执行真实迁移。

### 1. fixture 同步（完整 C.1，不是补单列）

`backend/scripts/upload_session_acl_fixture.sql` 的 `CREATE TABLE upload_session` 块现与 PR #8 HEAD `d945733` 的 C.1 **逐字一致**（本地 `diff` 为空），包括：

- 新增 `consumed_scan_job_id UUID REFERENCES supplier_attachment_scan_job(id) ON DELETE RESTRICT`；
- `ck_upload_session_consumed` 更新为：未消费时五个 consumed 字段全 NULL；消费后 `consumed_scan_job_id` 必须非 NULL；
- 其余全部列、FK、CHECK、两个索引保持不变。

头部来源声明与机器可读头更新为：

```text
-- at commit d94573335ef9ca946016a63237f92c6f81f312c5
-- SOURCE_SHA: d94573335ef9ca946016a63237f92c6f81f312c5
```

**CI-only 前置表：** database-schema 只应用 bootstrap SQL `0001–0005`，而 `supplier_attachment_scan_job` 由 Alembic `0006` 创建，新 FK 在该 job 会找不到目标表。fixture 因此增加：

```sql
CREATE TABLE IF NOT EXISTS supplier_attachment_scan_job (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid()
);
```

并注明：compose-ci 已执行真实迁移，该语句为 no-op，FK 指向真实表。漂移比较只取 C.1 块，不受该前置表影响。

### 2. 防漂移门禁（新增脚本 + 两条 workflow）

新增 `backend/scripts/check_upload_session_fixture.py`：

1. 从 fixture 头读取 `SOURCE_SHA`（缺失即 exit 2）；
2. 提取 `CREATE TABLE upload_session (...)` 块，去除 `--` 注释并规范化空白后比较：
   - fixture ↔ **该 SOURCE_SHA 提交**的 C.1；
   - 该提交 C.1 ↔ **PR #8 分支 tip** 的 C.1。
3. 任一不一致输出 unified diff 并 exit 1；提示重新同步并更新 `SOURCE_SHA`。

两条 workflow 在数据库步骤之前新增 `Verify upload_session fixture matches PR #8 C.1 (drift gate)`：

```bash
git fetch --no-tags --depth=1 origin design/enterprise-upload-lifecycle-v1
git show FETCH_HEAD:docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1_DDL_DRAFT.sql > "$RUNNER_TEMP/pr8-c1-tip.sql"
git fetch --no-tags --depth=1 origin "$SOURCE_SHA"
git show "$SOURCE_SHA":docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1_DDL_DRAFT.sql > "$RUNNER_TEMP/pr8-c1-source.sql"
python3 backend/scripts/check_upload_session_fixture.py --fixture ... --ddl-at-source ... --ddl-at-tip ...
```

fail-closed：PR #8 分支或来源提交不可获取、fixture 与来源不一致、PR #8 C.1 已前进而 fixture 未重同步，job 均失败，不跳过。两条 workflow 的触发路径同时加入 `grant_runtime_role.sql`、fixture 与 checker，单独修改这些文件也会运行门禁。

## 3. 列级负向探针

upload_session 门禁改为可复用断言函数 `assert_upload_session_acl`，在任何改动后都执行同一有效权限检查（含角色继承与残留列级 ACL）。步骤顺序：

```text
fixture → grant 脚本 → 正向断言
GRANT DELETE → 断言必须失败 → REVOKE → 正向断言
GRANT UPDATE (consumed_scan_job_id) → 断言必须失败 → REVOKE → 正向断言
```

正向断言保持不变：runtime `SELECT`、`INSERT`、`UPDATE(revoked_at)`；表级 `UPDATE/DELETE/TRUNCATE` 与除 `revoked_at` 外所有列的 UPDATE 全部拒绝；attachment 最小授权不变。

### 4. 本地 PG16 实测（一次性容器，已删除）

PostgreSQL 16（`postgres:16-alpine`），应用 bootstrap `0001–0005`（88 表）→ 创建 `nomi_runtime` → fixture → `grant_runtime_role.sql`：

```text
== positive
rc=0
== grant DELETE
negative rc=3 (expect nonzero)
ERROR:  runtime has a forbidden upload_session table privilege
== restored
rc=0
== grant UPDATE (consumed_scan_job_id)
negative rc=3 (expect nonzero)
ERROR:  runtime can UPDATE upload_session.consumed_scan_job_id
== restored 2
rc=0
```

漂移脚本本地场景：

```text
fixture 与来源一致            PASS, rc=0
删除 consumed_scan_job_id 列  rc=1（unified diff + 要求重新同步）
PR #8 tip 改变 CHECK          rc=1（要求重新同步并更新 SOURCE_SHA）
缺少 SOURCE_SHA 头            rc=2
```

### 5. GitHub Actions（新 HEAD `f5d6c63`）

| 工作流 | 运行 | 结果 |
|---|---|---|
| database-schema | #48692400794（PR）/ #48692393433（push） | success |
| Compose Configuration CI | #48692400847（PR）/ #48692393436（push） | success |
| Backend CI | #48692400782（PR）/ #48692393469（push） | success |
| Frontend CI | #48692400790（PR） | success |

新步骤均**实际执行**（非 skipped）：`postgres16-schema` step 4 / `compose-config` step 3 为漂移门禁；`postgres16-schema` step 9 / `compose-config` step 12 为 upload_session 门禁。关键原始日志：

```text
PASS: fixture C.1 is identical to PR #8 C.1 at d94573335ef9ca946016a63237f92c6f81f312c5 and at the branch tip

ERROR:  runtime has a forbidden upload_session table privilege
ERROR:  runtime can UPDATE upload_session.consumed_scan_job_id
```

最后两行分别来自 DELETE 与 `consumed_scan_job_id` 列级 UPDATE 负向注入；步骤随后撤销授权并再次正向断言通过，因此 job 以 exit 0 结束。步骤使用 `set -euo pipefail`；若任一负向注入未被门禁发现，step 会打印 “failed to detect …” 并 exit 1。

### 6. PASS / FAIL / NOT RUN

| 项 | 结果 |
|---|---|
| fixture 与 PR #8 `d945733` C.1 逐字一致（本地 diff） | PASS |
| 全部列/FK/CHECK 同步，含 consumed_scan_job_id | PASS |
| 来源 SHA 显式声明并被门禁校验 | PASS |
| fixture ↔ 来源提交 ↔ PR #8 tip 规范化比较 | PASS |
| 漂移时 fail closed（列缺失 / tip 前进 / 缺 SHA） | PASS |
| `GRANT DELETE` 负向探针 | PASS |
| `GRANT UPDATE (consumed_scan_job_id)` 负向探针 | PASS |
| 撤销后正向断言恢复 | PASS |
| worker / migration / function / HTTP/API/E2E | NOT RUN（本次仅 ACL fixture 门禁，不表述为完整验收） |
| PR #8 rebase / F.4b-F.5b 四函数门禁 | 未做（按 OWN-029 依赖顺序，待本修复稳定后再执行） |

### 7. 自检

| 检查项 | 结果 |
|---|---|
| 起始 SHA 重读 = `6bf608e` | PASS |
| 仅改 PR #6 fixture/workflow/脚本/文档 | PASS |
| 未改 PR #2、PR #8 DDL、main | PASS |
| 未合并、未部署、未连真实库、未改 secrets | PASS |
| 探针容器已删除 | PASS |
| 未触碰 `frontend/src/app/enroll/page.tsx` | PASS |

**已知边界:** 漂移门禁依赖 PR #8 分支与其来源提交可获取；分支删除或 force-push 使 SHA 不可达时 CI 会失败（fail closed），需要重新同步 fixture 并更新 `SOURCE_SHA`。upload_session 迁移落地后应删除 fixture 并把该步骤指向真实迁移，不得删除门禁。

**结论:** OWN-028 已在 PR #6 闭合。新 HEAD `f5d6c63`，两条数据库 workflow 实际执行漂移门禁与 `consumed_scan_job_id` 列级负向探针并通过；PR #8 保持 `d945733`，等待 OWN-029 的 rebase/F.4b-F.5b 后续任务。
