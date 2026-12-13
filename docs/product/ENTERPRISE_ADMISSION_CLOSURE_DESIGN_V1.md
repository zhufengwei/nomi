# 企业注册与准入闭环设计 V1（DESIGN ONLY）

- **任务：** `CLAUDE-NOMI-AUTH-ADMISSION-DESIGN-001`
- **基线：** PR #2 HEAD `4610327fa8f9c47b57696e0370f18be96603bfa2`；branch `design/page-inventory-v1`；base `main` `57ae9a9ef90917c6cb01f4427f6b19d9c8eea946`；PR #2 Open/Draft。
- **状态：** 仅设计交付。未修改业务代码、SQL/DDL、Alembic、测试、配置或 secrets；未执行 SQL/PG16/Alembic/API/E2E；未连接数据库或生产；不合并、不部署。
- **输入：** Claude `CLAUDE-NOMI-AUTH-ADMISSION-AUDIT-001`（Issue #31 `#7669239729` / `#7669240696`）；豆包 X-01/X-02/X-03（`#7669845634`）；ChatGPT 协调裁定（`#7670018582`）；现有 `docs/product/SUPPLIER_ADMISSION_TRANSACTION_DESIGN_V1.md`（下称“既有准入事务设计”，D1–D10）。
- **阅读约定：** `[S]` 当前代码/DDL 静态事实；`[T]` 现有自动化测试；`[NV]` 未运行/未验证；**“建议”一律是提案，不是现状**。路径均相对仓库根目录。
- **边界：** 本设计不构成实施授权。实施须经 ChatGPT/豆包审查、产品确认未决问题并由用户另行批准；不得把 `approved` 状态、OIDC 登录或现有成员管理当作已完成企业准入。

---

## 1. 现状证据与缺口（[S]/[T]）

| # | 事实 | 证据 |
|---|---|---|
| 1 | 认证为 OIDC ID-token Bearer；后端校验 RS256、issuer、audience、exp；首个认证请求 JIT 创建 `user_account` | `backend/app/core/identity.py:21-70`、`backend/app/core/auth.py:16-84` [S] |
| 2 | 账号与企业成员关系分表；成员角色 owner/admin/editor/viewer，状态 invited/active/suspended/revoked | `backend/alembic/sql/0004_004_identity_geography_research_ai.sql:10-41` [S] |
| 3 | 企业有 `country_code + registration_authority + registration_number` 与 active 部分唯一索引；三者可空，空值不参与唯一性 | `backend/alembic/sql/0001_001_enterprise_factory_base.sql:11-44` [S] |
| 4 | 申请 step 仅要求 `legal_name + country_code`；前端企业资料仅名称/国家/城市/省州/官网/简介；无统一社会信用代码、注册号、法人、授权书字段 | `backend/app/schemas/application_steps.py:45-78`、`frontend/src/app/enroll/page.tsx:65-72` [S] |
| 5 | `supplier_application` 可由同一账号无限创建；无申请身份唯一约束、无重复/冲突检测、无 `disputed` 状态（仅 draft…withdrawn/closed） | `backend/app/api/supplier_applications.py:126-207`、`backend/alembic/sql/0003_003_supplier_enrollment_capability_extension.sql:9-23` [S] |
| 6 | `enterprise_representative` 支持法人/授权代表与有效期，但不关联 `user_account`、无授权范围、无文件关联；`enterprise_document` 无授权书类型，也不关联代表人或授权记录 | `backend/alembic/sql/0001_001_enterprise_factory_base.sql:374-395`、`:397-445` [S] |
| 7 | 平台审批 `approve` 只写 review event、改状态 `approved`、写 `platform_audit_event`；不创建/关联 enterprise、factory、relation、admission、membership | `backend/app/api/platform_supplier_applications.py:21-145`、`:254-271` [S]；既有准入事务设计 `docs/product/SUPPLIER_ADMISSION_TRANSACTION_DESIGN_V1.md:8-47` [S] |
| 8 | `supplier_admission` 有 enterprise/factory/application/approved_by，无 `source_revision_id`；唯一索引无 `admission_status='active'` 谓词 | `backend/alembic/sql/0003_003_supplier_enrollment_capability_extension.sql:64-78` [S] |
| 9 | runtime 角色对 public 全部表拥有 SELECT/INSERT/UPDATE/DELETE；准入关键表可被应用直写 | `backend/scripts/grant_runtime_role.sql:10-12` [S]；`backend/tests/test_runtime_db_role.py:65-90` 仅测无 DDL/角色管理 [T] |
| 10 | 成员邀请必须主动接受；最后 active owner 有 API 检查 + deferred DB trigger；角色变更写 append-only `enterprise_membership_event`，但无授权依据引用、无平台审计 | `backend/app/api/workbench_members.py:154-288`、`:376-456`、`:459-592`；`backend/alembic/versions/0018_membership_lifecycle.py:88-198`、`:227-286` [S] |
| 11 | 平台权限 DB 化、global 范围、过期检查；reviewer/decider 权限分离 | `backend/app/core/platform_permissions.py:17-51`；`backend/alembic/sql/0005_005_platform_operations_authorization.sql:78-122` [S] |
| 12 | 附件私有存储、MIME/签名校验、恶意扫描、clean+available 才可下载、审计成功/失败；平台侧校验不可变 revision 快照 | `backend/app/api/supplier_attachments.py:27-39`、`:552-638`；`backend/app/api/platform_supplier_attachments.py:119-215` [S] |
| 13 | 现有负向测试覆盖成员邀请/越权/最后 owner、申请角色隔离、审批权限、并发 owner 降级 | `backend/tests/test_workbench_members.py:40-213`；`test_enterprise_membership_application_access.py:11-149`；`test_platform_supplier_applications.py`；`test_membership_lifecycle_constraints.py:214` [T] |

### 1.1 缺口分级（与 AUDIT-001 / ChatGPT 裁定一致）

- **P0-1 授权模型缺失：** 无法表达法人本人/授权书、授权主体、范围、有效期、签署依据、材料版本、撤销/过期。
- **P0-2 审批无闭环：** `approved` 不产生 enterprise/admission/membership；无受控初始角色授予；不得默认 Owner。
- **P0-3 企业身份与重复申请：** 无统一身份键/证据等级；重复、并发、冲突、争议冻结缺失。
- **P0-4 非法人申请人无授权校验。**
- **P1-1** 授权到期/撤销未联动 membership 暂停/收回。
- **P1-2** 冲突申请/争议冻结与人工裁决缺失。
- **P1-3** Owner 恢复/转移、owner/admin 提升无授权依据与 step-up。
- **P1-4** admission 缺 `source_revision_id`、唯一索引无 active 谓词、历史 approved 无 admission 未盘点。
- **P1-5** runtime 全表 DML，准入关键表无 DB 层受控写入边界。

---

## 2. 设计原则与不变量

1. **认证 ≠ 准入。** OIDC 仅建立个人账号；企业权限只能来自经审核的授权与成员关系。
2. **申请域与正式域分离。** 未批准数据不写 enterprise/factory/relation/admission/membership；批准时在同一受控事务中物化。
3. **企业身份优先于名称。** 唯一性以规范化官方注册识别信息为准；名称/邮箱域名只能作提示，不得自动认领或合并。
4. **授权决定角色。** 初始成员角色必须由已核实的授权范围决定；法人本人与非法人被授权人分流；代办不得默认 Owner。
5. **无先到先得。** 同一企业存在冲突申请、争议材料或已有有效管理关系时，暂停授予并进入人工争议处理。
6. **审批幂等且可恢复。** 审批、admission、成员授予、审计要么全部提交，要么全部回滚；重试不得产生重复。
7. **历史不猜测。** 既有 approved 无 admission 只做只读盘点与人工确认的 dry-run 回填。
8. **最小权限。** runtime 不直写准入关键表；受控函数/角色是唯一写入路径；审计 append-only。
9. **材料私有。** 授权书与法人证明复用现有私有存储/扫描链路，不生成公开 URL，不把文件内容写入审计 metadata。
10. **失效即回收。** 授权到期/撤销必须可靠联动 membership 暂停/收回；若会移除最后 Owner，转人工恢复而非自动清空。

---

## 3. 领域模型（提案）

### 3.1 ER 概览

```mermaid
erDiagram
  user_account ||--o{ supplier_application : applies
  supplier_application ||--o{ supplier_application_revision : revisions
  supplier_application ||--o| enterprise_authorization : authorization
  enterprise_authorization ||--o{ authorization_scope : scopes
  enterprise_authorization ||--o{ authorization_document : documents
  enterprise_authorization ||--o{ authorization_event : events
  enterprise ||--o{ enterprise_registration_identity : identities
  enterprise ||--o{ enterprise_membership : members
  enterprise ||--o{ supplier_admission : admissions
  supplier_application ||--o| supplier_admission : produces
  enterprise_authorization ||--o{ enterprise_membership : grants
  application_conflict ||--o{ supplier_application : groups
```

### 3.2 企业身份（建议新增）

```sql
CREATE TABLE enterprise_registration_identity (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  enterprise_id uuid NOT NULL REFERENCES enterprise(id) ON DELETE RESTRICT,
  identifier_type varchar(32) NOT NULL CHECK (identifier_type IN (
    'cn_uscc', 'cn_old_registration', 'foreign_registry', 'tax_id', 'other'
  )),
  country_code char(2) NOT NULL,
  registration_authority varchar(200),
  identifier_value varchar(160) NOT NULL,
  normalized_value varchar(160) NOT NULL,
  evidence_level smallint NOT NULL DEFAULT 0 CHECK (evidence_level BETWEEN 0 AND 4),
  status varchar(20) NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending','verified','disputed','revoked')),
  is_primary boolean NOT NULL DEFAULT false,
  verified_at timestamptz, verified_by_account_id uuid REFERENCES user_account(id),
  evidence_reference varchar(500),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CHECK (country_code ~ '^[A-Z]{2}$'),
  CHECK (identifier_type <> 'cn_uscc' OR length(normalized_value) = 18)
);

-- 同一规范化官方标识只能属于一个企业（verified/disputed 均占用，防止争议期间被重新认领）
CREATE UNIQUE INDEX uq_enterprise_registration_identity_verified
  ON enterprise_registration_identity (identifier_type, country_code, normalized_value)
  WHERE status IN ('verified','disputed');

-- 每企业最多一个主标识
CREATE UNIQUE INDEX uq_enterprise_registration_identity_primary
  ON enterprise_registration_identity (enterprise_id)
  WHERE is_primary AND status = 'verified';
```

**证据等级（建议）：**

| 等级 | 含义 | 可用于创建/关联企业 |
|---|---|---|
| E0 | 无 | 否 |
| E1 | 申请人自述 | 否 |
| E2 | 已上传材料（未审核） | 否 |
| E3 | 平台审核人核验材料 | 是 |
| E4 | 官方登记渠道/第三方权威核验 | 是 |

**规范化（建议）：**

- `cn_uscc`：去除空白/连字符，统一大写；校验 18 位格式与 GB 32100-2015 校验位；校验位失败拒绝提交（[S] 现状无此校验）。
- `foreign_registry`：`country_code + registration_authority + identifier_value` 统一 `trim + upper`；authority 必填。
- 旧注册号：保留为独立 identifier_type，不参与主标识唯一性，除非审阅人显式设为主标识。
- 名称、地址、邮箱域名只做**疑似重复提示**，不得自动合并或认领。

### 3.3 企业授权（建议新增）

```sql
CREATE TABLE enterprise_authorization (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  application_id uuid NOT NULL REFERENCES supplier_application(id) ON DELETE RESTRICT,
  enterprise_id uuid REFERENCES enterprise(id) ON DELETE RESTRICT, -- 审批时确定
  authorization_type varchar(32) NOT NULL
    CHECK (authorization_type IN ('legal_representative','authorized_agent')),
  representative_id uuid REFERENCES enterprise_representative(id),
  representative_name varchar(200) NOT NULL,
  representative_account_id uuid REFERENCES user_account(id),
  applicant_account_id uuid NOT NULL REFERENCES user_account(id),
  signer_name varchar(200),
  signed_on date,
  seal_reference varchar(200),
  valid_from date NOT NULL,
  valid_until date,
  status varchar(24) NOT NULL DEFAULT 'draft' CHECK (status IN (
    'draft','submitted','under_review','supplement_required',
    'approved','rejected','expired','revoked','disputed'
  )),
  source_revision_id uuid NOT NULL,
  decided_by_account_id uuid REFERENCES user_account(id),
  decided_at timestamptz,
  revoked_by_account_id uuid REFERENCES user_account(id),
  revoked_at timestamptz, revoke_reason text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CHECK (valid_until IS NULL OR valid_until >= valid_from),
  CHECK (authorization_type <> 'legal_representative' OR signer_name IS NOT NULL),
  FOREIGN KEY (source_revision_id, application_id)
    REFERENCES supplier_application_revision (id, application_id) ON DELETE RESTRICT
);

CREATE TABLE authorization_scope (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  authorization_id uuid NOT NULL REFERENCES enterprise_authorization(id) ON DELETE RESTRICT,
  scope_code varchar(64) NOT NULL,
  granted_role varchar(24) CHECK (granted_role IN ('owner','admin','editor','viewer')),
  factory_profile_id uuid REFERENCES factory_profile(id),
  product_category_id uuid,
  constraints jsonb NOT NULL DEFAULT '{}'::jsonb,
  UNIQUE NULLS NOT DISTINCT (authorization_id, scope_code, factory_profile_id)
);

CREATE TABLE authorization_document (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  authorization_id uuid NOT NULL REFERENCES enterprise_authorization(id) ON DELETE RESTRICT,
  document_type varchar(48) NOT NULL CHECK (document_type IN (
    'power_of_attorney','legal_representative_identity',
    'business_license','registry_extract','seal_record','other'
  )),
  file_asset_id uuid NOT NULL REFERENCES file_asset(id) ON DELETE RESTRICT,
  file_asset_version_id uuid NOT NULL REFERENCES file_asset_version(id) ON DELETE RESTRICT,
  sha256 char(64) NOT NULL,
  scan_status varchar(20) NOT NULL DEFAULT 'pending',
  review_status varchar(20) NOT NULL DEFAULT 'pending'
    CHECK (review_status IN ('pending','verified','rejected')),
  reviewed_by_account_id uuid REFERENCES user_account(id),
  reviewed_at timestamptz,
  version_no integer NOT NULL CHECK (version_no > 0),
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (authorization_id, document_type, version_no)
);

CREATE TABLE authorization_event (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  authorization_id uuid NOT NULL REFERENCES enterprise_authorization(id) ON DELETE RESTRICT,
  actor_account_id uuid REFERENCES user_account(id),
  action varchar(48) NOT NULL,
  old_status varchar(24), new_status varchar(24),
  reason text, request_id varchar(120),
  occurred_at timestamptz NOT NULL DEFAULT now()
);
```

**说明：**

- 授权属于**申请**而不是企业：新企业尚未创建时也可先审核授权；审批成功后再写 `enterprise_id`。
- `authorization_type=legal_representative` 时，`representative_account_id` 应为申请人本人或经核验的法人账号；`authorized_agent` 必须有授权书与签署/盖章依据。
- 文件复用现有 `file_asset` / `file_asset_version` 与私有存储、扫描链路；`authorization_document` 只存引用，不复制二进制、不生成公开 URL。
- 具体 scope_code 字典见 §6。

### 3.4 申请冲突（建议新增/扩展）

```sql
-- supplier_application 扩展（建议）
ALTER TABLE supplier_application
  ADD COLUMN identity_claim_type varchar(32),
  ADD COLUMN identity_claim_country char(2),
  ADD COLUMN identity_claim_authority varchar(200),
  ADD COLUMN identity_claim_value varchar(160),
  ADD COLUMN identity_claim_normalized varchar(160),
  ADD COLUMN conflict_group_id uuid,
  ADD COLUMN withdrawn_at timestamptz,
  ADD COLUMN closed_at timestamptz;

ALTER TABLE supplier_application
  DROP CONSTRAINT supplier_application_status_check;  -- 约束名以实际迁移为准
ALTER TABLE supplier_application
  ADD CONSTRAINT supplier_application_status_check CHECK (status IN (
    'draft','submitted','under_review','supplement_required',
    'approved','rejected','withdrawn','closed','disputed'
  ));

CREATE TABLE application_conflict (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  identity_normalized varchar(160) NOT NULL,
  status varchar(20) NOT NULL DEFAULT 'open'
    CHECK (status IN ('open','frozen','resolved')),
  resolution varchar(32) CHECK (resolution IN ('approved','rejected','merged','withdrawn')),
  resolved_by_account_id uuid REFERENCES user_account(id),
  resolved_at timestamptz,
  note text,
  created_at timestamptz NOT NULL DEFAULT now()
);

-- 同一身份同时只允许一个未结冲突组
CREATE UNIQUE INDEX uq_application_conflict_open
  ON application_conflict (identity_normalized)
  WHERE status IN ('open','frozen');
```

- `supplier_application.conflict_group_id` 建议加 FK `REFERENCES application_conflict(id)`；迁移时先创建 `application_conflict` 再加列/FK。
- `enterprise_authorization` 补充唯一性：同一申请 revision 最多一个 `approved` 授权：

```sql
CREATE UNIQUE INDEX uq_authorization_approved_revision
  ON enterprise_authorization (application_id, source_revision_id)
  WHERE status = 'approved';
```

- `representative_id` 在新企业尚未创建时为空；审批时创建/关联 `enterprise_representative` 后回填。审批前使用 `representative_name/type` 字段承载申报信息。
- `authorization_document` 的 `(file_asset_id, file_asset_version_id)` 必须指向同一资产；迁移时需为 `file_asset_version` 增加 `UNIQUE (id, file_asset_id)` 并用复合 FK 校验，或以触发器等价校验。

**冲突规则（建议）：**

- 提交/审批时发现同一规范化身份存在其他非终结申请（非 rejected/withdrawn/closed）→ 创建/加入 `application_conflict`，相关申请状态 `disputed`，冻结审批与角色授予。
- 同一申请人重复提交同一企业：允许保存草稿，但提交时返回 409 并指向已有申请。
- 已有有效管理关系（active owner/admin + active admission）时的新申请：进入人工争议处理，不自动授予。
- 裁决只能由具备独立权限的平台角色执行；裁决写 audit + 通知；不得由申请人或利益相关企业裁决。

### 3.5 Admission 扩展（建议）

```sql
ALTER TABLE supplier_admission
  ADD COLUMN source_revision_id uuid REFERENCES supplier_application_revision(id) ON DELETE RESTRICT,
  ADD COLUMN revoked_at timestamptz,
  ADD COLUMN revoked_by_account_id uuid REFERENCES user_account(id),
  ADD COLUMN revoke_reason text,
  ADD COLUMN updated_at timestamptz NOT NULL DEFAULT now();

-- 历史行回填前允许 NULL；新行由受控函数强制非空
CREATE UNIQUE INDEX uq_supplier_admission_application_revision
  ON supplier_admission (application_id, source_revision_id)
  WHERE source_revision_id IS NOT NULL;

CREATE UNIQUE INDEX uq_supplier_admission_active_enterprise_factory
  ON supplier_admission (enterprise_id, factory_profile_id)
  WHERE admission_status = 'active' AND factory_profile_id IS NOT NULL;

CREATE UNIQUE INDEX uq_supplier_admission_active_enterprise
  ON supplier_admission (enterprise_id)
  WHERE admission_status = 'active' AND factory_profile_id IS NULL;
```

- 现有 `uq_supplier_admission_enterprise_factory` / `uq_supplier_admission_enterprise_only` 在新增 active 谓词索引后应删除或改为非唯一，否则 revoked/expired 历史会阻塞重新准入（设计决策，需迁移验证）。
- `source_revision_id` 必须与申请 `current_revision_no` 对应；复合 FK/触发器校验 revision 属于同一 application。

### 3.6 Membership 授予溯源（建议）

```sql
ALTER TABLE enterprise_membership
  ADD COLUMN authorization_id uuid REFERENCES enterprise_authorization(id),
  ADD COLUMN authorization_scope_id uuid REFERENCES authorization_scope(id),
  ADD COLUMN grant_source varchar(24) NOT NULL DEFAULT 'legacy'
    CHECK (grant_source IN ('legacy','application_approval','invitation','owner_transfer','recovery')),
  ADD COLUMN role_valid_until date;

ALTER TABLE enterprise_membership_event
  ADD COLUMN authorization_id uuid,
  ADD COLUMN request_id varchar(120);
```

- `application_approval` 授予必须带 `authorization_id` + `authorization_scope_id`。
- 邀请授予保持 `invitation`；邀请不能替代企业开户授权。
- 授权撤销时按 `authorization_id` 找到需暂停/收回的成员关系。

### 3.7 账号生命周期（建议）

```sql
ALTER TABLE user_account
  ADD COLUMN registration_source varchar(32),
  ADD COLUMN terms_version varchar(32),
  ADD COLUMN terms_accepted_at timestamptz,
  ADD COLUMN closed_at timestamptz;
```

- 注销只改账号状态，不删除 `enterprise` / membership 历史 / 业务数据；企业历史保留。
- 建议 `enterprise` 增加 `recovery_required boolean NOT NULL DEFAULT false`（Owner 恢复/授权失效冲突时置位，人工处理后清除）。

---

## 4. 状态机（提案）

### 4.1 `supplier_application`

```mermaid
stateDiagram-v2
  [*] --> draft
  draft --> submitted: submit
  submitted --> under_review: start_review
  under_review --> supplement_required: request_supplement
  supplement_required --> submitted: resubmit
  under_review --> approved: approve (atomic closure)
  under_review --> rejected: reject
  submitted --> withdrawn: withdraw
  draft --> withdrawn: withdraw
  supplement_required --> withdrawn: withdraw
  under_review --> disputed: conflict detected
  submitted --> disputed: conflict detected
  disputed --> under_review: conflict resolved (continue)
  disputed --> rejected: conflict resolved (reject)
  approved --> closed: close (optional)
```

| 转换 | 允许角色 | 守卫 | 副作用/审计 |
|---|---|---|---|
| submit | 申请人/企业 editor+ | 必填 step 完整、revision 有效、身份键格式有效、无同身份冲突（否则 disputed） | 生成不可变 revision、review event、audit |
| start_review | `supplier_application.review` | 状态 submitted | review event、audit |
| request_supplement | `supplier_application.request_supplement` | 状态 under_review、原因必填 | review event、audit、通知 |
| approve | `supplier_application.decide` | 授权 approved 且有效、身份 E3+、无冲突、无重复 admission | **受控事务**：enterprise/identity/admission/membership/audit/outbox |
| reject | `supplier_application.decide` | 状态 under_review、原因必填 | review event、audit、通知 |
| withdraw | 申请人/企业 owner/admin | 非终结状态 | 状态、audit；不删除 revision |
| disputed | 系统/平台 | 检测到冲突 | 冻结审批；创建 conflict；audit |

**关键约束：** `approved` 只能由受控函数在写入 admission 的同一事务中设置；DB deferred trigger 校验“approved ⇒ 存在与当前 revision 匹配的 admission”（对迁移后新行生效，历史行需白名单/人工确认）。

### 4.2 `enterprise_authorization`

```mermaid
stateDiagram-v2
  [*] --> draft
  draft --> submitted: submit
  submitted --> under_review: start_review
  under_review --> supplement_required: request_supplement
  supplement_required --> submitted: resubmit
  under_review --> approved: approve
  under_review --> rejected: reject
  approved --> expired: valid_until passed
  approved --> revoked: revoke
  approved --> disputed: dispute
  disputed --> approved: resolved
  disputed --> revoked: resolved invalid
```

- 状态转换与文件级审核结论必须一致：至少一份 `power_of_attorney`（代理）或法人身份证明（法人）为 `verified` 且 `scan_status='clean'`。
- `approved` 时校验有效期覆盖申请审批日期；`valid_until` 必须有明确策略（建议最长 12 个月，产品确认）。
- 撤销/过期写 `authorization_event`，触发 §10 联动。

### 4.3 `enterprise_membership`（授权驱动）

`invited → active → suspended → active`（恢复）或 `→ revoked`；由授权授予的成员关系带 `authorization_id` 与 `role_valid_until`。

- 授权撤销/过期：对该 `authorization_id` 的成员关系执行 `suspended`（可恢复）或 `revoked`（不可恢复），保留事件与历史。
- 若操作会移除最后 active owner：不自动执行；将企业标记 `recovery_required`，创建平台任务并告警，等待人工重新核验后转移/恢复。

### 4.4 冲突/争议

`open → frozen → resolved(approved|rejected|merged|withdrawn)`。冻结期间：相关申请不可审批、不可授予角色、不可创建 admission；已存在的角色不被自动删除，但不得提升。

---

## 5. 企业身份、唯一性与并发（提案）

### 5.1 采集与校验

- 申请 `enterprise` step 新增必填：`identifier_type`、`country_code`、`registration_authority`、`registration_number`（CN 为 USCC）。
- API 校验：必填、长度、字符集、CN 校验位；规范化后写入 `identity_claim_normalized`。
- 上传营业执照/注册证/授权书；扫描 clean 后进入审核。
- 审核人必须给出 `evidence_level` 与 `evidence_reference`；E3+ 才可审批通过。
- 名称/地址/邮箱域名只作疑似重复提示；不得作为唯一性或自动认领依据。

### 5.2 唯一性与并发

- **审批时**按规范化身份键 `SELECT ... FOR UPDATE` 查 `enterprise_registration_identity`（`verified` 或 `disputed` 均视为占用）：
  - 0 条：创建 enterprise + identity（E3+，同一事务）。
  - 1 条且 `status='verified'`、enterprise active：关联该企业；若申请声明的主体信息与档案不一致 → 409/人工争议，不静默覆盖。
  - 1 条且 `status='disputed'`：进入争议冻结，不关联、不审批。
  - >1 条：理论上唯一索引阻止；出现即 fail-closed 并告警。
- 并发审批由 `enterprise_registration_identity` 唯一索引 + 申请行锁 + admission active 唯一索引共同兜底；捕获 `23505` 映射 409，返回已有 enterprise/admission id。
- 重复申请：提交时检测同规范化身份的非终结申请；存在则 409 或进入 `disputed`（产品确认）。
- 冲突裁决必须人工；不得按提交时间自动通过。

### 5.3 历史数据

- 现有 `enterprise.registration_authority/number` 为空的企业：不自动推断；先只读盘点，人工补录并核验后写入 identity 表。
- 同名/近似名企业不得自动合并；需人工证据与合并审计（合并方案另行设计）。

---

## 6. 授权范围与角色映射（提案）

### 6.1 scope_code（建议字典）

| scope_code | 含义 | 可映射角色 |
|---|---|---|
| `enterprise.profile.manage` | 企业资料维护 | admin/editor |
| `enterprise.membership.manage` | 成员邀请/角色管理 | admin |
| `enterprise.membership.owner` | 授予/转移 Owner | owner（需额外核验） |
| `factory.register` | 新建工厂/关系 | admin/editor |
| `supplier.apply` | 提交供应商申请 | admin/editor |
| `documents.manage` | 企业文件管理 | admin/editor |

### 6.2 角色映射规则（建议，待产品确认）

1. **法人本人**：完成法人身份核验（E3+）后，可按授权范围授予 `owner`（默认建议：法人本人可 owner）。
2. **非法人被授权人**：默认授予 `admin` 或 `editor`；仅当授权书**明确包含 Owner 级控制权**、经平台 decider + step-up 复核、且申请人非唯一 owner 时，才可授予 `owner`。
3. **不得**因“第一个提交申请”自动授予 Owner。
4. 邀请成员的角色不得超过邀请人的授权范围；Owner 邀请/授予 Owner 需 step-up。
5. 角色变更/转移写 `enterprise_membership_event` + `platform_audit_event`，记录 `authorization_id`、原因、request_id。

### 6.3 授权材料私有性

- 复用 `file_asset`/`file_asset_version`、私有存储与扫描；不新增公开 URL、不写入 CDN。
- 下载需企业成员资格或平台专用权限；建议新增 `supplier_application.authorization_document.read` 权限，避免所有 reviewer 默认可读。
- 审计只记录 document id/version/sha256，不记录文件内容或个人信息。

---

## 7. 审批原子闭环（提案）

### 7.1 事务时序

```mermaid
sequenceDiagram
  participant API as platform approve API
  participant DB as PostgreSQL
  API->>DB: BEGIN
  API->>DB: lock supplier_application FOR UPDATE
  API->>DB: load current revision + authorization + documents
  API->>DB: verify status/validity/scope/evidence
  API->>DB: lock/resolve enterprise_registration_identity
  API->>DB: create/link enterprise, factory, relation
  API->>DB: insert supplier_admission(source_revision_id)
  API->>DB: grant membership(s) per scope + events
  API->>DB: update application approved + decided_at
  API->>DB: insert platform_audit_event + outbox
  API->>DB: COMMIT
```

### 7.2 步骤与失败语义

1. `SELECT ... FROM supplier_application WHERE id=:id FOR UPDATE`；要求 `status='under_review'`、`current_revision_no >= 1`。
2. 读取 `current_revision_no` 对应 revision；要求存在且 `source_revision_id` 将写入 admission。
3. 读取并校验授权：
   - `new_supplier`（含 `enterprise_id` 为空或非空）：必须有绑定该申请 revision 的 `enterprise_authorization`，且 `status='approved'`、`valid_from <= current_date`、`valid_until IS NULL OR valid_until >= current_date`、必需材料 `verified + clean`；`source_revision_id` 必须等于当前 revision。
   - `existing_factory`（`enterprise_id` 非空）：除申请级授权外，**不能仅凭 active membership**；还必须存在覆盖该 enterprise 的有效授权（企业级或申请级），明确允许该 acting account 执行 `supplier.apply`。仅有邀请成员关系不足以证明企业开户授权。
   - acting account 必须是授权中的 `applicant_account_id` 或 `representative_account_id`，或经该授权 scope 覆盖的 active owner/admin；editor 仅在 scope 明确覆盖时可提交/审批，否则 409。
4. 校验授权 scope 覆盖本次要授予的角色；未覆盖 → 409，不降级授予。
5. 解析/创建企业身份：按 §5.2；若冲突/重复 → 409 或 disputed，不写入正式表。
6. 按既有准入事务设计 D5 创建/关联 factory/facility/relation（若适用）；`existing_factory` 必须满足 D3 的 approved claim 条件（当前 claim 无 API，需产品确认）。
7. 插入 `supplier_admission`（`source_revision_id`、approved_by）；唯一冲突 → 409 并返回已有 id。
8. 按 scope 写入 membership + `enterprise_membership_event`；不得默认 Owner。
9. 更新 application `approved` + `decided_at`；写 review event、`platform_audit_event`、outbox（通知/索引）。
10. 任一失败 → 全部回滚，application 保持 `under_review`；不得出现“approved 但无 admission”。

### 7.3 幂等与重放

- 幂等键：`(application_id, current_revision_no)`；admission 唯一索引 `(application_id, source_revision_id)`。
- 重复 approve：第二次在行锁后看到 `approved` → 409，返回已有 admission id；**禁止** `ON CONFLICT DO NOTHING` 伪装成功。
- 并发 approve：申请行锁串行化；后到者 409。
- 不同申请并发写同一企业/工厂：identity/admission active 唯一索引兜底；冲突 409，不自动合并。
- 回滚/恢复：事务失败无残留；outbox 仅在提交后投递；重试安全。

### 7.4 DB 层兜底

- `approve` 只能通过受控函数 `nomi_approve_supplier_admission(...)`（SECURITY DEFINER，owner 为迁移角色，`search_path` 固定）执行；runtime 仅 `EXECUTE`。
- deferred constraint trigger：仅在申请**从非 `approved` 转为 `approved`**（INSERT 或 UPDATE）时触发，要求存在 `supplier_admission(source_revision_id = current revision)`。已存在的历史 approved 行不会被迁移自动触发，避免强制历史回填；触发器不得依赖 runtime 可修改的开关绕过。历史行回填仍按 §8.2 人工确认。
- 触发器只做兜底，不替代应用层校验。

---

## 8. Admission 完整性与历史数据（提案）

### 8.1 字段与约束

见 §3.5。补充：

- `admission_status` 扩展为 `active/suspended/expired/revoked`（现有已含）；状态变更写 `supplier_admission_event`（建议新增）。
- 撤销/过期保留行与事件；active 唯一索引允许后续重新准入。
- `source_revision_id` 非空约束仅对迁移后新行；历史行回填前允许 NULL，但不得把 NULL 当合法新写入。

### 8.2 历史 approved 无 admission

只读盘点 SQL（设计，不执行）：

```sql
SELECT a.id, a.application_kind, a.enterprise_id, a.target_factory_profile_id,
       a.current_revision_no, a.decided_at
FROM supplier_application a
WHERE a.status = 'approved'
  AND NOT EXISTS (SELECT 1 FROM supplier_admission d WHERE d.application_id = a.id)
ORDER BY a.decided_at, a.id;
```

- 输出清单交运营逐条确认 enterprise/factory/relation/角色映射；**不得自动创建 Owner 或猜测主体**。
- 回填必须走与在线审批相同的受控函数，幂等键 `(application_id, source_revision_id, factory_profile_id)`；重复执行不新增行。
- 回填前备份/只读快照；回填报告归档。

---

## 9. 权限矩阵与审计（提案）

### 9.1 DB 角色

| 角色 | 能力 | 准入关键表 |
|---|---|---|
| `nomi_migration` | DDL/迁移/受控函数 owner | 全部；仅迁移窗口 |
| `nomi_runtime` | API 运行 | **无直接 DML**（enterprise、enterprise_membership、supplier_admission、enterprise_authorization*、authorization_document）；仅 `EXECUTE` 受控函数 + 必要 SELECT |
| `nomi_maintenance` | 到期/撤销任务、受控修复 | 显式授权；不得绕过审计 |
| `nomi_readonly` | 监控/报表 | SELECT（脱敏视图） |

建议迁移动作（设计，不执行）：

```sql
REVOKE INSERT, UPDATE, DELETE ON enterprise, enterprise_membership,
  supplier_admission, enterprise_authorization, authorization_scope,
  authorization_document, authorization_event
  FROM nomi_runtime;
GRANT EXECUTE ON FUNCTION nomi_approve_supplier_admission(...) TO nomi_runtime;
GRANT EXECUTE ON FUNCTION nomi_grant_membership_from_authorization(...) TO nomi_runtime;
```

- 受控函数内部做完整校验；`SECURITY DEFINER` + 固定 `search_path` + 最小 owner 权限。
- 现有 `grant_runtime_role.sql:10-12` 的 `ALL TABLES` 必须改为显式表清单；新增表默认不授权。
- 列级 ACL/RLS 作为纵深防御（可选，按威胁模型）。

### 9.2 平台/企业角色矩阵

| 动作 | 申请人 | 企业 owner | 企业 admin | reviewer | decider | access manager |
|---|---|---|---|---|---|---|
| 提交/修改申请 | ✓（本人/成员） | ✓ | ✓ | — | — | — |
| 审核材料 | — | — | — | ✓ | — | — |
| 批准/拒绝 | — | — | — | — | ✓ | — |
| 授予 Owner（首次） | — | — | — | — | ✓（+step-up） | — |
| 转移/恢复 Owner | — | ✓（+step-up） | — | — | ✓（+授权证据） | — |
| 平台角色管理 | — | — | — | — | — | ✓ |
| 查看授权材料 | 本人申请 | ✓ | ✓（按权限） | ✓（专用权限） | ✓（专用权限） | — |

- 申请人不得审核/裁决自己的申请；reviewer 与 decider 建议分离（现有权限已分离，见 `0005:95-122`）。
- 平台 access manager 不得审批企业准入。

### 9.3 Step-up 与审计

- Owner 授予/转移/恢复：要求近期再认证（OIDC `max_age` 或重新登录）并记录 `auth_time`；平台侧记录操作原因/证据引用。
- 审计事件（append-only）：申请状态、授权决定、文件核验、admission 创建/撤销、membership 授予/暂停/恢复、Owner 变更、冲突裁决、历史回填。
- 审计字段：actor、actor_type、action、resource_id、outcome、request_id、metadata（仅 id/sha256/原因，不含文件内容/身份证号）。
- `platform_audit_event` 与领域事件表均需 REVOKE UPDATE/DELETE；触发器拒改（参考 `0018:198-225` 模式）。

---

## 10. 授权到期/撤销联动（提案）

### 10.1 任务设计

- 调度：`nomi_maintenance` 角色执行的幂等任务（建议每分钟/每小时，按 SLA 确认）。
- 扫描 `enterprise_authorization`：`status='approved' AND valid_until < current_date` → `expired`（`valid_until` 当日仍有效，次日起过期）；显式撤销 → `revoked`。
- 对每个授权：锁 authorization → 锁 enterprise → 查询 `enterprise_membership.authorization_id = :id AND status='active'` → 按 scope 暂停/收回。
- 若操作会移除最后 active owner：不执行；设置 `enterprise.recovery_required`（建议新增字段/表），写高优先级审计与告警，等待人工重新核验后转移/恢复。
- 幂等：以 `(authorization_id, event_type)` 唯一键或状态条件更新；重试安全；失败告警与死信记录。
- 竞态：与审批/角色提升共用锁顺序 `authorization → enterprise → membership`；审批时校验授权仍有效；撤销与授予并发时以锁内状态为准，fail-closed。

### 10.2 通知与恢复

- 到期前提醒（如 30/7/1 天）给企业 owner 与平台运营。
- 恢复需重新提交授权材料并审核，不得仅凭邮箱/手机号找回。
- 成员关系暂停/收回保留历史与事件；企业主体与业务数据不删除。

---

## 11. 迁移、兼容与回滚（提案）

| 阶段 | 内容 | 回滚 |
|---|---|---|
| D0 | 只读盘点：approved 无 admission、企业身份缺失、授权材料、runtime 权限 | 无写入 |
| D1 | 新增表/列/索引（可空、向后兼容）；不切换审批 | 删除新增对象（forward-only 环境按实际策略） |
| D2 | 文件/身份证据回填（人工确认）；启用授权录入 UI/API | 停用功能开关；保留数据 |
| D3 | 受控函数 + runtime 撤权 + 审批写入切换（feature flag） | 恢复旧授权（受审计）；函数保留 |
| D4 | 启用 approved⇒admission 兜底触发器（仅迁移后新行） | 禁用触发器；不删历史 |
| D5 | 历史 dry-run 回填（逐条、幂等、人工确认） | 停止回填；不删除已确认行 |

- 迁移脚本仅设计；实际执行须独立 Draft PR + PG16 隔离演练 + 备份/恢复演练。
- 不允许 downgrade 删除历史/审计；回滚以功能开关与兼容读为主。
- 与现有 `SUPPLIER_ADMISSION_TRANSACTION_DESIGN_V1.md` 的 D1–D10 对齐；本设计补充授权、冲突、权限与联动，不覆盖其未决问题。

---

## 12. 威胁模型（提案）

| ID | 威胁 | 场景 | 缓解 | 测试 |
|---|---|---|---|---|
| T1 | 首个申请人劫持 Owner | 任意账号创建企业申请并获批 | 授权范围决定角色；代办默认非 Owner；Owner 需 step-up + 证据 | 负向 API/DB 测试 |
| T2 | 重复企业 | 名称近似/注册号缺失，重复创建 | 规范化身份键 + verified 唯一索引；名称仅提示 | 并发/唯一约束测试 |
| T3 | 伪造/过期授权 | 上传无效授权书或过期后审批 | 文件核验 + 有效期 + 审批时复核；过期任务 | 过期/撤销测试 |
| T4 | 审批重放/并发 | 重复 approve / 两申请并发 | 行锁 + 幂等键 + admission 唯一索引 + 409 | 并发测试 |
| T5 | 跨租户访问 | 猜测 enterprise_id/资源 id | 服务端 active membership + 资源 enterprise_id 校验（现状已成立） | 现有 + 新增负向 |
| T6 | 授权材料泄漏 | 公开 URL/过宽权限 | 私有存储、clean+available、专用权限、审计 | 下载权限测试 |
| T7 | runtime 直写准入表 | 应用被攻破/错误代码 | runtime 撤权 + 受控函数 + 触发器兜底 | grant 测试 + 42501 |
| T8 | Owner 恢复被邮箱接管 | 仅凭邮箱找回 | 重新核验企业授权 + step-up + 人工 | 恢复流程测试 |
| T9 | 冲突申请先到先得 | 两申请人同时提交 | 冲突冻结 + 人工裁决 | 并发/状态机测试 |
| T10 | 审计篡改 | UPDATE/DELETE 审计表 | append-only 触发器 + 最小权限 | 触发器测试 |

---

## 13. 测试矩阵（提案，NOT RUN）

| ID | 级别 | 场景 | 期望 | 类型 |
|---|---|---|---|---|
| A-01 | P0 | CN USCC 校验位错误 | 422，不创建申请 | API |
| A-02 | P0 | 两申请同规范化身份并发提交 | 一个成功/一个 409 或 disputed，无重复企业 | PG16 并发 |
| A-03 | P0 | 审批时身份已存在且材料不一致 | 409/争议，不覆盖档案 | API/DB |
| A-04 | P0 | 代办授权书 scope=admin 申请 owner | 拒绝授予 owner，按 scope 授 admin | API |
| A-05 | P0 | 法人本人核验 E3 后申请 owner | 允许，写授权引用 + step-up 审计 | API |
| A-06 | P0 | 审批成功 | enterprise/identity/admission/membership/audit 同事务存在 | PG16 |
| A-07 | P0 | 审批中途失败（注入 audit 失败） | 全部回滚，application 仍 under_review | 故障注入 |
| A-08 | P0 | 重复 approve | 第二次 409，admission 仍 1 条 | API |
| A-09 | P0 | 两会话并发 approve | 一成功一 409 | 并发 |
| A-10 | P1 | 授权过期后任务运行 | authorization=expired，membership 暂停/收回，审计 1 条 | 任务测试 |
| A-11 | P1 | 撤销会移除最后 Owner | 不自动移除；企业进入 recovery_required，告警 | 任务/API |
| A-12 | P1 | 冲突冻结期间 approve | 409，无 admission/角色写入 | API |
| A-13 | P1 | runtime 直接 INSERT admission/membership | 42501 | DB grant |
| A-14 | P1 | 授权材料未 clean/未 verified 下载 | 404 | API |
| A-15 | P1 | approved 无 admission 历史盘点 | 只读清单准确，回填 dry-run 幂等 | SQL/PG16 |
| A-16 | P1 | role_changed by admin 越权 | 403，无写入 | API |
| A-17 | P2 | 审计表 UPDATE/DELETE | 触发器拒绝 | DB |
| A-18 | P2 | 跨企业资源 id 猜测 | 404/403，无数据泄漏 | API |

现有测试可作为基础扩展：`test_workbench_members.py`、`test_enterprise_membership_application_access.py`、`test_platform_supplier_applications.py`、`test_membership_lifecycle_constraints.py`、`test_supplier_applications.py`、`test_private_local_storage.py`、`test_runtime_db_role.py`。新增测试必须使用一次性 PG16，不得连生产。

---

## 14. 未决产品问题（阻塞实现，需产品确认）

| ID | 问题 | 建议默认（未确认不得实现） |
|---|---|---|
| Q1 | 代办授权书是否可授予 Owner？ | 仅显式 Owner 级授权 + decider + step-up；默认 admin |
| Q2 | 证据等级门槛：E3 是否足够创建企业？ | E3 足够；E4 可选增强 |
| Q3 | 授权有效期上限/续期规则 | 建议 12 个月，到期前提醒，续期重新审核 |
| Q4 | 同身份重复申请：409 还是 disputed？ | 首次并发 409；已有管理关系/材料冲突 → disputed |
| Q5 | 冲突裁决主体 | 独立平台角色 + 双人复核（建议） |
| Q6 | 历史 approved 回填谁确认 | 运营逐条确认 + 平台 decider 复核 |
| Q7 | 授权材料保留期/删除 | 按合规要求；业务存续期保留，删除需审计 |
| Q8 | reviewer 与 decider 是否强制分离 | 建议强制；紧急情况双人复核 |
| Q9 | 境外企业身份证据 | 官方注册文件 E3；必要时 E4 |
| Q10 | Owner 恢复的再核验方式 | 重新提交授权 + 平台人工 + step-up；禁止仅邮箱 |

---

## 15. 阶段门禁与实施切片（提案）

- **Gate 0：** 本设计经 ChatGPT + 豆包对抗性审查；未决问题 Q1–Q10 关闭。
- **Gate 1：** 用户明确批准实施范围与顺序。
- **Gate 2：** PG16 隔离演练 + 迁移/回滚/权限恢复证据通过。
- **Gate 3：** 代码/DDL 实施走独立 Draft PR，逐切片验收。

建议切片：

1. **S1（P0）** 身份与授权数据模型 + 迁移（可空/兼容，不接审批）。
2. **S2（P0）** 申请采集/校验、授权材料私有上传/审核、重复检测与冲突状态。
3. **S3（P0）** 受控审批函数 + admission 完整性 + 初始 membership（按授权 scope，不默认 Owner）+ 审计/outbox。
4. **S4（P1）** 授权到期/撤销任务 + membership 联动 + recovery_required。
5. **S5（P1）** runtime 最小权限 + 受控函数撤权 + 历史 approved 盘点/dry-run 回填。
6. **S6（P2）** 统一企业成员依赖、路由契约测试、文档/运营手册。

依赖：S1→S2→S3；S4/S5 依赖 S3；S6 可与 S4/S5 并行，但验收覆盖全部。

---

## 16. NOT RUN 与边界

- 未执行任何 SQL、Alembic、PG16、pytest、ruff、浏览器或 CI；未启动容器；未连接数据库/生产。
- 未修改任何业务代码、SQL/DDL、Alembic、测试、配置或 secrets；本文件为唯一交付物。
- 本文所有“建议/建议新增”均为设计提案，不代表现状或已批准；现状事实均标注 [S]/[T]。
- 不合并、不部署、不执行生产迁移；PR #2 保持 Draft。实施须另行批准。
