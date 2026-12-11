# NOMI-001 供应商准入事务设计 V1（DESIGN ONLY）

- **任务:** `CHATGPT-OWN-032` / Issue #9 NOMI-001。
- **基线:** PR #2 `design/page-inventory-v1` @ `a58d424637d867a5e0cc77ff6b8e08c51d610390`；`main` @ `57ae9a9ef90917c6cb01f4427f6b19d9c8eea946`。
- **状态:** 仅设计交付。未修改 API、DDL、迁移或测试；**未执行 SQL、PG16、Alembic、API/E2E**；不合并、不部署。
- **边界:** 本文件只回答“通过审批时如何原子地产生正式准入”，不把 `supplier_application.status='approved'` 当作已完成准入，也不把工厂认领通过等同于供应商准入通过。

## 1. 现状证据

| 证据 | 位置 | 结论 |
|---|---|---|
| 审批事务 | `backend/app/api/platform_supplier_applications.py:21-138` | 在 `session.begin()` 内锁申请、读当前 revision、写 review event、更新 `supplier_application.status='approved'`、写 `platform_audit_event`；**没有写入 `supplier_admission`，也没有创建/关联正式企业、工厂或关系** |
| 审批路由 | `backend/app/api/platform_supplier_applications.py:254-269` | `approve` 只调用 `_transition_application(next_status='approved')` |
| 申请主表 | `backend/alembic/sql/0003_003_supplier_enrollment_capability_extension.sql:9-23` | `application_kind ∈ {new_supplier, existing_factory}`；`enterprise_id` 可空；`existing_factory` 必须有 `target_factory_profile_id`；`new_supplier` 不允许 target factory |
| 准入表 | 同上 `:64-78` | `supplier_admission` 必须有 `enterprise_id`、`application_id`；`factory_profile_id` 可空；当前唯一索引是 `(enterprise_id, factory_profile_id)` 与 `(enterprise_id)`，**没有状态谓词** |
| 认领表 | 同上 `:81-89` 与 `backend/alembic/versions/0020_claim_evidence.py:80-165` | `approved` 认领必须有 `enterprise_id` 和已批准的 `enterprise_factory_relation`，并由触发器校验 relation 的 enterprise/factory/type 一致 |
| 关系表 | `backend/alembic/sql/0001_001_enterprise_factory_base.sql:241-258` | `enterprise_factory_relation` 以 `(enterprise, factory, relation_type)` 唯一，状态含 `active/ended/disputed/unknown` |
| 申请创建 | `backend/app/api/supplier_applications.py:126-207` | `new_supplier` 可带或不带 `enterprise_id`；`existing_factory` 必须带 enterprise + factory，且创建时要求两者已有 active relation |
| 提交快照 | `backend/app/api/supplier_applications.py:336-460` | revision payload 保存六个 step 的 `draft_payload` 快照与附件快照；step payload 只做最低结构校验，没有正式表字段映射 |

**当前缺口:** 审批通过只改变申请状态，供应商搜索/准入判断没有正式事实源；若不修，`approved` 申请不会成为供应商。反过来，如果直接在 approve 中猜测企业/工厂映射，会把未经确认的主体写入正式表。

## 2. 必须保持的业务不变量

1. 账号注册、供应商入库、工厂认领是三条独立流程；认领通过 ≠ 供应商准入通过。
2. 草稿/待审/补充资料只存在于申请域；未批准内容不得写入正式企业/工厂/产品表，也不得进入供应商搜索。
3. 正式准入必须引用已通过的申请及其**当前审批 revision**；审批决定、状态变更、准入记录与审计事件必须同一事务提交或全部回滚。
4. 一个 `existing_factory` 申请在审批前必须能证明目标工厂的认领已独立通过；仅有 `enterprise_factory_relation` 行不足以证明认领通过（工作台自建工厂也会产生 relation）。
5. 重复审批、并发审批、拒绝/补充/撤回都不得产生重复或多余的 admission。
6. 历史申请/准入不得静默覆盖或级联删除；回填不得猜测历史企业/工厂映射。

## 3. 需要产品负责人先确认的规则（阻塞实现）

| ID | 问题 | 建议（未确认，不得据此实现） | 影响 |
|---|---|---|---|
| D1 | `new_supplier` 且 `enterprise_id IS NULL` 时，审批是否创建 `enterprise`？ | 首期只在审批时按 revision 的 enterprise step 创建企业，并把 applicant 设为 `owner` membership；若注册身份已存在则 **409 + 人工合并**，不得静默复用 | 决定是否需要企业创建能力与 owner membership |
| D2 | `new_supplier` 且 `enterprise_id` 非空时，审批是否允许更换 enterprise？ | 不允许；admission.enterprise_id 必须等于申请上的 enterprise_id；revision 中的企业字段只能作为核对材料 | 决定字段冲突策略 |
| D3 | `existing_factory` 审批是否必须存在 `enterprise_claim_request.status='approved'` 且其 approved relation 仍 active？ | 必须。`enterprise_id` + `target_factory_profile_id` + approved relation id 三者一致；仅有 active relation（工作台自建）不足 | 决定 `existing_factory` 的资格门槛 |
| D4 | 一个申请是否允许产生多个 admission（多工厂）？ | 首期一个申请只产生一条 admission：`new_supplier` 用 factory step 的单一工厂；产品项引用其他工厂时在审批阶段拒绝。多工厂需要独立设计 | 决定唯一约束与事务结构 |
| D5 | `new_supplier` 审批是否创建 `factory_profile`/`facility`/`enterprise_factory_relation`？ | 建议创建：factory step → factory_profile + facility + factory_profile_facility + enterprise_factory_relation(`owner` 或确认后的关系类型) | 决定正式工厂物化范围 |
| D6 | admission 唯一性按“企业—工厂”永久唯一，还是仅 active 状态唯一？ | 建议改为 **partial unique on `admission_status='active'`**；`revoked/expired/suspended` 保留历史并允许后续重新准入 | 现有索引在撤销后仍阻止再次准入 |
| D7 | 重复/并发审批的期望响应？ | 先到者成功；后到者 409 并返回已有 admission id；唯一索引冲突映射为 409，不返回 500 | 决定错误契约 |
| D8 | 审批是否物化产品/设备/质量/现场资料？ | 首期只物化企业、工厂、关系、admission；产品目录、设备、质量、现场资料作为申请证据保留，待各自映射确认后再分批物化 | 决定本事务范围 |
| D9 | 申请人是否自动成为新企业的 owner？若申请人是代办方呢？ | 建议 applicant → owner，并在审计中记录；代办场景后续引入显式授权 | 决定 membership 写入 |
| D10 | 已 approved 但无 admission 的历史申请如何处理？ | 不自动回填；先出 dry-run 清单，逐条由运营确认 enterprise/factory 映射后受控回填 | 决定迁移策略 |

在 D1–D10 未确认前，本设计**不授权任何代码/DDL 实现**。

## 4. 三种路径的映射与事务

### 4.1 `new_supplier` + `enterprise_id` 非空

前置：创建申请时 `_require_enterprise_editor` 已要求申请人具备 active 的 owner/admin/editor membership（`supplier_applications.py:147-148`）。

审批事务：

1. `SELECT ... FROM supplier_application WHERE id=:id FOR UPDATE`；校验 `status='under_review'`、`current_revision_no>=1`。
2. 读取 current revision payload（不可变，不需要锁）。
3. `SELECT ... FROM enterprise WHERE id=:enterprise_id FOR UPDATE`；校验 `record_status='active'`。
4. 按 D5 物化 factory（若配置允许）：`factory_profile` + `facility` + `factory_profile_facility` + `enterprise_factory_relation`。
5. 插入 `supplier_admission(enterprise_id, factory_profile_id, application_id, source_revision_id, approved_by_account_id)`。
6. 写 review event（已有）→ 更新 application 状态/decided_at → 写 audit（已有）；全部在同一事务。

### 4.2 `new_supplier` + `enterprise_id IS NULL`

这是 D1/D9 未确认的路径，不能直接实现。若确认“审批时创建企业”：

1. 申请行 `FOR UPDATE`，revision 读取。
2. 以 revision 的 enterprise step 构造企业候选；按 `(country_code, registration_authority, registration_number)` 检查 active 企业唯一索引（`0001_001_enterprise_factory_base.sql:40-45`）。
   - 找到 0 条 → 创建 enterprise。
   - 找到 1 条 → **不自动合并**；返回 409，要求运营确认是同一主体并改用已有 `enterprise_id` 的申请/人工流程。
   - 找到 >1 条（理论上唯一索引阻止）→ 失败。
3. 创建 factory（D5）与 relation。
4. 创建 applicant 的 owner membership（D9），写 membership event。
5. 插入 admission；review event/状态/audit 同一事务。
6. 任一步失败（包括唯一索引冲突）→ 整个事务回滚，不留下企业/工厂/成员/admission。

### 4.3 `existing_factory`

1. 申请行 `FOR UPDATE`；校验 `application_kind='existing_factory'`、`enterprise_id`/`target_factory_profile_id` 非空。
2. 读取 current revision；校验 revision 快照中的 `enterprise_id`/`target_factory_profile_id` 与申请行一致。
3. 按 D3 校验认领：
   - `SELECT ... FROM enterprise_claim_request WHERE enterprise_id=:e AND factory_profile_id=:f AND status='approved' ORDER BY decided_at DESC`，取当前有效认领；
   - 其 `approved_enterprise_factory_relation_id` 必须指向 `(id, enterprise_id, factory_profile_id)` 完全匹配的 relation（`0020_claim_evidence.py:92-111` 的复合 FK 已保证身份）；
   - 该 relation 必须 `relation_status='active'` 且当前日期在有效期内；
   - 校验申请人/企业主体与认领主体一致（认领的 `applicant_account_id` 是该 enterprise 的 active owner/admin，或企业与认领主体相同）。
4. 锁顺序：claim → relation → enterprise → factory（与创建/工作台路径一致，避免与认领审批互相等待）。
5. 插入 admission：`enterprise_id`、`factory_profile_id`、`application_id`、`source_revision_id`、`approved_by_account_id`。
6. review event/状态/audit 同一事务。

**不得**用“申请创建时已存在 active relation”替代第 3 步；工作台 `create_factory`（`workbench_factories.py:228-307`）会直接创建 relation，但没有任何认领审批记录。

## 5. 字段映射（申请 revision → 正式表）

> 当前 step payload 是自由 JSONB，只做最低结构校验（`backend/app/schemas/application_steps.py`）。实现前必须把下列“建议键”固化为显式 allowlist/规范化，否则不得写正式表。

### 5.1 enterprise step

| 建议 payload 键（含现有别名） | 目标 | 说明 |
|---|---|---|
| `legal_name` / `company_name` / `enterprise_name`（必填） | `enterprise.legal_name` | 校验器已要求非空 |
| `country_code`（必填，2 字母） | `enterprise.country_code` | 校验器已要求 |
| `registration_authority` + `registration_number` | `enterprise.registration_authority/number` | 必须成对；参与唯一索引 |
| `legal_form` | `enterprise.legal_form` | 可选 |
| `established_on` | `enterprise.established_on` | ISO date |
| `registered_country_code` / `registered_admin_area_1` / `registered_city` / `registered_address_line` / `registered_postal_code` | 同名列 | 可选 |
| `profile_description` | `enterprise.profile_description` | 可选 |
| business types / channels / contacts / representatives | `enterprise_business_type` / `enterprise_channel` / `enterprise_contact` / `enterprise_representative` 等 | **映射未确认（D8）**；首期不物化 |

### 5.2 factory step

| 建议 payload 键 | 目标 | 说明 |
|---|---|---|
| `profile_name` / `factory_name` / `name`（必填） | `factory_profile.profile_name` | 现有校验器 |
| `profile_description` | `factory_profile.profile_description` | 可选 |
| `country_code` / `city` / `address_line`（必填） | `facility.country_code/city/address_line` | 现有校验器 |
| `admin_area_1` / `admin_area_2` / `postal_code` / `latitude` / `longitude` | `facility` 同名列 | 可选 |
| `production_status` | `facility.production_status` | 默认 `unknown` |
| `relation_type` | `enterprise_factory_relation.relation_type` | **D5：首期固定/需确认**，不得由客户端任意指定 |

工厂创建时同一事务写 `factory_profile_facility` 关联 facility。

### 5.3 products / equipment_capacity / quality_qualification / site_media

首期（D8）**不物化**，只保留 revision 快照。若后续物化，目标表与未决问题：

| step | 目标表 | 未决映射 |
|---|---|---|
| products | `product` + `product_model`/`product_variant`/`product_gnb_category` | 产品名→product_name；型号/规格/类目/图片的字段结构未定义；产品必须绑定 enterprise |
| equipment_capacity | `factory_equipment_profile`、`factory_capacity_record`、`gnb_process_category`/`factory_process_capability` | 工艺名称→process_code 的字典映射未定义；产能单位/期间需规范化 |
| quality_qualification | `factory_quality_profile`、`qualification_type`/`enterprise_qualification` | 证书类型→qualification_type 的字典映射未定义；证书原件与附件边界 |
| site_media | `site_capture_record`/`site_capture_file`/`file_asset` | 申请附件是否复制为正式文件资产、照片 GPS/时间来源、水印策略未定义 |

## 6. 事务、并发与错误契约

### 6.1 事务边界

- `approve` 的全过程仍在现有 `async with session.begin()` 内；新增的物化/插入不得另开连接或吞掉异常。
- review event、status/decided_at、enterprise/factory/relation/membership/admission、audit 必须同一提交点。
- 任何 `HTTPException`/数据库异常 → 全部回滚；不得出现“状态已 approved 但 admission 缺失”。

### 6.2 锁顺序（避免死锁）

统一顺序：`supplier_application FOR UPDATE` → `enterprise_claim_request FOR SHARE`（existing_factory）→ `enterprise_factory_relation FOR SHARE` → `enterprise FOR UPDATE`（企业已存在时）→ `factory_profile FOR UPDATE`（工厂已存在时）→ 插入 admission → 更新 application。

所有会创建/修改这些对象的路径（工作台建厂、认领审批、准入审批）必须遵守同一顺序。创建新企业/工厂时先按唯一键做冲突预检，再插入；唯一索引冲突作为 409 处理。

### 6.3 重复与并发审批

- 顺序重复：第二次请求在 `FOR UPDATE` 后看到 `status='approved'` → 409，不写任何行。
- 并发审批：两事务串行于申请行锁；后到者 409。
- 不同申请并发写入同一 `(enterprise, factory)`：由唯一索引兜底；捕获 23505 → 409 并返回已有 admission id。
- 不允许用 `ON CONFLICT DO NOTHING` 把冲突伪装成成功；调用方必须知道没有新建 admission。

### 6.4 非 approve 动作

`start_review`/`request_supplement`/`reject`/`withdraw` 不进入物化分支；测试必须断言这些动作后 admission 计数为 0，且不会创建企业/工厂/关系。

## 7. 建议的 schema/权限变更（设计，不执行）

1. `supplier_admission.source_revision_id UUID REFERENCES supplier_application_revision(id) ON DELETE RESTRICT`；新行必填，历史行回填前可空。
2. 唯一性：按 D4/D6 改为
   - `UNIQUE (application_id) WHERE factory_profile_id IS NULL`；
   - `UNIQUE (application_id, factory_profile_id) WHERE factory_profile_id IS NOT NULL`；
   - `UNIQUE (enterprise_id, factory_profile_id) WHERE admission_status='active' AND factory_profile_id IS NOT NULL`；
   - `UNIQUE (enterprise_id) WHERE admission_status='active' AND factory_profile_id IS NULL`。
3. 身份校验：admission 的 `enterprise_id` 必须等于 `supplier_application.enterprise_id`（非空时），`existing_factory` 的 factory 必须等于 `target_factory_profile_id`，且 application 必须 `status='approved'`。建议用 `SECURITY DEFINER` 写入函数 + 触发器/复合 FK 实现，并 `REVOKE` runtime 对 `supplier_admission` 的直接 INSERT/UPDATE/DELETE（与 PR #8 E.11 的受控写模型一致）。
4. 审计：admission 插入/状态变化写 `platform_audit_event`；metadata 记录 application_id、revision_no、enterprise_id、factory_profile_id、claim_request_id/relation_id。
5. 认领 provenance：如果 D3 采用“必须 approved claim”，无需新增列；否则需要在 `enterprise_factory_relation` 增加来源（claim/application/relationship source）列，禁止把工作台自建 relation 当作认领证明。

## 8. 历史数据与回填

- 先运行只读清单：所有 `supplier_application.status='approved'` 且无 `supplier_admission` 的申请，输出申请 id、kind、enterprise_id、target_factory_profile_id、current_revision_no、decided_at。
- `enterprise_id IS NULL` 的历史 approved 申请无法自动映射企业；逐条人工确认，不猜测。
- `existing_factory` 历史申请必须有 approved claim 或人工确认的合法关系来源；否则标记为不可回填。
- 回填使用与在线审批相同的受控写入路径，逐条提交、幂等（`application_id + source_revision_id + factory_profile_id`），重复执行不产生第二行。
- 回填前先备份/只读快照；不修改 `main`、不执行真实迁移。

## 9. PG16 测试矩阵（设计；NOT RUN）

| # | 场景 | 期望 |
|---|---|---|
| 1 | new_supplier + 已有 enterprise，approve | 1 条 admission；enterprise/source_revision/approved_by 正确；application approved；audit 1 条 |
| 2 | new_supplier + NULL enterprise，D1 确认为创建 | 同一事务创建 enterprise/factory/relation/owner membership/admission；任一步失败全回滚 |
| 3 | new_supplier + NULL enterprise，注册身份已存在 | 409，无新 enterprise/admission，申请仍 under_review |
| 4 | existing_factory + approved claim + active relation | 1 条 admission；claim/relation 身份一致 |
| 5 | existing_factory 无 approved claim（仅 active relation） | 409，无 admission |
| 6 | claim approved 后 relation 被 ended/disputed | 409，无 admission |
| 7 | enterprise/factory 与申请不一致 | 409，无 admission |
| 8 | 顺序重复 approve | 第二次 409；admission 仍为 1 |
| 9 | 两会话并发 approve 同一申请 | 一成功一 409；admission 1 条 |
| 10 | 两申请并发写同一 enterprise/factory | 一成功一 409/23505；无重复 active admission |
| 11 | reject / supplement / withdraw | admission 0 条；无正式表写入 |
| 12 | audit 插入失败注入 | 申请状态与 admission 全部回滚 |
| 13 | runtime 直接 INSERT admission（若采用受控写入） | 42501 |
| 14 | 历史回填 dry-run + 幂等重跑 | 不猜测映射；重复执行不新增行 |

## 10. 交付边界与下一步

- 本文件是**设计交付**，不是实现授权；D1–D10 需要产品负责人确认，尤其是企业创建、owner membership、多工厂、认领证明与唯一性语义。
- 确认后建议拆成三阶段：
  1. schema/约束/受控写入函数与 PG16 迁移测试；
  2. approve 事务接入 new_supplier（先已有 enterprise 路径）；
  3. existing_factory 认领证明、历史回填与 API/E2E。
- 未确认前不得修改 `platform_supplier_applications.py`、DDL、迁移或测试；不得把 `approved` 当作 admission，也不得用 claim 通过代替供应商准入。
