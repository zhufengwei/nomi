# Deployment

部署文档：

- [fnOS / 局域网自托管生产部署（Compose + Logto + Caddy）](fnos/README.md)：
  角色分离、迁移与授权、Logto 初始化、备份恢复、升级回滚。
- [Logto 隔离开发环境](logto/README.md)：仅用于本地/CI 开发与集成测试，
  不可当作生产部署清单。
- [PostgreSQL 备份与恢复 runbook](docs/deployment/backup-restore.md)
- [数据库角色分离 V1.0](docs/deployment/DATABASE_ROLES_V1.md)

根目录 `docker-compose.yml` 是本地开发栈；生产部署请使用 `deployment/fnos/`。

环境变量模板（`*.env.example`）中包含的均为占位值，不得提交真实密钥。
生产环境变更需单独审批，不因代码迁移自动执行。
