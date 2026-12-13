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

因此本方案**不依赖 `created_at` 切分**，改用可验证的**写入屏障（drain + 写冻结）**：在 P2 期间冻结产能写入、摘除旧实例并确认旧事务结束，然后以屏障后的锁内计数作为唯一分类依据。

### 4.2 原子切换顺序

1. **P0 备份与基线**：`pg_dump`；记录 `count(*)`、`sum(quantity)`、`record_status` 分布（不使用 `created_at` 作为分类依据）。
2. **P1 DDL（不改数据）**：加 `declaring_enterprise_id`、`declaring_relation_id`、`ownership_status`（默认 `legacy_unverified`）、`quarantined_at`、CHECK、复合 FK、租户索引。DDL 完成后旧版本应用仍可正常运行（新列不参与其 SQL）。
3. **P2 写入屏障（drain + 写冻结）**：
   a. **冻结写入**：在入口层对产能写接口（`POST/PUT .../capacity`、`POST .../capacity/{id}/archive`）返回 503/维护模式；确保旧、新实例都无法写入。
   b. **摘除旧实例**：下线全部旧版本实例；新版本（v2）可先启动但保持写接口关闭。
   c. **确认旧事务结束（DB 证据）**：
      ```sql
      -- 只读证据：旧版本连接（示例按 application_name 约定为 nomi-api-v1）
      SELECT pid, usename, application_name, state, xact_start, query_start
        FROM pg_stat_activity
       WHERE application_name = 'nomi-api-v1';
      ```
      要求连续两次（间隔 ≥ 30s）查询结果为空；对仍在 `active` / `idle in transaction` 的旧后端执行 `pg_terminate_backend(pid)`，并记录被终止的 pid 与事务（其未提交写入随之回滚，不会产生行）。
   d. **记录屏障与基线（DB 时钟）**：旧连接清零后，在同一连接执行：
      ```sql
      SELECT clock_timestamp() AS barrier_at;
      SELECT count(*) AS post_drain_baseline
        FROM factory_capacity_record
       WHERE ownership_status = 'legacy_unverified';
      ```
      `barrier_at` 与 `post_drain_baseline` 写入迁移记录；此后不存在可提交的旧版本事务。
   e. **证据标准**：入口 503 日志、实例清单（全部 ≥ v2）、两次空的 `pg_stat_activity` 快照、被终止会话清单、`barrier_at` 与 `post_drain_baseline`。**无法给出这些证据则保持维护模式，禁止进入 P3。**
4. **P3 隔离历史行（单事务：先取锁 → 锁内计数复核 → 再 UPDATE）**：
   ```sql
   BEGIN;
   -- (1) 先取得 EXCLUSIVE 表锁；锁持有期间不允许任何 INSERT/UPDATE/DELETE
   LOCK TABLE factory_capacity_record IN EXCLUSIVE MODE;

   -- (2) 锁内复核：与屏障后基线计数比较，不依赖 created_at
   SELECT count(*) AS legacy_now
     FROM factory_capacity_record
    WHERE ownership_status = 'legacy_unverified';

   -- (3) 应用判定：
   --     * legacy_now <> :post_drain_baseline → ROLLBACK：
   --       说明屏障后仍有写入进入（漏网旧实例/旧事务/绕过入口），
   --       不更新任何行；定位来源并重新执行 P2 屏障。
   --     * legacy_now = :post_drain_baseline → 全部为屏障前历史行：
   UPDATE factory_capacity_record
      SET quarantined_at = now()
    WHERE ownership_status = 'legacy_unverified'
      AND quarantined_at IS NULL;

   COMMIT;
   ```
   - 分类依据是“屏障成立后 legacy 行计数不增”，**不是** `created_at`；`now()` 事务时间语义因此不再影响分类。
   - **失败动作：** 计数不等时事务 `ROLLBACK`，不产生任何隔离写入；保持维护模式，排查入口旁路/旧事务后重做屏障。
   - **锁覆盖：** EXCLUSIVE 锁必须在同一事务内覆盖“锁内计数”和“历史行 UPDATE”。
   - 屏障期间写入冻结，P3 不需要也不允许把 `created_at` 作为分类条件。
5. **P4 上线读路径（v3）**：所有列表/计数/更新/归档按 `declaring_enterprise_id` + `ownership_status='verified'` 过滤；隔离行对普通企业不可见；确认 v3 生效后再解除入口写冻结，并验证新写入均带 `verified` 归属。
6. **P5 复核**：见 §4.3；任何一项不满足时：P4 之前可回滚到 v2（写归属、旧读路径）；**P4 之后禁止回滚到无租户过滤的读代码**，只能回滚到保留过滤的兼容版本 v3r（见 §4.4）或停止产能读服务进入维护模式。

### 4.3 守恒校验（每阶段执行）

- `count(*)` 前后相等；
- `sum(quantity)` 前后相等；
- `record_status` 分布一致；
- P3 前：屏障后记录 `post_drain_baseline`（legacy 计数）；P3 锁内 `legacy_now` 必须等于该值；
- P3 后：`legacy_unverified` 行数 = `post_drain_baseline`；屏障至 P4 前写入冻结，`verified` 行数保持 0；
- 分类不依赖 `created_at`；`barrier_at` 仅用于审计与日志；
- `legacy_unverified` 且 `quarantined_at IS NULL` 的行数 = 0；
- 非数量字段抽样 20 行（id/factory/type/period/statistic_date）迁移前后一致；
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
| T13 屏障后计数复核 | 屏障后基线记录完成、P3 拿锁前，由入口旁路或漏网旧实例插入 1 条 legacy 行 | P3 锁内 `legacy_now` 与 `post_drain_baseline` 不等 → ROLLBACK 且该行未被隔离；排查入口旁路/旧实例后重建屏障 |
| T14 屏障前长事务 | 旧实例在屏障前开启事务，屏障/写冻结后才 INSERT 并 COMMIT（默认 `created_at=now()` 早于屏障） | 屏障步骤必须发现并 `pg_terminate_backend` 该会话（未提交写入回滚）或等待其结束；P3 计数等于基线；不得把该行静默标为历史。若提交发生在屏障完成前，则计入 `post_drain_baseline` 并作为历史行隔离（有记录、非静默） |

测试数据：一次性 PG16，构造 A/B/C 三企业、共享工厂、owner/partner/operator/authorized_manager 关系、ended 关系、archived 行、无 product_id 行、legacy 行。

---

## 7. 风险与开放问题

1. **历史数据默认不可见**：迁移后所有现有产能记录对用户消失，需产品确认通知与人工核实 SLA。
2. **关系终止后的读/归档**：需 Stage B 明确（§5 决策点）；若要求 active relation，则原企业会失去自己历史数据的可见性，与规则第 6 条冲突。
3. **计数/空列表侧信道**：返回 200 + 空列表 vs 404 的选择需统一；建议工厂存在且关系 active 时返回 200 空列表，否则 404。
4. **前端影响**：产能列表可能变为空，需 WorkBuddy 配合“历史记录核实中”的提示，不得显示为“无产能”。
5. **设备权限（R-01）、F-28-1 能力声明披露、R-03 产品关系过滤**不在本方案范围，分别处理。
6. **迁移可逆性**：一旦出现 `verified` 行，降级必须拒绝；需要明确运维窗口。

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
| F-08 时间边界（ChatGPT 复核） | P1 | §4.1/§4.2 明确 `created_at DEFAULT now()` 为事务开始时间，不再用时间戳切分；改为 P2 写入冻结 + 旧实例/旧事务 drain + DB 证据 + `post_drain_baseline`，P3 锁内按计数相等分类；增 T14 |
