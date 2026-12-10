# NOMI 数据库现状审计（静态代码审计）

- 审计日期：2026-12-10
- 仓库：`zhufengwei/nomi`
- 基准：`main` = `57ae9a9ef90917c6cb01f4427f6b19d9c8eea946`
- 对照分支：PR #2 `design/page-inventory-v1` = `622c9d1185d9fdf7a1bfebaa2e41bdbb9d362e97`
- 叠加分支：PR #6 `fix/nomi-core-acceptance-v1` = `196467768dfd86fcd508540a5c44d6d12c93158e`（base 为 PR #2，未合并）
- 审计性质：以只读 GitHub 源码审计为主；PR #6 的 CI 在隔离 PostgreSQL 16 服务上执行空库迁移与测试，未连接任何真实/生产 PostgreSQL 实例。

## 1. 结论摘要

1. NOMI 已有实际数据库实现，不是只有设计稿。数据库使用 PostgreSQL 16，Alembic 是后端迁移入口。
2. `main` 当前包含 13 个连续 Alembic revision，head 为 `0013_group_production`。
3. 初始基线由 5 份 SQL 组成：前 4 份由 `0001_initial_schema` 执行，第 5 份平台运营授权 SQL 由 `0002_platform_ops_auth` 执行。PostgreSQL 16 schema CI 对这 5 份 SQL 的基础结构断言为 88 张 public 表。
4. `0004`、`0006`、`0009`、`0010`、`0011`、`0012`、`0013` 共新增 13 张表。按迁移静态定义，`main` 的预期最终表数约为 101（88 + 13）；这不是对任何实际数据库 catalog 的实时计数。
5. PR #2 分支比 `main` 多一个 `0014_asset_ownership_scope` revision，并将初始 SQL 中 `file_asset.ownership_scope` 的 CHECK 值加入 `applicant_owned`。因此历史部署记录中的 `0014` 与 PR #2 分支一致，但不能据此说 `main` 已到 `0014`。
6. PR #6 分支在 PR #2 之上再叠加 `0015_product_config_version` 与 `0016_file_visibility_shared`，head 为 `0016`。这两个 revision 不新增表，只改 `product` 列/约束与 `file_asset` 可见性 CHECK。PR #6 CI 在隔离 PostgreSQL 16 空库实测 `0016` head，`public` schema 有 102 张表；静态业务表估算为 101 张，差异可能来自 `alembic_version` 记账表或静态估算口径，须以 catalog 明细核对。
7. 当前未找到 SQLAlchemy ORM 声明模型；`backend/app/db` 只有会话/引擎模块，Alembic `target_metadata = None`。目前数据库结构主要由 SQL bootstrap 与显式 Alembic revision 管理，而不是 ORM metadata 管理。

## 2. 当前结构来源与权威边界

### 2.1 当前可执行结构

- `backend/alembic/sql/0001_001_enterprise_factory_base.sql`
- `backend/alembic/sql/0002_002_product_catalog.sql`
- `backend/alembic/sql/0003_003_supplier_enrollment_capability_extension.sql`
- `backend/alembic/sql/0004_004_identity_geography_research_ai.sql`
- `backend/alembic/sql/0005_005_platform_operations_authorization.sql`
- `backend/alembic/versions/*.py`

后续数据库结构变更应以已发布 Alembic revision 为准；不得修改已发布 revision 来重写历史。

### 2.2 容易混淆的资料位置

- `database/README.md` 目前只是目录占位说明，没有实际 schema 文件。
- `docs/legacy-source/database/` 保存历史设计稿、旧 SQL 和计划文件；其中部分内容标注为早期草案或实施前计划，不能覆盖当前迁移事实。
- 旧 `DATABASE_COMPLETION_PLAN.md` 中“37 张表、生产能力/质量/研发等领域尚无物理表”的进度描述是早期历史快照；当前 SQL 与迁移已经扩展，不能再作为当前状态统计。

建议后续将 `backend/alembic/sql` + `backend/alembic/versions` 明确标记为数据库结构事实源，`docs/project-memory` 只做索引、解释和审计记录。

## 3. 基础 SQL 表清单（88 张）

| SQL 文件 | 表数 | 范围 |
|---|---:|---|
| 0001_001_enterprise_factory_base.sql | 26 | 企业、品牌、工厂、场所、联系方式、来源、变更、证照 |
| 0002_002_product_catalog.sql | 11 | 产品分类、产品、型号、规格、MOQ、图片、生产工厂关系 |
| 0003_003_supplier_enrollment_capability_extension.sql | 32 | 入库申请、修订、审核、文件资产、设备、工艺、产能、质量、研发、证据、授权、审计 |
| 0004_004_identity_geography_research_ai.sql | 15 | 账号、企业成员、地理、产业分类/集群、研究笔记、能力声明、AI 推断、文档提取 |
| 0005_005_platform_operations_authorization.sql | 4 | 平台角色、权限、角色权限、用户平台角色 |
| **合计** | **88** | PostgreSQL 16 schema CI 断言基础表数 |

### 3.1 后续迁移新增表（13 张）

| Revision | 新增表 |
|---|---|
| 0004_supplier_upload_intents | supplier_attachment_upload_intent |
| 0006_attachment_scan_jobs | supplier_attachment_scan_job |
| 0009_factory_directory | enterprise_directory_profile、enterprise_partner_bookmark |
| 0010_platform_messages | platform_conversation、platform_message、platform_conversation_read_state |
| 0011_product_factory_workbench | product_price_tier |
| 0012_cooperation_relationships | enterprise_cooperation_relationship |
| 0013_group_production | group_production、group_production_participant、group_production_order、group_production_progress |

其他 revision 对既有表增加字段、约束、索引或调整约束，不增加新表。

## 4. Alembic 迁移链

| 顺序 | Revision | 主要变化 |
|---:|---|---|
| 1 | 0001_initial_schema | 执行前 4 份 SQL，建立初始企业/工厂/产品/入库/能力/身份等结构 |
| 2 | 0002_platform_ops_auth | 增加平台运营角色与权限 SQL |
| 3 | 0003_attachment_metadata | 申请附件关联 file_asset / file_asset_version，增加 MIME、SHA-256、扫描与生命周期状态 |
| 4 | 0004_supplier_upload_intents | 增加一次性上传意图、token hash、过期/消费/撤销状态 |
| 5 | 0005_upload_intent_link | 上传意图关联唯一消费后的附件 |
| 6 | 0006_attachment_scan_jobs | 增加扫描任务、回调重放证据和幂等约束 |
| 7 | 0007_scan_job_verdict | 强化扫描 provider、回调证据和终态 verdict 一致性 |
| 8 | 0008_scan_dispatch_leases | 增加扫描任务派发租约/重试协调字段 |
| 9 | 0009_factory_directory | 增加企业目录披露配置和伙伴收藏 |
| 10 | 0010_platform_messages | 增加站内会话、消息、会话已读状态 |
| 11 | 0011_product_factory_workbench | 增加产品描述/材质/品牌名、设备品牌/型号、价格阶梯 |
| 12 | 0012_cooperation_relationships | 增加已接受的企业合作关系 |
| 13 | 0013_group_production | 增加拼单、参与者、订单和生产进度 |

PR #2 分支另有：
- `0014_asset_ownership_scope`：重新建立 file_asset ownership_scope CHECK 约束。
- 同时其 `0003` 初始 SQL 将 `applicant_owned` 加入 ownership_scope 初始允许值。
- 该 revision 当前只存在于 PR #2 分支；PR #2 未合并，`main` 仍是 0013。

PR #6 分支（基于 PR #2，未合并）另有：
- `0015_product_config_version`：为 `product` 增加 `configuration_version bigint not null default 1` 及正向 CHECK；用于产品结构/商务条款的乐观并发控制，不新增表。
- `0016_file_visibility_shared`：重建 `file_asset` visibility CHECK，加入 `shared`；既有值保持不变，不新增表。
- PR #6 的 Alembic head 为 `0016_file_visibility_shared`；仅在隔离测试库执行，未对真实/生产数据库迁移。

## 5. 已确认的工程与验证事实

- `backend/README.md` 指定空 PostgreSQL 数据库通过 `alembic upgrade head` 初始化；应用启动不自动执行迁移。
- `backend-ci.yml` 在 PostgreSQL 16 服务上执行 `alembic upgrade head`、`alembic current`、pytest 和 Ruff。
- PR #6 当前 HEAD `1964677...` 的 Backend CI run `48557129440` success：空库升级到 `0016_file_visibility_shared`，pytest 113 passed（Linux CI），Ruff 通过。该证据只代表此 SHA 的隔离 CI。
- `database-schema.yml` 执行 5 份基础 SQL，并断言 88 张 public 表、外键均已验证、供应商入库唯一索引、研究笔记私有约束、平台授权表及种子权限数量。
- 上述为 CI 配置与已读取的 CI 结果；本审计没有连接 NAS/生产数据库读取 catalog。
- `backend/alembic/env.py` 的 `target_metadata = None`；目前没有 Alembic ORM autogenerate / metadata drift 比对能力。
- 多数迁移的 downgrade 明确抛出 RuntimeError，属于有意的 forward-only 迁移策略；恢复依赖备份/恢复或经过审查的前向修复，不应把 downgrade 当作通用回滚方案。

## 6. 首轮风险与待审事项

### P1 / 高优先级核查

1. **数据库字段授权与 API 投影必须一致。** 企业目录 `searchable_fields` 是数据库授权配置，API 的 WHERE 筛选和 SELECT 输出投影都必须遵守。PR #2 原有披露 P1 已由 PR #6 修复：搜索按字段授权投影，未授权名称/位置返回 `null`，并有 location-only、products-only、business_types-only 三类专项测试。代码与 CI 已验证，生产未验证；数据库约束本身仍不能替代 API 脱敏。
2. **拼单跨实体关联一致性。** `group_production_order` 分别引用 `group_production_id` 与 `participant_id`，当前 DDL 未见复合外键保证 participant 属于同一个 group_production；`buyer_enterprise_id` 与 participant 的 buyer 也需要服务层校验或数据库约束。PR #2 已有 P1/P2 审查（评论 `7587648016`、`7587709182`），仍未修复；应补负向集成测试，并评估复合唯一键/复合外键。
3. **ORM metadata 缺位。** 当前迁移可执行，但没有 SQLAlchemy declarative metadata 作为第二份结构映射/漂移检查依据。需要明确这是刻意采用 SQL-first 还是后续补齐映射模型；不要在没有模型的情况下声称已完成 ORM/schema drift 检查。
4. **产品价格阶梯与接收方模型。** `product_price_tier` 的区间重叠和 `selected_partners` 接收方约束需要数据库约束或服务层校验；PR #2 P2 审查评论 `7587737119` 仍待处理。

### P2 / 维护性与完整性

5. **数据库目录权威入口不够清楚。** 根目录 `database/` 只有占位 README，真正 DDL 在 `backend/alembic/sql`；历史资料仍散落在 `docs/legacy-source/database`。建议补充入口索引和历史状态标记。
6. **基础结构 CI 与迁移 CI 分层。** schema workflow 主要验证 88 张基础 SQL 表；backend CI 才执行完整 Alembic 链。建议增加最终 head 的 catalog 断言（表数、关键约束、索引、复合外键），让完整迁移后的 schema 也有可读结构证据。
7. **前向迁移策略需要操作手册。** 既然多版本禁止 downgrade，应明确生产升级前备份、恢复演练、失败处理和前向修复步骤。
8. **历史设计文档需要标注过期。** 旧数据库完成计划中的表数和“尚未建立物理表”描述与当前迁移状态不一致，容易误导后续 AI/开发人员。

### 需进一步核对（不能仅凭静态代码定性）

- 最终 head 的全部表逐字段类型、NULL、默认值、PK/FK/CHECK/UNIQUE/INDEX 数据字典（静态业务表估算约 101 张，PR #6 隔离实测 102 张 public 表，需核对口径）。
- 所有 tenant/enterprise 归属字段是否形成完整隔离边界；哪些关联依赖服务层而不是 FK。
- 产品图片 `product_image` 与 file_asset/file_asset_version 的关联完整性和历史数据迁移。
- 拼单 participant/order 状态机与数据库约束的一致性。
- 质量、研发、资质、现场采集等领域的字段是否满足最新产品决策，避免沿用旧设计中已被用户否决的自动核验含义。
- 现存数据库的真实表数、revision、索引、约束、数据量和备份恢复情况。

## 7. 下一步审计顺序

1. 以 PR #2 head 为当前待审交付分支，复核 `0014` 与其对 `0003` 的修改；确认该分支完整 Alembic 链与 main 的差异，并处理订单/participant/buyer 复合归属、group/product 复合外键、价格阶梯重叠与 `selected_partners` 审查。
2. 保持 PR #6 的 `0015`/`0016` 叠加关系，等待最终复审；PR #6 不能先于 PR #2 合并。PR #6 当前 CI head 为 `0016`，本地/真实数据库未迁移。
3. 生成最终 head 的逐表字段/约束/索引数据字典，并核对复合关系与租户归属。
4. 检查关键业务 API 的数据库读写与租户授权路径，重点覆盖目录披露、文件资产、拼单。
5. 在隔离的临时 PostgreSQL 16 实例上复跑空库升级和 catalog 查询；不连接、不修改任何真实业务数据库。
6. 补齐 ER 图、schema fingerprint、测试证据和迁移运维手册。

## 8. 安全边界

本审计只读取 GitHub 仓库文件、PR 元数据与公开 CI 结果。没有读取任何真实、生产或 NAS 数据库，也没有修改数据、执行迁移或触碰持久化存储。后续临时数据库验证必须使用隔离测试实例。
