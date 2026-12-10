# 数据库角色分离 V1.0

- 目标：API 运行连接不得是 PostgreSQL 初始化超级用户，append-only/owner guard 不能依赖应用连接自觉。
- 配置：`docker-compose.yml`、`.env.example`
- 初始化：`backend/scripts/postgres-init-roles.sh`
- 授权：`backend/scripts/grant_runtime_role.sql`
- 运行时测试：`backend/tests/test_runtime_db_role.py`

## 1. 角色

| 角色 | 用途 | 权限 |
|---|---|---|
| `POSTGRES_USER`（初始化超级用户） | 仅数据库初始化、`db-roles` 一次性创建角色 | 超级用户；不注入 API |
| `nomi_migration` | 仅 `migrate` 一次性服务执行 Alembic | LOGIN，NOSUPERUSER/NOCREATEDB/NOCREATEROLE/NOREPLICATION/NOBYPASSRLS；schema `CREATE`；表/函数 owner |
| `nomi_runtime` | API 长期连接 | LOGIN，同上属性；仅 schema USAGE、表 CRUD、序列 USAGE/SELECT；不拥有任何对象 |
| `nomi_maintenance` | 受控维护（清理测试/运维） | NOLOGIN；仅被显式授予受保护表的 UPDATE/DELETE；普通应用连接不是其成员 |

`nomi_maintenance` 的旁路检查使用 `current_user = 'nomi_maintenance'`（或超级用户，超级用户本来就可禁用触发器）。普通 runtime 连接不能 `SET ROLE` 到维护角色，也没有 `CREATEROLE`。

## 2. 启动顺序

1. `postgres` 启动并以初始化超级用户创建数据库。
2. `db-roles` 连接一次，创建 migration/runtime/maintenance 角色，授予 schema/默认权限；随后退出。
3. `migrate` 以 `nomi_migration` 执行 `alembic upgrade head`；成功后才启动 API。
4. `api` 以 `nomi_runtime` 启动 uvicorn，不再执行迁移。

迁移与 API 使用不同 DATABASE_URL；API 的 URL 不得使用 `POSTGRES_USER`。

## 3. 授权

- 初始化脚本对 migration 角色设置 `ALTER DEFAULT PRIVILEGES`，未来迁移创建的表/序列自动授予 runtime。
- 对已存在的 bootstrap 表（如 schema-test 直接执行 SQL），运行 `grant_runtime_role.sql`。
- runtime 不获得 `CREATE` on schema、`TRUNCATE`、DDL、角色管理或 `BYPASSRLS`。
- 函数默认由 PUBLIC 执行；如后续引入 SECURITY DEFINER 函数，必须显式 `REVOKE EXECUTE FROM PUBLIC` 并只授予需要的角色。

## 4. 验证

`backend/tests/test_runtime_db_role.py` 以真实 runtime 角色连接并断言：

- `rolsuper/rolcreatedb/rolcreaterole/rolreplication/rolbypassrls` 全为 false；
- 不是表 owner；
- 不能 `SET ROLE` 到 migration 角色；
- 不能 `ALTER/DROP/TRUNCATE/DISABLE TRIGGER`；
- 不能 `CREATE ROLE`；
- 正常 SELECT/INSERT 仍可用。

CI：

- `backend-ci` 通过 pytest 执行上述测试；
- `database-schema` 在 bootstrap schema 上创建 runtime 角色，验证属性、owner、GRANT 与 schema CREATE 权限；
- `compose-ci` 验证 API 使用 `nomi_runtime`、migrate 使用 `nomi_migration`，且 API 不再使用 bootstrap 用户。

## 5. RLS 与后续

当前未启用 RLS。若启用：

- runtime 必须是表 owner 之外的角色，且不能 `BYPASSRLS`；
- 对需要租户隔离的表启用 `FORCE ROW LEVEL SECURITY`；
- RLS 是纵深防御，不替代现有 API 租户授权与复合外键。

## 6. 已知限制

- `CREATE ROLE` 需要初始化超级用户或具备 CREATEROLE 的部署角色；托管数据库需由平台管理员预创建角色并执行等价 GRANT。
- `nomi_maintenance` 的清理入口尚未实现为独立作业；当前只用于受控维护/测试。
- 迁移角色仍拥有对象；生产环境应禁止 runtime 与 migration 角色互相 `SET ROLE`，并把迁移凭据仅注入一次性 Job。
