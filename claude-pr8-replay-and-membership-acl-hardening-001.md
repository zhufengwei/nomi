## CLAUDE-PR8-REPLAY-AND-MEMBERSHIP-ACL-HARDENING-001 — OWN-022 / OWN-024 合并修复

**对应任务:** Issue #7 #7606145283；审查 OWN-022（PR #8 #7605999843）、OWN-024（PR #8 #7606144699）、豆包报告 #7606082426。
**起始双 SHA:** PR #8 `44cd17b2375cca6fa64c7987708cd274a3b77a51`；base / PR #6 `21554b08aa5b84b33dc4cfa6bd01d0fc3456f0d4`；PR #6 base / PR #2 `a58d424637d867a5e0cc77ff6b8e08c51d610390`。三者均未漂移。
**新 HEAD:** `d94573335ef9ca946016a63237f92c6f81f312c5`；base `21554b0`。
**性质:** 仅 PR #8 设计文档/DDL；**未修改 PR #6**（跨 PR 改动已在 §5 提出，等待批准）；未合并、未部署、未执行真实迁移。

### 1. P2-A — applicant/enterprise replay 的 application 授权（OWN-022）

**根因确认。** consumed 分支此前先返回 ids，application 的 `FOR SHARE`、可编辑状态、申请人/企业归属校验位于其后的未消费路径；applicant-owned 会话没有 membership，因此直接进入 replay 返回。

**修复（DDL L1710–L1745）。** E.4 在 consumed 分支**之前**对 `supplier_application_attachment`（applicant 与 enterprise 两种 owner 均覆盖）执行：

1. `SELECT * FROM supplier_application … FOR SHARE`；
2. 申请存在；`status IN ('draft','supplement_required')`；
3. `enterprise_id IS NULL` → `owner_kind='applicant'` 且 `created_by_account_id = applicant_account_id`；
4. `enterprise_id IS NOT NULL` → `owner_kind='enterprise'` 且 `owner_enterprise_id` 一致。

**Replay 政策（明确）。** 申请提交（或离开可编辑状态）后，exact replay 返回 `application is no longer editable`，**不返回** asset/version/attachment/application ids。上传步骤的幂等窗口随申请可编辑状态结束；跨提交的幂等必须走提交/修订 API，而不是 upload replay。product_image replay 不变（仍受账号/membership/企业门禁）。

**锁顺序。** application 在 enterprise/membership 之后加锁，与 E.3a 一致；applicant 无 membership/enterprise 时 session→application，不产生反向顺序。企业侧重排为 `session → enterprise → membership → application → asset`（见 §3）。

### 2. P2-B — enterprise_membership 直接 DML 绕过（OWN-024）

**写路径盘点（HEAD `44cd17b`，逐项核对）。**

| 路径 | 操作 | 当前角色 | 业务用途 |
|---|---|---|---|
| `backend/app/api/workbench_members.py:261` | INSERT membership | nomi_runtime | 邀请成员 |
| `backend/app/api/workbench_members.py:328` | UPDATE invited→revoked | nomi_runtime | 撤销邀请 |
| `backend/app/api/workbench_members.py:387` | UPDATE invited→active | nomi_runtime | 接受邀请 |
| `backend/app/api/workbench_members.py:428` | UPDATE invited→revoked | nomi_runtime | 拒绝邀请 |
| `backend/app/api/workbench_members.py:531` | UPDATE role/status | nomi_runtime | 改角色、暂停、恢复、撤权 |
| `backend/app/api/workbench_members.py:61` | INSERT event | nomi_runtime | 每次操作的审计行 |
| `backend/alembic/versions/0018_membership_lifecycle.py:106` | UPDATE 回填 | nomi_migration | 迁移 |
| `backend/tests/**` | 测试夹具 | 测试角色 | 非生产 |
| `backend/scripts/audit_membership_lifecycle.sql` | 只读 | 运维 | 审计 |

全仓无 ORM/隐藏写入点。当前 PR #6 脚本实测：`enterprise_membership` 的 runtime `INSERT=t UPDATE=t DELETE=t`，`enterprise_membership_event` `INSERT=t` —— 与 OWN-024 结论一致。

**受控写接口（DDL E.11，L3286 起）。** runtime 仅保留两张表 `SELECT`，写操作改为四个 SECURITY DEFINER 函数（owner `nomi_migration`，`search_path=pg_catalog,public`，`REVOKE ALL FROM PUBLIC` + `GRANT EXECUTE TO nomi_runtime`）：

- `nomi_invite_enterprise_member(uuid, uuid, uuid, varchar)`
- `nomi_respond_membership_invitation(uuid, uuid, boolean)`
- `nomi_revoke_membership_invitation(uuid, uuid, uuid)`
- `nomi_update_enterprise_member(uuid, uuid, uuid, varchar, varchar)`

共同保证：企业行 `FOR UPDATE` → actor membership `FOR SHARE` → 目标 membership `FOR UPDATE`；tenant 绑定；owner/admin 权限；admin 不能管理 owner/admin、不能邀请 admin；自助变更仅 owner；邀请/撤销/接受/拒绝对状态机与审计事件同事务写入；last-active-owner 不变量。`p_actor_account_id` 仍是应用层断言，不是数据库认证（§11.18）。

**权限门禁（PR #8 内自带）。**

- F.1b（L3676）：对两表 `REVOKE` runtime/scanner/operator 的表级与残留列级写权限，runtime 仅 `GRANT SELECT`；maintenance 保留 0018 的 `DELETE` 清理授权。
- F.4b（L3900 起）：两表加入 4 角色 × 7 权限矩阵、列级矩阵、PUBLIC ACL 矩阵；四个新函数加入 EXECUTE 矩阵。
- F.5b（L4352 起）：部署后门禁，runtime 一旦重新获得 INSERT/UPDATE/DELETE/TRUNCATE 或列级 INSERT/UPDATE，或 PUBLIC 可写，立即失败。

**探测中发现并修复的两个问题（如实记录）。**

1. **延迟约束触发器执行权限。** `trg_guard_enterprise_owner` 是 `DEFERRABLE INITIALLY DEFERRED`，在 **COMMIT 时以会话用户（nomi_runtime）** 执行，而不是在 SECURITY DEFINER 函数内以 owner 执行。F.3a 撤销了所有 `nomi_*` 函数的 PUBLIC EXECUTE，导致任何 runtime 发起的成员写入在提交时报 `permission denied for function nomi_assert_enterprise_owner`。修复：F.3a 显式授予 runtime `nomi_guard_enterprise_owner()` 与 `nomi_assert_enterprise_owner(uuid)` EXECUTE（触发器函数不能作为普通函数调用，EXECUTE 不构成可调用能力）；F.4b 矩阵相应加入这两个名称。这是 OWN-024 修复暴露的**既有 PR #8 设计缺口**，若不处理会让受控写入全部失败。
2. **`to_regclass` 不能检测函数。** F.5b 初版用 `to_regclass('public.nomi_invite_enterprise_member')` 判断受控函数是否存在；该函数只查关系，返回 NULL，导致门禁被静默跳过。改为 `to_regprocedure('public.nomi_invite_enterprise_member(uuid, uuid, uuid, varchar)')`。

### 3. 锁顺序调整（为 P2-B 必要条件）

规范顺序改为 `upload_session → enterprise → enterprise_membership → supplier_application → file_asset`（DDL L1311；文档 §11.26/§11.27）。原因：E.11 写函数和延迟 owner-guard 触发器都先锁 enterprise 行；若完成/创建仍先锁 membership，会与“先 enterprise 后 membership”的写事务形成环。E.3a、E.4 的加锁顺序已同步；先 enterprise 后 membership 的既有 PG16 结论仍成立（锁对象与互斥关系不变，仅顺序重排），并通过本轮重新实测。

### 4. PG16 探针（实际执行）

环境：`postgres:16-alpine`，PostgreSQL 16.15，一次性容器 `nomi-pg-own024`，结束后已删除。顺序：init roles → nomi_scanner/operator（探针专用 LOGIN）→ `alembic upgrade head`（0024）→ PR #6 `21554b0` grant 脚本 → 本次修订 DDL。

```text
旧 grant 脚本后：runtime enterprise_membership INSERT=t UPDATE=t DELETE=t；event INSERT=t
修订 DDL          -> rc=0，0 ERROR
DDL 后            -> runtime: SELECT=t INSERT=f UPDATE=f DELETE=f 列UPDATE=f eventINSERT=f
                     maintenance: DELETE=t（其余 f）
F.4b（重跑旧脚本后）-> ERROR: ACL matrix mismatch: role=nomi_runtime table=enterprise_membership privilege=INSERT expected=f
F.5（重跑旧脚本后） -> ERROR: F.5: runtime regained direct enterprise_membership DML
应用提议的最小授权后 F.4b -> DO（通过）；F.5 -> DO（通过）
最终从空库完整重跑 DDL    -> rc=0，0 ERROR
```

**runtime 直接 DML 负向（全部 42501）：**

```text
INSERT enterprise_membership        -> permission denied for table enterprise_membership
UPDATE membership_role              -> permission denied
UPDATE membership_status（列级）    -> permission denied
DELETE enterprise_membership        -> permission denied
INSERT enterprise_membership_event  -> permission denied for table enterprise_membership_event
SELECT enterprise_membership        -> 允许（count=4）
```

**受控写接口正向/负向（以 nomi_runtime 调用）：**

```text
invite user2 (editor)               -> 返回 membership id
duplicate invite                    -> ERROR: membership is already active or invited
revoke invitation                   -> 返回 id
invite again + decline              -> 'revoked'
invite again + accept               -> 'active'
update accepted member -> viewer    -> 返回 id（role_changed 事件）
admin self-promote                  -> ERROR: admins cannot change their own membership
admin invites admin                 -> ERROR: only an owner may invite an admin
cross-tenant invite                 -> ERROR: enterprise owner or admin required
demote second owner                 -> 成功
demote last owner                   -> ERROR: the last active owner cannot be removed or demoted
events: accepted 1 / declined 1 / invited 3 / revoked 1 / role_changed 1
```

**E.3a/E.4 与受控写函数串行化：** A（runtime）完成上传并 `pg_sleep(5)`；B（runtime）调用 `nomi_update_enterprise_member` 降级 A 的成员，`lock_timeout=1500ms`：

```text
B elapsed ms: 1867
ERROR: canceling statement due to lock timeout
CONTEXT: while locking tuple (0,1) in relation "enterprise"
PL/pgSQL function nomi_update_enterprise_member ... line 11 at PERFORM
A 提交成功；成员角色保持 owner
```

**P2-A replay 实测：**

```text
applicant 会话首次完成 -> asset 8fac2297…, attachment 9ec07699…
applicant draft 下 replay -> 相同 ids
enterprise application 首次完成 -> asset 0dc21315…, attachment 60e964d3…
enterprise draft 下 replay -> 相同 ids
两申请 status='submitted' 后 replay -> ERROR: application is no longer editable（两条均拒绝）
applicant_account_id 改为他人后 replay -> ERROR: application owner no longer matches the session
product_image 已消费 replay -> 相同 ids（对照，行为不变）
```

### 5. PR #6 跨 PR 依赖（已提出，未提交，等待批准）

需要修改 `backend/scripts/grant_runtime_role.sql`（当前 PR #6 HEAD `21554b0`，base `a58d424`）：

1. 保护数组加入 `enterprise_membership`、`enterprise_membership_event`；保护循环对这两表执行 `REVOKE ALL` + 逐列 `REVOKE`。
2. 为兼容当前 API 仍在直写的窗口：当 `to_regprocedure('public.nomi_invite_enterprise_member(uuid,uuid,uuid,varchar)') IS NULL` 时跳过这两表的保护与业务 DML 排除（legacy 窗口）；函数存在后自动切换为受控写。
3. 业务 DML 循环增加动态排除：`AND NOT (tablename IN ('enterprise_membership','enterprise_membership_event') AND <受控函数存在>)`。
4. 显式 `GRANT SELECT` 两表；自检断言 runtime 无 INSERT/UPDATE/DELETE/TRUNCATE、无列级 INSERT/UPDATE，maintenance 仅 DELETE，scanner/operator/PUBLIC 无权限。
5. 修改后必须重跑 PR #8 F.4b/F.5b；两处均应通过且无权限回流。

按任务要求，**本次未改动 PR #6**；上述改动需要新的 PR #6 HEAD（会从 `21554b0` 前进）与总协调批准。获批前 PR #8 的 F.5b 对旧脚本保持 fail-closed（部署被阻断），这是预期门禁而非缺陷。

### 6. PASS / FAIL / NOT RUN

| 项 | 结果 |
|---|---|
| OWN-022 根因静态确认 | PASS |
| applicant/enterprise replay 前 application 门禁（PG16） | PASS |
| 提交后 replay 拒绝、不返回 ids（PG16） | PASS |
| 归属变更后 replay 拒绝（PG16） | PASS |
| runtime 直接 INSERT/UPDATE/DELETE/列写全部拒绝（PG16） | PASS |
| 受控 invite/accept/decline/revoke/update 成功并写审计（PG16） | PASS |
| 越权：自助提权、admin 邀 admin、跨租户（PG16） | PASS |
| last-active-owner 不变量（PG16） | PASS |
| E.4 ↔ 受控写函数锁串行化、无死锁（PG16） | PASS |
| F.4b/F.5b 对旧授权脚本 fail-closed（PG16） | PASS |
| 提议授权后 F.4b/F.5b 通过（PG16） | PASS |
| 最终 DDL 从空库执行 rc=0 | PASS |
| pglast 静态解析 | PASS（167 条语句，`$$` 82 成对） |
| PR #6 grant 脚本修改 | **未提交（等待批准）** |
| HTTP/API/E2E、完整迁移链验收、生产部署 | NOT RUN |

### 7. 自检

| 检查项 | 结果 |
|---|---|
| 重新读取 PR #2/#6/#8 元数据，SHA 未漂移 | PASS |
| 未覆盖他人提交；仅 PR #8 两文件 | PASS |
| 未改 PR #6 / 未合并 / 未部署 / 未连真实库 | PASS |
| 未触碰 `frontend/src/app/enroll/page.tsx` | PASS |
| 探针容器已删除 | PASS |
| 静态改动未冒充 PG16 通过 | PASS |

**结论:** OWN-022 与 OWN-024 在设计/DDL 层闭合，并用一次性 PG16 验证了 replay 门禁、成员写 ACL、受控函数行为与锁串行化。PR #8 新 HEAD `d945733`，base `21554b0`，保持 Open/Draft。PR #6 grant 脚本改动待协调批准。
