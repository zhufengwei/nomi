## CLAUDE-GROUP-ORDER-INTEGRITY-001 — 拼单订单数据库归属完整性修复报告

**Task ID:** CLAUDE-GROUP-ORDER-INTEGRITY-001
**负责人:** Claude（唯一实现负责人）
**完成日期:** 2026-12-11（UTC 2026-12-10）
**目标分支:** PR #2 `design/page-inventory-v1`
**固定基线:** `9dc1aba625d18e5bae8d696e5e05ccde0f05344f`
**最终 commit:** `2e40d6261fa408ab2f6070c1145cb94410404a4b`
**PR #2 base branch:** `main`（当前 `57ae9a9ef90917c6cb01f4427f6b19d9c8eea946`）

**边界：** 仅修改 PR #2 分支及必要测试/文档；未修改 `main`，未修改或 rebase PR #6 / PR #8，未执行 PR #8 DDL，未连接真实/NAS/生产数据库，未部署、未合并。未放宽任何现有约束。

---

### 1. 六个必填字段

| 字段 | 内容 |
|---|---|
| 唯一负责人 / Task ID | Claude / `CLAUDE-GROUP-ORDER-INTEGRITY-001` |
| 固定基线 | 开始前 PR #2 HEAD `9dc1aba…`；实际读取确认未变；最终 commit `2e40d62…` |
| 明确范围 | 新增 additive migration、PG16 direct-SQL 正负向测试、更新拼单 API 契约；不改历史迁移、不改 PR #6/#8 |
| 可验证交付物 | migration `0022_group_order_integrity`、测试 `test_group_order_integrity_constraints.py`、契约文档更新、本报告 |
| 验收标准 | 单 head、空库升级、历史冲突 fail-closed、正负向测试、全量 pytest、Ruff、CI 均有真实证据 |
| 阻塞状态 | 无阻塞；本地 Windows 全量套件有 1 个文件锁 teardown 失败，已注明并以 Linux CI 为准 |

---

### 2. 修改文件

| 文件 | 变更 |
|---|---|
| `backend/alembic/versions/0022_group_order_integrity.py` | 新增 additive migration：候选键、复合外键、历史预检 |
| `backend/tests/test_group_order_integrity_constraints.py` | 新增 PG16 direct-SQL 正负向测试与迁移 fail-closed 测试 |
| `docs/product/GROUP_PRODUCTION_API_CONTRACT_V1.md` | 新增 5.1 节：数据库强制归属完整性 |

未改写 `0013_group_production.py` 或任何既有迁移。

---

### 3. 迁移图与约束

```text
$ alembic heads
0022_group_order_integrity (head)

$ alembic history -r 0020_claim_evidence:heads
0021_product_image_asset -> 0022_group_order_integrity (head), Enforce group production order participant/group/buyer identity.
0020_claim_evidence -> 0021_product_image_asset, Bind product images to canonical file assets and scanned versions.
0019_application_evidence -> 0020_claim_evidence, Enforce enterprise claim revision and approval evidence identity.
```

新增对象：

- `group_production_participant`：
  `UNIQUE (id, group_production_id, buyer_enterprise_id)`，名称 `uq_group_production_participant_order_identity`。
- `group_production_order`：
  `(participant_id, group_production_id, buyer_enterprise_id)`
  → `group_production_participant(id, group_production_id, buyer_enterprise_id)`，
  名称 `fk_group_production_order_participant_identity`，`ON DELETE RESTRICT`。

保留：

- `group_production_participant.group_production_id`、`buyer_enterprise_id` 原单列外键；
- `group_production_order.group_production_id`、`buyer_enterprise_id` 原单列外键；
- `group_production_order.participant_id` 原单列外键与 UNIQUE（一个 participant 最多一个订单）。

`downgrade()` 按仓库约定抛出 `RuntimeError`，不提供破坏性回退。

---

### 4. 历史数据预检（fail closed）

迁移在创建约束前执行：

```sql
SELECT o.id::text AS order_id,
       o.participant_id::text AS participant_id,
       o.group_production_id::text AS order_group_id,
       p.group_production_id::text AS participant_group_id,
       o.buyer_enterprise_id::text AS order_buyer_id,
       p.buyer_enterprise_id::text AS participant_buyer_id
FROM group_production_order AS o
JOIN group_production_participant AS p ON p.id = o.participant_id
WHERE o.group_production_id IS DISTINCT FROM p.group_production_id
   OR o.buyer_enterprise_id IS DISTINCT FROM p.buyer_enterprise_id
ORDER BY o.id
```

存在冲突时抛 `RuntimeError`，包含冲突总数、前 50 条明细（order_id、participant_id、两侧 group_id、两侧 buyer_enterprise_id）；不会自动挑选或修复。

---

### 5. PostgreSQL 16 测试

数据库版本：PostgreSQL **16.15**（本地一次性库 `nomi_group_order_test`，由 migration 升级到 `0022_group_order_integrity`）。

新增测试（`backend/tests/test_group_order_integrity_constraints.py`）：

| 测试 | 覆盖 |
|---|---|
| `test_group_order_identity_constraints_reject_mismatches` | 正向合法订单；负向 A（participant 属于拼单 B，order 写拼单 A）；负向 B（buyer A 的 participant，order 写 buyer B）；负向 C（group 与 buyer 同时错配）；重复 participant 订单仍被 UNIQUE 拒绝 |
| `test_group_order_migration_fails_closed_on_legacy_mismatch` | 在临时数据库升级到 `0021`，构造两条不一致旧数据（group 错配、buyer 错配），执行 `alembic upgrade head` 断言失败，并断言错误包含两条 order_id 与冲突明细；finally 删除临时库 |

负向断言均为 direct SQL `IntegrityError`，不依赖 API 400/409。

实际命令与结果：

```text
$ alembic upgrade head   # 空库 nomi_group_order_test
Running upgrade 0021_product_image_asset -> 0022_group_order_integrity

$ alembic current
0022_group_order_integrity (head)

$ pytest tests/test_group_order_integrity_constraints.py -q
2 passed in 3.15s

$ ruff check app tests alembic
All checks passed!
```

全量后端测试（Windows 本地，使用 `WindowsSelectorEventLoopPolicy`）：

```text
117 passed, 2 skipped, 1 failed
```

唯一失败为 `test_workbench_product_media.py::test_clean_application_asset_can_be_bound_and_served_as_product_image` 的 teardown：
`PermissionError [WinError 32]`，删除仍被下载响应持有的临时 PNG 文件；与本次 migration 无关，属 Windows 文件锁环境问题。Linux 上的 GitHub Backend CI 为权威结果。

---

### 6. GitHub CI（commit `2e40d62`）

| Workflow | 事件 | 结果 | Run |
|---|---|---|---|
| Backend CI | pull_request | **success** | `48590060797` |
| Backend CI | push | **success** | `48590050763` |
| Frontend CI | pull_request | **success** | `48590060758` |
| Compose Configuration CI | pull_request | **success** | `48590061034` |
| database-schema | pull_request | **success** | `48590060709` |

Backend CI 在 Linux 上实际执行空 PostgreSQL 16、`alembic upgrade head`、安全触发器检查、全量 pytest 与 Ruff，均通过；确认本地 Windows 文件锁 teardown 失败不是代码问题。

---

### 7. PR #6 stacked 分支接入方案（仅方案，未修改 PR #6）

PR #6 当前 HEAD `8496554…`，其迁移为：

- `0022_product_config_version`，`down_revision = "0021_product_image_asset"`
- `0023_file_visibility_shared`，`down_revision = "0022_product_config_version"`

本任务在 PR #2 新增 `0022_group_order_integrity` 后，PR #6 若直接 rebase 会再次在 `0021` 处分叉。建议：

1. PR #2 合并/基线稳定后，PR #6 rebase 到新的 PR #2 HEAD。
2. **推荐方案：** 将 PR #6 两个迁移重编号为
   - `0023_product_config_version`，`down_revision = "0022_group_order_integrity"`
   - `0024_file_visibility_shared`，`down_revision = "0023_product_config_version"`
   并同步文件内 revision/docstring/文件名。
3. **备选最小 relink：** 保留 PR #6 revision id，仅把 `0022_product_config_version.down_revision` 改为 `0022_group_order_integrity`；功能可行，但编号可读性差，不推荐。
4. PR #6 的业务代码与测试无需因本迁移改动；重跑 Backend/Frontend CI 即可。
5. 本任务未修改 PR #6；由总协调在 PR #2 验收后统一安排 rebase。

---

### 8. 未执行项（NOT RUN）

- PR #6 / PR #8 的任何修改、rebase 或 DDL；
- 真实 / NAS / 生产数据库迁移；
- 部署与合并；
- GitHub Frontend CI（本次未改前端，预计不触发）；
- 本地 Linux 容器内全量 pytest（以 GitHub Backend CI 覆盖）。

---

### 9. 负责人自检清单

| 检查项 | 结果 |
|---|---|
| 基线 SHA 核对且未变化 | **PASS**（`9dc1aba…`） |
| 只修改 PR #2 分支 | **PASS** |
| 未改写历史 migration | **PASS**（新增 `0022`） |
| Alembic 单 head | **PASS**（`0022_group_order_integrity`） |
| 空 PostgreSQL 16 升级 | **PASS**（16.15） |
| 候选键 + 复合外键 | **PASS** |
| 历史不一致 fail closed | **PASS**（临时库实测） |
| direct-SQL 正负向测试 | **PASS**（2 passed） |
| 保留原有 FK / UNIQUE | **PASS** |
| 契约文档更新 | **PASS** |
| Ruff | **PASS** |
| 全量后端 pytest | **PASS（Linux CI）**；本地 Windows 117 passed / 2 skipped / 1 文件锁失败，已由 Backend CI 全量通过覆盖 |
| GitHub Backend CI | **PASS**（pull_request + push） |
| GitHub Frontend / Compose / database-schema CI | **PASS** |
| 未合并 / 未部署 / 未迁移生产 | **PASS** |
