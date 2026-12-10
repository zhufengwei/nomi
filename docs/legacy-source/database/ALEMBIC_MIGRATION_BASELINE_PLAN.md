# Alembic 迁移基线实施方案

- 状态：实施前方案；不是已创建的 Alembic 环境或迁移
- 日期：2026-12-08
- 目标：把当前 PostgreSQL 16 已验证的 001—004 schema bootstrap 纳入可审计、可升级的 Alembic 迁移链。
- 依据：PostgreSQL 16 CI run [48081069899](https://github.com/zhufengwei/GNB/actions/runs/48081069899)、ADR-001 身份边界。

## 1. 当前事实

- 001—004 是可执行 SQL bootstrap 文件，不是 Alembic revision。
- 四份 SQL 在 PostgreSQL 16 临时 CI 实例中按顺序执行成功，形成 84 张表。
- 主 `docker-compose.yml` 只初始化 001、002；不得把主 Compose 的数据库视为完整 84 表数据库。
- 仓库当前没有 Alembic 配置、版本目录或后端应用包。
- 不存在可供迁移的生产数据库，也没有证据表明存在需要保留的正式业务数据。

## 2. 基线迁移策略

采用**空库初始化基线**，不采用对未知数据库自动 stamp 的方式：

1. 建立 FastAPI 项目包、SQLAlchemy 2 数据库元数据与 Alembic 环境。
2. 将 001—004 的结构整理成一个可重复执行、可审查的初始 revision（例如 `0001_initial_schema`）；保留原 SQL 文件作为 schema bootstrap/审计材料，明确标注与 Alembic revision 的关系，避免两条升级路径同时维护。
3. 初始 revision 在空 PostgreSQL 16 数据库完整创建全部 84 张表、索引、外键、CHECK、部分唯一索引和必要扩展。
4. 新数据库只通过 `alembic upgrade head` 初始化。应用启动时不得自动执行迁移。
5. 后续每个结构变化新增独立 revision；禁止改写已发布 revision。生产迁移必须先备份、在同版本快照恢复环境演练，再安排维护窗口。
6. 对已存在数据库，仅在完整 schema fingerprint、约束、索引、扩展和 Alembic revision 状态全部核对一致后，才可由人工批准执行 `alembic stamp`；不一致则先制定显式 reconcile migration，绝不直接 stamp。
7. 不使用 `Base.metadata.create_all()` 作为部署迁移方案；ORM metadata 用于模型映射与差异审查，Alembic revision 是唯一 schema 变更来源。

## 3. SQL 与 ORM 的一致性

- 首个 revision 可用显式 Alembic Operations，或受控执行经审查的 SQL；必须保证 upgrade/downgrade 行为、事务边界和 PostgreSQL 方言行为明确。
- 不得只靠 autogenerate 生成首次基线；必须对照四份 SQL 和 PostgreSQL catalog 核对。
- PostgreSQL 特性（部分索引、表达式索引、CHECK、复合外键、扩展、函数/触发器如有）需显式纳入迁移和测试。
- ORM 模型与数据库命名统一采用现有 DDL 的表名、列名和约束名；不在迁移时顺便重命名业务字段。
- `user_account` 按 ADR-001 保留 `identity_provider + subject_id` 映射，不增加 password_hash；`auth_session` 与 `auth_event` 在本轮以新 revision 增加，不回写初始基线。

## 4. 必须建立的验证门禁

### 空库迁移
- PostgreSQL 16 空数据库执行 `alembic upgrade head` 成功。
- 重复执行 `alembic upgrade head` 无副作用。
- revision 表仅记录预期 head。
- catalog 检查表、列、类型、默认值、索引、FK、CHECK、部分索引 predicate 和扩展。
- 对照当前 84 表基准与结构 fingerprint；任何差异必须解释。

### 回滚与恢复
- 对允许回滚的 revision 执行 downgrade 测试；不可安全逆转的迁移需在 revision 说明中明确，并提供前向修复方案。
- 使用备份恢复到全新 PostgreSQL 16 实例，验证表数、关键记录计数和约束。
- 生产数据迁移不以 downgrade 代替备份恢复。

### 应用集成
- FastAPI 启动时只检查数据库连通性和当前 revision，不自动修改 schema。
- readiness 检查发现 schema 落后时返回明确状态，不泄露凭据或连接串。
- CI 在每次 PR 执行空库迁移、catalog 断言、应用测试和 Alembic drift 检查。

## 5. 建议目录

```text
backend/
  pyproject.toml
  alembic.ini
  alembic/
    env.py
    versions/
      0001_initial_schema.py
      0002_auth_session_and_event.py
  app/
    main.py
    core/
    db/
      base.py
      session.py
    modules/
      identity/
      enterprise/
      factory/
      supplier_application/
```

此目录是目标结构，不代表已创建。

## 6. 实施顺序

1. 核对 001—004 SQL 的完整内容和依赖顺序，固定已验证 schema fingerprint。
2. 建立最小 FastAPI + SQLAlchemy + Alembic 工程和配置加载。
3. 创建初始 revision，在全新 PostgreSQL 16 CI 中执行。
4. 对照 84 表和所有结构断言，完成 catalog diff。
5. 新增认证会话/审计 revision，保持与 ADR-001 一致。
6. 接入数据库 health/readiness、request_id、统一错误处理。
7. 再进入身份适配器和业务 API 实现。

## 7. 安全边界

- 迁移连接凭据通过环境变量或部署密钥管理，禁止提交真实密码。
- 生产环境禁止公开 PostgreSQL 端口；数据库仅允许应用网络访问。
- 不自动执行 destructive downgrade，不执行 `docker compose down -v` 清理含业务数据的卷。
- 不将测试容器的成功报告当作生产部署或备份恢复证明。
