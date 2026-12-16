## CLAUDE-PR6-E11-FUNCTION-COMPLETE-SWITCH-GATE-002 — 四函数完整集合切换门禁

**对应任务:** Issue #7 #7606464257；审查 OWN-027（PR #6 #7606463590）、OWN-029（PR #8 #7606550449）。
**起始基线:** PR #6 `b23be1b6484278af8e62daf46953ecef6a1f1379`；base / PR #2 `a58d424637d867a5e0cc77ff6b8e08c51d610390`。未漂移。
**新 HEAD:** `6bf608e`（`8b6cc5b` 功能提交 + `6bf608e` CI env 修复）；base 不变。
**性质:** 仅 PR #6 授权脚本/CI/部署文档；按任务要求**未 rebase PR #8**、未改 PR #8 文件；未合并、未部署、未执行真实迁移。

### 1. 根因

`grant_runtime_role.sql` 的三个切换点只检测 `nomi_invite_enterprise_member`。当只有 invite 函数存在、其余三个缺失或签名漂移时，脚本会撤销 legacy 直写并宣称 hardened，导致 accept/decline/revoke/update 在部署后才失败。PR #8 的 F.4b/F.5b 也有同类缺口（OWN-029），按任务要求留待 PR #6 gate 稳定后随 PR #8 rebase 处理。

### 2. 修复

新增单一路径判定函数（脚本创建、`REVOKE ALL FROM PUBLIC`）：

```sql
public.nomi_membership_writers_complete() RETURNS boolean
  -- 四个签名全部存在才返回 true
  nomi_invite_enterprise_member(uuid,uuid,uuid,varchar)
  nomi_respond_membership_invitation(uuid,uuid,boolean)
  nomi_revoke_membership_invitation(uuid,uuid,uuid)
  nomi_update_enterprise_member(uuid,uuid,uuid,varchar,varchar)
```

四处共用该判据，不存在分叉：

| 位置 | 行为 |
|---|---|
| 保护名单跳过 | `NOT nomi_membership_writers_complete()` → 保持 legacy |
| 业务 DML 排除 | 仅完整集合时排除两表 |
| 最小 GRANT | 仅完整集合时 `GRANT SELECT` |
| 自检 | 仅完整集合时断言 runtime 只读、仍可 SELECT |

任一函数缺失或签名漂移 → 不进入 hardened，业务循环继续授予 INSERT/UPDATE/DELETE，legacy API 不中断。

### 3. CI 门禁（两个工作流）

新步骤 `Verify enterprise_membership ACL gate requires all four writers`：

1. 创建四个签名匹配的 stub；
2. 重跑授权脚本 → 断言 runtime 仅 SELECT、两表无表级/列级写；
3. **逐一删除**四个函数（4 个场景），每次重跑脚本 → 断言 legacy INSERT/UPDATE/DELETE 仍在；
4. 恢复完整集合；再用 3 参数 invite 制造签名漂移 → 断言仍为 legacy；
5. 恢复完整集合 → 断言 hardened；连续重跑验证幂等；
6. 注入 `GRANT INSERT` → 断言检测函数失败；撤销后恢复；
7. 清理 stub 与判定函数。

### 4. PG16.15 实测（一次性容器，已删除）

按上述 CI 逻辑在真实 0024 基线上执行（`grant rc=0` 全部场景）：

```text
== full-set
priv: t|f|f|f|f|f          # SELECT / INSERT / UPDATE / DELETE / 列UPDATE / event INSERT
complete: t
== missing nomi_invite_enterprise_member(uuid, uuid, uuid, varchar)
priv: t|t|t|t|t|t          # legacy 直写保留
complete: f
== missing nomi_respond_membership_invitation(uuid, uuid, boolean)
priv: t|t|t|t|t|t
complete: f
== missing nomi_revoke_membership_invitation(uuid, uuid, uuid)
priv: t|t|t|t|t|t
complete: f
== missing nomi_update_enterprise_member(uuid, uuid, uuid, varchar, varchar)
priv: t|t|t|t|t|t
complete: f
== signature drift (invite 3 参数)
priv: t|t|t|t|t|t
complete: f
== restored full-set
priv: t|f|f|f|f|f
== idempotent rerun（两次）
priv: t|f|f|f|f|f
```

**与 PR #8 DDL 集成：** 基线 → 完整 stub 集合 → 授权脚本 → PR #8 `d945733` DDL → 再跑授权脚本：

```text
PR #8 DDL rc=0（F.4b/F.5 通过）
post-DDL 授权脚本 rc=0（真实四函数 → hardened）
F.4b -> DO（通过，含判定函数在函数矩阵中无任何应用角色 EXECUTE）
F.5  -> DO（通过）
runtime: SELECT=t INSERT=f UPDATE=f DELETE=f eventINSERT=f
maintenance DELETE=t；nomi_membership_writers_complete EXECUTE=f
第二次授权脚本 rc=0（幂等）
```

### 5. PASS / FAIL / NOT RUN

| 项 | 结果 |
|---|---|
| 单一 completeness predicate（四处一致） | PASS |
| 四函数齐备 → hardened（PG16） | PASS |
| 任一函数缺失 → legacy（PG16，4 场景） | PASS |
| 签名漂移 → legacy（PG16） | PASS |
| 恢复完整集合 → hardened、幂等（PG16） | PASS |
| 注入越权可被检测（PG16/CI 逻辑） | PASS |
| 与 PR #8 DDL + F.4b/F.5 集成（PG16） | PASS |
| 两个工作流 shell/YAML 语法校验 | PASS |
| GitHub Actions 本轮运行 | 见 §6 |
| PR #8 rebase / F.4b/F.5b 修正 | **未做（按要求等待 PR #6 gate 稳定）** |
| 全栈 pytest、HTTP/API/E2E、生产部署 | NOT RUN |

### 6. CI 结果

head `6bf608e`：

| 工作流 | 运行 | 结果 |
|---|---|---|
| Backend CI | #399 | success |
| Compose Configuration CI | #34 | success |
| database-schema | #223（push）/ #224（PR） | success |
| Frontend CI | #287 | success |

新步骤 `Verify enterprise_membership ACL gate requires all four writers` 在 database-schema（run 48691522155 / 48691527373，job `postgres16-schema`）与 compose-ci（run 48691527851，job `compose-config`）中均**实际执行且 success**。

**CI 过程中修复的问题：** 首轮 `postgres16-schema` 因重写步骤时丢失 `PGPASSWORD` 在第一条 psql 前失败（`password authentication failed`），提交 `6bf608e` 恢复 env 后全部通过；四函数矩阵与负向断言在 CI 中真实执行。

### 7. 自检

| 检查项 | 结果 |
|---|---|
| PR #6 起始 SHA 重读 = b23be1b | PASS |
| 只改 PR #6 脚本/CI/文档 | PASS |
| 未改/未 rebase PR #8 | PASS |
| 未合并/未部署/未连接真实库/未改 secrets | PASS |
| 未触碰 `frontend/src/app/enroll/page.tsx` | PASS |
| 探针容器已删除 | PASS |

**结论:** OWN-027 的四函数完整集合切换已在 PR #6 闭合，legacy 与 hardened 之间无部分切换可能。PR #6 新 HEAD `8b6cc5b`，等待 CI 结果后报告；PR #8 保持 `d945733`，待本 gate 稳定后再 rebase 并处理 OWN-029。
