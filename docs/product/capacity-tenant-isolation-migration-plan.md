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
SELECT count(*) FROM platform_audit_event
WHERE resource_type ILIKE '%capacity%' OR action ILIKE '%capacity%';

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
    AND e.resource_id = factory_capacity_record.id::text
);
```

### 2.3 人工核实流程（迁移后）

1. 隔离行保留原值，`ownership_status='legacy_unverified'`，对所有企业不可见。
2. 平台运营导出隔离清单（不含跨企业可见性），要求申报企业提供凭据（原始录入时间、批次、产品关系历史）。
3. 核实通过后由专用管理端点写入 `declaring_enterprise_id/declaring_relation_id` 并置 `verified`，写入平台审计事件。
4. 无凭据的记录保持隔离，不删除、不分配。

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

-- 关系与申报企业/工厂的一致性（推荐）
CREATE UNIQUE INDEX uq_efr_id_enterprise_factory
  ON enterprise_factory_relation (id, enterprise_id, factory_profile_id);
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

## 4. 迁移步骤与守恒（Stage C 演练用）

1. **备份**：`pg_dump` 全库 + 记录 `factory_capacity_record` 行数/数量总和/状态分布。
2. **加列**（可空、默认 legacy）：单事务 DDL，不重写全表（PG16 常量默认值）。
3. **隔离标记**：`UPDATE factory_capacity_record SET quarantined_at = now() WHERE ownership_status = 'legacy_unverified'`（一次性、可重复执行前先计数）。
4. **校验（迁移后，同一事务外复核）**：
   - `count(*)` 前后相等；
   - `sum(quantity)` 前后相等；
   - `verified` 行数 = 0（历史阶段）；`legacy_unverified` = 迁移前行数；
   - 无 `verified` 行缺 `declaring_*`；无 NULL factory/statistic_date。
5. **代码切换**：读路径加 `declaring_enterprise_id = :enterprise_id AND ownership_status='verified'`；写路径写入归属；计数改为按企业过滤。
6. **回滚**：
   - 代码回滚到迁移前版本（隔离列不被读取）；
   - DB 降级仅在 `verified` 行数为 0 时允许（否则拒绝），删除新增索引/约束/列；
   - 数据回滚依赖步骤 1 备份；隔离标记不回滚数据行，只回滚列。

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

\* 决策点：规则第 6 条允许原申报企业保留“读取/归档”，但当前端点统一要求 active 工厂关系。建议实现为：读/归档按 `declaring_enterprise_id` 判定，不再要求 active relation；创建/更新仍要求 active relation。**该语义需 Stage B 明确确认。**

实现要点：

- 所有写路径的 `WHERE` 增加 `declaring_enterprise_id = :enterprise_id`（更新/归档用 `RETURNING` 判空 → 404，避免 409/404 差异暴露存在性）。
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
