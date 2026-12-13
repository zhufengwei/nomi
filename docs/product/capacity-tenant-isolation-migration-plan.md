# 共享工厂产能记录企业归属隔离 — 迁移方案（Stage A，只读）

- **TASK-ID：** `CLAUDE-NOMI-CAPACITY-TENANT-ISOLATION-MIGRATION-PLAN-001`
- **基线：** PR #29 集成栈 HEAD `6ea90eb5a1194d3c2b8f205aa46f535512b505bd`（#24 `3e58fd9`、#25 `8b9c7a8`）
- **migration graph：** `0025_nomi_product_taxonomy_v1 → 0026_factory_asset_maintenance`（#24）与 `0026_phase1_product_persistence`（#21）→ `0027_nomi_phase1_merge_heads` → `0028_factory_oem_capability`
- **状态：** Stage A 方案，等待 Stage B 独立审查；**本文件不改变任何代码、迁移或数据。**

> 硬限制遵循：本阶段未修改业务代码/迁移/测试/数据库，未执行 alembic upgrade/downgrade，未运行任何写入 SQL，未连接生产库。

---

## 1. 生命周期盘点（静态只读）

### 1.1 表与迁移

| 位置 | 内容 |
|---|---|
| `backend/alembic/sql/0003_003_supplier_enrollment_capability_extension.sql:192-207` | `factory_capacity_record` 建表：`factory_profile_id`、`production_line_id`、`product_id`、`category_id`、`capacity_type`、`quantity`、`quantity_unit`、`period_type`、`period_start/end`、`statistic_date`、`source_record_id`、`created_at`；索引 `ix_factory_capacity_factory(factory_profile_id, statistic_date DESC)` |
| `backend/alembic/versions/0017_factory_assets.py:178-258` | 复合身份约束：`fk_factory_capacity_production_line`（line 必须属于同一 factory）、`fk_factory_capacity_product_relation`（product + factory + relation 三元一致）、CHECK `ck_factory_capacity_product_relation_pair` |
| `backend/alembic/versions/0026_factory_asset_maintenance.py:48-104` | 新增 `record_status`（active/archived）、`archived_at`、`updated_at`；部分索引 `ix_factory_capacity_active`；降级守卫要求无 archived 行 |

**关键结论：表内没有任何“申报企业/创建人”列；`source_record_id` 指向 `data_source_record`，不是身份证据。**

### 1.2 读写入口（全部为 raw SQL，无 ORM 模型）

| 入口 | 位置 | 当前过滤 |
|---|---|---|
| 工厂列表计数 | `backend/app/api/workbench_factories.py:255-275`（`capacity_record_count` 子查询） | 仅 `factory_profile_id`，**跨企业计数侧信道** |
| 产能列表 | `workbench_factories.py:612-640`（`GET /workbench/factories/{id}/capacity`） | membership + `_require_factory_access`；仅 `factory_profile_id`，可选 `record_status` |
| 产能更新 | `workbench_factories.py:641-754`（`PUT .../capacity/{record_id}`） | writer + active relation；定位条件 `id + factory_profile_id + record_status='active'` |
| 产能创建 | `workbench_factories.py:756-820`（`POST .../capacity`） | writer + active relation；不写任何申报企业字段 |
| 产能归档 | `workbench_factory_maintenance.py:183-240`（`POST .../capacity/{record_id}/archive`） | writer + active relation（#29 起含 archived-factory 404）；定位 `id + factory_profile_id` |
| 状态读取 | `workbench_factory_maintenance.py:109-127`（`_capacity_state`） | 仅 `id + factory_profile_id` |

- `_require_factory_access`（`workbench_factories.py:149-183`）只校验 active `enterprise_factory_relation`，**不区分 relation_type**；#29 增加 archived 拒绝。
- 全仓 `app/` 内没有产能相关的目录/统计/导出读取路径；`platform_audit_event` 未被产能端点写入（`grep` 无结果）。
- 测试：`test_factory_workbench_search.py`、`test_factory_asset_identity_constraints.py`、`test_factory_asset_maintenance.py`、`test_archived_factory_access.py`、`test_workbench_factories.py`；fixtures 直接插入行，无企业归属字段。

### 1.3 结论

现有 schema 与代码路径都**不保存**申报企业，也没有审计事件可回溯创建者。按已批准规则第 4 条，不能再用“当前 owner / 当前关系 / 产品关系 / 设备”反推归属；因此历史数据只能 fail-closed 隔离。

---

## 2. 历史数据映射分类（不执行，仅方案）

### 2.1 分类定义

| 类别 | 判定 | 当前证据 |
|---|---|---|
| A. 可信外键/审计事件唯一确定 | 存在显式记录：审计事件写明 `capacity_record_id` + `enterprise_id`，或创建会话/幂等键带企业身份 | **0 条**：产能端点不写 `platform_audit_event`，表无创建人列 |
| B. 可靠业务证据唯一确定 | 有不可伪造的业务凭据（例如带企业签名的导入批次记录） | **0 条**：`source_record_id` 指向数据源记录，不携带申报企业 |
| C. 多候选 | 同一记录在现有证据下可对应多个企业 | **0 条**（无证据链，故无“候选”） |
| D. 完全无法确定 | 其余全部行 | **= 全表历史行数**（隔离） |

> 产品关系（`product_factory_relation.enterprise_id`）**不作为归属证据**：一条产能可能由关联企业代录、或在关系变更前由另一企业录入；按规则第 4 条禁止据此猜测。

### 2.2 只读核查 SQL（由运维/审查者执行，本阶段未运行）

```sql
-- 总量与状态分布（映射守恒基线）
SELECT record_status, count(*) FROM factory_capacity_record GROUP BY record_status;

-- 是否存在可信审计证据（预期 0）
-- 注意：platform_audit_event.resource_id 在 0003 DDL 中为 UUID（`resource_id UUID`），
-- 必须按 UUID 比较，不能写成 `c.id::text`。
SELECT count(*) FROM platform_audit_event
WHERE resource_type ILIKE '%capacity%' OR action ILIKE '%capacity%';

-- 可信映射候选（若未来有写入方）：UUID 对 UUID
SELECT count(DISTINCT c.id)
FROM factory_capacity_record c
JOIN platform_audit_event e
  ON e.resource_type = 'factory_capacity_record'
 AND e.resource_id = c.id
WHERE e.actor_type = 'enterprise_user';

-- 是否为多候选（即使存在也不得据此分配）
SELECT c.id, count(DISTINCT pfr.enterprise_id) AS candidates
FROM factory_capacity_record c
JOIN product_factory_relation pfr
  ON pfr.product_id = c.product_id
 AND pfr.factory_profile_id = c.factory_profile_id
WHERE c.product_id IS NOT NULL
GROUP BY c.id
HAVING count(DISTINCT pfr.enterprise_id) > 1;

-- 孤儿/失效引用（迁移前必须显式确认）
SELECT count(*) FROM factory_capacity_record c
WHERE c.product_id IS NOT NULL
  AND NOT EXISTS (
    SELECT 1 FROM product_factory_relation pfr
    WHERE pfr.id = c.product_factory_relation_id
  );

-- 空归属候选（预期 = 全表）
SELECT count(*) FROM factory_capacity_record
WHERE NOT EXISTS (
  SELECT 1 FROM platform_audit_event e
  WHERE e.resource_type = 'factory_capacity_record'
    AND e.resource_id = factory_capacity_record.id
);
```

### 2.3 人工核实流程（迁移后）

1. 隔离行保留原值，`ownership_status='legacy_unverified'`，对所有企业不可见。
2. **核实端点（Stage C 契约）**：`POST /platform/factory-capacity/{id}/ownership`
   - 权限：平台权限 `factory_capacity.reconcile_ownership`（沿用 `require_platform_permission`）；普通企业角色与运营会话均不可调用；不提供企业自助认领。
   - 入参：`declaring_enterprise_id`、`declaring_relation_id`、`evidence_reference`、`expected_updated_at`。
   - 校验：关系必须存在且属于 `(enterprise_id, factory_id)`；不允许把记录分配给当前 owner 以外的任意企业，除非凭据已人工核验（凭据引用必填）。
   - 事务：`SELECT ... FOR UPDATE` 锁定该行；单事务内写归属、置 `verified`、清 `quarantined_at`。
   - 审计：写 `platform_audit_event`，`resource_type='factory_capacity_record'`、`resource_id=<uuid>`、`action='factory_capacity.reconcile_ownership'`、`actor_type='platform_operator'`、`metadata={evidence_reference, previous_status}`。
   - 幂等：同一行重复核实请求返回 409；已 `verified` 行不得改归属（需单独反向更正流程，另行设计）。
3. 核实后企业立即可见该记录；普通企业任何接口都不能触发核实或写归属。
4. 无凭据的记录保持隔离，不删除、不分配。
5. **快照一致性**：核实批处理必须在单连接快照（REPEATABLE READ）内读取待核实清单并逐行锁更新；批处理期间新隔离行不进入本批。守恒抽样记录批前后 `verified/legacy` 计数。

---

## 3. Schema 设计（Stage C 建议，未执行）

```sql
ALTER TABLE factory_capacity_record
  ADD COLUMN declaring_enterprise_id uuid NULL
    REFERENCES enterprise(id) ON DELETE RESTRICT,
  ADD COLUMN declaring_relation_id uuid NULL
    REFERENCES enterprise_factory_relation(id) ON DELETE RESTRICT,
  ADD COLUMN ownership_status varchar(16) NOT NULL DEFAULT 'legacy_unverified',
  ADD COLUMN quarantined_at timestamptz NULL,
  ADD CONSTRAINT ck_factory_capacity_ownership_status
    CHECK (ownership_status IN ('verified', 'legacy_unverified')),
  ADD CONSTRAINT ck_factory_capacity_ownership_pair
    CHECK ((ownership_status = 'verified')
           = (declaring_enterprise_id IS NOT NULL
              AND declaring_relation_id IS NOT NULL));

-- 关系与申报企业/工厂的一致性（复用 0015 既有唯一约束
-- uq_enterprise_factory_relation_identity (id, enterprise_id, factory_profile_id)，
-- 不重复创建唯一索引）
ALTER TABLE factory_capacity_record
  ADD CONSTRAINT fk_factory_capacity_declaring_relation
  FOREIGN KEY (declaring_relation_id, declaring_enterprise_id, factory_profile_id)
  REFERENCES enterprise_factory_relation (id, enterprise_id, factory_profile_id)
  ON DELETE RESTRICT;

-- 租户读取索引
CREATE INDEX ix_factory_capacity_tenant
  ON factory_capacity_record
     (factory_profile_id, declaring_enterprise_id, record_status, statistic_date DESC);
CREATE INDEX ix_factory_capacity_tenant_active
  ON factory_capacity_record (declaring_enterprise_id, factory_profile_id)
  WHERE record_status = 'active';
```

- 历史行：迁移只置 `quarantined_at = now()`（或迁移时间），`declaring_*` 保持 NULL；**不做任何自动归属回填**。
- 新行：应用层必须写 `declaring_enterprise_id`、`declaring_relation_id`、`ownership_status='verified'`；DB CHECK 保证成对。
- `declaring_relation_id` 记录“申报时”的关系；关系终止后不更新、不转移。
- 归档语义不变：`record_status='archived'` 仍可被原申报企业读取/归档（见 §5 决策点）。

---

## 4. 迁移步骤与守恒（Stage C 演练用，含并发窗口）

### 4.1 并发与时间边界风险（Stage B F-01 / F-08）

旧版本应用在“加列后、写归属上线前”继续 INSERT 时，新行会以默认 `legacy_unverified` 落库、`declaring_*` 为空，被永久隔离且无法回溯。

更关键的是：`factory_capacity_record.created_at` 的默认值是 `now()`（`0003...sql:192-207`），PostgreSQL `now()` 返回**事务开始时间**，不是 INSERT 执行时间。一个在屏障前开始、屏障后才 INSERT/COMMIT 的旧实例长事务，其 `created_at` 会早于屏障时间，任何基于 `created_at < :barrier` 的历史/新写入切分都会误分类。

因此本方案**不依赖 `created_at` 切分**，改用可验证的**写入屏障（角色级 drain + DB 写冻结 + 全量摘要）**。同时，旧连接识别不能只依赖 `application_name`：基线 `backend/app/db/session.py:12` 未设置该参数，`backend/app/core/config.py:13-16` 的 URL 默认值也没有，且运行时代码共用单一 `nomi_runtime` 角色（`docker-compose.yml:92`、`backend/scripts/grant_runtime_role.sql:140-283`）。屏障必须以**版本专属登录角色**为主证据，`application_name` 仅作辅助。

### 4.2 原子切换顺序

1. **P0 备份与基线**：`pg_dump`；记录 `count(*)`、`sum(quantity)`、`record_status` 分布（不使用 `created_at` 作为分类依据）。
2. **P1 DDL（不改数据）**：加 `declaring_enterprise_id`、`declaring_relation_id`、`ownership_status`（默认 `legacy_unverified`）、`quarantined_at`、CHECK、复合 FK、租户索引。DDL 完成后旧版本应用仍可正常运行（新列不参与其 SQL）。
3. **P2 写入屏障（角色级 drain + DB 写冻结 + 摘要基线）**：
   **前置条件（Stage C 必须先在隔离环境建立；不满足则本方案不可执行）：**
   - **版本专属 DB 登录角色**：`nomi_runtime_v1`、`nomi_runtime_v2`（后续版本同理）。当前基线只有一个共享 `nomi_runtime`，`grant_runtime_role.sql` 硬编码该名称，Stage C 需参数化或新增角色脚本；表 owner 不得是应用角色。
   - 各版本部署的 `DATABASE_URL` 使用自身角色与独立密码；连接池/代理必须透传凭据，不能把多个版本合并到同一服务角色；代理若无法区分，改为直连或 per-version 凭据，否则 fail-closed。
   - v2+ 在 `app/db/session.py` 的 engine 中强制 `application_name`（如 `nomi-api-v2`）；该标识只作辅助证据，不能单独证明旧连接已结束。
   a. **冻结全部写入主体**：
      - HTTP 入口对产能写接口（`POST/PUT .../capacity`、`POST .../capacity/{id}/archive`）返回 503；
      - 静态盘点所有可写 `factory_capacity_record` 的主体：当前仓库只有 API 路径写入（`workbench_factories.py:756-820`、`workbench_factory_maintenance.py:183-240`），无产能后台任务/脚本；运行时角色通过 `grant_runtime_role.sql` 获得全部业务表 DML；迁移/运维角色可直写。
      - **DB 级冻结**（防止入口旁路/直连）：
        ```sql
        REVOKE INSERT, UPDATE, DELETE ON TABLE public.factory_capacity_record
          FROM nomi_runtime_v1, nomi_runtime_v2;
        -- 并对盘点出的其他非迁移写入角色逐一 REVOKE
        ```
        冻结后只有迁移/owner 角色可写；P3 只使用该角色的单一连接。无法列出并撤销全部非迁移写入角色 → 保持维护模式。
   b. **旧角色 drain 与禁止重连**：
      ```sql
      ALTER ROLE nomi_runtime_v1 NOLOGIN;
      SELECT pg_terminate_backend(pid)
        FROM pg_stat_activity
       WHERE usename = 'nomi_runtime_v1'
         AND datname = current_database()
         AND pid <> pg_backend_pid();
      ```
      重复终止直到 0；验证 `pg_roles.rolcanlogin = false`；轮换/作废旧密码，旧部署不再具备可登录凭据。
   c. **全量会话与可写角色盘点（覆盖 application_name 缺失/代理改写）**：
      ```sql
      -- 目标库全部会话：逐行核对角色、application_name、client_addr、状态、事务开始时间
      SELECT pid, usename, application_name, client_addr, state,
             xact_start, query_start
        FROM pg_stat_activity
       WHERE datname = current_database();

      -- 当前仍可写该表的角色清单
      SELECT r.rolname
        FROM pg_roles r
       WHERE has_table_privilege(r.rolname, 'public.factory_capacity_record',
                                 'INSERT,UPDATE,DELETE');
      ```
      允许的连接仅为：v2 角色（写冻结下空闲/只读）、迁移/owner 会话（P3 单连接）、只读监控角色。**未知写入角色、application_name 为空/不在约定集合且具备写权限的会话、经代理共享的服务角色 → fail-closed，停留维护模式，不得 P3。** 连续两次（间隔 ≥30s）快照一致。
   d. **记录屏障、基线与确定性摘要（DB 时钟）**：
      ```sql
      SELECT clock_timestamp() AS barrier_at;

      SELECT count(*) AS post_drain_count,
             md5(string_agg(
                 id::text || '|' || factory_profile_id::text || '|' ||
                 coalesce(product_id::text, '') || '|' ||
                 coalesce(product_factory_relation_id::text, '') || '|' ||
                 capacity_type || '|' || quantity::text || '|' ||
                 quantity_unit || '|' || period_type || '|' ||
                 coalesce(period_start::text, '') || '|' ||
                 coalesce(period_end::text, '') || '|' ||
                 statistic_date::text || '|' || record_status || '|' ||
                 coalesce(archived_at::text, '') || '|' || updated_at::text,
                 E'\n' ORDER BY id)) AS post_drain_digest
        FROM factory_capacity_record
       WHERE ownership_status = 'legacy_unverified';
      ```
      - 摘要覆盖全部稳定业务列 + `updated_at`，按 `id` 排序，NULL 以空串编码；大表按 `id` 分块计算再聚合，或使用 order-independent `bit_xor(hashtextextended(...))` 并注明碰撞概率。
      - 20 行抽样仅作人工核验，**不能**替代全量摘要。
   e. **证据标准**：入口 503 日志；角色 `NOLOGIN` 与密码轮换记录；DB 级 `REVOKE` 执行记录与可写角色清单；两次全量会话快照；被终止 pid 清单；`barrier_at`、`post_drain_count`、`post_drain_digest`；全部写入主体覆盖说明。任何一项缺失 → 维护模式，禁止 P3。
4. **P3 隔离历史行（单事务：先取锁 → 锁内计数与摘要复核 → 再 UPDATE）**：
   ```sql
   BEGIN;
   -- (1) 先取得 EXCLUSIVE 表锁；锁持有期间不允许任何 INSERT/UPDATE/DELETE
   LOCK TABLE factory_capacity_record IN EXCLUSIVE MODE;

   -- (2) 锁内复核：计数 + 确定性摘要，均与屏障基线比较
   SELECT count(*) AS legacy_now,
          md5(string_agg(
              id::text || '|' || factory_profile_id::text || '|' ||
              coalesce(product_id::text, '') || '|' ||
              coalesce(product_factory_relation_id::text, '') || '|' ||
              capacity_type || '|' || quantity::text || '|' ||
              quantity_unit || '|' || period_type || '|' ||
              coalesce(period_start::text, '') || '|' ||
              coalesce(period_end::text, '') || '|' ||
              statistic_date::text || '|' || record_status || '|' ||
              coalesce(archived_at::text, '') || '|' || updated_at::text,
              E'\n' ORDER BY id)) AS legacy_digest
     FROM factory_capacity_record
    WHERE ownership_status = 'legacy_unverified';

   -- (3) 应用判定：
   --     * legacy_now <> :post_drain_count 或 legacy_digest <> :post_drain_digest
   --       → ROLLBACK：集合或内容已变化（新增/删除/替换/更新），
   --         不更新任何行；排查未冻结写入主体并重做 P2 屏障。
   --     * 两者都相等 → 屏障后无任何变化，全部为历史行：
   UPDATE factory_capacity_record
      SET quarantined_at = now()
    WHERE ownership_status = 'legacy_unverified'
      AND quarantined_at IS NULL;

   COMMIT;
   ```
   - 分类依据是“屏障成立后 legacy 集合与内容完全不变”，**不是** `created_at`。
   - **失败动作：** 计数或摘要任一不等 → `ROLLBACK`，不产生任何隔离写入；保持维护模式。
   - **锁覆盖：** EXCLUSIVE 锁必须在同一事务内覆盖“锁内计数/摘要”和“历史行 UPDATE”。
5. **P4 上线读路径（v3）**：所有列表/计数/更新/归档按 `declaring_enterprise_id` + `ownership_status='verified'` 过滤；隔离行对普通企业不可见；确认 v3 生效后再恢复 v2 角色 DML 授权并解除入口写冻结，验证新写入均带 `verified` 归属。
6. **P5 复核**：见 §4.3；任何一项不满足时：P4 之前可回滚到 v2（写归属、旧读路径）；**P4 之后禁止回滚到无租户过滤的读代码**，只能回滚到保留过滤的兼容版本 v3r（见 §4.4）或停止产能读服务进入维护模式。

### 4.3 守恒校验（每阶段执行）

- `count(*)` 前后相等；
- `sum(quantity)` 前后相等；
- `record_status` 分布一致；
- P3 前：屏障后记录 `post_drain_count` 与 `post_drain_digest`（legacy 集合/内容摘要）；P3 锁内 `legacy_now` 与 `legacy_digest` 必须同时相等；
- P3 后：`legacy_unverified` 行数 = `post_drain_count`；屏障至 P4 前写入冻结，`verified` 行数保持 0；
- 分类不依赖 `created_at`；`barrier_at` 仅用于审计与日志；
- `legacy_unverified` 且 `quarantined_at IS NULL` 的行数 = 0；
- 20 行抽样（id/factory/type/period/statistic_date）仅作人工核验，不能替代全量摘要；
- `verified` 行不存在 `declaring_*` 为空；不存在复合 FK 失配。

### 4.4 回滚（区分 P4 前 / P4 后）

**原则：任何代码回滚都不得让共享工厂的产能读路径重新失去租户过滤，也不得让旧版本实例成为可写入口。**

1. **P4 之前回滚**（尚未启用租户过滤读取）：
   - 回滚到 v2：写路径继续写 `declaring_enterprise_id/relation_id/verified`，读路径保持旧的 `factory_profile_id` 语义；隔离历史行的 `quarantined_at` 可保留，不删除。解除写冻结前必须确认所有实例 ≥ v2。
   - P3 之前回滚：清除 `quarantined_at` 并保留新列；若屏障未完成，保持维护模式，不得恢复旧实例写入。
2. **P4 之后回滚**（已启用租户过滤）：
   - 禁止回滚到 v2 或更早的“无过滤读”版本；
   - 回滚目标为 **v3r 兼容版本**：读路径保留 `declaring_enterprise_id = :eid AND ownership_status='verified'` 过滤（与 v3 相同），写路径保持 v2/v3 的归属写入；仅回退与隔离无关的 UI/非关键变更；
   - 若 v3r 无法保证隔离（例如依赖的列/索引不可用），必须**停止产能读接口（503/维护模式）**，而不是恢复全量共享读取；
   - 计数接口同步保留过滤或一并停止，避免侧信道。
3. **数据库列/约束**：`declaring_*`、`ownership_status`、`quarantined_at`、CHECK、复合 FK、租户索引在任何应用回滚中都保持存在；不得因回滚删除列或让旧实例写入无归属行。
4. **实例管理**：滚动回滚时，低于 v2 的实例一律先停止，不允许其继续写 `factory_capacity_record`；写路径始终要求归属字段。
5. **P1 降级**：仅当 `verified` 行数为 0 且已确认无旧实例运行时，才允许降级删除列/索引/约束；否则拒绝。
6. **数据回滚**：依赖 P0 备份；Stage C 在 PG16 环境完成备份/恢复演练并记录退出码与行数对照。
7. **partial 失败**：屏障证据不完整（旧连接未清零/基线未记录）时禁止 P3，保持维护模式；P3 失败则事务回滚，停留“写冻结 + 屏障已记录”状态，排查后重做 P3；任何情况下不得让旧实例恢复写入。
8. **验证**：回滚演练必须包含 T12（见 §6），证明 P4 后回滚不会恢复跨企业可见性。

Dry-run 输出建议（脚本化）：分类计数、隔离计数、守恒对照表、抽样 20 行（仅 ID/工厂/状态，不含企业信息）。

---

## 5. 权限与租户过滤矩阵（目标状态）

| 入口 | A 企业 owner/admin/editor | A viewer | B 企业任意角色（partner/other/operator/authorized_manager） | 无关系 | 关系已终止的原申报企业 |
|---|---|---|---|---|---|
| 产能列表 | 200（仅 A 的行） | 200（仅 A 的行） | 200 空列表（不泄露数量/存在性） | 404 | 200（仅其历史行）* |
| 产能创建 | 201（写 A 归属 + active 关系） | 403 | 404（不能为 B 写 A 的记录） | 404 | 404（关系终止不可写） |
| 产能更新 | 200（仅 A 的行） | 403 | 404（猜 ID 也 404） | 404 | 404（关系终止不可写） |
| 产能归档 | 200（仅 A 的行） | 403 | 404 | 404 | 200（仅其自己的行）* |
| 工厂列表计数 | 仅统计 A 自己的产能 | 同左 | 0 | 不存在工厂 | 仅统计其历史行 |
| 隔离（legacy）行 | 不可见 | 不可见 | 不可见 | — | 不可见（仅平台运营核实流程可见） |

\* 决策点：规则第 6 条允许原申报企业保留“读取/归档”，但当前端点统一要求 active 工厂关系。**本方案按规则第 6 条落地为：读/归档按 `declaring_enterprise_id` 判定，不要求 active relation；创建/更新仍要求 active relation。** 该语义仍请 ChatGPT 在 Stage B 裁定中明确确认。

### 5.1 端点级 SQL 条件（目标状态）

| 操作 | 工厂校验 | 关系校验 | 记录校验 |
|---|---|---|---|
| 列表/读 | `factory_profile` 存在（允许 archived） | 无（仅 membership） | `declaring_enterprise_id = :eid AND ownership_status='verified'` |
| 创建 | `profile_status <> 'archived'` | active relation 属于 `(eid, fid)` | 写入归属 |
| 更新 | `profile_status <> 'archived'` | active relation 属于 `(eid, fid)` | `id + factory_profile_id + declaring_enterprise_id = :eid` |
| 归档 | 允许 archived 工厂 | **不要求 active**（规则第 6 条；仅限本人记录） | `id + factory_profile_id + declaring_enterprise_id = :eid` |

- 更新/归档一律 `RETURNING` 判空 → 404，不区分“不存在”和“非本企业”，避免存在性侧信道。
- 关系终止（`relation_status='ended'`）：原企业可读、可归档自己的记录；创建/更新 404。`declaring_relation_id` 保留申报时关系，不随终止更新。
- 归档工厂（`factory_profile.profile_status='archived'`）：原企业可读、可归档自己的记录；创建/更新 404（沿用 #29 archived 语义）。
- 工厂被归档但关系仍 active 时，创建/更新已由 #29 拦截；归档记录仍允许，避免数据无法收口。
- 平台运营核实端点不属于企业端点，按 §2.3 独立授权。

### 5.2 实现要点

- 所有写路径的 `WHERE` 增加 `declaring_enterprise_id = :enterprise_id`（更新/归档用 `RETURNING` 判空 → 404）。
- 读取列表不返回隔离行；`include_archived` 只影响本人 archived 行。
- `list_factories` 的 `capacity_record_count` 改为：
  ```sql
  (SELECT count(*) FROM factory_capacity_record c
   WHERE c.factory_profile_id = fp.id
     AND c.declaring_enterprise_id = :enterprise_id
     AND c.ownership_status = 'verified')
  ```
- 创建时校验 `declaring_relation_id` 指向的 active 关系属于 `(enterprise_id, factory_id)`；写入后不可变更归属。
- 不新增目录/导出路径；若未来新增，必须先接入同一过滤。

---

## 6. 跨租户测试设计

| 用例 | 前置 | 期望 |
|---|---|---|
| T1 列表隔离 | A、B 各 1 条同工厂产能 | A 只见 1 条；B 只见 1 条；ID 互不出现在对方响应 |
| T2 ID 猜测读/写/归档 | B 使用 A 的 `capacity_record_id` | 全部 404；响应体与“记录不存在”一致 |
| T3 计数侧信道 | A 2 条、B 1 条 | A 列表工厂计数=2，B=1；不出现总数 3 |
| T4 隔离行不可见 | 1 条 legacy 行 | A/B 列表均不含；计数不含 |
| T5 关系终止 | A 关系 ended 后 | A 可读/归档自己的历史行；不可创建/更新；B 仍不可见 |
| T6 归档行 | A archived 行 | 默认列表不含；`include_archived` 仅 A 可见 |
| T7 混合角色 | B 为 operator/authorized_manager/partner/other writer | T1/T2 结果一致 404/空列表 |
| T8 并发 | 两请求同时更新同一 A 行 | 一个成功，一个 409 `capacity_conflict`；无跨企业写 |
| T9 守恒 | 迁移前后 | 行数、`sum(quantity)`、状态分布一致；legacy 数=迁移前总数 |
| T10 同厂多企业 legacy 对照 | 同一工厂下 A、B 各有多条 legacy 行（隔离态） | A/B 列表均不含 legacy 行；计数不含；双方无法通过 ID 看到对方行 |
| T11 多候选/证据缺失强制隔离 | 构造 1 条产品关系可关联多家企业的历史行 | 迁移后仍为 `legacy_unverified`、不可见；不自动分配；核实端点可人工指定并写审计 |
| T12 P4 后回滚安全 | 启用租户过滤后模拟 P5 失败与应用回滚 | B 始终无法读取 A 的产能明细、产品名称与计数；回滚版本保留过滤；无法保证隔离时产能读接口返回 503/维护而非全量共享 |
| T13 屏障后集合复核 | 屏障后基线记录完成、P3 拿锁前，由入口旁路/漏网写入新增或替换 1 条 legacy 行 | P3 锁内 `legacy_now`/`legacy_digest` 与基线不等 → ROLLBACK，且无任何隔离写入；排查未冻结写入主体后重建屏障 |
| T14 旧连接标识缺失/长事务 | 旧角色会话 `application_name` 为空或经代理改写；另一个会话在屏障前开启事务、屏障后才 INSERT/COMMIT | 角色级 drain 必须发现并 `pg_terminate_backend` 旧角色会话（未提交回滚）；旧角色 `NOLOGIN` 阻止重连；未知写入会话使屏障 fail-closed，不得 P3；不得把长事务行静默标为历史 |
| T15 DELETE+INSERT 计数不变 | 冻结基线后删除 1 条 legacy 行并插入另 1 条 legacy 行 | 计数相等但摘要不同 → P3 ROLLBACK；若 DB 级冻结生效，操作本身被拒绝 |
| T16 UPDATE 内容计数不变 | 冻结基线后更新 1 条 legacy 行业务字段（如 quantity） | 计数不变但摘要不同 → P3 ROLLBACK；若 DB 级冻结生效，操作本身被拒绝 |

测试数据：一次性 PG16，构造 A/B/C 三企业、共享工厂、owner/partner/operator/authorized_manager 关系、ended 关系、archived 行、无 product_id 行、legacy 行。

---

## 7. 风险与开放问题

1. **历史数据默认不可见**：迁移后所有现有产能记录对用户消失，需产品确认通知与人工核实 SLA。
2. **关系终止后的读/归档**：需 Stage B 明确（§5 决策点）；若要求 active relation，则原企业会失去自己历史数据的可见性，与规则第 6 条冲突。
3. **计数/空列表侧信道**：返回 200 + 空列表 vs 404 的选择需统一；建议工厂存在且关系 active 时返回 200 空列表，否则 404。
4. **前端影响**：产能列表可能变为空，需 WorkBuddy 配合“历史记录核实中”的提示，不得显示为“无产能”。
5. **设备权限（R-01）、F-28-1 能力声明披露、R-03 产品关系过滤**不在本方案范围，分别处理。
6. **迁移可逆性**：一旦出现 `verified` 行，降级必须拒绝；需要明确运维窗口。
7. **版本专属角色是 Stage C 前置改造**：需新增/参数化角色脚本（当前 `grant_runtime_role.sql` 硬编码 `nomi_runtime`）、为每个版本配置独立密码与 `DATABASE_URL`，并确认连接池/代理透传凭据；代理共享服务角色时无法按版本 drain，方案不可执行。
8. **DB 级冻结的恢复**：P2 对非迁移角色 `REVOKE` 产能表 DML，P4 后需按最小权限恢复 v2+ 授权；恢复脚本必须在 Stage C 演练中测试，遗漏会导致产能写功能不可用。
9. **摘要成本与碰撞**：全表 `md5(string_agg)` 在超大表上有排序/内存成本；分块或 `bit_xor` 方案需在 Stage C 用代表性数据量测并记录；摘要碰撞概率虽低但非零，需与 DB 级冻结证据配合使用。

## 8. NOT RUN

- 未执行任何 SQL（含只读计数）、未运行 Alembic、未启动数据库或容器、未运行 pytest/ruff、未连接生产库、未修改代码或迁移。
- 所有计数与分类结论来自静态 schema/代码证据；实际生产行数需由运维按 §2.2 执行后填入。

## 9. 修订记录（Stage B findings）

| Finding | 级别 | 处理 |
|---|---|---|
| F-01 并发窗口/原子切换 | P1 | §4 重写为“先上线写归属（v2）→ 全实例确认 → 单事务表锁隔离历史 → 上线读过滤（v3）”，含窗口内旧实例写入检测查询与分阶段回滚 |
| F-02 审计 SQL 类型不匹配 | P2 | §2.2 全部改为 `platform_audit_event.resource_id = c.id`（UUID 对 UUID），注明 0003 DDL 类型 |
| F-03 重复唯一约束 | P3 | §3 删除自建唯一索引，改为复用 0015 `uq_enterprise_factory_relation_identity` |
| F-04 关系终止/归档工厂语义 | P2 | §5 增端点级 SQL 条件表：读/归档按归属企业、不要求 active relation；创建/更新要求 active + 非 archived；归档工厂下读/归档允许、写拒绝 |
| F-05 人工核实缺口 | P3 | §2.3 增核实端点权限、审计契约、幂等与快照一致性 |
| F-06 反例偏弱 | P3 | §6 增 T10 同厂多企业 legacy 对照、T11 多候选强制隔离 |
| F-07 回滚安全（ChatGPT 预审） | P1 | §4.2/§4.4 区分 P4 前后：P4 后禁止回滚到无过滤读；提供保留过滤的 v3r，否则停读（503）；列与约束始终保留；增 T12 回滚反例 |
| F-01 复审（锁内复核，ChatGPT 复核） | P1 | §4.2 P3 改为先取 `EXCLUSIVE` 锁、同一事务内复核 legacy 计数；非预期增量立即 `ROLLBACK`；增 T13 |
| F-08 时间边界（ChatGPT 复核） | P1 | §4.1/§4.2 明确 `created_at DEFAULT now()` 为事务开始时间，不再用时间戳切分；改为 P2 写入冻结 + 旧实例/旧事务 drain + DB 证据 + 基线，P3 锁内按计数相等分类；增 T14 |
| F-09 旧连接识别（ChatGPT 预审） | P1 | §4.2 改为版本专属 DB 登录角色为主证据：旧角色 `NOLOGIN` + 轮换密码 + 终止全部会话；`application_name` 仅辅助；全量会话与可写角色盘点，未知写入主体 fail-closed；增 T14（标识缺失/代理改写/长事务） |
| F-10 集合/内容守恒（ChatGPT 预审） | P2 | §4.2 P2 增加 DB 级 `REVOKE` 冻结全部非迁移写入角色；基线改记 `post_drain_count` + `post_drain_digest`（稳定业务列 + `updated_at`，按 id 排序）；P3 锁内计数与摘要同时比对；增 T15（删除+插入）、T16（更新内容） |
