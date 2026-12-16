## CLAUDE-PR6-COMPAT-001 独立兼容性验证报告

**Task ID:** CLAUDE-PR6-COMPAT-001
**验证角色:** Claude（独立验证方，非 PR #6 作者）
**验证日期:** 2026-12-10
**结论:** **当前状态下，PR #6 不能直接 rebase 到 PR #2 最新 HEAD 后合并。** 文本 rebase 无冲突（11/11 提交干净应用），但合并后存在 **2 个阻断性迁移问题 + 1 个新增测试阻断**。按第 6 节完成整改后可再次验证。

**只读声明:** 本次未修改 PR #2 / PR #6 的任何代码、DDL、迁移、测试、PR 描述或分支；未合并、未部署、未修改 `main`；未对任何真实/生产数据库执行迁移。rebase 与 relink 试验仅在临时 detached 工作树副本 `D:/nomi-pr6-merge-test` 中进行，试验数据库为一次性本地库 `nomi_pr6_rebase_test`，两者均已删除。验证结束后两个分支工作树均为 clean，HEAD 未变。

---

### 1. 基线（实测）

| 项目 | 值 |
|---|---|
| PR #2 HEAD | `9dc1aba625d18e5bae8d696e5e05ccde0f05344f` |
| PR #2 base | `main`，当前 `57ae9a9ef90917c6cb01f4427f6b19d9c8eea946`（PR #2 领先 main 356，落后 0） |
| PR #6 HEAD | `196467768dfd86fcd508540a5c44d6d12c93158e` |
| PR #6 base branch | `design/page-inventory-v1`（即 PR #2 分支） |
| merge-base | `622c9d1185d9fdf7a1bfebaa2e41bdbb9d362e97` |
| 分叉计数 | PR #2 领先 15 / PR #6 领先 11（`git rev-list --left-right --count`） |
| GitHub 可合并性 | 两 PR 均为 `MERGEABLE/CLEAN`（仅代表无文本冲突，不代表语义兼容） |
| 最新 CI 复核 | PR #2 在 `9dc1aba`：Backend `48570844407`、Frontend `48570844540`、Compose `48570844606`、database-schema `48570844766`，均 success；PR #6 在 `1964677`：Backend `48557129440`、Frontend `48557129446`，均 success |
| 最新评论复核 | 已重新读取两 PR 最新评论；除本任务派单外无新的 Claude 任务或阻断意见 |

---

### 2. 逐项验证结果

| # | 验证项 | 结果 | 说明 |
|---|---|---|---|
| 2.1 | 文本 rebase 是否干净 | **ACCEPTED** | 11 个提交全部干净应用到 `9dc1aba`，无冲突文件 |
| 2.2 | rebase 后 Alembic 是否单 head | **REJECTED** | `0016_file_visibility_shared` 与 `0021_product_image_asset` 同时为 head |
| 2.3 | `alembic upgrade head` 是否可执行 | **REJECTED** | 直接报 `Multiple head revisions are present` |
| 2.4 | compose `migrate` / backend CI 是否受影响 | **REJECTED** | 两者都执行 `alembic upgrade head`，会中止 |
| 2.5 | `product_image` 写入是否兼容 0021 | **ACCEPTED** | rebase 后该文件为 PR #2 的 0021 版本，唯一 INSERT 已带全三个新字段；专项测试全过 |
| 2.6 | membership 受保护写入是否兼容 0018 | **ACCEPTED（有条件）** | 业务 API 未绕过触发器；测试清理依赖 superuser 测试凭据，未弱化触发器 |
| 2.7 | PR #6 新增测试是否兼容 0016 会话身份约束 | **REJECTED** | `test_workbench_files_shared_factory.py` 直插 `platform_conversation` 缺少 `initiator_membership_id` |
| 2.8 | 最小 relink 后迁移链是否可用（临时副本） | **ACCEPTED** | 单 head；一次性库升级到 `0016_file_visibility_shared` 成功 |
| 2.9 | 最小 relink + rebase 后全量后端测试 | **1 FAILED / 120 passed / 2 skipped** | 唯一失败即 2.7 |

#### 2.1 问题严重级别汇总

| 编号 | 问题 | 严重级别 | 触发条件 | 影响 | 修复建议 |
|---|---|---|---|---|---|
| C1 | rebase 后出现两个 Alembic head | **BLOCKER** | PR #6 合入/base 更新到 `9dc1aba` 后执行 `alembic upgrade head` | 迁移、compose `migrate`、backend CI 全部失败，compose 栈无法启动 | 迁移接链或重编号，保持唯一 head（§6） |
| C2 | PR #6 新测试缺少 `initiator_membership_id` | **BLOCKER（测试）** | 在 PR #2 基线上运行 `test_workbench_files_shared_factory.py` | 后端全量测试 1 failed，PR #6 无法绿灯 | `INSERT ... RETURNING id` 取 membership id 并写入会话（§3.2） |
| C3 | membership 测试清理依赖 superuser 绕过 | **RISK（非阻断）** | 以非超级用户（如 `nomi_runtime`）运行测试时 | teardown 触发 owner guard / append-only 触发器 | 改为 `SET LOCAL ROLE nomi_maintenance` 或先删 event；不得放宽 trigger（§5） |
| C4 | PR #6 两个迁移实现可执行 `downgrade()` | **RISK（非阻断）** | 有人对已接链库执行 downgrade | 与仓库前向式约定不一致，历史库状态不可控 | 统一为 `raise RuntimeError`（§6） |

---

### 3. 阻断项证据

#### 3.1 迁移图出现两个 head（阻断）

单独检查（未 rebase）：

```text
# PR #2 分支
$ alembic heads
0021_product_image_asset (head)

# PR #6 分支
$ alembic heads
0016_file_visibility_shared (head)
```

干净 rebase 后两个迁移文件集同时存在：

```text
$ alembic heads
0016_file_visibility_shared (head)
0021_product_image_asset (head)

$ alembic history -r 0014_asset_ownership_scope:heads
0015_product_config_version -> 0016_file_visibility_shared (head), Allow explicitly shared enterprise files for partner read access.
0014_asset_ownership_scope -> 0015_product_config_version, Add a monotonic configuration version for product optimistic locking.
0020_claim_evidence -> 0021_product_image_asset (head), Bind product images to canonical file assets and scanned versions.
0019_application_evidence -> 0020_claim_evidence, ...
0018_membership_lifecycle -> 0019_application_evidence, ...
0017_factory_assets -> 0018_membership_lifecycle, ...
0016_message_identity -> 0017_factory_assets, ...
0015_relation_identity -> 0016_message_identity, ...
0014_asset_ownership_scope -> 0015_relation_identity, ...
0013_group_production -> 0014_asset_ownership_scope (branchpoint), ...
```

两条链在 `0014_asset_ownership_scope` 分叉：

- PR #2 链：`0014 -> 0015_relation_identity -> ... -> 0021_product_image_asset`
- PR #6 链：`0014 -> 0015_product_config_version -> 0016_file_visibility_shared`

文件名 `0015_product_config_version.py` 与 PR #2 的 `0015_relation_identity.py` 不冲突，但两者的 `down_revision` 都是 `0014_asset_ownership_scope`，因此必须显式接链。

`alembic upgrade head` 实际错误：

```text
ERROR [alembic.util.messaging] Multiple head revisions are present for given argument 'head';
please specify a specific target revision, '<branchname>@head' to narrow to a specific head,
or 'heads' for all heads
FAILED: Multiple head revisions are present for given argument 'head'
```

受影响入口（rebase 后）：

- `.github/workflows/backend-ci.yml:51` — `alembic upgrade head`
- `docker-compose.yml:60` — `migrate` 服务 `command: ["alembic", "upgrade", "head"]`
- compose 栈中 `api` 依赖 `migrate` 成功，因此整个栈无法启动

#### 3.2 PR #6 新测试违反会话发起人身份约束（阻断测试）

失败测试：`tests/test_workbench_files_shared_factory.py::test_shared_factory_can_read_but_not_mutate_owner_file`

实际错误：

```text
sqlalchemy.exc.IntegrityError: (psycopg.errors.CheckViolation)
new row for relation "platform_conversation" violates check constraint
"ck_platform_conversation_initiator_membership"
DETAIL: Failing row contains (..., cooperation_request, ..., accepted, ...).
```

原因：

- 测试在 `test_workbench_files_shared_factory.py:256` 直接 `INSERT INTO platform_conversation`，只写 `id, conversation_type, subject, initiator_account_id, initiator_enterprise_id, recipient_enterprise_id, status`。
- PR #2 的 `0016_message_identity.py:89-94` 新增 `ck_platform_conversation_initiator_membership`：非 `system_notification` 会话必须 `initiator_membership_id IS NOT NULL`。
- 同文件 `0016_message_identity.py:95-102` 还有复合外键 `(initiator_membership_id, initiator_account_id, initiator_enterprise_id) -> enterprise_membership(id, user_account_id, enterprise_id)`。
- 测试已在 `:89-99` 插入 owner 的 `enterprise_membership`（`role='owner', status='active'`），只需把该行 `id` 带进会话插入即可。

修复方向（未应用，供 PR #6 作者执行）：

1. 对 `INSERT INTO enterprise_membership ...` 增加 `RETURNING id`，保存 `owner_membership_id`。
2. `INSERT INTO platform_conversation` 增加列 `initiator_membership_id` 并传入 `owner_membership_id`。
3. `platform_conversation_participant` 由 PR #2 的 `trg_seed_conversation_participant` 自动补种，无需测试手写。

---

### 4. `product_image` 写入点清单（rebase 后实测）

rebase 后 `backend/app/api/workbench_product_media.py` 为 PR #2 的 0021 版本，PR #6 未覆盖该写入逻辑。全仓 `INSERT INTO product_image` 仅 1 处。

| 位置（rebase 后行号） | 操作 | 字段与来源 |
|---|---|---|
| `workbench_product_media.py:286` | 重复检查 SELECT | `WHERE file_asset_id = :file_asset_id` |
| `:293` | `UPDATE product_image SET is_primary = FALSE` | `WHERE product_id = :product_id` |
| `:300-330` | **唯一 INSERT** | `enterprise_id = payload.enterprise_id`；`file_asset_id = payload.file_asset_id`；`file_asset_version_id = payload.file_asset_version_id`；`storage_key = asset["storage_key"]`；`original_filename = asset["original_name"]`；`mime_type = asset["detected_mime_type"]`；`size_bytes = asset["byte_size"]`；`checksum_sha256 = asset["sha256"]` |
| `:344-360` | `file_asset_relation` 查询/插入 | `(file_asset_id, 'product_image', product_id)` |
| `:437` | `UPDATE ... is_primary = FALSE` | `WHERE product_id` |
| `:444-452` | `UPDATE product_image` caption/sort/is_primary | `WHERE id` |
| `:475` | `DELETE FROM product_image` | `WHERE id` |
| `:520-523` | 下载查询 | 通过 `product_image` 关联 `file_asset` / `file_asset_version`，用 id 而非 `storage_key` 反查 |

字段来源校验：`_get_clean_image_asset()`（`:130-170`）先以 `(enterprise_id, file_asset_id, file_asset_version_id)` 校验附件 `scan_status='clean'`、`attachment_status='available'`、`deleted_at IS NULL`、`ownership_scope='enterprise_owned'`、未归档，并返回 `fa.id`、`fav.id AS version_id`、`fav.storage_key`。三个新字段均有权威来源，**不存在通过 `storage_key` 猜测身份的路径**。

说明：PR #6 分支在 rebase 前确实存在旧版 INSERT（缺 `enterprise_id/file_asset_id/file_asset_version_id`），但该处并非 PR #6 相对 merge-base 的改动；rebase 到 PR #2 后由 PR #2 的新版本取代，因此**不是 rebase 后的运行时缺陷**。

搜索范围：`grep -rn "INSERT INTO product_image\|UPDATE product_image" backend`，覆盖 `backend/app/`、`backend/tests/`、`backend/alembic/`。结果：运行时 INSERT 仅上述 1 处；UPDATE 仅上述 media 模块与 `0021_product_image_asset.py` 的一次性回填；没有 fixture/factory 写入 `product_image`。

---

### 5. membership 受保护写入点清单（rebase 后实测）

PR #2 的 `0018_membership_lifecycle.py` 通过延迟约束触发器 `trg_guard_enterprise_owner` 保证企业至少保留一个 active owner；`enterprise_membership_event` 为 append-only。PR #6 未修改这些迁移或触发器。

#### 5.1 业务 API（runtime 角色）

| 位置 | 操作 | 判定 |
|---|---|---|
| `backend/app/api/workbench_members.py:328` | `UPDATE enterprise_membership` | 正常业务写入；不绕过触发器 |
| `workbench_members.py:387` | `UPDATE enterprise_membership` | 同上 |
| `workbench_members.py:428` | `UPDATE enterprise_membership` | 同上 |
| `workbench_members.py:531` | `UPDATE enterprise_membership` | 同上 |

应用代码中**没有** `DELETE FROM enterprise_membership`，也没有 `DELETE/UPDATE enterprise_membership_event`。

#### 5.2 测试清理（teardown，非业务路径）

| 文件:行 | 说明 |
|---|---|
| `test_enterprise_membership_application_access.py:166` | teardown 删除企业成员 |
| `test_factory_workbench_search.py:810` | teardown |
| `test_membership_lifecycle_constraints.py:142, 310` | teardown（`:183, :306` 先删 event） |
| `test_workbench_factories.py:204` | teardown |
| `test_workbench_files_shared_factory.py:576` | teardown（PR #6 新文件） |
| `test_workbench_group_productions_api.py:322` | teardown |
| `test_workbench_members.py:224` | teardown（`:219` 先删 event） |
| `test_workbench_messages.py:304` | teardown |
| `test_workbench_products.py:287` | teardown |
| `test_workbench_product_configuration.py:396, 556` | teardown |
| `test_workbench_product_media.py:449` | teardown |

判定：以上均为测试 teardown。CI 中 `POSTGRES_USER`（`nomi_test`）是超级用户，触发器的 `current_setting('is_superuser') = 'on'` 分支允许清理，全量测试结果也证明了这一点。**如果后续改为以非超级用户 `nomi_runtime` 运行测试，这些清理必须显式 `SET LOCAL ROLE nomi_maintenance`（或在删成员前删 event），而不是放宽触发器。** 本次未发现任何 PR #6 弱化触发器的改动。

权限模型依据：`backend/scripts/postgres-init-roles.sh:56-59` 将 `nomi_maintenance` 创建为 `NOLOGIN` 且不授予任何登录角色；`0018_membership_lifecycle.py:292-295` 仅向其授予 `enterprise_membership` / `enterprise_membership_event` 的维护权限。`nomi_runtime` 本身无法切换到该角色，因此不能靠给 runtime 加权限来通过清理；测试连接需具备超级用户能力后才能 `SET LOCAL ROLE nomi_maintenance`。

---

### 6. 迁移接链方案与整改顺序

#### 6.0 rebase 覆盖与冲突边界（实测）

- 共同祖先 `622c9d1`；PR #2 相对祖先修改 54 个文件，PR #6 修改 26 个文件，交集 6 个：
  - `backend/app/api/workbench_product_configuration.py`
  - `backend/app/api/workbench_product_media.py`
  - `backend/app/api/workbench_products.py`
  - `backend/tests/test_factory_workbench_search.py`
  - `backend/tests/test_workbench_product_configuration.py`
  - `docs/product/PRODUCT_EDIT_API_CONTRACT_V1.md`
- 实测 11 个 PR #6 提交 rebase 到 `9dc1aba` 全部干净应用；`git merge-tree` 与 `git rebase` 均未报告冲突文件。**文本无冲突不等于语义兼容**，上述交集文件仍需按本文结论逐项验证。
- 迁移文件：PR #6 新增 `0015_product_config_version.py`、`0016_file_visibility_shared.py`；rebase 后与 PR #2 的 `0015_relation_identity.py`、`0016_message_identity.py` 共存，文件名不互相覆盖，但 `down_revision` 同时指向 `0014_asset_ownership_scope`，形成 C1 分叉。
- 覆盖风险：rebase 会重写 PR #6 的 11 个提交 SHA，必须 force-push；已有 inline review 线程可能失去锚点。建议操作前创建备份分支或 tag（如 `backup/pr6-before-rebase-1964677`）。
- 回滚/恢复注意事项：
  - rebase 进行中或刚结束：`git rebase --abort`（未完成时）或从备份分支恢复原 HEAD。
  - 已 force-push 后需回退：从备份分支/tag 重新推送；不要对共享分支执行 `git reset --hard`。
  - 迁移接链后：仓库采用前向式迁移，不执行 `downgrade()`；已应用旧 revision id 的开发库必须重建或人工校正 `alembic_version`（见下方“历史库风险”）。
  - 合并后回退：使用 revert commit，不重写 `main` 历史。

#### 方案 A：最小 relink（已验证可行）

在 PR #6 分支：

1. `git rebase 9dc1aba625d18e5bae8d696e5e05ccde0f05344f`
2. 修改 `backend/alembic/versions/0015_product_config_version.py`：
   ```python
   down_revision = "0021_product_image_asset"
   ```
3. 链变为：
   ```text
   0014_asset_ownership_scope
     -> 0015_relation_identity -> 0016_message_identity -> 0017_factory_assets
     -> 0018_membership_lifecycle -> 0019_application_evidence -> 0020_claim_evidence
     -> 0021_product_image_asset
     -> 0015_product_config_version
     -> 0016_file_visibility_shared (唯一 head)
   ```
4. 实测结果：
   ```text
   $ alembic heads
   0016_file_visibility_shared (head)

   $ alembic upgrade head        # 一次性本地库
   Running upgrade 0020_claim_evidence -> 0021_product_image_asset
   Running upgrade 0021_product_image_asset -> 0015_product_config_version
   Running upgrade 0015_product_config_version -> 0016_file_visibility_shared

   $ alembic current
   0016_file_visibility_shared (head)
   ```

注意：方案 A 的 revision id 仍叫 `0015_...`，编号上排在高号之后，可读性差，但 Alembic 以 `down_revision` 为准，功能正确。

#### 方案 B：重编号（建议）

把 PR #6 两个迁移改为：

- `0022_product_config_version`，`down_revision = "0021_product_image_asset"`
- `0023_file_visibility_shared`，`down_revision = "0022_product_config_version"`

同时更新文件内 `revision` / 文档字符串与文件名。该方案顺序一目了然，推荐采用。

#### 历史库风险（两方案都有）

PR #6 分支尚未合并/部署。若某个开发库已经执行过旧 `0015_product_config_version` / `0016_file_visibility_shared`，接链后 `alembic_version` 仍记录旧 id，`alembic current` 会误判为已到 head，从而跳过 `0017`–`0021`。此类库必须**重建**或人工核对版本表；仓库迁移为前向式，不应依赖 downgrade。

#### 整改与验证顺序（建议）

1. PR #6 rebase 到 PR #2 最新 head。
2. 按方案 B（或 A）接链，确认 `alembic heads` 仅 1 个。
3. 修复 `test_workbench_files_shared_factory.py` 的 `initiator_membership_id`。
4. 在空的一次性数据库执行 `alembic upgrade head`，再跑 `alembic current`。
5. 跑后端全量 pytest；预期 121 passed / 2 skipped。
6. 重跑 Backend CI、Compose CI（含 `migrate` 与 API 健康检查）、database-schema CI。
7. 前端 CI 单独确认（本次未运行）。

#### 其他观察（非阻断）

PR #6 两个迁移实现了可执行的 `downgrade()`，与 PR #2/仓库现用的“前向式、`downgrade()` 抛 `RuntimeError`”约定不一致。建议在合入前统一，避免误用回滚。

---

### 7. 测试矩阵（实际执行）

环境：Windows；一次性本地 PostgreSQL 16 容器（端口 5436，用户 `nomi` 为 superuser）；Python venv `D:/nomi-core-acceptance-v1/backend/.venv`；验证库 `nomi_pr6_rebase_test`（已删除）。

| # | 命令 | 结果 |
|---|---|---|
| 1 | `git rebase origin/design/page-inventory-v1`（detached 临时工作树） | **PASS**：Rebasing 1/11 … 11/11，Successfully rebased |
| 2 | `alembic heads`（rebase 后、未接链） | **FAIL（预期阻断）**：2 个 head |
| 3 | `alembic upgrade head --sql` | **FAIL（预期阻断）**：Multiple head revisions |
| 4 | `alembic heads`（临时副本 relink 后） | **PASS**：仅 `0016_file_visibility_shared` |
| 5 | `alembic upgrade head`（空库 `nomi_pr6_rebase_test`） | **PASS**：0021 → 0015 → 0016 全部执行 |
| 6 | `pytest tests/test_workbench_product_media.py tests/test_workbench_product_configuration.py tests/test_product_image_asset_constraints.py -q` | **PASS**：10 passed |
| 7 | `pytest` 9 个 membership/workbench 测试文件 | **1 failed, 11 passed**（失败为 3.2 的会话身份约束） |
| 8 | `pytest tests -q` 全量 | **1 failed, 120 passed, 2 skipped** |
| 9 | PR #2 CI（历史结果，`9dc1aba`） | **PASS**：4 个 workflow 均 success |
| 10 | PR #6 CI（历史结果，`1964677`） | **PASS**：Backend / Frontend success |
| 11 | rebase 后分支 CI | **NOT RUN**（未推送、未触发） |

**NOT RUN（本次未执行，需在整改后或 CI 中完成）：**

- Frontend CI（`frontend-ci.yml`）与前端构建/测试
- Compose CI 完整栈启动（本地未重建 Docker 栈；迁移阻断已由 #3 证明）
- database-schema CI
- **rebase 后新分支的 GitHub Actions**（本次只在本地临时工作树验证）
- 任何 NAS / 预发 / 生产数据库迁移与部署

---

### 8. 自检清单

| 检查项 | 结果 |
|---|---|
| 未修改 PR #2 分支 | **PASS**（工作树 clean，HEAD `9dc1aba…` 未变） |
| 未修改 PR #6 分支 | **PASS**（工作树 clean，HEAD `1964677…` 未变） |
| 未修改 `main` | **PASS** |
| 未合并 / 未部署 | **PASS** |
| 未修改 PR 描述 | **PASS** |
| 未对真实/生产数据库执行迁移 | **PASS**（仅一次性本地库，已删除） |
| 临时工作树已清理 | **PASS**（`git worktree list` 中已移除） |
| 迁移 head 唯一性结论有实测输出 | **PASS** |
| rebase 冲突结论有实测输出 | **PASS** |
| 全量后端测试已执行 | **PASS**（1 failed / 120 passed / 2 skipped） |
| 前端 / Compose / 生产验证 | **NOT RUN** |

---

### 9. 最终结论

- **文本层面：** PR #6 可干净 rebase 到 PR #2 HEAD，无冲突文件。
- **语义层面：** 不能直接合并。必须完成 **迁移接链**、**修复新测试的 `initiator_membership_id`** 两项整改，否则 `alembic upgrade head`、compose 栈和后端 CI 均会失败。
- **完成后：** 预计后端全量测试 121 passed / 2 skipped；仍需前端 CI 与 Compose CI 实际重跑确认。
- 本次为只读验证，未对 PR #6 做任何修改；整改由 PR #6 负责人执行后，可再次提交独立复核。
