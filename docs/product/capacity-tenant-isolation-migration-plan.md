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
   a. **冻结全部有效写入主体（P2 基线之前完成，持续到 P3 结束）**：
      - **HTTP 入口**：产能写接口（`POST/PUT .../capacity`、`POST .../capacity/{id}/archive`）返回 503。
      - **静态盘点**：当前仓库仅 `workbench_factories.py:756-820`、`workbench_factory_maintenance.py:183-240` 写产能，无后台任务/脚本；运行时角色经 `grant_runtime_role.sql` 获得业务表 DML；`nomi_migration`、`nomi_maintenance`（`compose-ci.yml:411`、`database-schema.yml:297-299`）具备高权限；表 owner 与 superuser/BYPASSRLS 角色拥有固有能力。
      - **有效权限盘点（catalog/ACL，不靠角色名单）**：
        ```sql
        -- 1) 角色级有效权限（含继承、组角色、PUBLIC 的最终结果）
        SELECT r.rolname, r.rolcanlogin, r.rolsuper, r.rolbypassrls,
               has_table_privilege(r.oid, 'public.factory_capacity_record'::regclass, 'INSERT') AS ins,
               has_table_privilege(r.oid, 'public.factory_capacity_record'::regclass, 'UPDATE') AS upd,
               has_table_privilege(r.oid, 'public.factory_capacity_record'::regclass, 'DELETE') AS del,
               has_any_column_privilege(r.oid, 'public.factory_capacity_record'::regclass, 'INSERT') AS col_ins,
               has_any_column_privilege(r.oid, 'public.factory_capacity_record'::regclass, 'UPDATE') AS col_upd
          FROM pg_roles r
         WHERE has_table_privilege(r.oid, 'public.factory_capacity_record'::regclass, 'INSERT')
            OR has_table_privilege(r.oid, 'public.factory_capacity_record'::regclass, 'UPDATE')
            OR has_table_privilege(r.oid, 'public.factory_capacity_record'::regclass, 'DELETE')
            OR has_any_column_privilege(r.oid, 'public.factory_capacity_record'::regclass, 'INSERT')
            OR has_any_column_privilege(r.oid, 'public.factory_capacity_record'::regclass, 'UPDATE');

        -- 2) 表级 ACL 明细（含 PUBLIC：aclexplode 的 grantee = 0）
        SELECT c.relowner::regrole AS owner, c.relacl,
               a.grantee,
               CASE WHEN a.grantee = 0 THEN 'PUBLIC' ELSE a.grantee::regrole::text END AS grantee_name,
               a.privilege_type, a.is_grantable
          FROM pg_class c
          LEFT JOIN LATERAL aclexplode(c.relacl) a ON TRUE
         WHERE c.oid = 'public.factory_capacity_record'::regclass;

        -- 3) 列级 ACL 明细（PG16：列级授权存放于 pg_attribute.attacl，含 PUBLIC grantee=0）
        SELECT att.attnum, att.attname, att.attacl,
               a.grantee,
               CASE WHEN a.grantee = 0 THEN 'PUBLIC' ELSE a.grantee::regrole::text END AS grantee_name,
               a.privilege_type, a.is_grantable
          FROM pg_attribute att
          LEFT JOIN LATERAL aclexplode(att.attacl) a ON TRUE
         WHERE att.attrelid = 'public.factory_capacity_record'::regclass
           AND att.attnum > 0
           AND NOT att.attisdropped
         ORDER BY att.attnum, a.grantee, a.privilege_type;

        -- 4) 交叉核对：attacl 中每个 INSERT/UPDATE grantee（含 0=PUBLIC）及其递归成员，
        --    必须能在 has_any_column_privilege 结果中体现；反之，任何 col_ins/col_upd = true
        --    必须有表级或列级授权来源。无法逐项解释 → fail-closed。
        WITH RECURSIVE members AS (
          SELECT roleid AS granted_role, member AS subject, 1 AS depth
            FROM pg_auth_members
          UNION ALL
          SELECT m.granted_role, am.member, m.depth + 1
            FROM members m
            JOIN pg_auth_members am ON am.roleid = m.subject
           WHERE m.depth < 32
        ),
        col_grants AS (
          SELECT x.grantee AS granted_role, x.privilege_type
            FROM pg_attribute att
            CROSS JOIN LATERAL aclexplode(att.attacl) x
           WHERE att.attrelid = 'public.factory_capacity_record'::regclass
             AND att.attnum > 0 AND NOT att.attisdropped
             AND x.privilege_type IN ('INSERT','UPDATE')
        )
        SELECT g.granted_role::regrole AS granted_role, g.privilege_type,
               s.subject::regrole AS subject,
               has_any_column_privilege(s.subject,
                 'public.factory_capacity_record'::regclass, g.privilege_type) AS subject_any_col
          FROM col_grants g
          LEFT JOIN members s ON s.granted_role = g.granted_role
         ORDER BY 1, 2, 3;

        -- 5) 默认权限是否会向未来角色授予该表（default ACL 只影响新对象，需确认无遗留）
        SELECT * FROM pg_default_acl;
        ```
        说明：`attacl IS NULL` 表示该列没有列级授权；`aclexplode(NULL)` 不产出行，`LEFT JOIN LATERAL` 仍保留该列。`grantee = 0` 即 PUBLIC。查询 4 中 grantee 自身的谓词由查询 1 覆盖；PUBLIC 授权无法映射到具体角色，须由撤权后 `public_column_writer` 为空证明。列级谓词与 attacl 明细必须互相可解释，任何遗漏或无法解释的写权限 → fail-closed。
      - **冻结动作（表级 + 逐列；主体取自上面的 ACL 明细，含 PUBLIC）**：
        ```sql
        -- 对每个实际授权主体 <role>（含现有运行角色、未来版本角色、运维/扫描/代理角色）：
        REVOKE ALL PRIVILEGES ON TABLE public.factory_capacity_record FROM <role>;
        REVOKE INSERT (<col>), UPDATE (<col>) ON TABLE public.factory_capacity_record FROM <role>;
        -- ↑ 对该 role 在 attacl 中实际持有 INSERT/UPDATE 的每一列逐列撤销

        -- PUBLIC 必须同样表级 + 逐列撤销（表级 REVOKE 不清除列级 ACL）：
        REVOKE ALL PRIVILEGES ON TABLE public.factory_capacity_record FROM PUBLIC;
        REVOKE INSERT (<col>), UPDATE (<col>) ON TABLE public.factory_capacity_record FROM PUBLIC;
        -- ↑ 对 attacl 中 grantee = 0 且 privilege_type ∈ {INSERT, UPDATE} 的每一列

        -- 撤权后完整复核：表级 + 列级 + PUBLIC 任一残留都必须被解释，否则 fail-closed
        WITH writers AS (
          SELECT r.oid AS role_oid, r.rolname, r.rolcanlogin, r.rolsuper, r.rolbypassrls
            FROM pg_roles r
           WHERE has_table_privilege(r.oid, 'public.factory_capacity_record'::regclass, 'INSERT')
              OR has_table_privilege(r.oid, 'public.factory_capacity_record'::regclass, 'UPDATE')
              OR has_table_privilege(r.oid, 'public.factory_capacity_record'::regclass, 'DELETE')
              OR has_any_column_privilege(r.oid, 'public.factory_capacity_record'::regclass, 'INSERT')
              OR has_any_column_privilege(r.oid, 'public.factory_capacity_record'::regclass, 'UPDATE')
        ),
        public_column_writers AS (
          SELECT att.attname, x.privilege_type
            FROM pg_attribute att
            CROSS JOIN LATERAL aclexplode(att.attacl) x
           WHERE att.attrelid = 'public.factory_capacity_record'::regclass
             AND att.attnum > 0 AND NOT att.attisdropped
             AND x.grantee = 0
             AND x.privilege_type IN ('INSERT','UPDATE')
        )
        SELECT 'role_writer' AS kind, r.rolname AS subject, NULL::text AS detail,
               r.rolcanlogin, r.rolsuper, r.rolbypassrls
          FROM writers r
        UNION ALL
        SELECT 'public_column_writer', p.attname, p.privilege_type,
               false, false, false
          FROM public_column_writers p
        ORDER BY 1, 2, 3;
        -- role_writer 必须精确等于声明的允许清单（P3 单连接 nomi_migration、表 owner、
        -- 明确声明且不连接的非登录角色）；public_column_writer 必须为空。
        ```
        任何未列入允许清单的有效写主体（含纯列级 INSERT/UPDATE）→ 不得 P3。Stage C 必须以 DO 块或参数化脚本遍历上述查询结果执行“表级 + 逐列”撤权，不得只硬编码角色名或只做表级 REVOKE。
      - **组角色、NOINHERIT 与 SET ROLE（PG16 可执行枚举）**：`has_table_privilege` 返回包含成员继承后的**有效**权限；但 NOINHERIT 成员即使自身没有自动继承写权限，仍可能 `SET ROLE` 到被授权角色。必须同时枚举成员链与可切换目标：
        ```sql
        -- (a) 递归成员链：PG16 pg_auth_members 提供 inherit_option / set_option
        WITH RECURSIVE chain AS (
          SELECT m.member, m.roleid, m.grantor, m.admin_option,
                 m.inherit_option, m.set_option, 1 AS depth
            FROM pg_auth_members m
          UNION ALL
          SELECT c.member, m.roleid, m.grantor, m.admin_option,
                 m.inherit_option, m.set_option, c.depth + 1
            FROM chain c
            JOIN pg_auth_members m ON m.member = c.roleid
           WHERE c.depth < 32
        )
        SELECT c.member::regrole AS member_role,
               c.roleid::regrole AS granted_role,
               c.inherit_option, c.set_option, c.depth
          FROM chain c
         ORDER BY 1, 2, 5;

        -- (b) 每个可登录主体可 SET ROLE 到的、具备表级或列级写权限的角色
        --     pg_has_role(..., 'SET') 覆盖直接/间接成员、NOINHERIT 与 superuser 语义
        SELECT login.rolname AS login_role,
               writer.rolname AS settable_writer,
               writer.rolsuper, writer.rolbypassrls
          FROM pg_roles login
          JOIN pg_roles writer ON writer.oid <> login.oid
         WHERE login.rolcanlogin
           AND pg_has_role(login.oid, writer.oid, 'SET')
           AND (has_table_privilege(writer.oid, 'public.factory_capacity_record'::regclass, 'INSERT')
             OR has_table_privilege(writer.oid, 'public.factory_capacity_record'::regclass, 'UPDATE')
             OR has_table_privilege(writer.oid, 'public.factory_capacity_record'::regclass, 'DELETE')
             OR has_any_column_privilege(writer.oid, 'public.factory_capacity_record'::regclass, 'INSERT')
             OR has_any_column_privilege(writer.oid, 'public.factory_capacity_record'::regclass, 'UPDATE'))
         ORDER BY 1, 2;
        ```
        门禁：结果 (b) 必须为空（superuser 登录除外，见下）。对每个 `login_role → settable_writer` 路径，执行 `REVOKE settable_writer FROM login_role`（移除成员路径）或停用/终止该登录主体，然后重新执行 (b) 直到为空；**间接路径**须逐条移除链上的成员关系（只 REVOKE 直接目标不能消除经由组角色的 SET 路径），并以 `pg_has_role(...,'SET')` 重跑结果为准。superuser 登录会与每个写入角色成对出现且无法通过 REVOKE 消除，必须按下方 owner/superuser 会话查询逐个终止或证明无会话。无法枚举、结果不一致或存在无法移除的路径 → fail-closed。
      - **owner / superuser / BYPASSRLS**：`REVOKE` 不能剥夺其固有能力，因此必须：确认表 owner 不是应用角色；用下列可执行查询核对 P2→P3 期间不存在除 P3 连接外的 owner/superuser/BYPASSRLS 会话：
        ```sql
        -- 目标库内全部 superuser / BYPASSRLS 会话
        -- pg_stat_activity 本身没有 rolsuper/rolbypassrls，必须按 usesysid JOIN pg_roles
        SELECT a.pid, a.usename, r.rolsuper, r.rolbypassrls,
               a.application_name, a.client_addr, a.state, a.xact_start, a.query_start
          FROM pg_stat_activity a
          JOIN pg_roles r ON r.oid = a.usesysid
         WHERE a.datname = current_database()
           AND (r.rolsuper OR r.rolbypassrls)
         ORDER BY a.pid;

        -- 表 owner 身份及其当前会话
        SELECT c.relowner::regrole AS owner,
               a.pid, a.usename, a.application_name, a.state
          FROM pg_class c
          LEFT JOIN pg_stat_activity a
            ON a.usesysid = c.relowner
           AND a.datname = current_database()
         WHERE c.oid = 'public.factory_capacity_record'::regclass;
        ```
        只允许 P3 单连接；其余会话必须终止或证明无写路径。迁移/维护账号凭据只在 P3 操作期间使用；无法证明 → 维护模式。superuser 会出现在上面 `writers` 结果中且无法撤权，因此必须按本查询逐个排除其会话，不能以“已 REVOKE”为由放行。
      - **代理/连接池**：若代理使用统一服务角色，或会话通过 `SET ROLE` 切换到具有写权限的角色，该主体必须同样撤销写权限；若无法撤销、无法识别后端会话或无法确认 `SET ROLE` 目标 → fail-closed，不得 P3。
      - **证据**：冻结前后两份有效权限查询结果（表级 + `has_any_column_privilege`）、`pg_class.relacl` 与 `pg_attribute.attacl` 明细（含 PUBLIC grantee=0）、撤权后复核结果、`pg_auth_members` 递归链与 `pg_has_role(...,'SET')` 结果、`pg_default_acl` 结果、撤销语句与影响行、owner 身份、P2→P3 期间 owner/superuser/BYPASSRLS 会话清单及理由。冻结必须先于基线摘要执行。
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

      -- 当前仍可写该表的角色清单（最终门禁：表级 + 列级，不能只用表级谓词）
      SELECT r.rolname, r.rolcanlogin, r.rolsuper, r.rolbypassrls
        FROM pg_roles r
       WHERE has_table_privilege(r.oid, 'public.factory_capacity_record'::regclass, 'INSERT')
          OR has_table_privilege(r.oid, 'public.factory_capacity_record'::regclass, 'UPDATE')
          OR has_table_privilege(r.oid, 'public.factory_capacity_record'::regclass, 'DELETE')
          OR has_any_column_privilege(r.oid, 'public.factory_capacity_record'::regclass, 'INSERT')
          OR has_any_column_privilege(r.oid, 'public.factory_capacity_record'::regclass, 'UPDATE')
       ORDER BY 1;
      ```
      允许的连接仅为：v2 角色（写冻结下空闲/只读）、迁移/owner 会话（P3 单连接）、只读监控角色。**未知写入角色（含纯列级 INSERT/UPDATE）、application_name 为空/不在约定集合且具备写权限的会话、经代理共享的服务角色、`SET ROLE` 可达写入角色的登录主体 → fail-closed，停留维护模式，不得 P3。** 同时 P2a 的 PUBLIC 列级复核结果必须为空。连续两次（间隔 ≥30s）快照一致。
   d. **记录屏障、基线与确定性内容摘要（DB 时钟；全列、无歧义编码）**：

      **覆盖列（无排除列）：** 摘要覆盖 `factory_capacity_record` 在 P1 之后的**全部 22 列**：
      `id, factory_profile_id, production_line_id, product_id, category_id, product_factory_relation_id, capacity_type, quantity, quantity_unit, period_type, period_start, period_end, statistic_date, source_record_id, created_at, record_status, archived_at, updated_at, declaring_enterprise_id, declaring_relation_id, ownership_status, quarantined_at`。
      理由：`production_line_id`、`category_id`、`source_record_id` 是既有业务列，必须纳入；P1 新增列虽非原始业务内容，但未被冻结的旁路写入若改动 `declaring_*`/`quarantined_at` 也应被内容守恒捕获，故不做排除、无需逐列论证。`created_at` 纳入是因为它是行内容的一部分（分类判断仍不使用它，见 §4.1）。

      **行编码（单行 → 规范 JSON 对象；逐列显式转文本）：**
      ```sql
      jsonb_build_object(
        'id',                          id::text,
        'factory_profile_id',          factory_profile_id::text,
        'production_line_id',          production_line_id::text,
        'product_id',                  product_id::text,
        'category_id',                 category_id::text,
        'product_factory_relation_id', product_factory_relation_id::text,
        'capacity_type',               capacity_type,
        'quantity',                    quantity::text,
        'quantity_unit',               quantity_unit,
        'period_type',                 period_type,
        'period_start',                to_char(period_start, 'YYYY-MM-DD'),
        'period_end',                  to_char(period_end, 'YYYY-MM-DD'),
        'statistic_date',              to_char(statistic_date, 'YYYY-MM-DD'),
        'source_record_id',            source_record_id::text,
        'created_at',                  to_char(created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
        'record_status',               record_status,
        'archived_at',                 to_char(archived_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
        'updated_at',                  to_char(updated_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
        'declaring_enterprise_id',     declaring_enterprise_id::text,
        'declaring_relation_id',       declaring_relation_id::text,
        'ownership_status',            ownership_status,
        'quarantined_at',              to_char(quarantined_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"')
      )
      ```
      **编码规则：**
      - **无分隔符歧义**：不使用 `'|'`/换行拼接，改用 `jsonb`。JSON 字符串转义保证字段内容（含 `|`、换行、引号、反斜杠、Unicode）不会改变结构；`jsonb` 文本输出对相等值规范一致。
      - **NULL 与空串不同**：SQL NULL 编码为 JSON `null`，空串编码为 `""`；`to_char(NULL)` 亦为 JSON `null`，与任何日期/时间文本不同。
      - **日期/时间**：`date` 用 `to_char(...,'YYYY-MM-DD')`；`timestamptz` 一律 `AT TIME ZONE 'UTC'` + 微秒精度 `US`，不依赖会话时区；摘要事务内固定 `SET LOCAL TimeZone='UTC'; SET LOCAL DateStyle='ISO, YMD';`。
      - **UUID/数值/枚举**：UUID `::text` 为小写规范形式；`quantity::text` 的确定性依据是列定义 `NUMERIC(20,4)` 固定 dscale=4，且 PostgreSQL `numeric` 输出（`numeric_out`）不受 `lc_numeric`/`DateStyle` 影响，恒为固定 4 位小数；**不使用** `to_char(numeric)`（其格式受 locale 影响）。Stage C 需在固定样本上复核 `quantity::text` 输出。
      - **JSONB 键序与键唯一性**：`jsonb_build_object` 的键集为上述固定 22 个且互不重复；`jsonb` 文本输出按键的规范化顺序（长度优先、再按字节序）排列，对相等对象输出稳定；不得传入重复键。
      - **字段与行序**：字段名与顺序固定；行按 `id`（UUID 全序）排序：`jsonb_agg(... ORDER BY id)`；P2/P3 使用同一 PG 主版本（`jsonb` 文本输出可能随大版本变化）。

      **空集合**：`jsonb_agg` 在空集合返回 SQL NULL；显式 `coalesce(jsonb_agg(...)::text, '[]')`，空集合摘要因此固定为 `sha256('[]')`（非 NULL），并在 P2 证据中记录该常量对应值。
      **比较**：使用 `legacy_now IS DISTINCT FROM :post_drain_count` / `legacy_digest IS DISTINCT FROM :post_drain_digest`（null-safe），不得用 `=`/`<>` 直接比较。
      **哈希算法（如实声明依赖）：**
      - 首选 `encode(digest(<text>, 'sha256'), 'hex')`：`digest()` 属 **pgcrypto** 扩展，不在 PostgreSQL 核心；Stage C 必须先确认扩展可用并记录版本，**不能假设** `digest()`/`sha256()` 已存在。
      - 无法安装 pgcrypto 时只能退回内置 `md5()`，并记录风险接受：MD5 已不具备抗碰撞性，仅作为“非蓄意写入/意外变更”的完整性信号，必须与 DB 级写冻结和计数同时使用，不得声称抗碰撞。
      - **禁止** `bit_xor(hashtextextended(...))` 作为守恒证明：64 位哈希非抗碰撞，且异或丢失多重性语义。

      **基线（P2，冻结完成后取 DB 时钟；以下为可执行完整片段 `capacity_digest_v1.sql`）：**
      ```sql
      SELECT clock_timestamp() AS barrier_at;

      BEGIN;
      SET LOCAL TimeZone = 'UTC';
      SET LOCAL DateStyle = 'ISO, YMD';

      WITH rows AS (
        SELECT id, jsonb_build_object(
          'id',                          id::text,
          'factory_profile_id',          factory_profile_id::text,
          'production_line_id',          production_line_id::text,
          'product_id',                  product_id::text,
          'category_id',                 category_id::text,
          'product_factory_relation_id', product_factory_relation_id::text,
          'capacity_type',               capacity_type,
          'quantity',                    quantity::text,
          'quantity_unit',               quantity_unit,
          'period_type',                 period_type,
          'period_start',                to_char(period_start, 'YYYY-MM-DD'),
          'period_end',                  to_char(period_end, 'YYYY-MM-DD'),
          'statistic_date',              to_char(statistic_date, 'YYYY-MM-DD'),
          'source_record_id',            source_record_id::text,
          'created_at',                  to_char(created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
          'record_status',               record_status,
          'archived_at',                 to_char(archived_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
          'updated_at',                  to_char(updated_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
          'declaring_enterprise_id',     declaring_enterprise_id::text,
          'declaring_relation_id',       declaring_relation_id::text,
          'ownership_status',            ownership_status,
          'quarantined_at',              to_char(quarantined_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"')
        ) AS j
          FROM factory_capacity_record
         WHERE ownership_status = 'legacy_unverified'
      )
      SELECT count(*) AS post_drain_count,
             encode(digest(coalesce(jsonb_agg(j ORDER BY id)::text, '[]'), 'sha256'), 'hex')
               AS post_drain_digest
        FROM rows;
      COMMIT;
      ```
      上述片段（行对象 + `jsonb_agg` + `digest`）是**版本化片段 `capacity_digest_v1.sql` 的完整内容**；P2 基线与 P3 锁内复核必须逐字引用同一片段，事务外壳由调用方提供，禁止在 P3 现场手写改写。P2 与 P3 必须在**同一 PG 主版本、同一服务器**上执行（`jsonb` 文本输出格式可能随大版本变化）。

      **大表分块（确定性边界，不得重新推导）：**
      - 基线时按 `id` 排序取固定边界 `b_1 < ... < b_{k-1}`（例如每 N 行一条，N 由 Stage C 量测），边界值写入证据；
      - 每个分块使用同一组字面边界：块 1 `id < b_1`，块 i `b_{i-1} <= id < b_i`，末块 `id >= b_{k-1}`；任何新增 id 必落入某块，不依赖边界重算；
      - 块摘要 = `sha256(coalesce(jsonb_agg(行对象 ORDER BY id)::text, '[]'))`，同时记录块内 `count(*)`；
      - 总摘要 = `sha256(按边界顺序拼接的每块 "边界/计数/块摘要" 行文本)`，行文本同样用 JSON 编码，避免分隔符歧义；
      - P3 锁内用**同一组字面边界**重算全部块，逐块及总计比较；内存上界 = 单块行数，Stage C 需用代表性数据量测 `work_mem`、耗时与 `statement_timeout`。
      - 20 行抽样仅作人工核验，**不能**替代全量摘要。
   e. **证据标准**：入口 503 日志；角色 `NOLOGIN` 与密码轮换记录；DB 级 `REVOKE` 执行记录与可写角色清单；两次全量会话快照；被终止 pid 清单；`barrier_at`、`post_drain_count`、`post_drain_digest`；全部写入主体覆盖说明。任何一项缺失 → 维护模式，禁止 P3。
4. **P3 隔离历史行（单事务：先取锁 → 锁内计数与摘要复核 → 再 UPDATE）**：
   ```sql
   BEGIN;
   SET LOCAL TimeZone = 'UTC';
   SET LOCAL DateStyle = 'ISO, YMD';

   -- (1) 先取得 EXCLUSIVE 表锁；锁持有期间不允许任何 INSERT/UPDATE/DELETE
   LOCK TABLE factory_capacity_record IN EXCLUSIVE MODE;

   -- (2) 锁内复核：执行与 P2 逐字相同的 capacity_digest_v1.sql（同一 22 列、同一 JSONB 编码、同一 hash）
   WITH rows AS (
     SELECT id, jsonb_build_object(
       'id',                          id::text,
       'factory_profile_id',          factory_profile_id::text,
       'production_line_id',          production_line_id::text,
       'product_id',                  product_id::text,
       'category_id',                 category_id::text,
       'product_factory_relation_id', product_factory_relation_id::text,
       'capacity_type',               capacity_type,
       'quantity',                    quantity::text,
       'quantity_unit',               quantity_unit,
       'period_type',                 period_type,
       'period_start',                to_char(period_start, 'YYYY-MM-DD'),
       'period_end',                  to_char(period_end, 'YYYY-MM-DD'),
       'statistic_date',              to_char(statistic_date, 'YYYY-MM-DD'),
       'source_record_id',            source_record_id::text,
       'created_at',                  to_char(created_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
       'record_status',               record_status,
       'archived_at',                 to_char(archived_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
       'updated_at',                  to_char(updated_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"'),
       'declaring_enterprise_id',     declaring_enterprise_id::text,
       'declaring_relation_id',       declaring_relation_id::text,
       'ownership_status',            ownership_status,
       'quarantined_at',              to_char(quarantined_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.US"Z"')
     ) AS j
       FROM factory_capacity_record
      WHERE ownership_status = 'legacy_unverified'
   )
   SELECT count(*) AS legacy_now,
          encode(digest(coalesce(jsonb_agg(j ORDER BY id)::text, '[]'), 'sha256'), 'hex')
            AS legacy_digest
     FROM rows;

   -- (3) 应用判定（null-safe）：
   --     * legacy_now IS DISTINCT FROM :post_drain_count
   --        OR legacy_digest IS DISTINCT FROM :post_drain_digest
   --       → ROLLBACK：集合或内容已变化（新增/删除/替换/任意列更新），
   --         不更新任何行；排查未冻结写入主体并重做 P2 屏障。
   --     * 两者都相等 → 屏障后无任何变化，全部为历史行：
   UPDATE factory_capacity_record
      SET quarantined_at = now()
    WHERE ownership_status = 'legacy_unverified'
      AND quarantined_at IS NULL;

   COMMIT;
   ```
   - 摘要查询与 `UPDATE` 必须在**同一事务、同一会话**内，且在 EXCLUSIVE 锁之后；`SET LOCAL`、行编码、列清单、hash 必须与 P2 基线逐字一致（引用同一版本化 SQL 文件）。
   - 分类依据是“屏障成立后 legacy 集合与内容完全不变”，**不是** `created_at`。
   - **失败动作：** 计数或摘要任一 `IS DISTINCT FROM` → `ROLLBACK`，不产生任何隔离写入；保持维护模式。
   - **锁覆盖：** EXCLUSIVE 锁必须在同一事务内覆盖“锁内计数/摘要”和“历史行 UPDATE”。
   - **分块回退：** 若 P2 使用固定边界分块，P3 必须用**同一组字面边界**重算并逐块比较；不得在 P3 重新推导边界。
5. **P4 上线读路径（v3）**：所有列表/计数/更新/归档按 `declaring_enterprise_id` + `ownership_status='verified'` 过滤；隔离行对普通企业不可见；确认 v3 生效后再恢复 v2 角色 DML 授权并解除入口写冻结，验证新写入均带 `verified` 归属。
6. **P5 复核**：见 §4.3；任何一项不满足时：P4 之前可回滚到 v2（写归属、旧读路径）；**P4 之后禁止回滚到无租户过滤的读代码**，只能回滚到保留过滤的兼容版本 v3r（见 §4.4）或停止产能读服务进入维护模式。

### 4.3 守恒校验（每阶段执行）

- `count(*)` 前后相等；
- `sum(quantity)` 前后相等；
- `record_status` 分布一致；
- P3 前：屏障后记录 `post_drain_count` 与 `post_drain_digest`（22 列全量内容摘要，JSONB 规范编码，SHA-256/pgcrypto 或记录在案的 MD5 回退）；P3 锁内 `legacy_now` / `legacy_digest` 必须用 `IS DISTINCT FROM` 比较且完全相等；
- 摘要的列清单、行编码、行序（`id`）、hash 算法、空集合常量（`sha256('[]')`）在 P2 与 P3 必须逐字一致；分块时边界字面量一致，逐块与总计同时相等；
- 空 legacy 集合时摘要为固定常量而非 NULL；比较逻辑不得把 NULL 当作相等；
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
| T14 有效权限冻结与旧连接 | (a) 旧角色会话 `application_name` 为空或经代理改写；(b) 另一会话在屏障前开启事务、屏障后才 INSERT/COMMIT；(c) 代理/连接池使用统一服务角色后 `SET ROLE`；(d) 存在 owner/superuser/BYPASSRLS 会话；(e) 存在未盘点的可登录写角色 | (a) 角色级 drain 必须发现并 `pg_terminate_backend` 旧角色会话（未提交回滚），旧角色 `NOLOGIN` 阻止重连；(b) 长事务行不得静默标为历史；(c)(d)(e) 有效权限查询必须暴露这些主体，无法撤销/排除/终止时屏障 fail-closed，不得 P3；冻结后复核查询只允许声明的迁移/owner 主体 |
| T15 DELETE+INSERT 计数不变 | 冻结基线后删除 1 条 legacy 行并插入另 1 条 legacy 行（不同 id，或同 id 但任一列不同；含分块场景：新 id 落在首块之前/末块之后） | 计数相等但摘要不同 → P3 ROLLBACK；分块时新 id 必须落入既有边界区间并被某块捕获；若 DB 级冻结生效，操作本身被拒绝。注：删除后原样重插完全相同行（同 id、全列同值）属内容等价，摘要相同且无归属变化 |
| T16 逐字段更新可检测 | 见下方「T16 22 列逐列矩阵」 | 每个可行的单列变更均使摘要不同 → P3 ROLLBACK；受约束拒绝的单列路径断言拒绝/无变化；若 DB 级冻结生效，UPDATE 本身被拒绝 |
| T17 编码无歧义/空集合/NULL 安全 | (a) 一行文本字段值含 `\|`、换行、引号、反斜杠、Unicode；(b) 可空列取 NULL vs 非 NULL；(c) legacy 集合为空；(d) 比较一侧为 NULL | (a) JSONB 编码后结构不变、摘要只随真实值变化，不同字段切分不得产生相同字节串；(b) NULL 与空串/任意值编码不同，摘要不同；(c) 空集合摘要为固定 `sha256('[]')` 常量，P2/P3 相等通过，且不为 NULL；(d) `IS DISTINCT FROM` 将 NULL 视为可比较值，不得把 NULL 当作“相等”放行 |

**T16 22 列逐列矩阵：** 每个可行单列变更后，P3 锁内 `legacy_digest` 必须不同；受约束拒绝的路径断言拒绝且摘要不变。该矩阵需在“DB 写冻结未生效”的测试分支执行才能观察摘要变化；冻结生效分支只断言 UPDATE 被拒绝。

| # | 列 | 约束/前置条件 | 变更与期望 |
|---|---|---|---|
| 1 | `id` | PK；原地 UPDATE 改变行身份并可能破坏 FK 引用，不具代表性 | 不做原地 UPDATE；由 T15 `DELETE+INSERT`（不同 id）覆盖，行集合与摘要必须变化 |
| 2 | `factory_profile_id` | FK `factory_profile`；若 `production_line_id` 或 `product_factory_relation_id` 非空，受复合 FK 约束，须选同厂一致值 | 在两者均 NULL 的 legacy 行上改为另一已存在工厂 → 摘要变化 |
| 3 | `production_line_id` | 复合 FK `(production_line_id, factory_profile_id)`；MATCH SIMPLE，可置 NULL | 改为同厂另一产线或 NULL → 摘要变化 |
| 4 | `product_id` | 与 `product_factory_relation_id` 成对 CHECK/FK；`num_nonnulls(product_id, category_id) <= 1` | 单列 NULL→值违反成对 CHECK；单列换值违反复合 FK。在 `category_id IS NULL` 且关系列成对调整的可行路径下变更 → 摘要变化；纯单列路径断言约束拒绝且摘要不变 |
| 5 | `category_id` | 与 `product_id` 互斥（`num_nonnulls <= 1`） | 在 `product_id IS NULL` 时 NULL↔合法分类 → 摘要变化；`product_id` 非空时单列设置应被 CHECK 拒绝 |
| 6 | `product_factory_relation_id` | 与 `product_id` 成对 CHECK/FK | 单列变更基本不可行；以成对路径变更并在该列断言摘要覆盖；非法单列路径断言拒绝 |
| 7 | `capacity_type` | CHECK `designed\|normal\|actual_output` | 改为另一合法值 → 摘要变化 |
| 8 | `quantity` | `NUMERIC(20,4)`；CHECK `>= 0` | 改为另一非负值（含 0）→ 摘要变化 |
| 9 | `quantity_unit` | NOT NULL 文本 | 改为另一非空文本（含 `\|`/换行等特殊字符）→ 摘要变化 |
| 10 | `period_type` | CHECK `day\|month\|year\|period` | 改为另一合法值 → 摘要变化 |
| 11 | `period_start` | 可空 DATE；保持 `period_end IS NULL OR period_end >= period_start` | NULL↔合法日期（保持顺序约束）→ 摘要变化 |
| 12 | `period_end` | 可空 DATE；同上 | NULL↔合法日期（保持顺序约束）→ 摘要变化 |
| 13 | `statistic_date` | NOT NULL DATE | 改为另一日期 → 摘要变化 |
| 14 | `source_record_id` | 可空 UUID；FK `data_source_record` | NULL↔已存在记录 → 摘要变化 |
| 15 | `created_at` | NOT NULL TIMESTAMPTZ | 显式改为另一时间（不依赖默认值）→ 摘要变化 |
| 16 | `record_status` | CHECK `active\|archived`；`archived_at` 为独立列，无联动约束 | `active`↔`archived` → 摘要变化 |
| 17 | `archived_at` | 可空 TIMESTAMPTZ | NULL↔时间 → 摘要变化 |
| 18 | `updated_at` | NOT NULL TIMESTAMPTZ | 显式改为另一时间 → 摘要变化 |
| 19 | `declaring_enterprise_id` | 可空 UUID；单列 FK `enterprise`；复合 FK 在另一列为 NULL 时按 MATCH SIMPLE 不启用；legacy 行 CHECK 允许仅一列非空 | 在 `declaring_relation_id IS NULL` 时置为已存在企业 → 摘要变化；两列成对非空会触发 ownership CHECK，须同步 `ownership_status='verified'`，该行离开 legacy 集合 → 计数+摘要不等 |
| 20 | `declaring_relation_id` | 可空 UUID；单列 FK `enterprise_factory_relation`；同上 MATCH SIMPLE | 在 `declaring_enterprise_id IS NULL` 时置为已存在关系 → 摘要变化；成对非空路径同 #19，由核实流程（T11）覆盖 |
| 21 | `ownership_status` | CHECK 仅 `verified\|legacy_unverified`；`ck_factory_capacity_ownership_pair` 要求 verified 与 `declaring_*` 成对非空 | 单独改为 `verified` 应被 CHECK 拒绝（摘要不变）；合法路径须同时置 `declaring_*`，行离开 legacy 过滤集合 → `legacy_now` 减少且摘要不等 → ROLLBACK |
| 22 | `quarantined_at` | 可空 TIMESTAMPTZ；不影响 CHECK | 单独置为时间（模拟提前隔离）→ 仍在 legacy 集合内，摘要变化 → ROLLBACK；P3 自身 UPDATE 在摘要复核之后执行 |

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
9. **摘要成本、哈希依赖与碰撞**：全表 `jsonb_agg` + `digest()` 在超大表上有排序/内存成本；分块方案（固定字面边界、逐块 JSONB 编码、逐块摘要再按序聚合）需在 Stage C 用代表性数据量测 `work_mem`、耗时与 `statement_timeout`。SHA-256 依赖 pgcrypto 扩展，未安装时只能退回 `md5()` 并记录“非抗碰撞、仅防意外变更”的风险接受；`bit_xor(hashtextextended())` 不得作为守恒证明。摘要碰撞概率虽低但非零，必须与 DB 级写冻结、ACL 证据和计数共同使用。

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
| F-10 集合/内容守恒（ChatGPT 预审） | P2 | §4.2 P2 增加 DB 级 `REVOKE` 冻结全部非迁移写入角色；基线改记 `post_drain_count` + `post_drain_digest`；P3 锁内计数与摘要同时比对；增 T15（删除+插入）、T16（更新内容）。**该行早期表述（稳定业务列 + `updated_at`、拼接摘要）已由下方 F-10a–d 行取代；现行口径为 22 列全量 JSONB + SHA-256（MD5 回退需记录风险）。** |
| F-09a 有效写权限冻结未闭环（Stage B-005） | P1 | §4.2 P2a 改为基于 catalog/ACL 的有效权限盘点：`pg_roles` + `has_table_privilege`/`has_any_column_privilege`、`aclexplode(relacl)` 覆盖 PUBLIC、`pg_default_acl`；逐表/逐列 `REVOKE`；owner/superuser/BYPASSRLS 的固有能力无法 REVOKE，须确认表 owner 非应用角色并在 P2→P3 排除/终止其会话；代理共享服务角色、`SET ROLE` 无法识别即 fail-closed；冻结必须先于基线摘要 |
| F-10a 摘要覆盖列不全（Stage B-005） | P1 | §4.2 P2d 摘要覆盖 P1 后**全部 22 列**，补入 `production_line_id`、`category_id`、`source_record_id`、`created_at` 及 P1 新增列，不设排除列 |
| F-10b/c 编码歧义/NULL/空集合（Stage B-005） | P1 | 弃用 `\|`/换行拼接，改 `jsonb_build_object` 规范编码；SQL NULL → JSON `null`、空串 → `""`；`date`/`timestamptz` 用 `to_char`（UTC、微秒）；行按 `id` 排序；空集合 `coalesce(...,'[]')`，摘要恒为 `sha256('[]')`；比较用 `IS DISTINCT FROM`；增 T17 |
| F-10d 哈希与分块确定性（Stage B-005） | P2 | 主用 pgcrypto `digest(...,'sha256')` 并如实声明扩展依赖；不可用才退回内置 `md5()` 且记录非抗碰撞风险；禁止 `bit_xor(hashtextextended())`；分块用固定字面边界、块内 JSONB 编码、按序聚合，Stage C 量测内存/耗时 |
| 测试覆盖（Stage B-005） | P1 | T14 扩展为代理共享角色/`SET ROLE`/owner/superuser/未知写角色 fail-closed；T15 补分块边界与等价重插说明；T16 改为逐列更新矩阵；新增 T17 编码/NULL/空集合 |
| F-09a/T16 复审（Stage B-006 / FIX-007） | P1/P2 | §4.2 P2a 补 `pg_attribute.attacl` 列级枚举（含 PUBLIC grantee=0）与 `has_any_column_privilege` 交叉核对；PUBLIC 表级 + 逐列撤权；撤权后含列级谓词的完整复核与最终门禁；增 `pg_auth_members` 递归链 + `pg_has_role(...,'SET')` 的 NOINHERIT/SET ROLE 枚举；superuser/BYPASSRLS 改为 `usesysid = pg_roles.oid` JOIN；§6 增 T16 22 列逐列矩阵；§4.2 补 `quantity::text` 确定性、jsonb 键序/无重复键说明，P2/P3 摘要片段去占位并逐字同构；§9 旧 F-10 行标注被取代 |
