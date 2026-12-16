# 数据库角色分离 V1.0

- 目标：API 运行连接不得是 PostgreSQL 初始化超级用户，append-only/owner guard 不能依赖应用连接自觉。
- 平台管理后台集成后：`platform_audit_event` 的数据库级 append-only 由 `grant_runtime_role.sql` 的 runtime `SELECT, INSERT` 最小授权强制；平台审计只读 API（无 DELETE/UPDATE 路由）不能替代该 DB 权限边界。部署每次迁移后必须运行 `db-grants`/`grant_runtime_role.sql`；新表 `enterprise_registration`、`enterprise_ownership_claim` 由脚本业务 DML 循环自动授权。
- 配置：`docker-compose.yml`、`.env.example`
- 初始化：`backend/scripts/postgres-init-roles.sh`
- 授权：`backend/scripts/grant_runtime_role.sql`
- 运行时测试：`backend/tests/test_runtime_db_role.py`

## 1. 角色

| 角色 | 用途 | 权限 |
|---|---|---|
| `POSTGRES_USER`（初始化超级用户） | 仅数据库初始化、`db-roles` 一次性创建角色 | 超级用户；不注入 API |
| `nomi_migration` | 仅 `migrate` 一次性服务执行 Alembic | LOGIN，NOSUPERUSER/NOCREATEDB/NOCREATEROLE/NOREPLICATION/NOBYPASSRLS；schema `CREATE`；表/函数 owner |
| `nomi_runtime` | API 长期连接 | LOGIN，同上属性；schema USAGE；所有表 SELECT；非保护业务表 INSERT/UPDATE/DELETE；保护表最小列级授权；序列 USAGE/SELECT；不拥有任何对象 |
| `nomi_maintenance` | 受控维护（清理测试/运维） | NOLOGIN；仅被显式授予受保护表的 UPDATE/DELETE；普通应用连接不是其成员 |

`nomi_maintenance` 的旁路检查使用 `current_user = 'nomi_maintenance'`（或超级用户，超级用户本来就可禁用触发器）。普通 runtime 连接不能 `SET ROLE` 到维护角色，也没有 `CREATEROLE`。

## 2. 启动顺序

1. `postgres` 启动并以初始化超级用户创建数据库。
2. `db-roles` 连接一次，创建 migration/runtime/maintenance 角色；表默认权限只授予 runtime `SELECT`（不授予 DML）。对已存在的同名角色（持久化 volume 升级）无条件执行 `ALTER ROLE` 收敛：runtime/migration 必须 `LOGIN` 且 `NOSUPERUSER/NOCREATEDB/NOCREATEROLE/NOREPLICATION/NOBYPASSRLS`，maintenance 必须 `NOLOGIN` 且同样无管理/绕过属性。`ALTER` 不带 `PASSWORD`，既有密码保持不变；收敛失败（例如执行者不是超级用户）直接中止，不会继续授权。三个角色名必须互不相同（runtime ≠ migration、runtime ≠ `nomi_maintenance`、migration ≠ `nomi_maintenance`），否则脚本在连接数据库前即失败；`grant_runtime_role.sql` 固定授予 `nomi_runtime` / `nomi_migration`，因此自定义角色名仅供隔离 bootstrap 测试，必须显式设置 `NOMI_ROLE_BOOTSTRAP_ONLY=1`，部署配置不能悄悄改名。bootstrap 同时收敛 schema CREATE：撤销 `public` 上 `PUBLIC` 与 runtime 的 `CREATE`（历史卷可能保留 pre-PG15 默认授权或显式 runtime 授权），migration 保留显式 `CREATE`。
3. `migrate` 以 `nomi_migration` 执行 `alembic upgrade head`。
4. `db-grants` 以 `nomi_migration` 执行 `grant_runtime_role.sql`，按对象授予业务 DML 并收紧保护表。
5. `api` 以 `nomi_runtime` 启动 uvicorn，不再执行迁移或授权。

迁移、授权与 API 使用不同 DATABASE_URL；API 的 URL 不得使用 `POSTGRES_USER` 或 `nomi_migration`。

## 3. 授权

- 初始化脚本的 `ALTER DEFAULT PRIVILEGES` 只给未来表 `SELECT`、未来序列 `USAGE/SELECT`；不再默认授予 runtime DML。DML 由 `db-grants` 在迁移后逐对象授予。
- `grant_runtime_role.sql` 的可重复策略：
  - 所有表 `SELECT`；序列 `USAGE, SELECT`；从不授予 `TRUNCATE`。
  - 除保护表外的当前业务表授予 `INSERT, UPDATE, DELETE`。
  - 保护表显式最小授权：
    | 表 | runtime |
    |---|---|
    | `file_asset` | SELECT + UPDATE(`visibility`) |
    | `file_asset_version` | SELECT |
    | `supplier_attachment_scan_job` | SELECT；在 upload-lifecycle schema 出现前保留 legacy INSERT/UPDATE，DELETE/TRUNCATE 始终拒绝 |
    | `platform_audit_event` | SELECT + INSERT（append-only） |
    | `file_asset_version_scan_state` | SELECT |
    | `supplier_application_attachment` | hardened schema：SELECT + UPDATE(`revision_id`)；legacy schema 保留 INSERT/UPDATE/DELETE（当前上传 API 直接写投影） |
    | `enterprise_upload_session` | SELECT + INSERT + UPDATE(`revoked_at`)（旧设计名；存在时同样受保护） |
    | `upload_session` | SELECT + INSERT + UPDATE(`revoked_at`)（迁移 0031 通用上传会话表、0032 新增可空 `target_file_asset_id` 列；runtime 不能直接写其他列/DELETE） |
    | `enterprise_membership` | hardened（PR #8 E.11 受控写函数存在时）：仅 SELECT；legacy 窗口保留 INSERT/UPDATE/DELETE（当前成员 API 直写） |
    | `enterprise_membership_event` | hardened：仅 SELECT（append-only，由受控函数写入）；legacy 窗口保留 INSERT |
    | `scan_job_dispatch_proof` | 无 |
    | `maintenance_authorization` | 无 |
    | `maintenance_exception_approval` | 无 |
- 脚本在任何 `GRANT` 之前执行 fail-closed catalog 自检（OWN-033/OWN-044）：runtime 与 migration 必须存在、`LOGIN` 且无 `SUPERUSER/CREATEDB/CREATEROLE/REPLICATION/BYPASSRLS`；maintenance 若存在必须 `NOLOGIN` 且无上述属性；runtime 不得直接或间接继承任何角色，也不得拥有 schema、关系（表/序列/视图）、函数或数据库；runtime 对**所有非系统 schema**（含 `public`）不得有有效 `CREATE`——用 `has_schema_privilege('nomi_runtime', n.oid, 'CREATE')` 检查，因此 `PUBLIC` 上的历史授权同样会被发现。bootstrap 收敛 `public`；其他未知业务 schema 上的 CREATE 不会被盲目撤销，而是 fail closed，由运维受控处理。表级 ACL 检查不能替代这些角色/schema 检查。继承检查使用 `pg_has_role(..., 'MEMBER')`：PG16 实测即使 `GRANT ... WITH INHERIT FALSE, SET FALSE`，`MEMBER` 仍为 true（`USAGE` 为 false），因此任何成员关系都会 fail closed，而不是只拦截自动继承。
- 脚本先 REVOKE 保护表上的所有旧授权，再逐列 REVOKE 残余列级 ACL（`REVOKE ALL ON TABLE` 不会清除列级授权），最后按上表重授；重复执行不会恢复越权权限。
- `upload_session` 是上传会话 bearer 能力表：runtime 只能 SELECT/INSERT 和单向撤销 `revoked_at`；DELETE、TRUNCATE 与其他列 UPDATE 都拒绝。脚本自检逐列检查有效权限（含继承与残留列级 ACL），任何不匹配立即失败，因此 `db-grants` 失败会阻断 `api` 启动。
- `enterprise_membership` / `enterprise_membership_event` 是受控写表（OWN-024/OWN-027）：只有当 PR #8 E.11 的**四个**写函数全部存在且签名匹配时，脚本才把两表移出业务 DML 循环、撤销表级与列级写权限并只授 runtime `SELECT`；任一缺失或签名漂移都保持 legacy 直写，绝不部分切换。四个签名由脚本内的 `nomi_membership_writers_complete()` 统一判定，保护名单跳过、业务 DML 排除、最小 GRANT 与自检共用该判据（`to_regprocedure`，`to_regclass` 只查关系不能检测函数）。函数集合：`nomi_invite_enterprise_member(uuid,uuid,uuid,varchar)`、`nomi_respond_membership_invitation(uuid,uuid,boolean)`、`nomi_revoke_membership_invitation(uuid,uuid,uuid)`、`nomi_update_enterprise_member(uuid,uuid,uuid,varchar,varchar)`。成员邀请/接受/撤销/角色变更只能走这些 SECURITY DEFINER 函数。
- 当 `file_asset_version_scan_state`、`enterprise_upload_session` 或 `upload_session` 存在（upload-lifecycle schema 已启用；迁移 0031 创建 `upload_session` 与 `file_asset_version_scan_state`）时，脚本不再授予 scan job 的 INSERT/UPDATE；job 创建/领取/判定只走受控函数。
- 对已存在的 bootstrap 表（如 schema-test 直接执行 SQL），同样运行 `grant_runtime_role.sql`。
- runtime 不获得 `CREATE` on schema、`TRUNCATE`、DDL、角色管理或 `BYPASSRLS`。
- 函数默认由 PUBLIC 执行；迁移 0031/0032 与脚本创建/校验的受控函数遵循 `REVOKE ALL FROM PUBLIC` 并只向 `nomi_runtime` 授予 API 所需 EXECUTE：
  - 可执行：`nomi_guard_upload_session(trigger)`、`nomi_guard_upload_session_update(trigger)`（迁移 0032，SECURITY INVOKER UPDATE guard）、`nomi_guard_upload_session_target(trigger)`（迁移 0032）、`nomi_complete_upload_session(...)`（0032 更新为同时支持 `enterprise_file_version` 追加不可变版本）、`nomi_complete_legacy_attachment_upload(...)`、`nomi_apply_scan_verdict(...)`、`nomi_enqueue_scan_job(...)`、`nomi_claim_scan_jobs(...)`、`nomi_release_scan_job_dispatch_failure(...)`；
  - 不可执行：内部辅助 `nomi_insert_upload_objects(...)`（脚本自检显式拒绝 runtime 对其的 EXECUTE，并检查 API 函数与目标 guard 可执行）。
- upload-lifecycle 迁移落地后 `compose-ci`/`database-schema` 的真实迁移步骤会创建实际表结构；`compose-ci` 仅在 `public.upload_session` 不存在时才回退执行 `upload_session_acl_fixture.sql`，随后仍运行 `grant_runtime_role.sql`、列级 ACL 正反向探针与函数 EXECUTE 边界断言。旧 fixture 漂移 gate 仍保留但实际迁移路径不再依赖 fixture。
- 可选 scanner worker（`app.storage.scanner_worker`）复用 `nomi_runtime` 连接，只执行已授权的 `nomi_claim_scan_jobs` / `nomi_release_scan_job_dispatch_failure` 等受控函数并 `SELECT` 读取版本元数据；不新增表级直写权限。worker 容器对本地存储只读挂载、对 S3 后端使用只读适配器包装，扫描结果经签名回调路由进入 `nomi_apply_scan_verdict`；未启动 worker 或未配置 provider 时 API 保持 fail-closed。
- 对象存储后端（`local` 默认 / 可选 S3 兼容）只改变物理对象读写位置，`storage_key` 保持不透明字符串语义，不改表结构、不新增迁移或数据库权限；S3 凭证属于部署 secrets，不写入数据库。

## 4. 验证

`backend/tests/test_runtime_db_role.py` 以真实 runtime 角色连接并断言：

- `rolsuper/rolcreatedb/rolcreaterole/rolreplication/rolbypassrls` 全为 false；
- 不是表 owner；
- 不能 `SET ROLE` 到 migration 角色；
- 不能 `ALTER/DROP/TRUNCATE/DISABLE TRIGGER`；
- 不能 `CREATE ROLE`；
- 正常 SELECT/INSERT 仍可用；
- `file_asset` 不能 INSERT/DELETE/TRUNCATE，只能 UPDATE(`visibility`)；
- `file_asset_version` 不能 INSERT/UPDATE/DELETE/TRUNCATE；
- 通用上传写入只能通过 `nomi_complete_upload_session` / `nomi_complete_legacy_attachment_upload` 等受控 SECURITY DEFINER 函数；runtime 不能直接 INSERT `file_asset`/`file_asset_version`/`supplier_application_attachment`/scan job，也不能 EXECUTE 内部 helper `nomi_insert_upload_objects`；
- `platform_audit_event` 只能 SELECT/INSERT，不能 UPDATE/DELETE/TRUNCATE；
- `supplier_attachment_scan_job` 不能 DELETE/TRUNCATE；upload-lifecycle schema 出现后也不能 INSERT/UPDATE；
- `file_asset_version_scan_state` / `enterprise_upload_session` / `upload_session` 在其存在时按上表授权；
- `upload_session` 存在时：SELECT/INSERT 与 `UPDATE(revoked_at)` 允许；表级 UPDATE、DELETE、TRUNCATE 与除 `revoked_at` 外每个列的 UPDATE 都拒绝；有效权限检查覆盖 role 继承和残留列级 ACL；
- 受控成员写函数**完整集合**存在时：runtime 对 `enterprise_membership` / `enterprise_membership_event` 仅 SELECT；表级 INSERT/UPDATE/DELETE/TRUNCATE 与列级 INSERT/UPDATE 全部拒绝；任一函数缺失或签名漂移时保留当前 API 所需直写（legacy 窗口），不得部分切换；
- proof / maintenance authorization / exception approval 表对 runtime 完全不可见。

CI：

- `backend-ci` 通过 pytest 执行上述测试；
- `database-schema` 在 bootstrap schema 上先覆盖两种角色场景：fresh cluster（另一组角色名，需 `NOMI_ROLE_BOOTSTRAP_ONLY=1`）创建后属性安全；再以同名、预先设为 `SUPERUSER/CREATEROLE/BYPASSRLS` 的 hostile runtime/migration/maintenance 运行 `postgres-init-roles.sh`，断言属性被收敛、密码哈希不变、runtime/migration 可登录、maintenance 不能登录，并重复运行验证幂等；运行前先验证名字冲突（runtime=migration、runtime=maintenance、migration=maintenance）与未加 opt-in 的自定义名都会被拒绝。随后注入 schema CREATE 的 hostile ACL（`GRANT CREATE ON SCHEMA public TO PUBLIC` 与直接授予 runtime），重跑 bootstrap，断言 runtime 有效 CREATE 为 false、migration 保留 CREATE；再在授权步骤注入 `PUBLIC` CREATE，断言 `grant_runtime_role.sql` 以非零退出并输出 `nomi_runtime has CREATE on schema public`，bootstrap 收敛后授权成功。随后运行 `grant_runtime_role.sql`，先注入 `GRANT nomi_ci_inherited TO nomi_runtime WITH INHERIT FALSE, SET FALSE` 并断言 precheck 失败（`nomi_runtime inherits another role`），撤销后再验证属性、owner、GRANT、保护表最小权限与 schema CREATE 权限；并用 `backend/scripts/upload_session_acl_fixture.sql`（PR #8 C.1 真实表结构的逐字副本）执行“建表 → 授权脚本 → 正反向断言”，其中反向场景先 `GRANT DELETE`，再注入 `GRANT UPDATE (consumed_scan_job_id)`，两次都必须证明门禁会失败，撤销后再次通过；
- `compose-ci` 验证 API 使用 `nomi_runtime`、migrate 使用 `nomi_migration`、`db-grants` 在 migrate 之后运行，且 API 不再使用 bootstrap 用户；同样执行 upload_session 门禁（建表 → 重跑授权脚本 → 有效权限正反向断言，含 `consumed_scan_job_id` 列级 UPDATE 负向探针）。测试末尾把已存在的 runtime/migration/maintenance 改为 hostile 属性，重新运行 `db-roles` 与 `db-grants`，断言属性收敛、密码哈希不变、maintenance 不能登录；再注入 runtime→辅助角色的 membership（`INHERIT FALSE, SET FALSE`）断言 `db-grants` 失败且输出 `nomi_runtime inherits another role`，撤销后再次成功；随后注入 `public` 上 `PUBLIC` 与 runtime 的 CREATE，重跑 `db-roles` 断言 runtime CREATE 为 false、migration 保留 CREATE；再单独注入 `PUBLIC` CREATE 并断言 `db-grants` 失败且输出 `nomi_runtime has CREATE on schema public`，收敛后再次成功；任何失败阻断发布。
- 两个工作流在数据库步骤之前都运行 fixture 漂移门禁：从 PR #8 分支与 fixture 头部 `SOURCE_SHA` 指定的提交读取 C.1，由 `backend/scripts/check_upload_session_fixture.py` 规范化比较 `CREATE TABLE upload_session` 块。fixture 与来源提交不一致、或 PR #8 C.1 已前进而 fixture 未重新同步时，job 直接失败；PR #8 分支或该提交不可获取同样按失败处理，不得跳过。fixture 因此不能被当作 migration/function/worker 的完整验收，只证明该表形状下的 ACL。
- 两个 CI 工作流还执行 `enterprise_membership` 门禁：创建四个受控写函数签名的 stub → 重跑授权脚本 → 断言 runtime 仅 SELECT、无表级/列级写 → 逐一删除任一函数（四个场景）验证仍为 legacy 直写 → 用一个签名漂移的函数验证仍为 legacy → 恢复完整集合后断言 hardened → 重跑幂等 → 注入 `GRANT INSERT` 证明门禁会失败 → 清理 stub。任何失败阻断发布。
- 迁移或授权脚本每次变化后都必须重跑 `db-grants`；`db-grants` 失败时 `api` 不会启动。upload-lifecycle 迁移落地时，把 fixture 步骤替换为真实迁移，不得删除该 gate。

## 5. RLS 与后续

当前未启用 RLS。若启用：

- runtime 必须是表 owner 之外的角色，且不能 `BYPASSRLS`；
- 对需要租户隔离的表启用 `FORCE ROW LEVEL SECURITY`；
- RLS 是纵深防御，不替代现有 API 租户授权与复合外键。

## 6. 已知限制

- `CREATE ROLE` 需要初始化超级用户或具备 CREATEROLE 的部署角色；托管数据库需由平台管理员预创建角色并执行等价 GRANT。
- 自定义 runtime/migration 角色名不受 `grant_runtime_role.sql` 支持（脚本固定 `nomi_runtime` / `nomi_migration`）；除隔离 bootstrap 测试外，bootstrap 会拒绝非默认名称，避免“配置可改、授权仍指向默认角色”的假配置。
- bootstrap 只自动收敛 `public` 的 schema CREATE；若持久化数据库在其他业务 schema 上给 runtime 或 PUBLIC 留有 CREATE，`grant_runtime_role.sql` 会 fail closed。受控处理方式是由运维确认该 schema 的用途后撤销授权，脚本不会盲目改写未知 schema 的 ACL。
- `db-roles` 不重置既有角色密码（OWN-033）；如果持久化 volume 中的密码与当前部署凭据不一致，API/migrate 会连接失败，必须由运维以受控流程轮换密码，不能依赖 bootstrap 覆盖。
- `nomi_maintenance` 的清理入口尚未实现为独立作业；当前只用于受控维护/测试。
- 迁移角色仍拥有对象；生产环境应禁止 runtime 与 migration 角色互相 `SET ROLE`，并把迁移凭据仅注入一次性 Job。
- 每次迁移后都必须运行 `grant_runtime_role.sql`（compose 的 `db-grants` 已自动执行）；否则新业务表只有 SELECT，没有 DML。
- 迁移 0031 已在真实迁移中落地 `upload_session`、`file_asset_version_scan_state` 与受控写入/扫描函数；此后 scan job 的 INSERT/UPDATE 由脚本自动撤销，改由受控函数处理，DELETE/TRUNCATE 始终拒绝。
- 迁移 0032 在 `upload_session` 增加可空 `target_file_asset_id` 与 `enterprise_file_version` 约束、新增目标 guard 与 SECURITY INVOKER UPDATE guard（修复 runtime 调用 SECURITY DEFINER 完成函数时被 0031 `session_user` 比较误拒），并更新 `nomi_complete_upload_session`；runtime 表级 SELECT/INSERT 权限自动覆盖新列，列级 UPDATE 仍仅 `revoked_at`，脚本自检会拒绝新列上的残留 UPDATE 权限且校验目标/UPDATE guard EXECUTE。
- 迁移 0031 的 `downgrade()` 为结构性回退并在存在版本级扫描任务（`attachment_id IS NULL`）时 fail-closed；迁移 0032 的 `downgrade()` 在存在 `enterprise_file_version` 上传会话时 fail-closed，否则恢复 0031 函数/约束并移除新列；生产回退优先使用升级前备份恢复，任何降级/恢复后都必须重跑 `grant_runtime_role.sql`。
