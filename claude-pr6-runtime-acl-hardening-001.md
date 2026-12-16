## CLAUDE-PR6-RUNTIME-ACL-HARDENING-001 — runtime 权限脚本加固报告

**Task ID:** CLAUDE-PR6-RUNTIME-ACL-HARDENING-001
**起始 HEAD:** `4795a90a783e02c904fee89bb071ff18cf98f3b9`
**新 HEAD:** `93bf5e616b611f8b0d806a40eb545a4282ca3737`（`93bf5e6`）
**Base:** PR #2 `a58d424637d867a5e0cc77ff6b8e08c51d610390`
**性质:** PR #6 实现脚本/部署/CI/文档修复；未连接真实项目/生产数据库，未合并、未部署，未创建或修改 CI secrets。探针只使用本机 Docker 一次性 PostgreSQL 16 容器，结束后已删除。

### 1. 修改内容

| 文件 | 变更 |
|---|---|
| `backend/scripts/postgres-init-roles.sh` | default privileges 不再授予 runtime 表 DML；只授予未来表 `SELECT`、未来序列 `USAGE/SELECT`，并显式 `REVOKE INSERT/UPDATE/DELETE/TRUNCATE` |
| `backend/scripts/grant_runtime_role.sql` | 从 `ALL TABLES` 全量 DML 改为逐对象授权：所有表 SELECT；非保护业务表 INSERT/UPDATE/DELETE；保护表最小授权；从不授予 TRUNCATE；脚本先 REVOKE 旧授权并自校验 |
| `docker-compose.yml` | 新增 `db-grants` 一次性服务，在 `migrate` 成功后以 `nomi_migration` 执行授权脚本；`api` 改为等待 `db-grants` |
| `.github/workflows/database-schema.yml` | 增加 file_asset / file_asset_version / audit 最小权限与 default ACL 断言 |
| `.github/workflows/compose-ci.yml` | 增加 `db-grants` 日志与“重跑授权脚本后保护表 ACL 不回流”断言 |
| `docs/deployment/DATABASE_ROLES_V1.md` | 更新角色权限、启动顺序、逐对象矩阵与验证说明 |

### 2. 逐对象权限矩阵（runtime）

| 对象 | SELECT | INSERT | UPDATE | DELETE | TRUNCATE | 说明 |
|---|---|---|---|---|---|---|
| 非保护业务表（当前 100+ 表） | yes | yes | yes | yes | no | 保持现有业务写能力 |
| `file_asset` | yes | no | `visibility` 列 | no | no | owner 只能通过 completion 函数创建 |
| `file_asset_version` | yes | no | no | no | no | append-only |
| `supplier_attachment_scan_job` | yes | 仅 legacy 窗口 | 仅 legacy 窗口 | no | no | 出现 upload-lifecycle schema 后 INSERT/UPDATE 也撤销 |
| `platform_audit_event` | yes | yes | no | no | no | append-only |
| `file_asset_version_scan_state`（存在时） | yes | no | no | no | no | canonical state 只由函数写 |
| `enterprise_upload_session`（存在时） | yes | yes | `revoked_at` 列 | no | no | 会话撤销单向由 guard 约束 |
| `scan_job_dispatch_proof`（存在时） | no | no | no | no | no | runtime 不可读 |
| `maintenance_authorization`（存在时） | no | no | no | no | no | 仅管理员/函数 |
| `maintenance_exception_approval`（存在时） | no | no | no | no | no | 仅管理员/函数 |

序列：`USAGE, SELECT`。脚本不授予 schema CREATE、DDL、角色管理或 BYPASSRLS。

### 3. 隔离 PG16 探针（实际执行）

环境：`postgres:16-alpine` 一次性容器，数据库 `nomi_probe`，角色由新 init 脚本创建；以 `nomi_migration` 执行 Alembic `upgrade head`（0024），再执行新授权脚本。

```text
# init 脚本后的 default ACL（nomi_runtime 视角）
nomi_migration | r | SELECT
nomi_migration | S | SELECT
nomi_migration | S | USAGE
```

```text
# 迁移 + 首次授权后（SELECT|INSERT|UPDATE|DELETE|TRUNCATE|visibility UPDATE）
file_asset          | t | f | f | f | f | t
file_asset_version  | t | f | f | f | f | f
scan_job            | t | t | t | f | f | f
audit               | t | t | f | f | f | f
enterprise          | t | t | t | t | f | f
```

```text
# runtime 实际写入
INSERT INTO platform_audit_event ...            -> INSERT 0 1（成功）
INSERT INTO file_asset ...                      -> ERROR: permission denied for table file_asset
DELETE FROM supplier_attachment_scan_job ...    -> ERROR: permission denied for table supplier_attachment_scan_job
INSERT INTO enterprise (...)                    -> INSERT 0 1（正常业务写保持）
```

```text
# 模拟 upload-lifecycle schema（创建 file_asset_version_scan_state 后重跑授权脚本）
scan_job INSERT|UPDATE -> f|f
file_asset_version_scan_state SELECT|INSERT -> t|f
```

```text
# 以 migration 创建未来表，init default 生效
probe_future_table SELECT|INSERT|UPDATE|DELETE -> t|f|f|f

# 重跑 init 脚本后，hardened 状态仍保持
scan_job INSERT|UPDATE -> f|f

# 删除 marker 后重跑授权脚本，legacy 窗口恢复
scan_job INSERT|UPDATE|DELETE|TRUNCATE -> t|t|f|f
```

结论：init/授权脚本可重复执行；保护表越权 DML/TRUNCATE 不回流；正常业务表写权限保留；upload-lifecycle schema 出现后 job DML 自动撤销。

### 4. 未运行项（NOT RUN）

- `docker compose up` 全栈与 API health（本机未执行；仅验证了 `docker compose config --quiet`）。
- GitHub Actions 的 `database-schema` / `compose-ci` 实际运行。
- `backend-ci` pytest / `test_runtime_db_role.py`。
- HTTP/API、E2E、真实 scanner、生产部署。
- PR #8 DDL 尚未合并，因此未在含 PR #8 表的真实 schema 上执行；仅用 marker 表模拟了脚本分支。

### 5. 自检

| 检查项 | 结果 |
|---|---|
| 起始 PR #6 HEAD = 4795a90 | PASS |
| 未改动 PR #2 / PR #8 文件 | PASS |
| init 脚本 `sh -n` | PASS |
| 授权脚本在 PG16 上执行并自校验 | PASS |
| default ACL 不再含 runtime DML | PASS |
| 保护表 INSERT/UPDATE/DELETE/TRUNCATE 拒绝 | PASS |
| 正常业务表 runtime 写保留 | PASS |
| 脚本重跑不回流 | PASS |
| 未连真实库/未合并/未部署 | PASS |

### 6. 结论

`CLAUDE-PR6-RUNTIME-ACL-HARDENING-001` 已完成：两个真实脚本、compose 启动链、CI 断言与部署文档均已更新，新 HEAD `93bf5e6`。PR #8 已 rebase 到该 HEAD（新 SHA `c3e4439`）。隔离 PG16 探针通过；全栈 compose、GitHub Actions 与 E2E 仍为 NOT RUN。
