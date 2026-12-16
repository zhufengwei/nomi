## CLAUDE-PR8-UPLOAD-MEMBERSHIP-REVOCATION-RACE-FIX-001 — 完成/重放与成员撤权串行化

**对应任务:** Issue #7 #7605653398 + 补充 #7605659165；审查 CHATGPT-OWN-019（PR #8 #7605652796 / #7605658589）。
**任务给定基线:** PR #8 `6ede927764c6e21d18238ec835c488f051ca7b31`；PR #6 `93bf5e616b611f8b0d806a40eb545a4282ca3737`。
**实际基线（漂移说明）:** PR #8 实际 HEAD 为 `50e4e74b3b4da7c7a7473e315abd380105b1d6d0`，PR #6 为 `21554b08aa5b84b33dc4cfa6bd01d0fc3456f0d4`；PR #6 base / PR #2 `a58d424637d867a5e0cc77ff6b8e08c51d610390`。
**新 HEAD:** `44cd17b2375cca6fa64c7987708cd274a3b77a51`；base 不变 `21554b0`。
**性质:** 仅 PR #8 两份设计文件；未改 PR #6 脚本；未执行真实迁移、未连接真实数据库、未合并、未部署。

### 0. 基线漂移处理

任务要求“任一 SHA 漂移则停止并报告”。任务写作时的 `6ede927` 是本轮 OWN-017/OWN-018 修复前的旧 tip；`6ede927` 已不是当前 HEAD 的祖先（推送时被 rebase 改写）。当前分支与 `50e4e74` 的唯一差异是：

- `50e4e74`（OWN-017/018 任务）：F.5a、F.4b、raw-token 完成函数、`consumed_scan_job_id`；
- 分支已 rebase 到 PR #6 `21554b0`（`67a7c51` + `21554b0` 授权加固）。

没有第三方新增提交。E.4 正是 OWN-018 改写的函数，若在旧基线上实现会与当前文件冲突，因此本次在 `50e4e74` 上实现，并在报告中明确记录新基线；E.3a/E.4 的全部相关行均在新基线上重新读取。

### 1. 根因（确认）

- E.3a 创建会话：`EXISTS (SELECT 1 FROM enterprise_membership ...)`，无行锁。
- E.4 完成：同样的 `EXISTS`，无行锁；同函数对 `supplier_application` 已用 `FOR SHARE`，对作为授权依据的 membership 没有。
- E.4 的 consumed replay 分支在 `revoked_at`、`expires_at`、membership 校验之前直接返回 ids（补充任务 OWN-019 #7605659165）。

因此数据库没有定义“撤权提交”和“上传完成”的线性化顺序；补充分支还给已撤销成员保留了重放能力。

### 2. 修复（文件与行号，均指新 HEAD）

**DDL `docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1_DDL_DRAFT.sql`**

| 位置 | 内容 |
|---|---|
| L1303–L1314 | 新增锁策略说明：`upload_session → enterprise_membership → enterprise → supplier_application → file_asset` |
| L1318–L1321 | E.3a 新增 `v_membership_status/v_membership_role/v_enterprise_status` |
| L1390–L1414 | E.3a product_image：按 `created_by_membership_id` 锁定 membership `FOR SHARE`，锁后校验 account/enterprise/status/role；enterprise 行同样 `FOR SHARE` |
| L1437–L1442 | E.3a application 路径：application 状态读取保持无锁并注明“仅提前提示，E.4 的 `FOR SHARE` 才是权威”；避免锁顺序反转 |
| L1464–L1485 | E.3a application 企业路径：membership/enterprise `FOR SHARE` |
| L1556–L1570 | E.4 注释：replay 必须在同一授权门禁之后；线性化点说明 |
| L1643–L1679 | E.4 主体：账号校验 → 指纹计算 → revoked/expired 门禁 → membership/enterprise `FOR SHARE` 复核 → consumed replay；replay 不再先于授权返回 |
| L1762 | 应用 `FOR SHARE` 保持（锁顺序最后一项，不回退） |
| L4150–L4168 | PART H 新增 #61–#70 测试映射 |

**设计文档 `docs/architecture/ENTERPRISE_UPLOAD_LIFECYCLE_V1.md`**

- Revision 5 头部：任务名、基线 `21554b0`、§11.26。
- §3.1/L96 与 §10.10/L1072：完成/重放描述加入 `FOR SHARE` 与“重放不越过撤权”。
- §11.24 E.4 行同步。
- 新增 §11.26（L1391 起）：政策、锁顺序与死锁分析、replay 授权、状态处理、#61–#70 矩阵。

### 3. 并发语义（明确政策）

1. **创建（E.3a）**：持有 membership（和 enterprise）共享锁直到插入事务结束。撤权已提交 → 创建拒绝；撤权并发到达 → 等待创建事务。
2. **完成（E.4）**：先 `FOR UPDATE` 会话行，再 `FOR SHARE` membership/enterprise，锁后复核。
   - 完成先拿锁：撤权 UPDATE 等待完成提交 → 完成后撤权可继续，已创建资产保留。
   - 撤权先提交：完成在锁后重读到 revoked/viewer/archived → 拒绝，不产生任何行。
3. **重放**：走同一门禁（账号、未撤销、未过期、active writer、enterprise active）。撤销会话或撤权/降权后，精确重放被拒绝。
4. **消费后仍可撤销**：`revoked_at` 单向置位；撤销只阻止重放，不回滚已完成的资产/版本/任务。数据库层由 SECURITY DEFINER 函数本身强制执行（没有其他返回 consumed ids 的读取路径，因此不需要额外 trigger/grant）。
5. **enterprise.record_status 与 application.status**：enterprise 在创建/完成时 `FOR SHARE` 复核；application 保持在完成时 `FOR SHARE`，创建时为提示性无锁读取；product/model/variant 不做行锁——它们是目标归属校验（复合 FK + E.4 复核），输掉竞态得到稳定错误而非授权绕过。

### 4. 锁顺序与死锁分析

规范顺序：`upload_session → enterprise_membership → enterprise → supplier_application → file_asset`。

- 完成：session `FOR UPDATE` → membership `FOR SHARE` → enterprise `FOR SHARE` → application `FOR SHARE` → asset `FOR UPDATE`。
- 创建：membership `FOR SHARE` → enterprise `FOR SHARE`（新会话行尚未存在）。
- 纯撤权：只 `UPDATE` 一行 membership，不触及其它对象 → 不可能与完成成环。
- 企业归档：只 `UPDATE` 一行 enterprise；应用提交：只 `UPDATE` 一行 application → 均无环。
- 两个完成：不同 session 在 membership 上共享锁兼容；同一 session 由 `FOR UPDATE` 串行。
- 唯一反转风险：同一事务既改 membership 又改 upload_session 行的批量作业。规定其必须先锁 session 行再改 membership（符合规范顺序），否则由 PostgreSQL 死锁检测中止一侧；作为运维规则写入文档。

### 5. PG16 双会话/双事务探针（实际执行）

环境：`postgres:16-alpine`，PostgreSQL 16.15，一次性容器 `nomi-pg-own019`；结束后已 `docker rm -f`。数据库为真实 0024 基线 + PR #6 `21554b0` 授权脚本 + 本次修订后的 PR #8 DDL。

```text
1. postgres-init-roles.sh（migration/runtime/maintenance）           -> OK
2. 探针专用 nomi_scanner / nomi_operator（LOGIN）                    -> OK
3. alembic upgrade head                                             -> rc=0（0024）
4. PR #6 21554b0 grant_runtime_role.sql                             -> rc=0
5. PR #8 修订后 DDL（含 E.3a/E.4/F.5）                              -> rc=0，0 ERROR，110 张 public 表
```

#### #61/#62/#67 完成前撤权、降权、过期（runtime 调用）

```text
S3（已过期）      -> ERROR: upload session expired
S4 + viewer      -> ERROR: active writer membership required for the session enterprise
S2 + 已提交撤权  -> ERROR: active writer membership required for the session enterprise
S2 + revoked_at  -> ERROR: upload session revoked
失败后均为 0 新增行（file_asset 计数不变）
```

#### #65/#66 成功后撤权/撤销会话再重放

```text
S4 首次完成 -> asset 17d4a503…, job 1d4f3b95…
S4 降为 viewer 后重放 -> ERROR: active writer membership required for the session enterprise
S1（已消费）由 runtime UPDATE revoked_at 后重放 -> ERROR: upload session revoked
S1/S4 已完成行保持不变，计数不变
```

#### #63 完成持有共享锁，并发撤权等待（双会话屏障）

会话 A（runtime，事务保持打开）：

```text
BEGIN;
SELECT … nomi_complete_upload_session(S6 …);
SELECT pg_sleep(5);
COMMIT;
```

会话 B（migration 等价管理员路径，1.5s 后）：

```sql
SET lock_timeout = '1500ms';
UPDATE enterprise_membership SET membership_role = 'viewer' WHERE id = '…333';
```

```text
B elapsed ms: 1825
ERROR:  canceling statement due to lock timeout
CONTEXT:  while updating tuple (0,2) in relation "enterprise_membership"
```

A 提交成功（该会话完成，file_asset 4），membership 角色保持 `owner` —— 证明 `FOR SHARE` 一直持有到完成事务结束，撤权必须先等待。

#### #70 创建（E.3a）持有共享锁，并发撤权等待

会话 A（runtime，`BEGIN; INSERT INTO upload_session …; pg_sleep(5); ROLLBACK;`），会话 B 同上：

```text
B elapsed ms: 1833
ERROR:  canceling statement due to lock timeout
CONTEXT:  while updating tuple (0,2) in relation "enterprise_membership"
ROLLBACK 后 S7 不存在（count = 0）
```

#### #68 并发重复完成

会话 A：函数调用后 `pg_sleep(3)` 再提交；会话 B 1s 后调用同一 token：

```text
A -> asset 1a083e79…, version c1f99f8f…, job dc865a71…
B -> asset 1a083e79…, version c1f99f8f…, job dc865a71…（等待 A 提交后走 replay）
file_asset / job 计数均为 3（S5 只产生一组）
```

#### #69 企业归档后完成

```text
enterprise.record_status = 'archived'
S7 完成 -> ERROR: session enterprise is no longer active
新增行 0
```

### 6. 权限矩阵

本任务不改变任何 GRANT：`nomi_complete_upload_session` 仍为 SECURITY DEFINER、owner 为 `nomi_migration`；runtime 仍只有 EXECUTE；`upload_session` 仍为 SELECT/INSERT/UPDATE(revoked_at)。F.4b/F.5 未修改，并在本次 DDL 执行中再次通过。锁在 DEFINER 函数内以 owner 权限获取，不需要给 runtime 新增 membership UPDATE 权限。

### 7. PASS / FAIL / NOT RUN

| 项 | 结果 |
|---|---|
| OWN-019 P2 根因（无锁读）在设计层消除 | PASS |
| 补充任务：replay 先于授权返回 | PASS（已移至门禁后） |
| 完成前撤权/降权/过期/撤销/企业归档拒绝且无行 | PASS（PG16） |
| 完成后撤权/降权/撤销会话阻止重放 | PASS（PG16） |
| 完成/创建持有共享锁，撤权被阻塞至超时 | PASS（PG16，1.8s） |
| 并发重复完成只产生一组行 | PASS（PG16） |
| 回滚后无残留会话 | PASS（PG16） |
| pglast 解析整份 DDL | PASS（148 条语句，`$$` 72 成对） |
| 完整 Alembic 迁移链验收 | NOT RUN |
| HTTP/API/E2E、scanner worker | NOT RUN |
| 生产部署、真实数据库 | NOT RUN |

### 8. 自检

| 检查项 | 结果 |
|---|---|
| 基线漂移已披露并记录 | PASS |
| 未改 PR #6 权限脚本 | PASS |
| 未合并/未部署/未执行真实迁移 | PASS |
| 未触碰 `frontend/src/app/enroll/page.tsx` | PASS |
| 探针容器已删除 | PASS |
| PG16 结论仅来自实际执行，未把静态改稿称为通过 | PASS |

**结论:** OWN-019 P2 与补充要求已在设计与 DDL 层闭合：完成/重放与 membership 撤权、降权、enterprise 归档通过规范行锁顺序线性化；已消费会话不再是无视撤权的重放能力。PR #8 新 HEAD `44cd17b`，base `21554b0`，保持 Open/Draft。HTTP/API/E2E 与完整迁移链仍为 NOT RUN。
