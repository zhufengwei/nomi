# 企业注册与准入闭环设计 V1（DESIGN ONLY）

- **任务：** `CLAUDE-NOMI-AUTH-ADMISSION-DESIGN-001`
- **修订：** Rev 7（2026-12-14），修正 Rev 6 复审 P1：审批/授权撤销统一按 membership→admission 锁序、所选 authorization `FOR SHARE` 锁定；核心敏感表补 TRUNCATE 与 maintenance 撤权、catalog 断言及 A-50~A-53；统一函数/事件表计数口径。
- **基线：** PR #2 HEAD `4610327fa8f9c47b57696e0370f18be96603bfa2`；branch `design/page-inventory-v1`；base `main` `57ae9a9ef90917c6cb01f4427f6b19d9c8eea946`；PR #2 Open/Draft。
- **状态：** 仅设计交付。未修改业务代码、SQL/DDL、Alembic、测试、配置或 secrets；未执行 SQL/PG16/Alembic/API/E2E；未连接数据库或生产；不合并、不部署。
- **输入：** Claude AUDIT-001；豆包 X-01/X-02/X-03、D-01~D-26、N-1~N-5；ChatGPT 协调裁定 `#7670018582` 与 PR #39 审查 `#7670252120`；既有 `docs/product/SUPPLIER_ADMISSION_TRANSACTION_DESIGN_V1.md`（D1–D10）。
- **阅读约定：** `[S]` 当前代码/DDL 静态事实；`[T]` 现有自动化测试；`[NV]` 未运行/未验证；**“建议/提案”一律不是现状，也不是已批准规则**。路径相对仓库根目录。
- **边界：** 本设计不构成实施授权。Q1–Q10 是产品决策门槛，本文只给建议与风险；实施须另行批准。

---

## 1. 现状证据与缺口（[S]/[T]）

| # | 事实 | 证据 |
|---|---|---|
| 1 | OIDC ID-token Bearer；后端校验 RS256、issuer、audience、exp；首个认证请求 JIT 创建 `user_account` | `backend/app/core/identity.py:21-70`、`backend/app/core/auth.py:16-84` [S] |
| 2 | 账号与企业成员关系分表；角色 owner/admin/editor/viewer；状态 invited/active/suspended/revoked | `backend/alembic/sql/0004_004_identity_geography_research_ai.sql:10-41` [S] |
| 3 | 企业有 `country_code + registration_authority + registration_number` 与 active 部分唯一索引；字段可空 | `backend/alembic/sql/0001_001_enterprise_factory_base.sql:11-44` [S] |
| 4 | 申请 step 仅要求 `legal_name + country_code`；前端仅收名称/国家/城市/省州/官网/简介 | `backend/app/schemas/application_steps.py:45-78`、`frontend/src/app/enroll/page.tsx:65-72` [S] |
| 5 | 申请可无限创建；无申请身份唯一约束、无重复/冲突检测、无 `disputed` 状态 | `backend/app/api/supplier_applications.py:126-207`、`backend/alembic/sql/0003_003_supplier_enrollment_capability_extension.sql:9-23` [S] |
| 6 | `enterprise_representative` 不关联账号、无授权范围、无文件关联；`enterprise_document` 无授权书类型 | `backend/alembic/sql/0001_001_enterprise_factory_base.sql:374-445` [S] |
| 7 | `approve` 只写 review event、改状态、写平台审计；不创建 enterprise/factory/relation/admission/membership | `backend/app/api/platform_supplier_applications.py:21-145`、`:254-271` [S] |
| 8 | `supplier_admission` 无 `source_revision_id`；唯一索引无 active 谓词 | `backend/alembic/sql/0003_003_...sql:64-78` [S] |
| 9 | runtime 对 public 全表 SELECT/INSERT/UPDATE/DELETE | `backend/scripts/grant_runtime_role.sql:10-12` [S] |
| 10 | 邀请需主动接受；最后 active owner 有 API + deferred trigger；角色变更写 membership_event，但无授权引用/平台审计 | `backend/app/api/workbench_members.py:154-592`；`backend/alembic/versions/0018_membership_lifecycle.py:88-286` [S] |
| 11 | 平台权限 DB 化、global、过期检查；reviewer/decider 分离 | `backend/app/core/platform_permissions.py:17-51`；`backend/alembic/sql/0005_005_platform_operations_authorization.sql:78-122` [S] |
| 12 | 附件私有存储、扫描、clean+available 下载、审计；平台侧校验 revision 快照 | `backend/app/api/supplier_attachments.py:27-39`、`:552-638`；`backend/app/api/platform_supplier_attachments.py:119-215` [S] |
| 13 | 现有负向测试：成员/越权/最后 owner、申请角色隔离、审批权限、并发 owner 降级 | `backend/tests/test_workbench_members.py:40-213`；`test_enterprise_membership_application_access.py:11-149`；`test_platform_supplier_applications.py`；`test_membership_lifecycle_constraints.py:214` [T] |

### 1.1 缺口分级

P0：授权模型缺失；审批无闭环；企业身份/重复申请不可控；非法人无授权校验。
P1：授权失效未联动 admission/membership；冲突冻结缺失；Owner 恢复/提升无依据与 step-up；admission 缺 `source_revision_id`/active 唯一性/历史盘点；runtime 全表 DML；法人身份无账号强绑定；受控写入口不全；最后 Owner 并发未锁内复核。
P2/P3：见 §17 处置矩阵。

---

## 2. 设计原则与不变量

1. 认证 ≠ 准入；OIDC 只建立个人账号。
2. 申请域与正式域分离；未批准数据不写正式表。
3. 企业身份以规范化官方注册识别信息为准；名称/邮箱域名只作提示。
4. 授权决定角色；法人本人与非法人被授权人分流；代办默认不得 Owner。
5. 无先到先得；冲突/争议冻结并人工裁决。
6. 审批幂等、原子、可恢复；重试不得重复。
7. 历史不猜测；approved 无 admission 只做只读盘点与人工确认回填。
8. 最小权限；runtime 不直写准入关键表；受控函数是唯一写入口。
9. 材料私有；不生成公开 URL；审计不写文件内容/身份证号。
10. 授权失效可靠联动 admission 与 membership；最后 Owner 不自动清空。

---

## 3. 领域模型（提案）

### 3.1 ER 概览

```mermaid
erDiagram
  user_account ||--o{ supplier_application : applies
  supplier_application ||--o{ supplier_application_revision : revisions
  supplier_application ||--o| enterprise_authorization : application_level
  enterprise ||--o{ enterprise_authorization : enterprise_level
  enterprise_authorization ||--o{ authorization_scope : scopes
  enterprise_authorization ||--o{ authorization_document : documents
  enterprise_authorization ||--o{ authorization_event : events
  natural_person_verification ||--o{ enterprise_authorization : verifies
  enterprise ||--o{ enterprise_registration_identity : identities
  enterprise ||--o{ enterprise_membership : members
  enterprise ||--o{ supplier_admission : admissions
  supplier_application ||--o| supplier_admission : produces
  enterprise_authorization ||--o{ enterprise_membership : grants
  application_conflict ||--o{ supplier_application : groups
```

### 3.2 企业身份（建议新增）

```sql
-- DB 端规范化：NFC、全角数字/字母转半角、去空白/连字符、统一大写。
-- CN USCC 还需校验 18 位与 GB 32100-2015 校验位；校验失败拒绝写入。
CREATE FUNCTION nomi_normalize_identifier(
  country_code char(2), identifier_type varchar, authority text, value text
) RETURNS text
LANGUAGE sql IMMUTABLE AS $$
  SELECT upper(
    regexp_replace(
      translate(normalize(coalesce(value,''), NFC),
                '０１２３４５６７８９ＡＢＣＤＥＦＧＨＩＪＫＬＭＮＯＰＱＲＳＴＵＶＷＸＹＺａｂｃｄｅｆｇｈｉｊｋｌｍｎｏｐｑｒｓｔｕｖｗｘｙｚ',
                '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz'),
      '[\s\-]+', '', 'g'))
$$;

CREATE TABLE enterprise_registration_identity (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  enterprise_id uuid NOT NULL REFERENCES enterprise(id) ON DELETE RESTRICT,
  identifier_type varchar(32) NOT NULL CHECK (identifier_type IN (
    'cn_uscc','cn_old_registration','foreign_registry','tax_id','other')),
  country_code char(2) NOT NULL,
  registration_authority varchar(200),
  registration_authority_normalized varchar(200) NOT NULL DEFAULT '',
  identifier_value varchar(160) NOT NULL,
  normalized_value varchar(160) NOT NULL,
  evidence_level smallint NOT NULL DEFAULT 0 CHECK (evidence_level BETWEEN 0 AND 4),
  status varchar(20) NOT NULL DEFAULT 'verified'
    CHECK (status IN ('pending','verified','disputed','revoked')),
  is_primary boolean NOT NULL DEFAULT false,
  verified_at timestamptz, verified_by_account_id uuid REFERENCES user_account(id),
  evidence_reference varchar(500),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CHECK (country_code ~ '^[A-Z]{2}$'),
  CHECK (identifier_type <> 'cn_uscc' OR length(normalized_value) = 18)
);

-- 复合身份键：类型 + 国家 + 机关（空串占位）+ DB 规范化号
-- pending/verified/disputed 均占用，防止并发双建与争议期重新认领
CREATE UNIQUE INDEX uq_enterprise_registration_identity_key
  ON enterprise_registration_identity
     (identifier_type, country_code, registration_authority_normalized, normalized_value)
  WHERE status IN ('pending','verified','disputed');

CREATE UNIQUE INDEX uq_enterprise_registration_identity_primary
  ON enterprise_registration_identity (enterprise_id)
  WHERE is_primary AND status = 'verified';
```

**规则：**

- 身份表行只在证据达 E3+ 时创建；审批事务内创建的初始 `status='verified'`，不是 pending。pending 仅供运营预录，并同样占用唯一键。
- `registration_authority_normalized` 由 BEFORE INSERT/UPDATE 触发器调用 `nomi_normalize_identifier`；应用层不得直接写 normalized 列（列级 REVOKE）。
- CN USCC：18 位、字符集与校验位在 API 与触发器双重校验；境外：`country_code + authority + number` 必填。
- 证据等级 E0–E4（E3 审核人核验材料，E4 官方渠道核验）；只有 E3+ 可创建/关联企业。
- 名称/地址/邮箱域名只做疑似提示；不自动认领/合并。

### 3.3 自然人与授权（建议新增）

#### 3.3.1 自然人身份核验记录

```sql
CREATE TABLE natural_person_verification (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  person_name varchar(200) NOT NULL,
  person_account_id uuid REFERENCES user_account(id),
  subject_role varchar(32) NOT NULL CHECK (subject_role IN (
    'legal_representative','authorized_agent','signer')),
  identity_document_type varchar(40) NOT NULL,
  identity_document_masked varchar(32) NOT NULL,       -- 仅掩码，不存完整证件号
  identity_document_number_hash char(64) NOT NULL,     -- 带服务端 pepper 的不可逆哈希，用于跨账号唯一绑定
  hash_version smallint NOT NULL DEFAULT 1,             -- pepper/算法版本；轮换策略见 N-19 决策记录
  identity_document_sha256 char(64),                    -- 证件影像/文件哈希；官方渠道核验可空
  identity_document_version_id uuid REFERENCES file_asset_version(id) ON DELETE RESTRICT,
  verification_method varchar(32) NOT NULL CHECK (verification_method IN (
    'document_review','official_registry','notarization','video_identity')),
  evidence_reference varchar(500) NOT NULL,
  evidence_captured_at timestamptz,                     -- official_registry 必填；记录取证时点
  evidence_sha256 char(64),                             -- 官方回执/截图哈希，可选
  status varchar(20) NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending','submitted','verified','rejected','expired','revoked')),
  submitted_at timestamptz,
  verified_by_account_id uuid REFERENCES user_account(id),
  verified_at timestamptz,
  valid_until date NOT NULL,                            -- 必须显式；建议 ≤24 个月，期限 Q 未决
  revoked_by_account_id uuid REFERENCES user_account(id),
  revoked_at timestamptz, revoke_reason text,
  superseded_by_id uuid REFERENCES natural_person_verification(id),
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CHECK (subject_role <> 'legal_representative' OR person_account_id IS NOT NULL),
  CHECK (valid_until >= (created_at AT TIME ZONE 'UTC')::date),
  CHECK (status <> 'verified'
         OR (verified_by_account_id IS NOT NULL AND verified_at IS NOT NULL)),
  CHECK (status <> 'revoked'
         OR (revoked_by_account_id IS NOT NULL AND revoked_at IS NOT NULL AND revoke_reason IS NOT NULL)),
  CHECK (verification_method = 'official_registry'
         OR status <> 'verified'
         OR (identity_document_version_id IS NOT NULL AND identity_document_sha256 IS NOT NULL)),
  CHECK (verification_method <> 'official_registry'
         OR status <> 'verified'
         OR evidence_captured_at IS NOT NULL)
);

-- 同一自然人证件同时只能有一条 pending/submitted/verified 绑定（N-8）
CREATE UNIQUE INDEX uq_natural_person_document_binding
  ON natural_person_verification (identity_document_type, identity_document_number_hash)
  WHERE status IN ('pending','submitted','verified');

CREATE TABLE natural_person_verification_event (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  verification_id uuid NOT NULL REFERENCES natural_person_verification(id) ON DELETE RESTRICT,
  actor_account_id uuid REFERENCES user_account(id),
  action varchar(32) NOT NULL CHECK (action IN (
    'created','submitted','verified','rejected','revoked','expired','superseded')),
  old_status varchar(20), new_status varchar(20),
  reason text, request_id varchar(120) NOT NULL,
  occurred_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (verification_id, action, request_id)          -- 幂等去重
);
```

- **受控写入口**：该表禁止 runtime 直写，创建/提交/核验决定/撤销/过期只能经 §9.2 的五个 `nomi_*_natural_person_verification*` 受控函数；事件写 `natural_person_verification_event` 与平台审计。
- **绑定关系**：`person_account_id` 是把“自然人”与“登录账号”绑定的唯一依据；姓名相同或上传证件不能自行推导法人。法人本人路径要求 `person_account_id` 非空且等于 `enterprise_authorization.representative_account_id`。
- **终态语义**：状态流转仅允许 `pending→submitted→verified/rejected`，`verified→expired/revoked`，`revoked/expired` 为终态，不可回到 `verified`；重新核验必须新建记录，旧记录写 `superseded_by_id` 并置 `revoked`（原因 `superseded`）。撤销/过期/替换均写 append-only 事件。
- **有效期**：`valid_until` 非空；审批与 Owner 授予要求 `valid_until >= current_date`，且 `valid_until >= enterprise_authorization.valid_until`（核验不得短于授权）。
- **文件绑定**：document 路径要求 `identity_document_version_id` 存在、未被 superseded、`scan_status='clean'`，且版本 sha256 与 `identity_document_sha256` 一致；official_registry 路径要求 `evidence_reference` 可回溯、`evidence_captured_at` 在有效期内，可选 `evidence_sha256`（N-13）。
- 证件号仅存掩码与带 pepper 哈希；完整影像走私有 `file_asset_version`，受专用权限与审计约束。
- **N-19 决策记录（未关闭）**：pepper 由 KMS/密钥管理托管，`hash_version` 随算法/密钥版本递增；轮换采用“新版本双写 + 分批重哈希 + 旧版本只读比对”，不得静默重哈希；pepper 撤销后的旧哈希按失效处理并要求重新核验。多证件类型、极端碰撞与人工复核策略仍待产品/安全决策，本轮不宣称闭合。

#### 3.3.2 授权表（统一企业级/申请级）

```sql
CREATE TABLE enterprise_authorization (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  authorization_level varchar(16) NOT NULL CHECK (authorization_level IN ('application','enterprise')),
  application_id uuid REFERENCES supplier_application(id) ON DELETE RESTRICT,
  enterprise_id uuid REFERENCES enterprise(id) ON DELETE RESTRICT,
  authorization_type varchar(32) NOT NULL
    CHECK (authorization_type IN ('legal_representative','authorized_agent')),
  representative_name varchar(200) NOT NULL,
  representative_account_id uuid REFERENCES user_account(id),
  applicant_account_id uuid NOT NULL REFERENCES user_account(id),
  representative_verification_id uuid REFERENCES natural_person_verification(id),
  signer_verification_id uuid REFERENCES natural_person_verification(id),
  signer_name varchar(200),
  signed_on date,
  seal_reference varchar(200),
  valid_from date NOT NULL,
  valid_until date NOT NULL,                  -- 默认禁止永久；永久需显式产品决策 Q3
  status varchar(24) NOT NULL DEFAULT 'draft' CHECK (status IN (
    'draft','submitted','under_review','supplement_required',
    'approved','rejected','expired','revoked','disputed')),
  source_revision_id uuid,
  decided_by_account_id uuid REFERENCES user_account(id),
  decided_at timestamptz,
  revoked_by_account_id uuid REFERENCES user_account(id),
  revoked_at timestamptz, revoke_reason text,
  created_at timestamptz NOT NULL DEFAULT now(),
  updated_at timestamptz NOT NULL DEFAULT now(),
  CHECK (valid_until >= valid_from),
  CHECK (authorization_level <> 'application'
         OR (application_id IS NOT NULL AND source_revision_id IS NOT NULL)),
  CHECK (authorization_level <> 'enterprise' OR enterprise_id IS NOT NULL),
  CHECK (authorization_type <> 'legal_representative'
         OR status = 'draft' OR representative_verification_id IS NOT NULL),
  FOREIGN KEY (source_revision_id, application_id)
    REFERENCES supplier_application_revision (id, application_id) ON DELETE RESTRICT
);

-- 申请级：同一申请 revision 最多一个 approved 授权
CREATE UNIQUE INDEX uq_authorization_application_revision_approved
  ON enterprise_authorization (application_id, source_revision_id)
  WHERE authorization_level = 'application' AND status = 'approved';

-- 企业级：允许多条 approved 并存（续期/多代理）；不自动挑选，申请必须显式引用
CREATE INDEX ix_authorization_enterprise_active
  ON enterprise_authorization (enterprise_id, valid_until)
  WHERE authorization_level = 'enterprise' AND status = 'approved';
```

**统一模型说明：**

- **申请级**：`application_id` 非空，`source_revision_id` 必填；只对当前申请 revision 有效；重新提交新 revision 后旧授权不得复用（N-1）。
- **企业级**：`enterprise_id` 非空，`application_id`/`source_revision_id` 为空；可在有效期内被多个申请复用。允许多条 approved 并存（续期/多代理），因此**必须由申请显式引用其中一条**（`supplier_application.enterprise_authorization_id`），审批不自动挑选；某条授权撤销/过期只影响引用它的 admission 与 membership。
- `existing_factory` 申请可选择引用企业级授权或提供申请级授权；审批时二选一，不得同时生效。
- 续期：新授权可在旧授权到期前获批，二者并存；旧授权到期只暂停引用它的 admission，新授权下新审批的 admission 不受影响。
- `representative_verification_id`/`signer_verification_id` 必须由平台核验人经受控函数创建；审批时要求记录 `status='verified'`、`valid_until >= current_date` 且 `valid_until >= authorization.valid_until`、`superseded_by_id IS NULL`、未被撤销/过期；法人本人路径还要求 `person_account_id` 与 `representative_account_id` 一致（审批函数同事务校验）。
- 申请级授权在审批时回填 `enterprise_id` 仅作溯源，不回写 `source_revision_id`/`application_id`，不改变 `authorization_level`，**不得被其他申请复用**（N-10）。
- 企业级授权的 `enterprise_id` 必须与审批步骤 6 解析出的企业一致；不一致 409 并回滚，不按名称猜测（N-14）。

#### 3.3.3 scope、映射与约束

```sql
CREATE TABLE authorization_scope_role_map (
  scope_code varchar(64) NOT NULL,
  granted_role varchar(24) NOT NULL CHECK (granted_role IN ('owner','admin','editor','viewer')),
  requires_owner_evidence boolean NOT NULL DEFAULT false,
  PRIMARY KEY (scope_code, granted_role)
);

CREATE TABLE authorization_scope (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  authorization_id uuid NOT NULL REFERENCES enterprise_authorization(id) ON DELETE RESTRICT,
  scope_code varchar(64) NOT NULL,
  granted_role varchar(24) NOT NULL CHECK (granted_role IN ('owner','admin','editor','viewer')),
  factory_profile_id uuid REFERENCES factory_profile(id),
  product_category_id uuid REFERENCES gnb_product_category(id),
  constraints jsonb NOT NULL DEFAULT '{}'::jsonb,
  UNIQUE (id, authorization_id),
  FOREIGN KEY (scope_code, granted_role)
    REFERENCES authorization_scope_role_map (scope_code, granted_role)
);

CREATE UNIQUE INDEX uq_authorization_scope_identity
  ON authorization_scope (authorization_id, scope_code, factory_profile_id)
  NULLS NOT DISTINCT;
```

- 映射表 `authorization_scope_role_map` 只由 `nomi_migration` 在迁移中写入；runtime/maintenance 无 INSERT/UPDATE/DELETE，且 PUBLIC 无权限（§9.1 可执行 ACL 与断言）；runtime 仅 SELECT 用于审批校验（N-9）。
- 建议种子：`enterprise.profile.manage→admin/editor`、`enterprise.membership.manage→admin`、`enterprise.membership.owner→owner`、`factory.register→admin/editor`、`supplier.apply→admin/editor`、`documents.manage→admin/editor`。
- 未知 scope_code 或非法组合无法插入（复合 FK）；`requires_owner_evidence=true` 的组合要求自然人核验/授权证据。
- `constraints` 首期只允许白名单键（如 `{"factory_ids":[...]}`），详细结构见 §17 D-20 处置。

#### 3.3.4 授权材料

```sql
CREATE TABLE authorization_document (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  authorization_id uuid NOT NULL REFERENCES enterprise_authorization(id) ON DELETE RESTRICT,
  document_type varchar(48) NOT NULL CHECK (document_type IN (
    'power_of_attorney','legal_representative_identity',
    'business_license','registry_extract','seal_record','other')),
  file_asset_id uuid NOT NULL REFERENCES file_asset(id) ON DELETE RESTRICT,
  file_asset_version_id uuid NOT NULL REFERENCES file_asset_version(id) ON DELETE RESTRICT,
  sha256 char(64) NOT NULL,
  scan_status varchar(20) NOT NULL DEFAULT 'pending',
  review_status varchar(20) NOT NULL DEFAULT 'pending'
    CHECK (review_status IN ('pending','verified','rejected')),
  reviewed_by_account_id uuid REFERENCES user_account(id),
  reviewed_at timestamptz,
  version_no integer NOT NULL CHECK (version_no > 0),
  superseded_by_id uuid REFERENCES authorization_document(id),
  created_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (authorization_id, document_type, version_no),
  FOREIGN KEY (file_asset_version_id, file_asset_id)
    REFERENCES file_asset_version (id, file_asset_id) ON DELETE RESTRICT
);
```

- 需为 `file_asset_version` 增加 `UNIQUE (id, file_asset_id)` 以支持上述复合 FK（迁移提案）。
- 审批只接受**当前 revision 快照中引用且未 superseded** 的材料版本与 sha256；材料换版后旧版本不再被新审批采用（D-10）。
- 文件私有存储、扫描 clean、专用读取权限；不生成公开 URL。

#### 3.3.5 授权事件

```sql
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

### 3.4 申请冲突（建议新增/扩展）

> 迁移顺序：先建 `application_conflict`，再执行下列 `ALTER TABLE supplier_application`（列引用新表）。

```sql
ALTER TABLE supplier_application
  ADD COLUMN identity_claim_type varchar(32),
  ADD COLUMN identity_claim_country char(2),
  ADD COLUMN identity_claim_authority_normalized varchar(200) NOT NULL DEFAULT '',
  ADD COLUMN identity_claim_normalized varchar(160),
  ADD COLUMN conflict_group_id uuid REFERENCES application_conflict(id),
  ADD COLUMN enterprise_authorization_id uuid REFERENCES enterprise_authorization(id),
  ADD COLUMN withdrawn_at timestamptz,
  ADD COLUMN closed_at timestamptz;

-- 状态约束扩展（约束名以实际迁移为准）
ALTER TABLE supplier_application DROP CONSTRAINT supplier_application_status_check;
ALTER TABLE supplier_application ADD CONSTRAINT supplier_application_status_check CHECK (status IN (
  'draft','submitted','under_review','supplement_required',
  'approved','rejected','withdrawn','closed','disputed'));

CREATE TABLE application_conflict (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  identifier_type varchar(32) NOT NULL,
  country_code char(2) NOT NULL,
  authority_normalized varchar(200) NOT NULL DEFAULT '',
  normalized_value varchar(160) NOT NULL,
  status varchar(20) NOT NULL DEFAULT 'open'
    CHECK (status IN ('open','frozen','resolved')),
  resolution varchar(32) CHECK (resolution IN ('approved','rejected','merged','withdrawn')),
  resolved_by_account_id uuid REFERENCES user_account(id),
  resolved_at timestamptz, note text,
  created_at timestamptz NOT NULL DEFAULT now()
);

CREATE UNIQUE INDEX uq_application_conflict_open
  ON application_conflict (identifier_type, country_code, authority_normalized, normalized_value)
  WHERE status IN ('open','frozen');

CREATE TABLE supplier_application_event (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  application_id uuid NOT NULL REFERENCES supplier_application(id) ON DELETE RESTRICT,
  actor_account_id uuid REFERENCES user_account(id),
  action varchar(32) NOT NULL CHECK (action IN (
    'created','submit','resubmit','withdraw','close','approve','reject','supplement','dispute','resolve')),
  old_status varchar(24), new_status varchar(24),
  reason text, request_id varchar(120) NOT NULL,
  occurred_at timestamptz NOT NULL DEFAULT now(),
  UNIQUE (application_id, action, request_id)          -- 幂等去重
);
```

- 申请表状态变更（submit/resubmit/withdraw/close/approve/reject/supplement/dispute/resolve）统一写 `supplier_application_event`，append-only；不得只改状态不写事件。
- 冲突键与正式身份键**完全一致**（类型+国家+机关+规范化号），不得只用单一 normalized 字符串。
- 提交/审批发现同键非终结申请 → 创建/加入 conflict，相关申请 `disputed`，冻结审批与角色授予。
- 裁决只能由独立平台角色执行；不得由申请人或利益相关企业裁决。

### 3.5 Admission（建议扩展）

> 迁移前置：`supplier_application_revision` 需存在 `UNIQUE (id, application_id)`；`file_asset_version` 需存在 `UNIQUE (id, file_asset_id)`；否则复合 FK 无法建立。

```sql
ALTER TABLE supplier_admission
  ADD COLUMN source_revision_id uuid,
  ADD COLUMN authorization_id uuid REFERENCES enterprise_authorization(id) ON DELETE RESTRICT,
  ADD COLUMN revoked_at timestamptz,
  ADD COLUMN revoked_by_account_id uuid REFERENCES user_account(id),
  ADD COLUMN revoke_reason text,
  ADD COLUMN updated_at timestamptz NOT NULL DEFAULT now();

-- revision 与 application 的复合归属
ALTER TABLE supplier_admission
  ADD CONSTRAINT fk_supplier_admission_revision_application
  FOREIGN KEY (source_revision_id, application_id)
  REFERENCES supplier_application_revision (id, application_id) ON DELETE RESTRICT;

-- 新行必须带 source_revision_id + authorization_id；历史行保持 NULL 直至人工回填
CREATE FUNCTION nomi_require_admission_revision() RETURNS trigger ...
-- BEFORE INSERT: NEW.source_revision_id IS NULL OR NEW.authorization_id IS NULL → RAISE
-- BEFORE UPDATE: 若 OLD.source_revision_id IS NULL 且未变更，允许历史行其它字段更新

CREATE UNIQUE INDEX uq_supplier_admission_application_revision
  ON supplier_admission (application_id, source_revision_id)
  WHERE source_revision_id IS NOT NULL;

CREATE UNIQUE INDEX uq_supplier_admission_active_enterprise_factory
  ON supplier_admission (enterprise_id, factory_profile_id)
  WHERE admission_status = 'active' AND factory_profile_id IS NOT NULL;

CREATE UNIQUE INDEX uq_supplier_admission_active_enterprise
  ON supplier_admission (enterprise_id)
  WHERE admission_status = 'active' AND factory_profile_id IS NULL;

CREATE TABLE supplier_admission_event (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  admission_id uuid NOT NULL REFERENCES supplier_admission(id) ON DELETE RESTRICT,
  authorization_id uuid REFERENCES enterprise_authorization(id),
  actor_account_id uuid REFERENCES user_account(id),
  action varchar(48) NOT NULL,
  old_status varchar(20), new_status varchar(20),
  reason text, request_id varchar(120),
  occurred_at timestamptz NOT NULL DEFAULT now()
);

-- existing_factory 复用既有 active admission 时的审批关联（deferred trigger 认可）
CREATE TABLE application_admission_reuse (
  application_id uuid PRIMARY KEY REFERENCES supplier_application(id),
  admission_id uuid NOT NULL REFERENCES supplier_admission(id) ON DELETE RESTRICT,
  source_revision_id uuid NOT NULL,
  created_at timestamptz NOT NULL DEFAULT now(),
  FOREIGN KEY (source_revision_id, application_id)
    REFERENCES supplier_application_revision (id, application_id) ON DELETE RESTRICT
);
```

- `source_revision_id` 必须属于同一 application，且其 `revision_no = application.current_revision_no`（触发器/受控函数校验）。
- `authorization_id` 记录本次准入实际依据的授权；新行必须非空；历史行 NULL 在回填前按 legacy 处理并列入风险清单。
- `source_revision_id`/`authorization_id` 的组合必须与审批函数当次选择一致（函数内校验），不得事后拼接到其它授权。
- 旧唯一索引 `uq_supplier_admission_enterprise_factory` / `uq_supplier_admission_enterprise_only` 在新 active 索引生效后删除或改非唯一，避免 revoked/expired 阻塞重新准入（D-17）。
- 历史 approved 无 admission 的例外通过 `admission_closure_exception`（见 §7.4）治理，不得无条件放宽。
- `application_admission_reuse` 只允许 `existing_factory` 且目标 `(enterprise, factory)` 已有 active admission；写入经受控函数并审计。复用前须校验或重绑该 admission 的有效授权（§7.3）。

### 3.6 Membership 授予溯源（建议）

```sql
ALTER TABLE enterprise_membership
  ADD COLUMN authorization_id uuid REFERENCES enterprise_authorization(id),
  ADD COLUMN authorization_scope_id uuid REFERENCES authorization_scope(id),
  ADD COLUMN grant_source varchar(32) NOT NULL DEFAULT 'legacy'
    CHECK (grant_source IN ('legacy','application_approval','enterprise_authorization',
                            'invitation','owner_transfer','initial_owner','recovery')),
  ADD COLUMN role_valid_until date;

ALTER TABLE enterprise_membership
  ADD CONSTRAINT fk_membership_authorization_scope
  FOREIGN KEY (authorization_scope_id, authorization_id)
  REFERENCES authorization_scope (id, authorization_id) ON DELETE RESTRICT,
  ADD CONSTRAINT ck_membership_authorization_pair CHECK (
    (grant_source IN ('application_approval','enterprise_authorization','initial_owner','recovery')
     AND authorization_id IS NOT NULL AND authorization_scope_id IS NOT NULL)
    OR grant_source NOT IN ('application_approval','enterprise_authorization','initial_owner','recovery')
  );

ALTER TABLE enterprise_membership_event
  ADD COLUMN authorization_id uuid,
  ADD COLUMN request_id varchar(120);
```

- 授权授予的 membership 必须带完整 `(authorization_scope_id, authorization_id)` 复合引用；DB 拒绝授权 A + scope B 的拼接。
- `initial_owner` 也必须带授权 scope 引用（法人/授权书 + 核验记录），不得手工裸插。
- 邀请（`invitation`）不得替代企业开户授权。

### 3.7 账号生命周期（建议）

```sql
ALTER TABLE user_account
  ADD COLUMN registration_source varchar(32),
  ADD COLUMN terms_version varchar(32),
  ADD COLUMN terms_accepted_at timestamptz,
  ADD COLUMN closed_at timestamptz;

ALTER TABLE enterprise
  ADD COLUMN recovery_required boolean NOT NULL DEFAULT false;
```

- 注销只改账号状态；不删除 enterprise/membership 历史/业务数据。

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
  submitted --> disputed: conflict
  under_review --> disputed: conflict
  disputed --> under_review: resolved continue
  disputed --> rejected: resolved reject
  approved --> closed: close
```

| 转换 | 角色 | 守卫 | 副作用 |
|---|---|---|---|
| submit | 申请人/授权 acting account | 身份键格式有效、无同键冲突（否则 disputed）、step 完整 | 不可变 revision、event、audit |
| approve | `supplier_application.decide` | 授权 approved+有效+材料版本匹配、身份 E3+、无冲突、无重复 admission | 受控事务：enterprise/identity/admission/membership/audit/outbox |
| withdraw | 申请人/owner/admin | 非终结 | 状态、audit；不删 revision |
| disputed | 系统/平台 | 冲突检测 | 冻结；conflict；audit |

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

- 审批要求：法人/签署人核验记录 `status='verified'`、`valid_until >= current_date` 且 `>= authorization.valid_until`、`superseded_by_id IS NULL`、未撤销/未过期；主体账号绑定与路径匹配（法人必须 `person_account_id = representative_account_id`）；材料 `review_status='verified'` 且 `scan_status='clean'`；当前 revision 快照引用的版本与 sha256 一致。
- 提交要求：法人/代理人核验记录已创建并至少 `submitted`；`approved` 前必须 `verified`，未通过则停在 `supplement_required`。
- 核验记录 `revoked`/`expired` 为终态，不得回到 `verified`；审批与 Owner 授予遇到即失败；撤销时关联 authorization 转 `disputed` 供平台复核（§10.4）。
- 申请级按 `(application_id, source_revision_id)` 唯一；企业级允许多条 approved 并存，续期不要求先撤销旧授权（见 §3.3.2）。

### 4.3 `enterprise_membership`

`invited → active → suspended → active` 或 `→ revoked`；授权授予带 `authorization_id/authorization_scope_id/role_valid_until`。

- 授权失效：对依赖该授权的 membership 执行 suspend/revoke；若会移除最后 active owner，不执行，置 `recovery_required`。
- 首授 Owner 与追加 Owner 分开规则（§6.2）。

---

## 5. 企业身份、唯一性与并发（提案）

### 5.1 采集与规范化

- 申请新增必填：identifier_type、country_code、registration_authority、registration_number（CN 为 USCC）。
- DB 触发器统一规范化并写 `*_normalized` 列；应用层不得写 normalized 列。
- CN USCC 校验 18 位与 GB 32100-2015 校验位；境外号按 `country + authority + number`。
- 上传营业执照/注册证/授权书；扫描 clean 后进入审核。

### 5.2 审批时解析与并发

- 按**完整复合键** `(identifier_type, country_code, authority_normalized, normalized_value)` `SELECT ... FOR UPDATE`。
- 目标行尚不存在时，先取 `pg_advisory_xact_lock(hashtextextended(key, 0))` 串行化同键审批，再插入；唯一索引是最终防线。
- 0 条：创建 enterprise + identity（初始 `status='verified'`，E3+）。
- 1 条且 verified：关联；主体信息不一致 → 409/争议。
- 1 条且 pending：不得审批，转人工确认。
- 1 条且 disputed：冻结。
- >1 条：理论唯一索引阻止；出现即 fail-closed。
- 并发双建：唯一索引含 pending/verified/disputed；`23505` → 409，返回已有 enterprise id。
- 申请提交时检测同键非终结申请 → 409 或 disputed（Q4）。

### 5.3 历史数据

- 现有企业 registration 字段为空：只读盘点，人工补录并核验后写 identity；不自动推断。
- 同名/近似名不自动合并；合并另行设计。

---

## 6. 授权范围与角色映射（提案）

### 6.1 scope→role 映射（强制）

| scope_code | 允许角色 | owner 证据 |
|---|---|---|
| `enterprise.profile.manage` | admin/editor | 否 |
| `enterprise.membership.manage` | admin | 否 |
| `enterprise.membership.owner` | owner | 是 |
| `factory.register` | admin/editor | 否 |
| `supplier.apply` | admin/editor | 否 |
| `documents.manage` | admin/editor | 否 |

- 映射落为 `authorization_scope_role_map` 复合 FK；未知组合拒绝。
- `requires_owner_evidence=true` 时审批必须引用 verified 的自然人核验/授权材料。

### 6.2 Owner 授予规则（修正 D-01）

1. **新企业首授 Owner（initial_owner）**：不要求“存在其他 owner”。要求：企业无 active membership/无冲突有效管理关系、授权 scope 含 `enterprise.membership.owner`、自然人核验/授权证据 verified（法人本人或明确的 Owner 级授权）、平台 decider + 独立复核 + step-up。首授必须与 admission 同一事务。
2. **追加 Owner**：要求至少一个现有 active owner、授权 scope、step-up；不得绕过 last-owner 保护。
3. **非法人被授权人**：默认 admin/editor；仅显式 Owner 级授权 + 上述证据才可首授/追加 Owner；不得因“第一个申请”自动成为 Owner。
4. 邀请成员角色不得超过邀请人授权范围；Owner 邀请/授予 Owner 需 step-up。
5. 角色变更/转移写 membership_event + platform_audit_event，带 authorization_id、原因、request_id。
6. 所有 Owner 授予（首授/追加/转移/恢复）必须在同一事务锁定并复核核验记录：`status='verified'`、`valid_until` 覆盖授权、未撤销/替换、账号绑定、文件版本/哈希有效；任一失败 409 或 `recovery_required`，不得只依赖审批时快照。

### 6.3 授权材料私有性

- 复用 `file_asset`/`file_asset_version`、私有存储、扫描；不生成公开 URL。
- 新增专用权限 `authorization_document.read`；企业侧仅 owner/admin（按 scope），平台侧仅 reviewer/decider 且需该权限。
- 下载走现有鉴权与审计链路；审计只记 document id/version/sha256，不记内容/证件号。

---

## 7. 审批原子闭环（提案）

### 7.1 全局锁序（D-11）

规范锁序：`supplier_application` → `enterprise_authorization` → `natural_person_verification` → `enterprise_registration_identity/enterprise` → `enterprise_membership` → `supplier_admission`。**任何任务不得先锁 verification 再锁 authorization**；若入口是 verification，必须先查询引用它的 authorization，按 `id` 升序加锁后，再锁 verification。

| 任务 | 锁序 | 是否锁 verification | 说明 |
|---|---|---|---|
| 审批（approve） | application → authorization → verification → identity/enterprise → membership → admission | 是，`FOR SHARE` | §7.3 step5；提交后不再改写核验记录 |
| 授权到期/撤销 | authorization → verification（仅当有关联且需复核）→ enterprise → membership → admission | 条件锁；无关联/不读取则跳过，不获取 | 不因“顺序表”而无条件加锁 |
| 核验撤销/过期 | authorization（先按 id 升序）→ verification → enterprise → membership → admission | 是，`FOR UPDATE` | §10.4；撤销会把关联 authorization 置 disputed |
| Owner 转移/恢复 | authorization → verification → enterprise → membership | 是，`FOR SHARE` | §6.2(6) 同事务复核 |
| 冲突冻结/裁决 | application → conflict → （如涉及正式域）enterprise → membership | 否，除非同时复核授权链 | 冲突任务本身不读取核验记录 |
| 提交/撤回/关闭申请 | application（含新行/advisory lock）→ application_event | 否 | §9.2 申请受控函数 |

交叉并发测试必须覆盖“审批 vs 核验撤销”“授权撤销 vs 核验撤销”“Owner 转移 vs 授权过期”。

### 7.2 事务时序

```mermaid
sequenceDiagram
  participant API as platform approve API
  participant DB as PostgreSQL
  API->>DB: BEGIN
  API->>DB: lock supplier_application FOR UPDATE
  API->>DB: load current revision + authorization(s) + documents
  API->>DB: lock selected authorization FOR SHARE (before verification)
  API->>DB: verify status/validity/scope/evidence/version-hash
  API->>DB: lock verification FOR SHARE
  API->>DB: lock/resolve enterprise_registration_identity
  API->>DB: create/link enterprise, factory, relation
  API->>DB: grant membership(s) per scope (first/added owner rules)
  API->>DB: insert supplier_admission(source_revision_id, authorization_id) or reuse
  API->>DB: update application approved + decided_at
  API->>DB: insert audit + outbox
  API->>DB: COMMIT
```

### 7.3 步骤与失败语义

1. 锁申请；要求 `status='under_review'`、`current_revision_no>=1`。
2. 读当前 revision；`source_revision_id` 将写入 admission；校验 revision 属于该 application 且为 current。
3. 选择授权（二选一，不得同时生效）：
   - 申请级：`application_id + source_revision_id` 匹配、`status='approved'`。
   - 企业级：`supplier_application.enterprise_authorization_id` 必须非空且指向该企业一条 `status='approved'`、有效期覆盖审批日的授权；不自动挑选。
   - 判定规则：`supplier_application.enterprise_authorization_id` 非空 → 只用该企业级授权；为空 → 只用申请级。两者都存在 approved 记录时，按该字段择一，另一条不参与本次授予并写审计说明。
   - 两者都必须：有效期覆盖审批日、材料 verified+clean 且版本/哈希匹配、acting account 被授权覆盖。
   - **锁定所选 authorization 行 `FOR SHARE`**，再进入 verification 锁；并发 revoke/expire 必须等待，若已转非 approved 则 409 回滚。
4. 校验 scope→role 映射；未覆盖 → 409，不降级。
5. 锁定并校验自然人核验（`FOR SHARE`，先于企业锁）：`status='verified'`、`valid_until >= current_date` 且 `>= authorization.valid_until`、`superseded_by_id IS NULL`、未被撤销/过期；法人路径要求 `person_account_id = representative_account_id`；代理/签署人路径要求账号绑定或 verified 授权书 + 签署人核验；document 路径校验文件版本未 superseded、`scan_status='clean'` 且 sha256 匹配；official_registry 路径校验 `evidence_captured_at` 可回溯。任一失败 → 409/补充材料。
6. 解析/创建企业身份（§5.2）；冲突/重复 → 409/disputed。解析后校验企业级授权的 `enterprise_id` 与解析企业一致，不一致 409 回滚（N-14）。
7. 按 D5 创建/关联 factory/facility/relation；`existing_factory` 必须满足 D3 approved claim（当前 claim 无 API，Q 未决，不得默认闭环）。
8. 首授/追加 Owner 规则（§6.2）；写 membership + events；申请级授权回填 `enterprise_id` 仅作溯源（不得被其他申请复用）。Owner 授予函数必须重复步骤 5 的核验检查，不得只依赖审批快照。
9. Admission：
   - 新企业/新工厂：插入 admission（`source_revision_id` + `authorization_id`）；`23505` → 409 返回已有 id。
   - `existing_factory` 且 `(enterprise, factory)` 已有 active admission：**复用**，不重复插入；复用前校验其 `authorization_id` 仍 approved+有效；若已失效但本次审批授权有效，则在同一事务内把 `authorization_id` 重绑到本次授权并写 event/audit；两者都无效 → 409。写 `application_admission_reuse` 与审计，并仍完整校验 scope/证据。
   - `existing_factory` 且无 active admission：按 D5/claim 规则插入或 409，不得静默跳过。
10. 更新 approved + review event + audit + outbox；任一失败全回滚。

### 7.4 幂等、兜底与历史例外

- 幂等键 `(application_id, current_revision_no)`；admission 唯一 `(application_id, source_revision_id)`；重复 approve 409。
- 禁止 `ON CONFLICT DO NOTHING` 伪装成功。
- 受控函数 `nomi_approve_supplier_admission(...)`（SECURITY DEFINER，owner=迁移角色，固定 `search_path`，无动态 SQL，输入白名单）。
- deferred trigger：仅在申请从非 approved 转为 approved 时触发，要求存在匹配 admission（`admission.application_id = application.id`）**或** `application_admission_reuse` 记录；否则 `admission_closure_exception` 中有人工确认记录。例外表：

```sql
CREATE TABLE admission_closure_exception (
  application_id uuid PRIMARY KEY REFERENCES supplier_application(id),
  reason text NOT NULL,
  approved_by_account_id uuid NOT NULL REFERENCES user_account(id),
  approved_at timestamptz NOT NULL DEFAULT now(),
  migration_id varchar(80) NOT NULL,
  expires_at timestamptz
);
```

- 例外只能由 maintenance 受控函数写入并审计；不得无条件放宽全部历史（D-18）。

### 7.5 Outbox（D-12）

- 审批事务内写 `admission_outbox`；提交后由后台投递（通知/索引）。
- 投递至少一次 + 消费幂等；失败重试上限、指数退避、死信状态与告警；崩溃后可扫描 pending 重投。
- 不得在事务内做外部调用。

```sql
CREATE TABLE admission_outbox (
  id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
  event_type varchar(64) NOT NULL,
  aggregate_id uuid NOT NULL,
  payload jsonb NOT NULL,
  status varchar(16) NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending','delivered','dead')),
  attempts integer NOT NULL DEFAULT 0,
  next_attempt_at timestamptz NOT NULL DEFAULT now(),
  last_error text,
  created_at timestamptz NOT NULL DEFAULT now(),
  delivered_at timestamptz
);

CREATE INDEX ix_admission_outbox_pending
  ON admission_outbox (next_attempt_at) WHERE status = 'pending';
```

---

## 8. Admission 完整性与历史数据（提案）

### 8.1 字段与约束

见 §3.5。补充：

- `source_revision_id` 新行强制非空；历史行 NULL 允许更新其他字段，但不得把 NULL 当新写入。
- `authorization_id` 新行强制非空并与审批选择一致；历史 NULL 行在回填前按 legacy 处理，不得参与自动撤销联动。
- 状态 active/suspended/expired/revoked；变更写 `supplier_admission_event`。
- active 唯一索引允许 revoked/expired 后重新准入；旧索引按 D-17 顺序切换。

### 8.2 历史 approved 无 admission

```sql
SELECT a.id, a.application_kind, a.enterprise_id, a.target_factory_profile_id,
       a.current_revision_no, a.decided_at
FROM supplier_application a
WHERE a.status='approved'
  AND NOT EXISTS (SELECT 1 FROM supplier_admission d WHERE d.application_id=a.id)
  AND NOT EXISTS (SELECT 1 FROM application_admission_reuse r WHERE r.application_id=a.id)
ORDER BY a.decided_at, a.id;
```

- 输出清单逐条人工确认；不自动创建 Owner、不猜测主体。
- 回填走同一受控函数；幂等键 `(application_id, source_revision_id, factory_profile_id)`；历史行必须补 `authorization_id`，无法定位合法授权时不得回填，转人工裁决。
- 回填前备份/只读快照；报告归档。

---

## 9. 权限、受控写入口与审计（提案）

### 9.1 DB 角色

| 角色 | 能力 | 准入关键表 |
|---|---|---|
| `nomi_migration` | DDL/迁移/函数 owner | 全部；仅迁移窗口 |
| `nomi_runtime` | API | 无直接 DML：enterprise、enterprise_registration_identity、enterprise_authorization*、authorization_*、natural_person_verification、natural_person_verification_event、supplier_application、supplier_application_revision、supplier_application_event、supplier_admission、supplier_admission_event、application_admission_reuse、application_conflict、enterprise_membership、admission_closure_exception、admission_outbox；仅 EXECUTE 受控函数 + 必要 SELECT |
| `nomi_maintenance` | 到期/撤销/历史回填 | 仅经受控函数；强制审计 |
| `nomi_readonly` | 监控/报表 | 脱敏视图 SELECT |

```sql
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON
  enterprise, enterprise_registration_identity,
  enterprise_authorization, authorization_scope, authorization_document,
  authorization_event, natural_person_verification, natural_person_verification_event,
  supplier_admission, supplier_admission_event,
  supplier_application, supplier_application_revision, supplier_application_event,
  application_admission_reuse, application_conflict,
  enterprise_membership, admission_closure_exception, admission_outbox
FROM PUBLIC, nomi_runtime, nomi_maintenance;

-- authorization_scope_role_map：ACL 是授权语义的一部分，写权限只属 migration
REVOKE ALL ON authorization_scope_role_map FROM PUBLIC;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON authorization_scope_role_map
  FROM nomi_runtime, nomi_maintenance;
GRANT SELECT ON authorization_scope_role_map
  TO nomi_runtime, nomi_maintenance, nomi_readonly;
GRANT SELECT, INSERT, UPDATE, DELETE ON authorization_scope_role_map
  TO nomi_migration;

-- append-only 事件表：INSERT 只能发生在 SECURITY DEFINER 受控函数内
REVOKE ALL ON
  enterprise_membership_event, authorization_event,
  natural_person_verification_event, supplier_admission_event,
  supplier_application_event, platform_audit_event
FROM PUBLIC;
REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON
  enterprise_membership_event, authorization_event,
  natural_person_verification_event, supplier_admission_event,
  supplier_application_event, platform_audit_event
FROM nomi_runtime, nomi_maintenance;
GRANT SELECT ON
  enterprise_membership_event, authorization_event,
  natural_person_verification_event, supplier_admission_event,
  supplier_application_event, platform_audit_event
TO nomi_runtime, nomi_maintenance, nomi_readonly;

-- 建表权限只给 migration；运行期角色不得建表（N-18）
REVOKE CREATE ON SCHEMA public FROM PUBLIC, nomi_runtime, nomi_maintenance, nomi_readonly;
GRANT CREATE ON SCHEMA public TO nomi_migration;

-- 默认权限覆盖所有可能建表的角色；不只 migration（N-18）
ALTER DEFAULT PRIVILEGES FOR ROLE nomi_migration IN SCHEMA public
  REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON TABLES
  FROM PUBLIC, nomi_runtime, nomi_maintenance;
ALTER DEFAULT PRIVILEGES FOR ROLE nomi_runtime IN SCHEMA public
  REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON TABLES
  FROM PUBLIC, nomi_runtime, nomi_maintenance;
ALTER DEFAULT PRIVILEGES FOR ROLE nomi_maintenance IN SCHEMA public
  REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON TABLES
  FROM PUBLIC, nomi_runtime, nomi_maintenance;
ALTER DEFAULT PRIVILEGES FOR ROLE nomi_readonly IN SCHEMA public
  REVOKE INSERT, UPDATE, DELETE, TRUNCATE ON TABLES
  FROM PUBLIC, nomi_runtime, nomi_maintenance;
```

| 表 | `nomi_migration` | `nomi_runtime` | `nomi_maintenance` | `nomi_readonly` | `PUBLIC` |
|---|---|---|---|---|---|
| `authorization_scope_role_map` | SELECT/INSERT/UPDATE/DELETE（仅迁移窗口） | SELECT | SELECT | SELECT | 无 |
| `enterprise_membership_event`、`authorization_event`、`natural_person_verification_event`、`supplier_admission_event`、`supplier_application_event`、`platform_audit_event` | SELECT；INSERT 仅经受控函数（函数 owner） | SELECT | SELECT | SELECT | 无 |

- 映射表是授权语义的一部分：runtime 只读用于审批校验 scope→role，maintenance 只读用于审计/联动；**任何运行期角色都不能写**，也没有对应受控写函数，唯一写入口是迁移。
- 撤销必须显式覆盖既有 schema-wide/default grants；`grant_runtime_role.sql:10-12` 的 `ALL TABLES` 改为逐表清单，新表默认不授权。
- 迁移顺序：先完成所有 GRANT，再对敏感表逐表 REVOKE；或在移除 `ALL TABLES` 后只做逐表 GRANT。任何后续 `GRANT ... ON ALL TABLES` 都必须重新执行本节的 REVOKE，否则视为迁移失败。
- append-only 事件表 INSERT 只能发生在 §9.2 受控函数内部；runtime/maintenance 无 INSERT。迁移回填或 legacy `platform_audit_event` 直写必须在 D3 前收敛；例外需白名单与审计，不得新增直写路径。
- 默认权限不只覆盖 `nomi_migration`：Gate 2 必须枚举 `pg_roles` 中所有 CREATEROLE/SUPERUSER 及实际建表角色，以及 `pg_default_acl` 的 `defaclrole`；任何角色创建的新表若默认授予 PUBLIC/runtime/maintenance 写权限即失败。运行期角色不得拥有 schema `CREATE`。
- Gate 2 必须对敏感表清单（枚举，不硬编码单表）执行 catalog 断言（非生产）：
  ```sql
  SELECT r.rolname, c.relname, p.privilege,
         has_table_privilege(r.rolname, c.oid, p.privilege)
    FROM pg_class c
    JOIN pg_roles r ON r.rolname IN ('nomi_runtime','nomi_maintenance')
   CROSS JOIN (VALUES ('INSERT'),('UPDATE'),('DELETE'),('TRUNCATE')) p(privilege)
   WHERE c.relkind IN ('r','p')
     AND c.relnamespace = 'public'::regnamespace
     AND c.relname = ANY (ARRAY[
         'authorization_scope_role_map',
         'enterprise','enterprise_registration_identity',
         'enterprise_authorization','authorization_scope','authorization_document',
         'natural_person_verification',
         'supplier_application','supplier_application_revision',
         'supplier_admission','enterprise_membership',
         'admission_closure_exception','application_conflict',
         'application_admission_reuse','admission_outbox',
         'enterprise_membership_event','authorization_event',
         'natural_person_verification_event','supplier_admission_event',
         'supplier_application_event','platform_audit_event']);
  -- 期望全部 false；PUBLIC 通过 aclexplode(COALESCE(c.relacl, acldefault('r', c.relowner))) 检查
  ```
  同时对 `pg_default_acl` 全量断言；出现意外写授权即 CI 失败。
- 第一组核心表中 `nomi_runtime` 与 `nomi_maintenance` 均无 INSERT/UPDATE/DELETE/TRUNCATE；runtime 仅经 §9.2 受控函数写入，maintenance 仅 EXECUTE 过期/回填函数。PUBLIC 同样无写权限。
- 迁移期内，`supplier_application` 的既有 API 直写可保留为受控例外（feature flag + 审计），D3 切换受控函数后撤销；例外范围不得扩大到其它敏感表。
- 敏感列（normalized 列、status 等）列级 REVOKE，防止绕过受控函数。
- RLS/列 ACL 作为强制第二道防线（D-26）：企业域表 `ENABLE` + `FORCE ROW LEVEL SECURITY`，策略以 `enterprise_id` 为租户键；受控 SECURITY DEFINER 函数在完成成员/角色校验后设置 `nomi.actor_id`/`nomi.enterprise_id` GUC 再读写，或使用 owner 绕过并配合列级 ACL。策略与函数必须成对评审，避免“函数绕过 RLS”变成新缺口。

### 9.2 受控写入口完整清单（D-04）

| 函数 | 可写表 | 关键校验 | 调用角色 | 审计 |
|---|---|---|---|---|
| `nomi_create_enterprise_identity` | enterprise, identity | 复合键、E3+、唯一冲突 409 | runtime（经审批函数） | ✓ |
| `nomi_submit_supplier_application` | supplier_application, revision, application_event, audit | 申请人/成员、步骤完整、身份冲突检查；`(application_id, revision_no, 'submit')` 幂等 | runtime | ✓ |
| `nomi_withdraw_supplier_application` | supplier_application, application_event, audit | 申请人/owner/admin、非终结状态、幂等 | runtime | ✓ |
| `nomi_close_supplier_application` | supplier_application, application_event, audit | approved 后由平台 decider/ops 关闭；幂等 | runtime/platform | ✓ |
| `nomi_review_supplier_application` | supplier_application, application_event, audit | 平台 reviewer 执行 reject/supplement/dispute；reviewer≠申请人；幂等 | runtime/platform | ✓ |
| `nomi_create_natural_person_verification` | natural_person_verification, verification_event | 申请人/代理人、文件版本/哈希、证件号哈希唯一 | runtime | ✓ |
| `nomi_submit_natural_person_verification` | natural_person_verification, verification_event | pending→submitted、必填证据、幂等 | runtime | ✓ |
| `nomi_decide_natural_person_verification` | natural_person_verification, verification_event | submitted→verified/rejected；`identity.verify`、reviewer≠submitter、scan clean、版本/哈希、valid_until | platform reviewer | ✓ |
| `nomi_revoke_natural_person_verification` | natural_person_verification, verification_event, enterprise_authorization | verified→revoked；`identity.revoke`、reason、关联授权 disputed | platform decider | ✓ |
| `nomi_expire_natural_person_verifications` | natural_person_verification, verification_event | verified→expired；UTC 日期、幂等、锁序 | maintenance | ✓ |
| `nomi_link_enterprise_identity` | identity | 主体一致、无冲突 | runtime | ✓ |
| `nomi_open_application_conflict` | application_conflict, supplier_application | 同键非终结申请 | runtime | ✓ |
| `nomi_resolve_application_conflict` | conflict, application | 独立裁决权限 | runtime | ✓ |
| `nomi_submit_authorization` | authorization, document | revision、材料版本/哈希 | runtime | ✓ |
| `nomi_decide_authorization` | authorization, event | reviewer/decider 分离、证据 | runtime | ✓ |
| `nomi_revoke_authorization` | authorization, event | 撤销权限、原因 | runtime | ✓ |
| `nomi_approve_supplier_admission` | 全部正式准入表 | §7 全流程 | runtime | ✓ |
| `nomi_link_application_admission_reuse` | application_admission_reuse, supplier_application | existing_factory、active admission、授权/scope 校验 | runtime（经审批函数） | ✓ |
| `nomi_grant_membership_from_authorization` | membership, event | scope→role、首授/追加 owner、step-up 标记 | runtime | ✓ |
| `nomi_suspend_membership_from_authorization` | membership, event | 授权关联、last-owner 锁内复核 | maintenance | ✓ |
| `nomi_transfer_owner` | membership, event | 现有 owner、授权、step-up | runtime | ✓ |
| `nomi_recover_owner` | membership, enterprise | 重新核验、recovery_required 清除 | runtime/平台 | ✓ |
| `nomi_record_admission_status` | admission, admission_event | 状态机、授权联动 | maintenance | ✓ |
| `nomi_expire_authorizations` | authorization, membership, admission | 幂等、锁序、last-owner | maintenance | ✓ |

- 未列入清单的写路径默认禁止；runtime 不拥有表级 DML。
- `authorization_scope_role_map` 没有受控写函数：它是迁移种子/授权语义表，仅 `nomi_migration` 在迁移窗口写入；runtime/maintenance 只有 SELECT（§9.1 ACL）。
- SECURITY DEFINER 要求：owner 为迁移角色、固定 `search_path`、无动态 SQL、入参白名单、错误不泄漏内部信息。
- 核验命令白名单：`create`/`submit`/`verify`/`reject`/`revoke`/`expire`/`supersede`；`supersede` 由“新建记录 + 旧记录 revoke(reason=superseded)”组合完成；未知动作或非法状态跳转一律拒绝。幂等键 `(verification_id, action, request_id)`；重复调用返回当前状态或 409，不得重复写事件。
- 核验职责分离：提交人不得裁决自己的记录；`verify` 需 `identity.verify`，`revoke` 需 `identity.revoke` 且与核验人分离；紧急单人操作需第二人复核并单独审计。

### 9.3 平台/企业角色矩阵

| 动作 | 申请人 | owner | admin | reviewer | decider | access manager |
|---|---|---|---|---|---|---|
| 提交/修改申请 | ✓ | ✓ | ✓ | — | — | — |
| 创建/提交自然人核验 | ✓（本人/代理人） | ✓（按 scope） | ✓（按 scope） | — | — | — |
| 核验决定（verify/reject） | — | — | — | ✓（`identity.verify`） | — | — |
| 撤销自然人核验 | — | — | — | — | ✓（`identity.revoke`，与核验人分离） | — |
| 审核材料 | — | — | — | ✓ | — | — |
| 批准/拒绝 | — | — | — | — | ✓ | — |
| 首授 Owner | — | — | — | — | ✓+复核+step-up | — |
| 追加/转移 Owner | — | ✓+step-up | — | — | ✓+证据 | — |
| 平台角色管理 | — | — | — | — | — | ✓ |
| 读取授权材料 | 本人 | ✓（按 scope） | ✓（按 scope） | ✓（专用权限） | ✓（专用权限） | — |

- 申请人不得审核/裁决自己的申请；reviewer 与 decider 建议强制分离；access manager 不参与准入审批。
- 新增平台权限 `identity.verify`（reviewer）与 `identity.revoke`（decider，且与核验人分离）；二者必须与 `platform_permissions` 的 DB 化授权和过期检查一致。

### 9.4 审计

- append-only：`platform_audit_event`、`enterprise_membership_event`、`authorization_event`、`natural_person_verification_event`、`supplier_application_event`、`supplier_admission_event` 均加拒改触发器并 REVOKE UPDATE/DELETE（D-16）。
- 字段：actor、actor_type、action、resource_id、outcome、request_id、metadata（仅 id/sha256/原因；禁止证件号、文件内容、个人联系方式）。
- 审计写入与业务事务同提交；审计失败 → 业务回滚。

---

## 10. 授权到期/撤销联动（提案）

### 10.1 任务与顺序

- `nomi_maintenance` 调用 `nomi_expire_authorizations`；UTC 日期边界：`valid_until` 当日有效，次日起过期（D-21）。
- 每个授权事务按 §7.1 规范锁序：锁 authorization →（如有关联且需复核）锁 verification → 锁 enterprise → 复核 last-owner → 更新 authorization 状态与 event → 暂停/收回引用同一授权的 membership 与 event → 按 `supplier_admission.authorization_id` 更新依赖 admission 状态（suspended/expired/revoked）与 event → 目录读取基于 effective admission 立即生效。
- 历史 admission（`authorization_id IS NULL`）不参与自动联动，列入回填清单；回填前按 legacy 处理并在运营报告标注。
- 同步联动优先于最终一致；若拆 outbox，读取路径必须实时校验授权有效性，禁止只依赖异步状态。
- 幂等键 `(authorization_id, target_id, event_type)`；状态条件更新；重试安全（D-22）。
- 失败：整事务回滚、告警、死信；不得部分撤销。

### 10.2 最后 Owner 并发保护（D-05）

- 必须在 `enterprise FOR UPDATE` 行锁内重新计数 active owner（不是事务外预检）。
- 若本次撤销会使 active owner 数降为 0：不做任何 membership 撤销；置 `enterprise.recovery_required=true`；写高优先级审计与告警；等待人工重新核验。
- 并发双撤测试：两事务分别撤不同 owner，必须一个成功、一个检测到会归零并退出，最终至少一个 owner。

### 10.3 通知与恢复

- 到期前 30/7/1 天提醒 owner 与平台运营。
- 恢复必须重新提交授权材料并审核；禁止仅凭邮箱/手机号找回。
- admission 状态与目录可见性由 effective admission 读取决定：存在 `admission_status='active'` 且其 `authorization_id` 对应授权 `status='approved'`、`current_date BETWEEN valid_from AND valid_until`。历史 `authorization_id IS NULL` 的 admission 在回填前按 legacy 放行并列入风险清单，不得视为已闭环。

### 10.4 自然人核验记录失效（N-7）

- `expired`：UTC 次日起由 `nomi_expire_natural_person_verifications` 标记；幂等，写事件。过期后不得用于新审批、续期或 Owner 授予；既有授权若已超出核验有效期，按授权失效流程处理。
- `revoked`：平台 decider 经 `nomi_revoke_natural_person_verification` 执行，必须填原因；按 §7.1 先按 `id` 升序锁引用该记录的 `enterprise_authorization`（置 `disputed`），再锁 verification 并置 `revoked`，然后联动 enterprise/membership/admission；冻结新授予，等待人工复核；不自动删除成员/准入，按复核结论走 §10.1。
- `superseded`：重新核验时旧记录置 `revoked`（原因 `superseded`）并写 `superseded_by_id`；同一证件唯一索引保证同一时刻只有一条有效绑定。
- 审批、Owner 授予、授权续期必须实时复核 `status/valid_until/superseded/账号绑定/文件版本与 hash`；不得只信任历史快照。

---

## 11. 迁移、兼容与回滚（提案）

| 阶段 | 内容 | 回滚 |
|---|---|---|
| D0 | 只读盘点：approved 无 admission、身份缺失、runtime 权限 | 无写入 |
| D1 | 新增表/列（可空、兼容）；不切换审批 | 删除新增对象（按环境策略） |
| D2 | 授权/身份证据回填（人工确认）；启用录入 | 功能开关停用；保留数据 |
| D3 | 受控函数 + runtime 撤权 + 审批切换（feature flag） | 恢复旧授权（审计）；函数保留 |
| D4 | approved⇒admission 触发器（仅状态转入；例外表） | 禁用触发器；不删历史 |
| D5 | 历史 dry-run 回填（人工确认、幂等） | 停止回填；不删已确认行 |

- **索引切换（D-17）：** 先建 active 谓词新索引 → 校验无重复 → 删除/改旧唯一索引；窗口期内禁止审批写入，或使用兼容触发器；演练脚本必须覆盖 revoked 后重新准入。
- **历史例外（D-18）：** 例外表由 maintenance 受控函数写入；触发器只放行有例外记录的历史申请；不得全局关闭。
- **回滚可见性（D-19）：** 回滚到旧审批路径时，审批入口 503/维护模式；不得出现新的 approved 无 admission；读取以 effective admission 为准。
- **RPO/RTO（D-24）：** 建议 RPO ≤ 15 分钟、RTO ≤ 4 小时（待运维确认）；备份/恢复演练纳入 Gate 2。
- 迁移脚本仅设计；执行须独立 Draft PR + PG16 隔离演练 + 备份/恢复证据。

---

## 12. 威胁模型（提案）

| ID | 威胁 | 缓解 | 测试 |
|---|---|---|---|
| T1 | 首个申请人劫持 Owner | 首授规则、自然人核验、step-up、独立复核 | A-04/A-05 |
| T2 | 重复企业 | 复合身份键、DB 规范化、唯一索引、23505→409 | A-02/A-03 |
| T3 | 伪造/过期授权 | 文件版本/哈希绑定、核验记录、有效期、联动 | A-10/A-14 |
| T4 | 审批重放/并发 | 行锁、幂等键、admission 唯一、409 | A-08/A-09 |
| T5 | 跨租户访问 | active membership + 资源 enterprise_id | A-18 |
| T6 | 授权材料泄漏 | 私有存储、专用权限、审计、PII 最小化 | A-14 |
| T7 | runtime 直写 | 撤权、受控函数、RLS/列 ACL | A-13 |
| T8 | Owner 恢复被邮箱接管 | 重新核验、step-up、人工 | A-11 |
| T9 | 冲突申请先到先得 | 冲突冻结、人工裁决 | A-12 |
| T10 | 审计篡改 | append-only 触发器、最小权限 | A-17 |
| T11 | 授权 A + scope B 拼接 | 复合 FK + CHECK | A-19 |
| T12 | 并发双建企业 | 唯一索引含 pending/verified/disputed | A-02 |
| T13 | 授权失效后 admission 仍 active | 联动任务 + effective admission | A-10 |
| T14 | 最后 Owner 并发双撤 | enterprise 行锁内复核 | A-20 |

---

## 13. 测试矩阵（提案，NOT RUN）

| ID | 级别 | 场景 | 期望 | 类型 |
|---|---|---|---|---|
| A-01 | P0 | CN USCC 校验位错误 | 422，不写申请 | API |
| A-02 | P0 | 两申请同复合身份并发提交/审批 | 一个成功/一个 409 或 disputed，无重复企业 | PG16 并发 |
| A-03 | P0 | 审批时身份已存在且主体不一致 | 409/争议，不覆盖 | API/DB |
| A-04 | P0 | 代办授权 scope=admin 申请 owner | 拒绝 owner，按 scope 授 admin | API |
| A-05 | P0 | 法人核验绑定账号后首授 owner | 允许；授权/核验/step-up 审计齐全 | API |
| A-06 | P0 | 审批成功 | enterprise/identity/admission/membership/audit 同事务 | PG16 |
| A-07 | P0 | 审批中途失败 | 全回滚，仍 under_review | 故障注入 |
| A-08 | P0 | 重复 approve | 409，admission 仍 1 条 | API |
| A-09 | P0 | 两会话并发 approve | 一成功一 409 | 并发 |
| A-10 | P1 | 授权过期任务 | authorization=expired，admission 非 active，membership 暂停/收回，审计 | 任务 |
| A-11 | P1 | 撤销会移除最后 Owner | 不自动移除；recovery_required；告警 | 任务/API |
| A-12 | P1 | 冲突冻结期间 approve | 409，无写入 | API |
| A-13 | P1 | runtime 直接 INSERT admission/membership | 42501 | DB grant |
| A-14 | P1 | 未 clean/未 verified/无专用权限下载授权材料 | 404/403 | API |
| A-15 | P1 | approved 无 admission 历史盘点与回填 | 清单准确、dry-run 幂等、例外表受控 | SQL/PG16 |
| A-16 | P1 | admin 越权改 owner | 403，无写入 | API |
| A-17 | P2 | 审计表 UPDATE/DELETE | 触发器拒绝 | DB |
| A-18 | P2 | 跨企业资源 id 猜测 | 404/403 | API |
| A-19 | P0 | membership 用授权 A + scope B 拼接 | DB 复合 FK 拒绝 | PG16 |
| A-20 | P1 | 并发撤销两个 owner | 至少保留一个 owner；失败方 recovery_required | PG16 并发 |
| A-21 | P1 | 申请引用企业级授权且同时存在申请级 approved | 只用企业级；不重复授予；审计记录被忽略的申请级 | API |
| A-22 | P1 | 材料换版后旧版本审批 | 拒绝旧版本/旧哈希 | API |
| A-23 | P2 | DB 规范化全角/空格变体 | 命中同一唯一键 | PG16 |
| A-24 | P2 | outbox 投递前崩溃 | 重投幂等，死信告警 | 任务 |
| A-25 | P1 | 企业级授权续期重叠 | 新旧并存；旧授权到期只暂停引用它的 admission，新授权下 admission 保持 active | 任务/PG16 |
| A-26 | P1 | existing_factory 复用 active admission | 不重复插入；写 reuse 关联与审计；仍校验授权/scope | API |
| A-27 | P1 | 撤销授权 A，同时存在引用 B 的 admission | 仅 A 关联的 admission 暂停；B 关联不受影响 | 任务/PG16 |
| A-28 | P2 | draft 授权未附法人核验 | draft 允许；submit/approve 拒绝 | API |
| A-29 | P2 | 新 admission 缺 authorization_id | DB 触发器拒绝 | PG16 |
| A-30 | P1 | 核验记录 valid_until 已过，审批/Owner 授予 | 409，无写入 | API/PG16 |
| A-31 | P1 | 核验记录 revoked，审批/Owner 授予 | 409；关联 authorization=disputed；事件/审计 | API/PG16 |
| A-32 | P1 | 法人核验 person_account_id 与 representative_account_id 不一致 | 409 | API |
| A-33 | P1 | 核验文件版本被 superseded 或 sha256 不匹配 | 409 | API |
| A-34 | P1 | 审批与核验撤销并发 | 锁序下二者互斥；审批失败或撤销后置 disputed，无部分写入 | PG16 并发 |
| A-35 | P1 | 同一证件哈希建第二条 verified 绑定 | 唯一索引拒绝（23505） | PG16 |
| A-36 | P2 | 同一 request_id 重放 verify/revoke | 幂等返回，事件仅 1 条 | API/DB |
| A-37 | P2 | official_registry 无文件但 evidence_captured_at 为空 | verified 写入被 CHECK 拒绝 | PG16 |
| A-38 | P1 | runtime INSERT/UPDATE/DELETE `authorization_scope_role_map` | 42501；catalog 无写授权 | PG16 |
| A-39 | P1 | maintenance INSERT/UPDATE/DELETE `authorization_scope_role_map` | 42501；catalog 无写授权 | PG16 |
| A-40 | P2 | migration 在迁移窗口写入新 scope 映射 | 成功；runtime 可 SELECT；审批按新映射授角色 | PG16 |
| A-41 | P2 | 新建表或默认权限意外授予 runtime/maintenance 写 | CI catalog/default ACL 断言失败 | CI/PG16 |
| A-42 | P2 | PUBLIC 对 `authorization_scope_role_map` 的任何权限 | 全部撤销；PUBLIC 查询/写入失败 | PG16 |
| A-43 | P1 | runtime/maintenance 直接 INSERT/UPDATE/DELETE 事件表 | 42501；仅受控函数可写 | PG16 |
| A-44 | P1 | 受控函数提交/撤销/关闭申请 | 恰好 1 条 application_event；状态与审计一致 | API/PG16 |
| A-45 | P1 | 直接 UPDATE 申请状态绕过受控函数 | 42501 或触发器拒绝 | PG16 |
| A-46 | P1 | 同一 request_id 重放 submit/withdraw/close | 幂等，状态不变，事件仅 1 条 | API/DB |
| A-47 | P1 | 审批与核验撤销并发 | 按 §7.1 锁序无死锁；一方等待/失败，无部分写入 | PG16 并发 |
| A-48 | P1 | 授权撤销与核验撤销并发 | 锁序一致；结果可解释，无死锁 | PG16 并发 |
| A-49 | P1 | 任意建表角色的默认 ACL 授予 runtime/maintenance 写 | Gate 2 catalog 断言失败 | PG16/CI |
| A-50 | P1 | 审批与授权 revoke/expire 并发 | 审批先 `FOR SHARE` 锁所选 authorization；撤销/过期等待；状态已变则审批 409，无部分写入 | PG16 并发 |
| A-51 | P1 | runtime TRUNCATE 核心敏感表 | 42501；catalog 无 TRUNCATE 授权 | PG16 |
| A-52 | P1 | maintenance TRUNCATE 核心敏感表 | 42501；catalog 无 TRUNCATE 授权 | PG16 |
| A-53 | P2 | 核心敏感表 catalog 全量断言 | runtime/maintenance/PUBLIC 无 INSERT/UPDATE/DELETE/TRUNCATE | PG16/CI |

现有测试可扩展：`test_workbench_members.py`、`test_enterprise_membership_application_access.py`、`test_platform_supplier_applications.py`、`test_membership_lifecycle_constraints.py`、`test_supplier_applications.py`、`test_private_local_storage.py`、`test_runtime_db_role.py`。全部使用一次性 PG16。

---

## 14. 未决产品问题（Q1–Q10，阻塞实现）

| ID | 问题 | 建议（未确认） | 风险 |
|---|---|---|---|
| Q1 | 代办是否可授 Owner | 仅显式 Owner 级授权 + decider + 独立复核 + step-up；默认 admin | 过宽导致劫持；过窄影响代办 |
| Q2 | 证据门槛 | E3 可创建/关联；E4 可选增强 | 伪造材料风险 |
| Q3 | 授权有效期 | 非空、默认 ≤12 个月；永久需单独审批标记 | 永久授权扩大滥用窗口 |
| Q4 | 重复申请 | 并发 409；已有管理关系/材料冲突 → disputed | 先到先得或误冻结 |
| Q5 | 冲突裁决主体 | 独立平台角色 + 双人复核 | 利益冲突 |
| Q6 | 历史回填确认人 | 运营逐条 + decider 复核 + 例外表 | 误归属 |
| Q7 | 材料保留期 | 业务存续期保留；删除需审计 | 合规/隐私冲突 |
| Q8 | reviewer/decider 分离 | 强制分离，紧急双人复核 | 单点滥用 |
| Q9 | 境外身份证据 | 官方注册文件 E3；必要时 E4 | 跨境核验困难 |
| Q10 | Owner 恢复方式 | 重新提交授权 + 平台人工 + step-up；禁止仅邮箱 | 账号接管 |

**Q1–Q10 均为待产品确认项，不是既定规则。** 实现前必须逐项关闭。

---

## 15. 阶段门禁与实施切片（提案）

- **Gate 0：** 本设计经 ChatGPT + 豆包复审；11 条必修主题闭合；D/N 处置矩阵完整。
- **Gate 1：** 产品确认 Q1–Q10 与实施范围。
- **Gate 2：** PG16 隔离演练：索引切换、并发、授权联动、回滚、权限恢复、RPO/RTO。
- **Gate 3：** 独立 Draft PR 实施，逐切片验收；不合并/部署未经另行批准。

切片：

1. S1（P0）身份/自然人核验/授权/冲突数据模型 + 迁移（兼容、不接审批）。
2. S2（P0）申请采集与校验、材料私有上传/审核、重复检测与冲突冻结。
3. S3（P0）受控审批函数 + admission 完整性 + 授权 scope 的初始/追加 membership（首授规则）。
4. S4（P1）到期/撤销联动 admission+membership、last-owner 锁内保护、recovery_required。
5. S5（P1）runtime 最小权限、受控函数清单、历史盘点/dry-run 回填、索引切换。
6. S6（P2）统一成员依赖、路由契约测试、PII/审计扫描、运营手册。

依赖：S1→S2→S3；S4/S5 依赖 S3；S6 并行但验收覆盖全部。

---

## 16. NOT RUN 与边界

- 未执行任何 SQL、Alembic、PG16、pytest、ruff、浏览器或 CI；未启动容器；未连接数据库/生产。
- 未修改业务代码、SQL/DDL、Alembic、测试、配置或 secrets；本文件为唯一交付物。
- “建议/建议新增”均为提案；现状事实均标注 [S]/[T]；Q1–Q10 未确认。
- 不合并、不部署、不执行生产迁移；PR #2 保持 Draft。

---

## 17. 对抗性发现处置矩阵（D-01~D-26、N-1~N-5）

> 状态：**采纳** = 已写入设计；**部分采纳** = 写入但有产品/实施前置；**不采纳** = 明确说明理由与风险。任何一项不得静默删除。

| ID | 级别 | 处置 | 设计位置/理由与残留风险 |
|---|---|---|---|
| D-01 首授 Owner 矛盾 | P1 | 采纳 | §6.2：区分 initial_owner 与追加 Owner；首授不要求现有 owner，改为证据+无冲突+step-up+独立复核 |
| D-02 失效未联动 admission | P1 | 采纳 | §3.5 `admission.authorization_id` 直连；§10.1 authorization→admission→membership 同事务联动；effective admission 读取；A-10/A-27 |
| D-03 身份初始状态/并发 | P1 | 采纳 | §3.2/§5.2：初始 verified；唯一索引含 pending/verified/disputed；23505→409；A-02 |
| D-04 受控写入口不全 | P1 | 采纳 | §9.2 全清单；未列路径默认禁止 |
| D-05 最后 Owner 并发 | P1 | 采纳 | §10.2：enterprise 行锁内复核；A-20 |
| D-06 法人身份强绑定 | P1 | 采纳 | §3.3.1：自然人核验记录 + account/文件版本/哈希绑定；未绑定降级人工 |
| D-07 境外键含 authority | P2 | 采纳 | §3.2：唯一键含 authority_normalized；空串占位 |
| D-08 DB 规范化兜底 | P2 | 采纳 | §3.2：DB 函数 + 触发器；应用不得写 normalized 列；A-23 |
| D-09 永久授权 | P2 | 部分采纳 | §3.3.2：valid_until NOT NULL；永久需 Q3 产品决策与显式审批 |
| D-10 材料换版 | P2 | 采纳 | §3.3.4/§7.3：仅当前 revision 快照且未 superseded 的版本/哈希；A-22 |
| D-11 锁序 | P2 | 采纳 | §7.1 全局锁序 + 交叉并发测试 |
| D-12 outbox 重投 | P2 | 采纳 | §7.5：至少一次、幂等消费、死信、告警；A-24 |
| D-13 SECURITY DEFINER | P2 | 采纳 | §9.2：owner/search_path/无动态 SQL/入参白名单 |
| D-14 maintenance 边界 | P2 | 采纳 | §9.2/§10：仅受控函数，强制审计 |
| D-15 材料读取权限 | P2 | 采纳 | §6.3/§9.3：专用权限 + 成员/平台双校验；A-14 |
| D-16 审计 append-only | P2 | 采纳 | §9.4：六张事件表（platform_audit_event、membership、authorization、verification、application、admission）拒改 + REVOKE；A-17 |
| D-17 索引切换窗口 | P2 | 采纳 | §11：先建新索引→校验→删/改旧索引；窗口禁写；演练 |
| D-18 历史例外治理 | P2 | 采纳 | §7.4/§11：例外表 + maintenance 受控函数；禁止全局放宽 |
| D-19 回滚可见性 | P2 | 采纳 | §11：回滚时审批 503；effective admission 读取；不产生新 approved 无 admission |
| D-20 constraints 结构化 | P3 | 部分采纳 | §3.3.3：首期白名单 JSONB + product_category FK；完整结构留待实施 |
| D-21 时区边界 | P3 | 采纳 | §10.1：UTC，valid_until 当日有效 |
| D-22 联动幂等 | P3 | 采纳 | §10.1：幂等键 + 状态条件更新 |
| D-23 审计 PII | P3 | 采纳 | §9.4：metadata 白名单，禁止证件号/内容；扫描建议 |
| D-24 RPO/RTO | P3 | 部分采纳 | §11：建议 RPO≤15m/RTO≤4h，待运维确认 |
| D-25 claim API 依赖 | P3 | 采纳 | §7.3：明确 existing_factory 依赖 approved claim，当前无 API，不得默认闭环 |
| D-26 RLS/列 ACL | P3 | 采纳 | §9.1：强制第二道防线 |
| N-1 跨 revision 授权复用 | P2 | 采纳 | §3.3.2：申请级绑定 revision，新 revision 需重新核验；企业级可复用 |
| N-2 scope 复合 FK | P2 | 采纳 | §3.3.3/§3.6：scope `(id, authorization_id)` + membership 复合 FK |
| N-3 editor 审批边界 | P3 | 采纳 | §7.3：editor 仅 scope 明确覆盖时可提交；审批只能平台 decider |
| N-4 source_revision_id DB 非空 | P2 | 采纳 | §3.5：BEFORE INSERT 强制非空；历史行例外 |
| N-5 PR 元数据漂移 | P3 | 采纳 | 本次修订更新 PR body 的 HEAD/行数/blob |
| N-6 核验记录无受控写入口 | P2 | 采纳 | §3.3.1 事件表 + §9.2 五个受控函数（创建/提交/核验决定/撤销/过期）+ 命令白名单/角色分离/幂等；A-36 |
| N-7 审批未复核核验时效/撤销 | P2 | 采纳 | §3.3.1 `valid_until NOT NULL`、`revoked/superseded`；§7.3 step5 同事务锁内校验；§10.4；A-30~A-34 |
| N-8 证件跨账号唯一绑定 | P3 | 采纳 | §3.3.1 `identity_document_number_hash` + 唯一索引（pending/submitted/verified）；A-35 |
| N-9 authority 规范化/映射写权限 | P3 | 采纳 | §3.2 统一规范化函数；§3.3.3/§9.1 映射表仅 migration 写，显式撤销 PUBLIC/runtime/maintenance 的 INSERT/UPDATE/DELETE/TRUNCATE，保留 SELECT；默认权限治理 + catalog 断言；A-38~A-42 |
| N-10 申请级回填企业 id 复用 | P3 | 采纳 | §3.3.2/§7.3：回填仅溯源，不改变级别、不得被其他申请复用 |
| N-11 索引/并发/权限 [NV] | 观察 | 记录 | §16/§18：Gate 2 PG16 隔离演练，设计闭合不等于运行验证 |
| N-12 核验变更无独立审计 | P2 | 采纳 | §3.3.1 `natural_person_verification_event` append-only；§9.4 |
| N-13 official_registry 证据不可回溯 | P3 | 部分采纳 | §3.3.1 `evidence_captured_at` 必填 + 可选 `evidence_sha256`；无文件版本，靠引用与时间点回溯 |
| N-14 企业级授权企业错配 | P3 | 采纳 | §3.3.2/§7.3 step6：解析企业后校验 `authorization.enterprise_id`，不一致 409 |
| N-15 事件表 INSERT 权限 | P3 | 采纳 | §9.1 append-only ACL：PUBLIC/runtime/maintenance 无写权限，INSERT 仅在受控函数内；A-43/A-44 |
| N-16 申请状态受控入口 | P3 | 采纳 | §3.4 `supplier_application_event`；§9.2 submit/withdraw/close/review 四个受控函数；A-44~A-46 |
| N-17 锁序统一 | P3 | 采纳 | §7.1 逐任务锁序表（含是否锁 verification）；§10.1/§10.4 对齐；A-47/A-48 |
| N-18 默认 ACL 全角色 | P3 | 采纳 | §9.1 撤销运行期 schema CREATE；默认权限覆盖 migration/runtime/maintenance/readonly；Gate 2 枚举所有建表角色与敏感表；A-49 |
| N-19 pepper/多证件策略 | 观察 | 未关闭 | §3.3.1 增加 `hash_version` 与轮换/撤销决策记录；多证件、碰撞与人工复核仍待产品/安全决策，本轮不宣称闭合 |

---

## 18. Gate 0 十一项关闭矩阵（自检）

| # | 主题 | 设计关闭点 |
|---|---|---|
| 1 | 授权/scope 复合绑定 | §3.3.3 `(id, authorization_id)` 唯一键；§3.6 membership 复合 FK + CHECK；A-19 |
| 2 | 法人/被授权人身份与文件版本绑定 | §3.3.1 自然人核验记录（account、文件版本、sha256、核验人/依据/时间、valid_until、revoked/superseded、证件哈希唯一）；§3.3.2 引用；§7.3 同事务校验；§9.2 五个受控函数 |
| 3 | 企业级/申请级授权统一 | §3.3.2 `authorization_level` + CHECK + 申请级唯一；企业级允许多条 approved 但申请必须显式引用；§7.3 二选一 |
| 4 | admission/revision/application 复合 FK | §3.5 `(source_revision_id, application_id)` FK + `authorization_id` 直连 + current revision 校验；§7.4 触发器 |
| 5 | 统一复合企业身份键 | §3.2 `(type,country,authority_normalized,value)`；§3.4 冲突键同构；DB 规范化 |
| 6 | scope→role 强制映射 | §3.3.3 映射表复合 FK；§6.1 字典；首授规则 §6.2 |
| 7 | 新企业首次 Owner 安全授予 | §6.2(1)：initial_owner 不要求现有 owner，要求证据+无冲突+step-up+独立复核；§7.3 |
| 8 | 授权撤销/过期与 admission 联动 | §3.5 `supplier_admission.authorization_id` 直连；§10.1 同事务 admission+membership；effective admission；A-10/A-25/A-27 |
| 9 | pending 身份并发唯一 | §3.2 唯一索引含 pending/verified/disputed；§5.2 初始 verified、23505→409；A-02 |
| 10 | 准入域受控写入口清单 | §9.2 24 个函数 + 默认禁止 + 撤权清单 |
| 11 | 最后 Owner 并发锁保护 | §10.2 enterprise 行锁内复核；recovery_required；A-20 |

**自检声明：** 以上为设计层面的关闭点，不等于运行时验证；PG16 索引/并发/触发器/权限行为均 [NV]，需 Gate 2 隔离演练。D-09/D-20/D-24/N-13 为部分采纳，N-19 未关闭，理由见 §17；N-6/N-7 已在 Rev 4 关闭，N-9 已在 Rev 5 关闭，N-15~N-18 已在 Rev 6 关闭；Rev 7 已修正锁序倒置、TRUNCATE 撤权与计数口径；Q1–Q10 仍需产品确认。
