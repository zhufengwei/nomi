## CLAUDE-PR6-MEMBERSHIP-ACL-HARDENING-001 — enterprise_membership 受控写授权切换

**对应任务:** OWN-024（PR #8 #7606144699）与 `CLAUDE-PR8-REPLAY-AND-MEMBERSHIP-ACL-HARDENING-001` 的跨 PR 依赖申请（Issue #7 #7606305892，已获批准）。
**起始双 SHA:** PR #6 `21554b08aa5b84b33dc4cfa6bd01d0fc3456f0d4`；PR #6 base / PR #2 `a58d424637d867a5e0cc77ff6b8e08c51d610390`；PR #8 `d94573335ef9ca946016a63237f92c6f81f312c5`。三者均未漂移。
**新 HEAD:** `b23be1b`（首个提交 `0e4a4d0` + CI 断言修复 `b23be1b`）；base `a58d424` 不变。
**性质:** PR #6 授权脚本/CI/部署文档；未连接真实数据库、未合并、未部署、未改 secrets。

### 1. 改动

| 文件 | 内容 |
|---|---|
| `backend/scripts/grant_runtime_role.sql` | 两表加入保护名单；受控函数存在时撤销表级/列级写并只授 runtime SELECT；业务 DML 循环条件排除；fail-closed 自检 |
| `.github/workflows/database-schema.yml` | 新增 enterprise_membership 门禁步骤 |
| `.github/workflows/compose-ci.yml` | 同上（真实 compose 数据库） |
| `docs/deployment/DATABASE_ROLES_V1.md` | 保护表矩阵、legacy/hardened 语义、验证与 CI 说明 |

**条件切换。** 检测 `to_regprocedure('public.nomi_invite_enterprise_member(uuid, uuid, uuid, varchar)')`：

- **不存在（legacy 窗口）**：跳过两表的保护与排除，保留 runtime INSERT/UPDATE/DELETE，当前成员 API 不破坏；
- **存在（PR #8 E.11 部署后）**：`REVOKE ALL` + 逐列 `REVOKE`，业务 DML 循环排除，显式 `GRANT SELECT`；自检断言 runtime 无表级/列级写、仍有 SELECT。

使用 `to_regprocedure` 而非 `to_regclass`（后者只查关系，会静默跳过）。

### 2. PG16 探针（实际执行）

环境：`postgres:16-alpine`，PostgreSQL 16.15，一次性容器 `nomi-pg-pr6mem`，结束后已删除。

**A. legacy 窗口（0024 基线，无受控函数）**

```text
alembic upgrade head -> rc=0
新 grant 脚本         -> rc=0（两次，自检通过）
runtime 权限         -> enterprise_membership SELECT=t INSERT=t UPDATE=t DELETE=t；event INSERT=t
runtime 实际 INSERT  -> INSERT 0 1（API 兼容）
```

**B. hardened 窗口（0024 → 新脚本 → PR #8 d945733 DDL → 再跑新脚本）**

```text
PR #8 DDL            -> rc=0，0 ERROR
新 grant 脚本（第1次）-> rc=0
新 grant 脚本（第2次）-> rc=0（幂等）
runtime 权限         -> SELECT=t INSERT=f UPDATE=f DELETE=f 列UPDATE=f eventINSERT=f
maintenance          -> enterprise_membership DELETE=t（保留 0018 清理授权）
runtime 直接 INSERT  -> ERROR: permission denied for table enterprise_membership
F.4b                 -> DO（通过）
F.5                  -> DO（通过）
注入 GRANT INSERT 后 F.5 -> ERROR: F.5: runtime regained direct enterprise_membership DML
撤销注入后 F.5       -> DO（通过）
```

### 3. CI 门禁

两个工作流新增步骤 `Verify enterprise_membership ACL gate once controlled writers exist`：

1. 创建与受控写函数同签名的 stub（仅用于切换脚本分支；不测试函数体）；
2. 重跑 `grant_runtime_role.sql`；
3. 断言 runtime 仅 SELECT、两表无表级/列级写、maintenance DELETE 保留；
4. 注入 `GRANT INSERT`，证明同一检查会失败；
5. 撤销注入并删除 stub。

任何失败阻断发布；真实受控函数由 PR #8 E.11 提供。

**CI 首轮发现并修复：** `database-schema` 作业的测试 schema 不含 `enterprise_membership_event`，新步骤无条件引用该表导致 `relation does not exist` 退出码 3。已把事件表断言包在 `to_regclass(...) IS NOT NULL` 内（与授权脚本一致），提交 `b23be1b`。

### 3.1 CI 实测（head `b23be1b`）

| 工作流 | 运行 | 结果 |
|---|---|---|
| Backend CI | #396 | success |
| Compose Configuration CI | #30 / #31 | success |
| database-schema | #219 / #220 | success |
| Frontend CI | #285 | success |

新步骤 **`Verify enterprise_membership ACL gate once controlled writers exist`** 在 `postgres16-schema`（run 48689757834 / 48689764913）与 `compose-config`（run 48689757918 / 48689765055）中均**实际执行且 success**（非跳过），即 stub → 重跑授权脚本 → 只读断言 → 注入越权失败 → 清理在 CI 中通过。

### 4. PASS / FAIL / NOT RUN

| 项 | 结果 |
|---|---|
| legacy 窗口脚本通过且 API 直写可用（PG16） | PASS |
| hardened 窗口脚本通过、幂等（PG16） | PASS |
| hardened runtime 仅 SELECT、直接写 42501（PG16） | PASS |
| maintenance DELETE 保留（PG16） | PASS |
| F.4b/F.5 在 hardened 状态通过（PG16） | PASS |
| 注入越权后 F.5 fail-closed（PG16） | PASS |
| YAML 校验（两个工作流） | PASS |
| GitHub Actions 本轮运行 | PASS（见 §3.1） |
| 全栈 pytest、HTTP/API/E2E | NOT RUN |
| 生产部署、真实数据库 | NOT RUN |

### 5. 自检

| 检查项 | 结果 |
|---|---|
| 起始 PR #2/#6/#8 SHA 未漂移 | PASS |
| 仅改 PR #6 授权/CI/文档，未改应用代码 | PASS |
| 未合并/未部署/未连接真实库/未改 secrets | PASS |
| 未触碰 `frontend/src/app/enroll/page.tsx` | PASS |
| 探针容器已删除 | PASS |

**结论:** OWN-024 的 PR #6 侧依赖已完成，PR #6 新 HEAD `0e4a4d0`。PR #8 的 F.5b 现在与已更新的授权脚本配套；PR #8 `d945733` 无需再改。
