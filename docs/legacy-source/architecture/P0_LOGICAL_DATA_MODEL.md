# GNB P0 逻辑数据模型

- 状态：逻辑模型草案，尚未转为物理数据库迁移
- 日期：2026-12-07

## 1. 建模原则

1. **企业主体与工厂场所分离**：一个企业主体可以关联多个工厂档案；一个工厂档案可以关联多个生产场所。企业主体、工厂档案和实际地址是三个独立对象。
2. **企业管理资料与运营者研究资料分离**：共享同一企业/工厂主键，但使用独立数据归属、访问范围和写入权限。
3. **能力声明可追溯**：重要字段不只保存一个最终值，还要能追溯声明来源、证据和核验状态。
4. **文件是知识资产，证据是证明关系**：文件可以属于知识库，也可以作为证据支持一个或多个能力声明。
5. **授权必须可审计**：授权对象、范围、目的、有效期、撤销时间均需留痕。
6. 第一版不实现复杂组织/员工体系，但数据库不得把企业管理员与个人登录账号混成一个实体。

## 2. 核心实体关系

```mermaid
erDiagram
  USER_ACCOUNT ||--o{ ENTERPRISE_MEMBERSHIP : joins
  ENTERPRISE ||--o{ ENTERPRISE_MEMBERSHIP : has
  ENTERPRISE ||--o{ ENTERPRISE_BUSINESS_TYPE : classified_as
  ENTERPRISE ||--o{ ENTERPRISE_CHANNEL : publishes
  ENTERPRISE ||--o{ ENTERPRISE_CONTACT : has
  ENTERPRISE ||--o{ BRAND_ENTERPRISE_RELATION : relates_to
  BRAND ||--o{ BRAND_ENTERPRISE_RELATION : linked_with
  BRAND ||--o{ BRAND_WEBSITE : publishes
  BRAND ||--o{ BRAND_TARGET_MARKET : targets
  ENTERPRISE ||--o{ ENTERPRISE_FACTORY_RELATION : manages
  FACTORY_PROFILE ||--o{ ENTERPRISE_FACTORY_RELATION : associated_with
  FACTORY_PROFILE ||--o{ FACTORY_PROFILE_FACILITY : has_site
  FACILITY ||--o{ FACTORY_PROFILE_FACILITY : belongs_to
  ENTERPRISE ||--o{ ENTERPRISE_FACILITY_RELATION : operates
  FACILITY ||--o{ ENTERPRISE_FACILITY_RELATION : operated_by
  FACILITY ||--o{ FACILITY_CONTACT : has
  FACILITY ||--o{ FACILITY_MEDIA : documents
  FACTORY_PROFILE ||--o{ PRODUCT_CAPABILITY : offers
  FACTORY_PROFILE ||--o{ MANUFACTURING_CAPABILITY : has
  MANUFACTURING_CAPABILITY ||--o{ CAPABILITY_CLAIM : asserted_as
  FACTORY_PROFILE ||--o{ KNOWLEDGE_DOCUMENT : stores
  KNOWLEDGE_DOCUMENT ||--o{ DOCUMENT_VERSION : versions
  KNOWLEDGE_DOCUMENT ||--o{ EVIDENCE_ITEM : may_support
  EVIDENCE_ITEM ||--o{ CLAIM_EVIDENCE : supports
  CAPABILITY_CLAIM ||--o{ CLAIM_EVIDENCE : evidenced_by
  FACTORY_PROFILE ||--o{ OPERATOR_RESEARCH_NOTE : privately_researched
  FACTORY_PROFILE ||--o{ SOURCE_RECORD : sourced_from
  ENTERPRISE ||--o{ DATA_SHARING_GRANT : authorizes
```

## 3. 实体清单

### 3.1 身份与企业归属

| 实体 | 用途 | 关键字段/约束 |
|---|---|---|
| user_account | 登录身份 | id、email/phone、password_hash/identity_provider、status、created_at |
| enterprise | 法律或商业主体 | id、country_code、legal_name、registration_number、registration_authority、legal_form、registered_address、status |
| enterprise_business_type | 企业业务身份（可多选） | enterprise_id、business_type |
| enterprise_channel | 企业网站/公开联系方式 | enterprise_id、channel_type（官网/独立站/社媒/电话/邮箱）、value |
| enterprise_contact | 企业联系人 | enterprise_id、contact_name、job_title、status |
| enterprise_contact_channel | 联系人联系方式 | contact_id、channel_type、channel_value |
| brand | 独立品牌档案 | id、brand_name、logo_storage_key、positioning、description、status |
| brand_enterprise_relation | 品牌与企业关系 | brand_id、enterprise_id、relation_type（所有/代理/授权/OEM 客户等） |
| brand_website | 品牌网站 | brand_id、website_type、url |
| brand_target_market | 品牌目标市场 | brand_id、country_code |
| enterprise_membership | 用户与企业关系 | user_id、enterprise_id、role、status、joined_at；唯一有效管理员约束 |
| enterprise_claim_request | 认领申请 | enterprise_id、factory_profile_id、applicant_user_id、proof_document_id、status、reviewed_by、reviewed_at、decision_reason |
| enterprise_claim_review | 认领审核历史 | request_id、action、reviewer、reason、created_at |

账号注册与企业认领分开。一个用户可在未来关联多个企业，但 MVP 可限制每个企业只有一个管理员。

### 3.2 工厂主体与场所

| 实体 | 用途 | 关键字段/约束 |
|---|---|---|
| factory_profile | 工厂情报档案 | id、enterprise_id nullable、display_name、country_code、industry_code、website、profile_status、created_by、created_at |
| facility | 物理场所 | id、facility_kind、country_code、admin_area_1、city、admin_area_2、address_line、geo、status |
| enterprise_factory_relation | 企业与工厂档案关系 | enterprise_id、factory_profile_id、relation_type、validity、status |
| factory_profile_facility | 工厂档案与物理场所关系 | factory_profile_id、facility_id、relation_type、status |
| enterprise_facility_relation | 企业与场所关系 | enterprise_id、facility_id、relation_type、validity、status |
| facility_contact / facility_contact_channel | 工厂场所联系人及联系方式 | facility_id、contact_name、channel_type、channel_value |
| facility_media | 场所图片 | facility_id、media_type、storage_key |
| factory_alias | 企业/工厂曾用名及别名 | factory_profile_id、alias、language、source_id |
| industry_category | 行业分类字典 | code、parent_code、name、scheme、version |

未注册企业可先有 factory_profile，enterprise_id 为空。企业认领通过后再关联主体，避免“必须先注册才能建档”。

### 3.3 产品与能力

| 实体 | 用途 | 关键字段/约束 |
|---|---|---|
| product | 产品/产品系列 | id、factory_profile_id、name、model、category_code、description、status |
| equipment | 设备台账 | id、factory_profile_id、name、brand、model、quantity、key_parameters |
| process | 工艺能力 | id、factory_profile_id、name、materials、process_range、tolerance、constraints |
| production_line | 产线 | id、factory_profile_id、name、line_type、configuration、shift_pattern |
| capacity_record | 产能口径 | id、factory_profile_id、product_id nullable、production_line_id nullable、metric、unit、value、period、capacity_basis、conditions |
| capability_claim | 能力声明 | id、factory_profile_id、subject_type、subject_id、claim_type、claim_value、unit、source_type、verification_status、valid_from、valid_until、created_by |
| certification | 资质证书 | id、factory_profile_id、certificate_type、certificate_number、issuer、scope、issued_at、expires_at、status |
| quality_capability | 质量/检测能力 | id、factory_profile_id、capability_type、description、standard_code、scope |

所有数值型能力必须保存单位、统计周期、计算口径和适用条件。比如“月产 10 万件”必须明确产品范围、工作日/班次假设及数据来源。

### 3.4 知识库与证据

| 实体 | 用途 | 关键字段/约束 |
|---|---|---|
| knowledge_document | 逻辑文档 | id、owner_type、owner_id、factory_profile_id、title、category、visibility、current_version_id |
| document_version | 不可变文件版本 | id、document_id、storage_key、mime_type、size_bytes、checksum、uploaded_by、uploaded_at、extracted_text_status |
| document_extraction | AI/解析提取任务及结果 | id、document_version_id、extractor_version、status、result_json、created_at、confirmed_by、confirmed_at |
| source_record | 外部/内部信息来源 | id、factory_profile_id、source_type、source_url、publisher、collected_at、collected_by、snapshot_document_version_id |
| data_source_record + typed source links | 企业/品牌/工厂资料来源 | source_type、source_url、recorded_at；通过 enterprise/brand/factory_profile/facility 专用关联表连接 |
| data_change_event | 第一维度资料变更历史 | entity_type、entity_id、action、changed_fields、actor_type、changed_at |
| evidence_item | 证据条目 | id、factory_profile_id、evidence_type、source_record_id nullable、document_version_id nullable、collected_at、collected_by、verification_status、notes |
| claim_evidence | 声明与证据关联 | claim_id、evidence_item_id、relation_type、assessment_note |
| operator_research_note | 运营者私有研究笔记 | id、factory_profile_id、note_type、content、visibility固定 operator_private、created_by、updated_at |

document_version 应不可原位覆盖；替换文件应新建版本。解析结果应绑定具体版本，避免文件变化后旧抽取结果失去上下文。

### 3.5 授权与审计

| 实体 | 用途 | 关键字段/约束 |
|---|---|---|
| data_sharing_grant | 企业授权 | id、enterprise_id、grantee_type、grantee_id、scope_json、purpose、granted_at、expires_at、revoked_at |
| visibility_policy | 资料可见策略 | resource_type、resource_id、owner_type、owner_id、visibility、policy_json |
| audit_event | 关键操作审计 | id、actor_user_id、actor_type、action、resource_type、resource_id、before_json、after_json、created_at |
| verification_event | 核验历史 | id、claim_id/evidence_item_id、verification_method、result、reviewer、evidence_refs、verified_at、expires_at |

授权和审计记录不得与业务资料放在同一更新流程中被静默覆盖。

## 4. 第一维度采集原则

- 企业资料由客户自主填写和维护；系统不以公开资料自动覆盖客户输入。
- 系统可提供国家/地区、行政区联动和地址格式辅助。产业基地候选匹配必须由企业确认后才形成正式归属。
- 企业主体、品牌、工厂档案和物理场所分别建模；企业可以关联多个品牌和全球多个生产场所。
- 企业业务类型与法律组织形式分开；企业业务类型允许多选。
- 企业官网与企业独立站分开；品牌网站独立关联到品牌。
- 第一维度 PostgreSQL 物理结构设计稿见 [001_ENTERPRISE_FACTORY_BASE.md](../database/001_ENTERPRISE_FACTORY_BASE.md) 和 [001_enterprise_factory_base.sql](../database/001_enterprise_factory_base.sql)。该 SQL 尚未执行。

## 5. 数据归属模型

### enterprise_owned
企业管理员管理的企业档案、产品、设备、工艺、产能、企业上传文件和企业提交的能力声明。

### operator_private
运营者的调查笔记、内部评估、私有采集记录及未授权内部材料。

### sourced_external
运营者从公开网页、政府公示或其他来源采集的信息。需要记录来源、采集时间、许可/使用边界；不因采集入库就变成 GNB 自有事实。

### verified_assessment
基于证据形成的核验事件和结论。核验人、核验方式、时间和证据必须明确。核验结论不能覆盖原始企业声明。

## 6. 权限矩阵（逻辑约束）

| 数据对象 | 运营者 | 企业管理员 | 未认领企业用户 |
|---|---|---|---|
| 未认领工厂档案 | 读写 | 只读公开字段/申请认领 | 只读公开字段/申请认领 |
| 企业私有资料 | 仅获授权可读；平台必要审核按最小权限 | 本企业读写 | 无权 |
| 企业公开资料 | 可读 | 本企业读写 | 可读 |
| 运营者私有笔记 | 读写 | 无权 | 无权 |
| 企业上传文件 | 按授权/必要审核可读 | 本企业读写 | 无权 |
| 核验事件 | 读写/审核 | 可读与本企业相关的披露结果 | 无权 |
| 授权记录 | 审计 | 本企业可读写授权 | 无权 |

平台管理员的技术运维权限不应自动等于业务数据浏览权限；敏感访问应审计。

## 7. 关键唯一性与完整性规则

- 企业注册号唯一性按 country_code + registration_authority + registration_number 组合约束；缺失时不能用名称强行唯一。
- 工厂档案允许未关联 enterprise；企业认领后通过明确的 claim workflow 关联。
- 一个工厂可有多个场所；一个企业可管理多个工厂。
- 企业账号访问任何企业资源都必须通过有效 membership 和 resource ownership/policy 校验。
- operator_private 资源在数据库和服务层都必须拒绝企业用户访问。
- 文件物理对象与逻辑文档分离，文件校验和用于去重/完整性检测；跨企业去重不得泄露文件存在性。
- 证据和版本采用追加历史，不能只保留最后一次状态。

## 8. 第一版物理建模建议

建议 PostgreSQL 起步，先不引入独立向量数据库：
- 关系数据：PostgreSQL
- 文件：S3 兼容对象存储或本地私有文件存储抽象
- 文本检索：PostgreSQL 全文检索
- AI 提取：后台任务，可先同步/轻量队列，任务记录必须持久化
- 语义检索：后续根据资料规模和实际检索效果再增加

物理表拆分与索引设计应在本逻辑模型评审后进行；本文件不是已执行的数据库迁移。


## 9. 第一维度补充实体：企业代表人与企业证照

### 9.1 企业代表人

新增 `enterprise_representative`：
- enterprise_id：所属企业主体。
- representative_type：法定代表人或当地登记制度对应角色、授权代表等。
- person_name、role_title：姓名与职务/角色。
- valid_from、valid_until、record_status：任职有效期与记录状态。
- 不保存身份证号码、护照号码或个人证件影像等非必要敏感信息。
- 企业联系人仍由 `enterprise_contact` 表示，不与代表人混为一类。

法律概念必须国际化处理：“法人”指法律主体本身；中国企业通常记录“法定代表人”，其他国家/地区记录当地登记制度对应的代表人角色。不要把所有国家的负责人字段硬编码成中国法定代表人。

### 9.2 企业证照

新增两张表：
- `enterprise_document`：企业登记证明/证照的逻辑档案，关联 enterprise；记录 document_type、display_name、issuing_authority、document_number（可选）、有效期（适用时）、verification_status、visibility。
- `enterprise_document_version`：不可变文件版本，记录 version_number、storage_key、original_filename、MIME、size、SHA-256、上传时间和上传者标识。更新文件必须新增版本，不得覆盖历史对象。

首期证照类型至少覆盖中国营业执照、海外公司注册证书/登记摘录及其他企业登记证明。证照默认 private，下载和 AI 读取均必须执行企业归属、授权和文件访问策略。企业证照不是认领申请附件；认领附件仍使用独立的 claim_attachment 流程。

ER 关系补充：
```mermaid
erDiagram
  ENTERPRISE ||--o{ ENTERPRISE_REPRESENTATIVE : has
  ENTERPRISE ||--o{ ENTERPRISE_DOCUMENT : owns
  ENTERPRISE_DOCUMENT ||--o{ ENTERPRISE_DOCUMENT_VERSION : versions
```
