## CLAUDE-PR6-INTEGRATE-002 — 接入最新主线并修复迁移编号冲突报告

**Task ID:** CLAUDE-PR6-INTEGRATE-002
**负责人:** Claude（唯一实现负责人）
**完成日期:** 2026-12-11（UTC 2026-12-10）
**目标 PR:** #6 `fix/nomi-core-acceptance-v1`（任务正文写 `feat/workbench-file-sharing`，但该分支不存在；PR #6 实际 head 为 `fix/nomi-core-acceptance-v1`，起始 HEAD 与任务一致为 `8496554…`，按实际 PR 分支执行）
**PR #2 集成基线:** `2e40d6261fa408ab2f6070c1145cb94410404a4b`
**PR #6 修复前 HEAD:** `849655499a02ef67eaa3451fb98fff74ae30cbc4`
**PR #6 修复后 HEAD:** `8fcb02e9f3d392f3f47344421dda32b779ca540e`
**备份 ref:** `backup/pr6-before-integrate-8496554`（指向 `8496554…`，已推送）

**边界：** 仅修改 PR #6 分支；未修改 `main`，未修改 PR #8，未执行 PR #8 DDL，未连接真实/NAS/生产数据库，未部署、未合并。未删除旧备份。

---

### 1. 更新方式

| 项目 | 结果 |
|---|---|
| 备份 ref | `backup/pr6-before-integrate-8496554` → `8496554…`，远程已确认 |
| 更新方式 | `git rebase origin/design/page-inventory-v1`（即 `2e40d62…`） |
| rebase 结果 | 12/12 提交干净应用，无冲突 |
| 推送 | `git push --force-with-lease=fix/nomi-core-acceptance-v1:8496554…` → `8496554...8fcb02e (forced update)` |
| PR 描述 | 已更新 base/head SHA、迁移编号、备份 ref |

---

### 2. Alembic 迁移图

PR #2 的 `0022_group_order_integrity` 保持不动；PR #6 两个迁移重编号并接续：

| 旧 revision / 文件 | 新 revision / 文件 | down_revision |
|---|---|---|
| `0022_product_config_version` | `0023_product_config_version` | `0022_group_order_integrity` |
| `0023_file_visibility_shared` | `0024_file_visibility_shared` | `0023_product_config_version` |

真实输出：

```text
$ alembic heads
0024_file_visibility_shared (head)

$ alembic history -r 0021_product_image_asset:heads
0023_product_config_version -> 0024_file_visibility_shared (head), Allow explicitly shared enterprise files for partner read access.
0022_group_order_integrity -> 0023_product_config_version, Add a monotonic configuration version for product optimistic locking.
0021_product_image_asset -> 0022_group_order_integrity, Enforce group production order participant/group/buyer identity.
0020_claim_evidence -> 0021_product_image_asset, Bind product images to canonical file assets and scanned versions.
```

全图唯一 head，revision ID 全局唯一；未改写 PR #2 历史迁移。

---

### 3. `0024_file_visibility_shared` 精确约束处理

基线 `file_asset` 上实际只有一个 visibility CHECK（已在 PostgreSQL 16 查询确认）：

```text
file_asset_visibility_check | CHECK (visibility IN ('private','shared_with_operator','restricted','public'))
```

新迁移不再使用 `pg_get_constraintdef(...) ILIKE '%visibility%'` 动态删除，而是：

1. 查询 `file_asset` 上定义含 visibility 的 CHECK；
2. 断言数量恰好为 1，且名称必须为 `file_asset_visibility_check`，否则 `RuntimeError`；
3. 解析约束定义中的值集合，断言等于 `{private, shared_with_operator, restricted, public}`，否则失败；
4. 断言新约束 `ck_file_asset_visibility` 尚不存在；
5. 按精确名称删除旧约束，创建仅包含预期值的新约束。

新增测试：

- `test_file_visibility_migration_fails_closed_without_legacy_constraint`
  在临时 PG16 库升级到 `0023`，删除旧约束后执行 `alembic upgrade head`，断言迁移失败且错误包含“Expected exactly one legacy file_asset visibility CHECK named file_asset_visibility_check”。

升级后实际约束：

```text
ck_file_asset_visibility | CHECK (visibility IN ('private','public','restricted','shared','shared_with_operator'))
```

---

### 4. database-schema workflow

`.github/workflows/database-schema.yml` 的 push / pull_request paths 均已加入：

```text
- "backend/alembic/versions/**"
```

保留 `backend/alembic/sql/**`、`docker-compose.yml`、`docker-compose.schema-test.yml` 与 workflow 自身。迁移文件变化现在会自动触发 PG16 schema workflow，无需手动 dispatch。

---

### 5. 空 PostgreSQL 16 验证

一次性空库 `nomi_pr6_integrate_002_test`（PostgreSQL 16.15）：

```text
$ alembic upgrade head
Running upgrade 0022_group_order_integrity -> 0023_product_config_version
Running upgrade 0023_product_config_version -> 0024_file_visibility_shared

$ alembic current
0024_file_visibility_shared (head)
```

---

### 6. 后端与前端验证

```text
$ pytest tests -q
124 passed, 2 skipped

$ ruff check app tests alembic
All checks passed!
```

前端（Node 24.16.0 / npm 11.13.0）：

| 命令 | 结果 |
|---|---|
| `npm ci --no-audit --no-fund` | added 417 packages |
| `npm run lint` | PASS |
| `npm run typecheck` | PASS |
| `npm test` | 4 passed |
| `npm run build` | PASS（19 routes） |

保留：`frontend/package-lock.json` 与 `npm ci`、搜索字段披露修复、session membership 约束、owner guard、扫描 fail-closed 行为；未降低任何安全边界。

---

### 7. GitHub CI（最终 HEAD `8fcb02e`）

| Workflow | 事件 | 结果 | Run |
|---|---|---|---|
| Backend CI | pull_request | **success** | `48592738603` |
| Backend CI | push | **success** | `48592723714` |
| Frontend CI | pull_request | **success** | `48592738720` |
| Frontend CI | push | **success** | `48592723728` |
| database-schema | pull_request | **success** | `48592738445` |
| database-schema | push | **success** | `48592723700` |
| Compose Configuration CI | — | **NOT RUN** | 未命中 paths |

`database-schema` 在本次 migration/workflow 变更后自动触发（不再需要手动 dispatch），push 与 pull_request 均成功。

### 7.1 总协调验收补充（评论 #7592743789）落实

1. **P1 搜索披露修复已在最终 SHA 保留**
   - `backend/app/api/workbench.py:291-295`：enterprise 的 `name` / `enterprise_name` 由 `e.is_own OR e.searchable_fields ? 'name'` 控制。
   - `:344-348`：factory 的 `name`（profile_name）/ `enterprise_name` 同样受 `name` 授权控制。
   - `:397-398`：product 结果的 `enterprise_name` 同样受 `name` 授权控制。
   - `backend/tests/test_factory_workbench_search.py` 覆盖：
     - location-only：`:545-546` 断言 `name` 与 `enterprise_name` 均为 `None`，location 可见；
     - products-only：`:561-563` 产品名可见、企业名与 location 为 `None`；
     - business_types-only：`:580-582` 名称与 location 为 `None`；
     - name-authorized：`:527` 工厂名称正常返回；
     - own-enterprise：`:527` 同一响应包含本企业 `Owner Huzhou Factory`，证明 `is_own` 路径可见。
   - 最终 SHA 定向复跑：
     ```text
     pytest tests/test_factory_workbench_search.py tests/test_workbench_files_shared_factory.py -q
     2 passed
     ```
     （共享文件/会话 membership 约束同时复验通过；全量套件为 124 passed / 2 skipped。）

2. **前端可重复构建已验证**
   - 最终 SHA 含 `frontend/package-lock.json`，CI 使用 `npm ci --no-audit --no-fund`。
   - 本地 `npm ci` 安装 417 packages；lint、typecheck、4 项单测、production build 均通过。

3. **页面/API 矩阵的最终 SHA 变更清单（矩阵由总协调更新，未擅自改写）**
   - 后端 API：`/workbench/search`；`/workbench/partners`、`/workbench/partners/{id}`；`/workbench/files`（upload-intents、列表、详情、relations、visibility、content）；`/workbench/products`（列表、创建、详情、更新）；`/workbench/products/{id}/structure`、`/commercial-terms`；`/workbench/products/{id}/images`（upload-intents、bind、列表、patch、delete、content）。
   - 前端路由：`/workbench/search`、`/workbench/files`、`/workbench/group-productions`、`/workbench/products`。
   - 新增/变更测试：`test_factory_workbench_search.py`、`test_file_streaming.py`、`test_workbench_files_shared_factory.py`、`test_workbench_product_configuration.py`、`test_file_visibility_migration_precheck.py`。
   - 矩阵文件 `docs/product/PAGE_API_DATA_MATRIX_V1.md` 未在本次整合中改写，等待总协调基于最终 SHA 更新。

---

### 8. 未执行项（NOT RUN）

- Compose Configuration CI：最终 HEAD 未命中其 paths（PR #6 相对新基线未改 `docker-compose.yml`；force-push 内容差异不含 Compose 文件）。PR #2 的同一 Compose 配置在 `2e40d62` 已通过（run `48590061034`），但本 PR 最终 SHA 的 Compose 结果为 **NOT RUN**。
- 真实/NAS/生产数据库迁移、部署、合并：按边界禁止。
- PR #8 的任何修改或 DDL。

---

### 9. 负责人自检清单

| 检查项 | 结果 |
|---|---|
| 任务分支与 PR 实际分支差异已记录 | **PASS**（任务写 `feat/workbench-file-sharing`，实际为 `fix/nomi-core-acceptance-v1`，HEAD 一致） |
| 备份 ref 已创建并远程确认 | **PASS** |
| rebase 到 PR #2 `2e40d62` | **PASS**（12/12 无冲突） |
| PR #2 `0022_group_order_integrity` 未改写 | **PASS** |
| PR #6 迁移重编号 0023/0024 | **PASS** |
| 全图单 head、revision 唯一 | **PASS** |
| 0024 精确约束预检与 fail-closed | **PASS** |
| database-schema 监听 `backend/alembic/versions/**` | **PASS** |
| 空 PG16 升级/current | **PASS**（0024） |
| 后端全量 pytest | **PASS**（124 passed / 2 skipped） |
| Ruff | **PASS** |
| 前端 npm ci/lint/typecheck/test/build | **PASS** |
| 搜索披露五类场景在最终 SHA 覆盖 | **PASS**（定向 2 passed；全量 124 passed） |
| 页面/API 矩阵变更清单已提供 | **PASS**（未改写矩阵） |
| PR 描述更新 | **PASS** |
| GitHub Backend / Frontend / database-schema CI | **PASS**（push 与 pull_request 均 success） |
| Compose CI（最终 SHA） | **NOT RUN**（未命中 paths） |
| 未合并 / 未部署 / 未迁移生产 | **PASS** |
| 旧备份未删除 | **PASS** |
