## CLAUDE-PR6-REPAIR-001 — 兼容性阻断修复与可重复构建报告

**Task ID:** CLAUDE-PR6-REPAIR-001
**负责人:** Claude（唯一实现负责人）
**完成时间:** 2026-12-10
**目标 PR:** #6 `fix/nomi-core-acceptance-v1`
**PR #2 集成基线:** `9dc1aba625d18e5bae8d696e5e05ccde0f05344f`
**PR #6 修复前 HEAD:** `196467768dfd86fcd508540a5c44d6d12c93158e`
**PR #6 修复后 HEAD:** `849655499a02ef67eaa3451fb98fff74ae30cbc4`
**PR #6 base branch:** `design/page-inventory-v1`（base SHA `9dc1aba…`）

**边界声明:** 仅修改 PR #6 分支及其必要测试/CI/锁文件；未修改 `main`，未修改 PR #8 设计稿或执行其 DDL，未连接真实/NAS/生产数据库，未部署、未合并。force-push 前已建立并推送可恢复备份 ref。未放宽 owner guard、membership trigger、租户隔离或文件扫描约束。

---

### 1. 更新方式与备份 ref

| 项目 | 值 |
|---|---|
| 备份 ref（本地 + 远程） | `backup/pr6-before-repair-1964677` |
| 备份指向 | `196467768dfd86fcd508540a5c44d6d12c93158e` |
| 远程备份确认 | `git push origin backup/pr6-before-repair-1964677:backup/pr6-before-repair-1964677` → `* [new branch]` |
| 更新方式 | `git rebase origin/design/page-inventory-v1`，11/11 提交干净应用 |
| 推送方式 | `git push --force-with-lease=fix/nomi-core-acceptance-v1:<上一远端 SHA>`；首次 `1964677...14efad9`，amend 后 `14efad9...8496554`，均为 forced update |
| 推送说明 | 首次推送 `14efad9` 后，为移除锁文件中本机镜像的 `resolved` URL，amend 为 `8496554` 并再次用 lease 强制推送；备份 ref 仍指向原始 `1964677` |
| 旧分支/备份 | 未删除；备份分支保留 |

---

### 2. Alembic 迁移图（真实输出）

修复前（rebase 后、重编号前）存在两个 head：

```text
$ alembic heads
0016_file_visibility_shared (head)
0021_product_image_asset (head)
```

修复后（重编号并接链）：

```text
$ alembic heads
0023_file_visibility_shared (head)

$ alembic history -r 0014_asset_ownership_scope:heads
0022_product_config_version -> 0023_file_visibility_shared (head), Allow explicitly shared enterprise files for partner read access.
0021_product_image_asset -> 0022_product_config_version, Add a monotonic configuration version for product optimistic locking.
0020_claim_evidence -> 0021_product_image_asset, Bind product images to canonical file assets and scanned versions.
0019_application_evidence -> 0020_claim_evidence, Enforce enterprise claim revision and approval evidence identity.
0018_membership_lifecycle -> 0019_application_evidence, Enforce supplier application revision and admission evidence identity.
0017_factory_assets -> 0018_membership_lifecycle, Harden enterprise membership lifecycle and preserve mutation history.
0016_message_identity -> 0017_factory_assets, Enforce factory asset ownership across facilities, processes and capacity.
0015_relation_identity -> 0016_message_identity, Persist membership and conversation-party identity for messages and cooperation.
0014_asset_ownership_scope -> 0015_relation_identity, Persist enterprise and factory-relation identity for product and group production.
0013_group_production -> 0014_asset_ownership_scope, Allow private applicant-owned uploads while preserving enterprise ownership scopes.
```

唯一线性顺序：`… -> 0021_product_image_asset -> 0022_product_config_version -> 0023_file_visibility_shared`。

迁移文件变更：

| 旧文件 / revision | 新文件 / revision | down_revision |
|---|---|---|
| `0015_product_config_version.py` | `0022_product_config_version.py` | `0021_product_image_asset` |
| `0016_file_visibility_shared.py` | `0023_file_visibility_shared.py` | `0022_product_config_version` |

两个迁移的 docstring、`revision`、`down_revision` 与文件名一致；未改写 PR #2 已存在的任何历史迁移。两个 `downgrade()` 已改为 `raise RuntimeError(...)`，与仓库前向式约定一致。

---

### 3. 空 PostgreSQL 16 数据库验证（真实输出）

环境：本地一次性 PostgreSQL 16 容器（端口 5436），新建空库 `nomi_pr6_repair_test`。

```text
$ alembic upgrade head
Running upgrade 0020_claim_evidence -> 0021_product_image_asset
Running upgrade 0021_product_image_asset -> 0022_product_config_version
Running upgrade 0022_product_config_version -> 0023_file_visibility_shared

$ alembic current
0023_file_visibility_shared (head)
```

结果：空库升级成功，唯一 head 为 `0023_file_visibility_shared`。

---

### 4. 后端验证

```text
$ python -m pytest tests -q
121 passed, 2 skipped, 1 warning in 6.65s

$ python -m ruff check app tests alembic
All checks passed!
```

修复的测试 fixture（`backend/tests/test_workbench_files_shared_factory.py`）：

1. owner / partner 两条 `enterprise_membership` 分别 `INSERT ... RETURNING id`，保存真实 `owner_membership_id` 与 `partner_membership_id`。
2. `platform_conversation` 写入 `initiator_membership_id = owner_membership_id`。
3. `enterprise_cooperation_relationship` 写入 `accepted_by_membership_id = partner_membership_id`，并把 `accepted_by_account_id` 改为 partner 账号（符合 PR #2 的复合外键：acceptor 必须属于 recipient enterprise）。
4. teardown 先删除自动补种的 `platform_conversation_participant`，再删除会话。

未使用 NULL、猜测值或关闭约束；仅修复实际失败的调用点。同仓其余 `INSERT INTO platform_conversation` 已在 PR #2 中带 membership 字段，未改动。

---

### 5. 前端可重复构建

| 项目 | 结果 |
|---|---|
| `frontend/package-lock.json` | 已生成并提交（`lockfileVersion: 3`，省略镜像专属 `resolved` URL，按环境 registry 解析） |
| `.github/workflows/frontend-ci.yml` | `npm install` → `npm ci --no-audit --no-fund` |
| Node / npm（本地） | v24.16.0 / 11.13.0 |
| `npm ci --no-audit --no-fund` | added 417 packages in 20s |
| `npm run lint` | PASS |
| `npm run typecheck` | PASS（另在删除 `.next` 后复跑仍 PASS） |
| `npm test` | 4 pass / 0 fail |
| `npm run build` | PASS（19 条路由生成成功） |

CI 的 Node 版本保持 `node-version: 24`。本地验证在 CI 之前执行 `typecheck` 的场景下同样通过。

---

### 6. 搜索披露修复保留验证

未回退 PR #6 的 `/workbench/search` 名称脱敏逻辑。源码证据：

- `backend/app/api/workbench.py:291-295`：enterprise 的 `name` 与 `enterprise_name` 均由 `e.is_own OR e.searchable_fields ? 'name'` 控制。
- `backend/app/api/workbench.py:344-348`：factory 的 `name`（factory profile name）与 `enterprise_name` 同样由 `name` 授权控制。
- `backend/app/api/workbench.py:397-398`：product 结果的 `enterprise_name` 同样由 `name` 授权控制。

测试证据（`backend/tests/test_factory_workbench_search.py`）：

- `:521-525`：legacy hidden 场景同时返回 enterprise 与 factory 条目，逐项断言 `name is None`、`enterprise_name is None`，仅 location 可见。
- `:539`：products-only 部分披露，`enterprise_name is None`。
- `:558`：business_types-only 部分披露，`enterprise_name is None`。
- `:505-508`：name 授权可见时工厂名称正常返回。

全量后端测试包含该文件并通过。

---

### 7. 修改文件清单

| 文件 | 变更 |
|---|---|
| `backend/alembic/versions/0015_product_config_version.py` → `0022_product_config_version.py` | 重编号、接 `0021`、前向式 downgrade |
| `backend/alembic/versions/0016_file_visibility_shared.py` → `0023_file_visibility_shared.py` | 重编号、接 `0022`、前向式 downgrade |
| `backend/tests/test_workbench_files_shared_factory.py` | membership id、cooperation acceptor、participant teardown |
| `.github/workflows/frontend-ci.yml` | `npm ci --no-audit --no-fund` |
| `frontend/package-lock.json` | 新增锁文件 |

rebase 同时把 PR #2 的最新 15 个提交带入 PR #6 分支（这是接基线所需，不是本次手工改动）；PR #6 原有 11 个提交的提交信息保持不变、SHA 被重写。

---

### 8. GitHub CI 结果（新 HEAD `8496554`）

| Workflow | 最终 HEAD 结果 | Run / 说明 |
|---|---|---|
| Backend CI（push） | **success** | run `48583589639` |
| Backend CI（pull_request） | **success** | run `48583604339` |
| Frontend CI（push） | **success** | run `48583589940` |
| Frontend CI（pull_request） | **success** | run `48583604602` |
| Compose Configuration CI | **NOT RUN** | 最终 HEAD 的 push 差异仅 `frontend/package-lock.json`；PR 差异不含 `docker-compose.yml`（基线已含 PR #2 版本），未命中 paths |
| database-schema | **NOT RUN** | 同上；且该 workflow 的 paths 不包含 `backend/alembic/versions/**` |

补充证据：紧邻的中间 HEAD `14efad9`（与最终 HEAD 仅差锁文件 `resolved` URL）已成功跑过全部六项：

- Backend CI：push `48583146874` success；pull_request `48583158632` success
- Frontend CI：push `48583146982` success；pull_request `48583159070` success
- Compose Configuration CI：`48583147426` success
- database-schema：`48583146725` success

`14efad9 → 8496554` 的差异仅为 `frontend/package-lock.json` 移除镜像专属 `resolved` URL，不影响 Compose 与数据库 schema 结果；但按任务要求，最终 HEAD 的两项仍标记为 **NOT RUN**。

---

### 9. 遗留风险

1. **旧开发库版本表：** 若某个开发库执行过旧 revision id `0015_product_config_version` / `0016_file_visibility_shared`，本次重编号后其 `alembic_version` 会误判；必须重建或人工校正版本表。仓库不提供 downgrade 回滚。生产未执行任何迁移。
2. **force-push 影响：** PR #6 的 11 个提交 SHA 已重写，已有 inline review 线程可能失去锚点；备份分支 `backup/pr6-before-repair-1964677` 保留用于恢复。
3. **锁文件维护：** 今后升级前端依赖需重新执行 `npm install` 并提交 lockfile，否则 `npm ci` 会失败。
4. **测试清理权限：** shared-factory teardown 仍依赖测试超级用户清理 membership；未放宽任何触发器。若改为非超级用户运行测试，需要按报告建议使用 `nomi_maintenance`。
5. **Compose CI 触发范围：** rebase 带入 PR #2 的 `docker-compose.yml` 变更，因此中间 HEAD `14efad9` 的 push 触发过 Compose CI 并通过；最终 HEAD 仅改锁文件，未再触发。
6. **database-schema 覆盖缺口：** 该 workflow 只监听 `backend/alembic/sql/**`，不监听 `backend/alembic/versions/**`；本次最终 HEAD 未触发它。Alembic 版本链目前由 Backend CI 的 `alembic upgrade head` 覆盖；建议后续把 `backend/alembic/versions/**` 加入该 workflow paths。

---

### 10. 自检清单

| 检查项 | 结果 |
|---|---|
| 只修改 PR #6 分支及必要测试/CI/锁文件 | **PASS** |
| 未修改 `main` | **PASS** |
| 未修改 PR #8 设计稿 / 未执行 PR #8 DDL | **PASS** |
| 未连接真实/NAS/生产数据库 | **PASS** |
| 未部署、未合并 | **PASS** |
| force-push 前建立并推送备份 ref | **PASS**（`backup/pr6-before-repair-1964677`） |
| 备份/旧分支未删除 | **PASS** |
| `alembic heads` 仅一个 head | **PASS**（`0023_file_visibility_shared`） |
| 空 PostgreSQL 16 库 `alembic upgrade head` | **PASS** |
| `alembic current` 到达唯一 head | **PASS** |
| 后端全量 pytest | **PASS**（121 passed / 2 skipped） |
| Ruff | **PASS** |
| 前端 `npm ci` / lint / typecheck / test / build | **PASS** |
| 搜索名称/企业名称披露测试保留 | **PASS** |
| 新 HEAD CI（Backend / Frontend） | **PASS**（push 与 pull_request 均 success） |
| 新 HEAD CI（Compose / database-schema） | **NOT RUN**（最终 HEAD 未触发；前一 HEAD `14efad9` 两项均 success） |
| 真实数据库迁移 / NAS / 部署 | **NOT RUN**（任务边界禁止） |
| 合并 | **NOT RUN**（任务边界禁止） |
