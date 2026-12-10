# 诺米核心供应商入库系统：ER 关系与数据库实施设计

- 仓库：`zhufengwei/GNB`
- 分支：`feat/nomi-portal-ui-prototype`
- 基线：现有两份 PostgreSQL DDL（26 + 11 = 37 张表）
- 本文与 `003_supplier_enrollment_capability_extension.sql` 均为设计/迁移候选稿；未在任何数据库执行。
- 本次审计未修改既有 37 张表。

## 1. 基线审计结论

| 文件 | 表数 | 职责 |
|---|---:|---|
| 001_enterprise_factory_base.sql | 26 | 企业、品牌、工厂、物理场所、关系、来源、变更、代表人、证照版本 |
| 002_product_catalog.sql | 11 | GNB 产品分类、企业分类、产品、型号、规格、MOQ、图片、产品工厂关系 |
| 合计 | 37 | 企业/工厂基础档案和产品目录 |

关键既有实体：
- `enterprise`：法律主体；`factory_profile`：制造工厂档案；`facility`：实际物理场所，三者不能合并。
- `enterprise_factory_relation`：企业与工厂管理/运营关系，已存在物理表；认领通过后复用它，不另建重复关系表。
- `factory_profile_facility`、`enterprise_facility_relation`：工厂—场所、企业—场所关系。
- `data_source_record`：来源记录；`enterprise_document` / `enterprise_document_version`：企业长期证照与版本。
- `product` 等 11 张产品表：继续复用，不在申请域复制一套产品主数据。

现有安全决策要求 claim 附件与企业知识库文件分离，且企业账号不可读取运营者私有笔记。现有 37 张 DDL 尚未物理实现 claim、供应商申请、统一文件资产、证据核验、授权披露等领域。

## 2. 目标关系（逻辑 ER）

```mermaid
erDiagram
  ENTERPRISE ||--o{ FACTORY_PROFILE : manages
  FACTORY_PROFILE ||--o{ FACTORY_PROFILE_FACILITY : locates
  FACILITY ||--o{ FACTORY_PROFILE_FACILITY : hosts
  ENTERPRISE ||--o{ SUPPLIER_APPLICATION : applies
  SUPPLIER_APPLICATION ||--o{ APPLICATION_REVISION : versions
  SUPPLIER_APPLICATION ||--o{ APPLICATION_STEP : drafts
  SUPPLIER_APPLICATION ||--o{ APPLICATION_REVIEW_EVENT : reviews
  SUPPLIER_APPLICATION ||--o{ APPLICATION_ATTACHMENT : attaches
  SUPPLIER_APPLICATION ||--o| SUPPLIER_ADMISSION : approves
  ENTERPRISE ||--o{ SUPPLIER_ADMISSION : admitted
  FACTORY_PROFILE ||--o{ SUPPLIER_ADMISSION : admitted_factory
  CLAIM_REQUEST ||--o{ CLAIM_REVISION : versions
  CLAIM_REQUEST ||--o{ CLAIM_ATTACHMENT : proves
  CLAIM_REQUEST ||--o{ CLAIM_REVIEW_EVENT : reviews
  ENTERPRISE ||--o{ ENTERPRISE_FACTORY_RELATION : manages
  FACTORY_PROFILE ||--o{ ENTERPRISE_FACTORY_RELATION : managed_by
  FACTORY_PROFILE ||--o{ EQUIPMENT_PROFILE : has
  FACTORY_PROFILE ||--o{ PROCESS_CAPABILITY : performs
  PROCESS_CAPABILITY }o--o{ EQUIPMENT_PROFILE : supported_by
  FACTORY_PROFILE ||--o{ PRODUCTION_LINE : operates
  FACTORY_PROFILE ||--o{ CAPACITY_RECORD : reports
  FACTORY_PROFILE ||--o| QUALITY_PROFILE : describes
  FACTORY_PROFILE ||--o| RD_PROFILE : describes
  ENTERPRISE ||--o{ QUALIFICATION : holds
  FACTORY_PROFILE ||--o{ QUALIFICATION : holds
  FILE_ASSET ||--o{ FILE_ASSET_VERSION : versions
  FILE_ASSET ||--o{ EVIDENCE_FILE : supports
  EVIDENCE_RECORD ||--o{ EVIDENCE_FILE : references
  FACTORY_PROFILE ||--o{ SITE_CAPTURE : captures
  SITE_CAPTURE ||--o{ SITE_CAPTURE_FILE : contains
  ENTERPRISE ||--o{ DATA_SHARING_CONSENT : authorizes
```

注：图中为概念关系。账号身份表尚未在这两份 DDL 中出现，因此 `applicant_account_id`、审核人、上传人等暂以 UUID 记录，必须在接入正式 IAM 后补真实外键。多态的业务目标关联采用明确的互斥外键列和 CHECK，不使用无约束的 entity_type/entity_id 代替核心关系。

## 3. 增量表分组

### A. 申请与准入
- `supplier_application`：申请主表；区分 `new_supplier` 与 `existing_factory`。已有工厂申请必须填写 `target_factory_profile_id`，新供应商申请可在审批前尚无 enterprise_id。
- `supplier_application_revision`：提交快照不可变；补充资料产生新 revision。
- `supplier_application_step`：七步草稿与完成状态。
- `supplier_application_review_event`：每次审核动作绑定明确 revision。
- `supplier_application_attachment`：申请过程附件，不自动转为企业知识库文件。
- `supplier_admission`：审核批准后正式准入，搜索索引只消费有效准入关系及符合披露策略的数据。

### B. 工厂认领
- `enterprise_claim_request`、`factory_claim_revision`、`claim_attachment`、`factory_claim_review_event`。
- 审核通过后写入既有 `enterprise_factory_relation`。认领批准只证明管理关系，不自动授予供应商准入。
- `claim_attachment` 与申请附件、企业证照、企业知识库文件保持用途隔离。

### C. 生产能力
- `factory_equipment_profile`：设备类别/名称/数量；不要求品牌型号，不是固定资产台账。
- `gnb_process_category`、`factory_process_capability`、`factory_process_equipment`：标准工艺字典、工厂工艺能力、设备关联；区分自主、外协、合作方完成。
- `factory_production_line`、`factory_capacity_record`：生产线概况与设计/正常/实际产量，单位和周期可变。
- AI 推断能力尚不落为已核验事实；下一轮应增加单独的推断记录表（模型版本、输入事实、输出、待确认状态），不能写入企业实际能力表。

### D. 质量、研发与资质
- `factory_quality_profile`、`factory_quality_inspection`：质量体系概况和检验环节。
- `factory_rd_profile`、`factory_rd_capability`：研发资源与能力项。
- `qualification_type`、`enterprise_qualification`：标准资质字典及企业/工厂资质档案；质量证书与检测报告仍需细化区分。

### E. 文件、现场、证据、授权与审计
- `file_asset`、`file_asset_version`、`file_asset_relation`：统一私有文件资产底座；存储对象版本不可覆盖。
- `site_capture_record`、`site_capture_file`：拍摄时间、位置、定位来源，原图/水印图分别关联。
- `evidence_record`、`evidence_file`、`evidence_verification_event`：证据来源、文件关联和核验历史分离；具体能力声明与证据的关系由 `capability_claim_evidence` 统一维护，避免重复关系表。
- `data_sharing_consent`：授权对象、数据范围、用途、有效期、撤销时间。
- `platform_audit_event`：关键操作和访问拒绝记录。

## 4. 关键状态与业务规则

1. 账号注册 ≠ 企业主体创建 ≠ 工厂档案认领 ≠ 供应商准入。
2. 申请草稿、未批准申请、claim 附件不进入供应商搜索索引。
3. 每次提交生成不可变 revision；审核事件必须引用 revision。
4. 新供应商申请批准后才物化正式 enterprise/factory 资料并创建 admission；已有工厂申请必须先完成 claim 管理关系审核，再独立完成准入审核。
5. 准入搜索条件至少为 admission_status=active、有效期内、档案未归档，并满足企业授权披露规则。
6. 企业自述、运营者调查、第三方材料、现场采集、AI 提取/推断必须区分；上传照片/OCR/AI 识别均不等于核验通过。
7. 企业私有、运营者私有、外部来源、已核验评估采用不同 ownership/provenance；不能只依靠单一 visibility 字段。
8. 数据库外键只负责引用完整性；API 必须做每次资源级授权、跨企业隔离、下载授权和审计。运营者私有笔记不得对企业端开放。
9. 删除策略以 RESTRICT + 状态归档为主；业务历史、审核记录、证据、授权不得级联物理删除。

## 5. 建议默认值（尚待业务确认）

- 一份供应商申请对应一个法律主体，可关联多个工厂；首期不支持一份申请跨多个无关联法律主体。
- 新主体申请：批准后创建/关联企业、工厂和 admission；若需分批批准多个工厂，admission 按企业—工厂分别记录。
- 已有工厂：claim 审核与 supplier admission 审核分两道关口。
- 准入有效期首期可不自动到期，但保留 valid_until；运营制度确定后再启用年度复核。
- 拒绝后不覆盖原申请；重新申请创建新 application，旧申请保留。
- 企业披露授权按用途、对象、范围、有效期记录；撤销后停止后续访问/搜索曝光，不追溯删除已合法留存的审计记录。

## 6. 本次 DDL 的已知限制 / 后续必须补齐

这份增量 DDL 是可审查的第一版候选，不应直接视为冻结 schema：
- IAM 账号表尚未接入，账户 UUID 暂无 FK；需从仓库实际 IAM 设计补齐。
- 业务申请 JSONB payload 需由 API 层 schema 校验并版本化；数据库不能仅凭 JSONB 保证七步字段正确。
- `supplier_admission` 的唯一键对 factory_profile_id 为 NULL 的企业级准入存在 PostgreSQL NULL 唯一性语义问题；应增加两个部分唯一索引（企业级与工厂级）替换普通 UNIQUE。
- `file_asset_relation`、`evidence_claim_link` 采用互斥外键；需增加实体一致性检查，确保上传文件/证据所属企业与关联目标一致。
- 文件下载权限不能由 storage_key 是否可猜测决定；对象存储必须私有，后端签发短时 URL。
- 申请批准时的“从 JSONB revision 物化到正式规范化表”需要事务化服务和幂等键；目前未实现。
- 现场原图与水印图需要保留同一 capture 的明确 rendition 关系；实际图片水印处理属于应用层，不在 DDL 内完成。
- 质量检测报告、客户验厂、证书等细分档案可在字段审定后扩展，避免把所有材料混为一种 qualification。
- 产业地理（全球行政区、产业集群、产业基地）尚未纳入本次 SQL；需要独立字典和多对多归属表。
- 运营者私有调查笔记尚未建表；应独立于企业资料与证据共享域，并由服务端严格禁止企业账号读取。
- AI 能力推断记录尚未建表；必须保存推断依据、模型版本、生成时间和人工确认状态。

## 7. 验证状态

| 检查项 | 状态 |
|---|---|
| 现有 37 张表数量盘点 | 已完成静态解析 |
| 既有企业—工厂关系复用检查 | 已完成 |
| 申请/认领/准入逻辑拆分 | 已形成设计 |
| 增量 DDL 文件入库 | 已提交 Git |
| DDL 在 PostgreSQL 16 执行 | 未执行 |
| 空库全量建表与重跑验证 | 未执行 |
| FK/约束/索引/并发唯一性测试 | 未执行 |
| Alembic migration 转换 | 未完成 |
| Docker Compose 部署、备份恢复 | 未验证 |
| API 级租户隔离与文件授权测试 | 未实现 |

**不得将数据库阶段标记为完成。** 必须先修正已知 DDL 问题、补齐剩余领域和 IAM 外键，再执行 PostgreSQL 16 验证与迁移测试。


## 8. 后续领域补充（004）

`004_identity_geography_research_ai.sql` 补充：
- `user_account`：平台身份映射，使用 identity_provider + subject_id，不存储明文密码。
- `enterprise_membership`：账号与企业的成员关系；账号存在不代表拥有企业权限。
- `geo_country`、`geo_admin_area`：国际国家/行政区字典。
- `industry_scheme`、`industry_category`：可版本化行业分类。
- `industrial_cluster`、`industrial_cluster_area`、`factory_cluster_affiliation`：产业集群与工厂归属；自动匹配先是 candidate，必须客户确认或运营核验后才成为确认状态。
- `operator_research_note`：运营者私有调查笔记，数据库约束 visibility 只能为 operator_private。
- `capability_claim`、`capability_claim_evidence`、`capability_claim_verification_event`：声明、证据关联、核验历史分离。
- `ai_capability_inference`：AI 推断记录模型/提示版本、输入快照、置信度和人工确认状态；不能直接变成已核验能力。
- `document_extraction`：解析任务绑定不可变文件版本。

身份表是平台应用级身份映射，不应与外部身份提供商的凭据表重复保存密码。实施时必须将现有认证实现中的稳定 subject 映射到 user_account；禁止用邮箱作为唯一身份键。

## 9. DDL 文件顺序与依赖

建议顺序：
1. `001_enterprise_factory_base.sql`
2. `002_product_catalog.sql`
3. `003_supplier_enrollment_capability_extension.sql`
4. `004_identity_geography_research_ai.sql`

001/002 是既有基础表；003 依赖企业、工厂、场所、来源、产品；004 依赖 003，并补齐 user_account 与 membership。所有文件目前仍是候选 SQL，不是已执行迁移。

静态扫描结果（本轮仓库版本）：
- 84 个 CREATE TABLE 定义，84 个表名唯一。
- 所有静态 REFERENCES 指向本组 SQL 中已定义的表。
- 尚未通过 PostgreSQL parser 或真实 PostgreSQL 16 执行，因此这不是 SQL 语法/运行通过证明。
