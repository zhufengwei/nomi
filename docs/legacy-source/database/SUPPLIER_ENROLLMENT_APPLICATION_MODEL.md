# 供应商入库申请与工厂认领：数据库模型设计（阶段 A）

- 项目：诺米核心供应商入库系统（仓库标识 GNB）
- 状态：阶段 A 设计稿，待业务确认；不是已冻结物理模型
- 依据：`P0_LOGICAL_DATA_MODEL.md`、`P0_SECURITY_AND_CLAIM_DECISIONS.md`、`DATABASE_COMPLETION_PLAN.md`、现有两份 SQL DDL
- 范围：区分新供应商入库、已有工厂档案认领、正式供应商准入；明确七步申请数据如何进入正式档案

## 1. 核心决策

### 1.1 三个流程必须分开

| 流程 | 解决的问题 | 通过后的结果 | 不代表什么 |
|---|---|---|---|
| 账号注册 | 谁能登录系统 | 创建登录账号 | 不证明其代表企业 |
| 新供应商入库申请（enrollment） | 企业希望成为诺米供应商 | 建立/关联企业、工厂档案，并创建正式准入关系 | 提交申请不等于入库 |
| 工厂档案认领（claim） | 申请人是否有权管理系统中已有的工厂档案 | 建立经审核的主体—工厂管理关系 | 认领通过不自动成为核心供应商 |

新入库申请和认领可以共用账号、文件存储底座、审核人员身份及审计基础设施，但不能共用一张含糊的申请主表，也不能共用同一套状态语义。

### 1.2 正式档案与申请资料隔离

- 草稿、已提交待审、补充资料中的内容属于申请域，不进入正式供应商搜索索引。
- 七步表单在申请域保存；提交时生成不可变版本快照。
- 审核通过后，在一个受控事务中将获批内容物化/关联到正式企业、工厂、产品等领域表，并创建准入关系。
- 审核拒绝、撤回或过期申请保留历史，不自动生成正式供应商档案。
- 申请人后续修改已提交资料时，必须产生新修订版本；审核员始终能看到当次审核对应的版本。

### 1.3 申请类型

首期建议只支持两种类型：
- `new_supplier`：新供应商入库，可能需要创建企业主体及一个或多个工厂档案。
- `existing_factory`：针对已存在工厂档案的供应商入库申请。申请人必须先证明其对目标工厂的管理关系；认领审核与供应商准入审核分别记录、分别作出结论。

对于 `existing_factory`，不得把“工厂认领通过”直接等同于“供应商准入通过”。两项审核可由同一审核人员连续处理，但数据库中应有独立记录与决定。

## 2. 流程边界与状态机

### 2.1 新供应商入库申请

```text
draft
  -> submitted
  -> under_review
       -> more_information_required -> submitted（新修订版本）
       -> rejected
       -> approved
  draft -> withdrawn
  submitted/under_review -> withdrawn（按规则允许）
```

建议状态：
- `draft`：企业填写中，可反复保存。
- `submitted`：已提交，提交时冻结一个 revision。
- `under_review`：审核受理中。
- `more_information_required`：需要补充；企业编辑补充后产生新 revision，再次提交。
- `approved`：准入审核通过。
- `rejected`：拒绝；保留原因与证据。
- `withdrawn`：申请人撤回。

### 2.2 已有工厂认领

认领继续沿用独立 claim 流程及既有决策中的状态：
`submitted`、`under_review`、`more_information_required`、`approved`、`rejected`、`withdrawn`、`disputed`、`revoked`。

认领必须核验：
1. 申请主体身份；
2. 申请人代表主体的权限；
3. 主体与目标工厂的拥有、运营或授权管理关系；
4. 是否存在有效认领、待审认领或争议；
5. 证明材料与申请范围是否一致。

同一工厂同一时间只能有一个有效主认领关系；共同管理必须走显式授权关系。争议期间冻结高风险变更。

### 2.3 准入结果

认领通过后仍可继续供应商准入审核。最终准入记录建议使用独立状态：
- `active`：有效供应商
- `suspended`：暂停
- `revoked`：撤销
- `expired`：到期（如未来启用有效期）

准入状态与企业主体状态、工厂档案状态、认领状态、账号状态分别维护。

## 3. 建议新增/补齐的表

以下是阶段 A 的逻辑表清单。字段是设计建议，下一阶段再逐项审定类型、索引、外键和删除策略。

### 3.1 新供应商申请域

#### `supplier_application` — 申请主表

建议字段：
- `id`：主键。
- `application_no`：全局唯一申请编号。
- `application_type`：`new_supplier` / `existing_factory`。
- `applicant_user_id`：提交人账号。
- `target_enterprise_id`：可空；指向已存在主体（如适用）。
- `target_factory_profile_id`：可空；existing_factory 必填，new_supplier 可空。
- `status`：当前申请状态。
- `current_revision_id`：当前提交审核的修订版本，可空。
- `submitted_at`、`decided_at`、`created_at`、`updated_at`。
- `withdrawn_at`、`closed_reason`：按需要记录。

约束建议：
- `application_no` 唯一。
- `existing_factory` 必须有 `target_factory_profile_id`。
- `new_supplier` 不允许仅凭申请主表直接成为正式供应商。
- 当前状态与事件历史一致；所有状态变化必须写审核/流程事件，不允许静默改状态。

#### `supplier_application_revision` — 不可变提交版本

建议字段：
- `id`、`application_id`、`revision_no`。
- `payload_schema_version`：快照结构版本。
- `step_payload`：JSONB，保存七步当次完整提交快照。
- `submitted_by`、`submitted_at`。
- `payload_checksum`：快照校验值。
- `created_at`。

约束建议：
- `(application_id, revision_no)` 唯一。
- revision 创建后禁止原位修改；补充资料必须新建 revision。
- 审核事件必须引用明确 revision。
- JSONB 仅用于申请快照，不替代正式领域表；正式入库后仍需将通过的数据写入规范化业务表。

#### `supplier_application_step` — 七步进度

建议字段：
- `id`、`application_id`。
- `step_code`：`enterprise`、`factory`、`products`、`production`、`quality`、`materials`、`submission`。
- `step_status`：`not_started`、`in_progress`、`completed`、`needs_correction`。
- `validation_result`：JSONB，保存字段校验结果/错误代码，不保存不必要的重复业务资料。
- `completed_at`、`updated_at`。

约束建议：
- `(application_id, step_code)` 唯一。
- 七步定义由系统代码/字典统一维护，客户端不能任意增加步骤。
- “完成”仅代表表单校验完成，不代表事实核验通过。

#### `supplier_application_review_event` — 审核事件

建议字段：
- `id`、`application_id`、`revision_id`。
- `action`：`submitted`、`accepted`、`request_information`、`approved`、`rejected`、`withdrawn`、`reopened`。
- `from_status`、`to_status`。
- `reviewer_user_id` / `actor_user_id`。
- `reason_code`、`reason_text`。
- `created_at`。

约束建议：
- 事件只追加，不覆盖。
- 审核决定必须绑定 revision。
- 只有具备相应后台权限的人员可执行审核决定；申请人只能执行允许的提交、补充、撤回动作。

#### `supplier_application_attachment` — 申请附件关系

建议字段：
- `id`、`application_id`、`revision_id`（可空，草稿阶段可先挂在申请上）。
- `step_code`、`attachment_type`、`storage_key`。
- `original_filename`、`mime_type`、`size_bytes`、`sha256`。
- `uploaded_by`、`uploaded_at`、`access_class`。

规则：
- 申请附件不等同于企业长期证照、企业知识库文档或 claim_attachment。
- 审核通过后，只有被批准并符合用途的附件才可复制/关联到正式企业资料；不得把所有申请附件自动公开。
- 对象存储私有，下载必须校验申请人/审核员权限并记录敏感访问审计。

### 3.2 正式供应商准入域

#### `supplier_admission` — 正式准入关系

建议字段：
- `id`、`admission_no`。
- `enterprise_id`、`factory_profile_id`。
- `source_application_id`、`source_revision_id`。
- `status`：`active`、`suspended`、`revoked`、`expired`。
- `approved_by`、`approved_at`、`effective_at`、`expires_at`。
- `suspended_at`、`revoked_at`、`decision_reason`。

约束建议：
- 正式准入必须引用已通过的申请及其 revision。
- 同一企业—工厂组合的有效准入关系应防止重复创建；唯一性范围在阶段 B 结合业务规则确定。
- 暂停/撤销保留历史记录，不物理删除。
- AI 供应商搜索只检索符合有效准入状态且披露/授权策略允许的数据。

### 3.3 工厂认领域（与入库申请分开）

逻辑模型已列出 `enterprise_claim_request`、`enterprise_claim_review`，安全决策还要求独立 `claim_attachment`。但当前 37 张 SQL 表中尚未看到这些表的物理 DDL。

建议补齐：
- `factory_claim_request`（或统一命名后沿用 `enterprise_claim_request`）：申请企业、目标工厂、申请账号、关系类型、状态、提交时间、当前审核状态。
- `factory_claim_revision`：认领申请的不可变提交版本。
- `claim_attachment`：认领专用证明附件，不依赖企业知识库权限。
- `factory_claim_review_event`：认领审核事件与决定。
- `enterprise_factory_relation`：认领批准后建立/变更的正式主体—工厂关系；保留有效期、关系类型和历史。

注意：先核对现有逻辑模型命名，不得同时创建语义重复的 `enterprise_claim_request` 和 `factory_claim_request`。阶段 B 需统一命名后再落 DDL。

## 4. 七步申请数据映射

| 步骤 | 申请阶段保存内容 | 审核通过后的正式目标 |
|---|---|---|
| 1 企业基本信息 | 国家/地区、登记机构、注册号、法定名称、企业类型、联系人、渠道、代表人、证照信息 | `enterprise`、`enterprise_business_type`、`enterprise_channel`、`enterprise_contact`、`enterprise_representative`、`enterprise_document` |
| 2 工厂信息 | 工厂名称、类型、地址、生产场所、企业与工厂关系说明 | `factory_profile`、`facility`、`enterprise_factory_relation`、`factory_profile_facility`、`enterprise_facility_relation` |
| 3 产品信息 | 产品名称、图片、型号、规格组合、MOQ、品牌、实际生产工厂 | 现有产品目录 11 张表及相关企业/工厂关系 |
| 4 设备与生产能力 | 设备类型/数量、工艺、产线、产能及口径 | 待补的设备、工艺、生产线、产能及能力声明表 |
| 5 质量与资质 | 质量控制、检测能力、认证/许可、证书信息 | 待补质量能力、资质分类/档案/主体关联及核验记录 |
| 6 现场照片及资料 | 现场拍摄记录、原图、水印图、位置/时间/拍摄人、其他证明文件 | 待补统一文件资产、现场拍照记录、照片文件关联、证据与来源关系 |
| 7 提交申请 | 申请确认、声明、授权范围、提交人确认 | `supplier_application`、`supplier_application_revision`、审核事件；通过后创建 `supplier_admission` |

申请阶段不要求先把七步内容写入正式表。申请快照先承载待审资料，审核通过时再按映射落入正式业务表，避免未审核数据污染正式供应商数据。

## 5. 与现有 37 张表的关系

当前已知：
- `001_enterprise_factory_base.sql`：26 张表，覆盖企业、品牌、工厂档案、物理场所、关系、来源/变更、代表人与企业证照版本。
- `002_product_catalog.sql`：11 张表，覆盖产品分类、产品、型号、规格、MOQ、图片及产品工厂关系。
- 合计 37 张；这是现有 SQL 的静态表数，不代表全库完成。

阶段 B 落 DDL 前必须检查：
1. 现有 SQL 的主键类型、时间字段、状态类型、命名风格与外键规则。
2. `enterprise_claim_request` 等逻辑实体是否已有其他分支/文件实现，避免重复建模。
3. 产品/工厂关系是否足以表达申请中多个工厂和多产品的关系。
4. 申请附件与企业证照版本、通用文件资产、claim_attachment 的边界。
5. 现有 enterprise/factory 关系是否需要增加来源申请、有效期和审核来源字段；优先增加独立关联/事件，不随意改写已审定表。

## 6. 权限与数据隔离要求

- 申请人只能读取/修改自己有权管理的申请；不能通过猜测 ID 访问其他企业申请。
- 审核员只能按后台授权访问分配/可处理的申请和必要附件。
- 企业 A 不得访问企业 B 的申请、附件、证照或正式私有资料。
- claim_attachment 与 supplier_application_attachment 均不因审批通过自动成为企业知识库文件。
- `operator_private` 调查笔记永远不向企业账号开放。
- 平台运营/运维权限不自动等于业务资料读取权限。
- 列表、详情、搜索、计数、导出、附件预览/下载和后台任务执行统一执行服务端授权。
- 状态变更、审核决定、附件下载、正式入库物化均需审计。
- 申请快照、审核事件、认领事件和准入历史不得静默覆盖或级联删除。

## 7. 阶段 B 前必须确认的事项

以下事项目前没有足够依据直接冻结，先标为待审：
1. 一个申请是否允许包含多个法律主体；建议首期一个申请一个主体，可关联多个工厂。
2. 一个申请是否允许分批提交多个工厂；建议首期一个申请可包含多个工厂，但每个工厂分别记录资料完整性。
3. existing_factory 类型是否要求认领先通过再进入准入审核；建议先通过认领，避免对无权管理的档案做准入决定。
4. 被拒绝申请是否允许原申请重新开启；建议保留原申请，重新提交时创建新申请或明确的新轮次，避免覆盖拒绝历史。
5. 正式供应商关系唯一性按企业、工厂还是企业—工厂组合约束；建议按企业—工厂组合建模。
6. 准入有效期与定期复核周期；首期可不设置自动到期，但保留字段设计空间。
7. 企业授权披露范围由申请流程收集，还是准入后单独授权；建议申请时记录初始披露意愿，正式数据共享仍通过独立 grant 机制授权。

## 8. 阶段 A 完成门禁

- [x] 明确账号注册、主体登记、工厂认领、供应商准入的概念边界。
- [x] 明确新供应商申请与已有工厂认领是独立流程。
- [x] 给出七步申请到正式领域表的映射。
- [x] 列出申请、修订、步骤、审核、附件、准入等建议表。
- [x] 明确未审核资料不进入正式供应商搜索。
- [ ] 用户确认第 7 节待审业务规则。
- [ ] 阶段 B 完成字段级 ER 图、DDL 与迁移设计。
- [ ] PostgreSQL 16 实际执行与隔离测试通过。

**当前结论：阶段 A 逻辑设计初稿完成，尚未冻结数据库结构；没有新增或修改任何现有 SQL 表。**
