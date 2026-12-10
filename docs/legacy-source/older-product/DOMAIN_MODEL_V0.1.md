# GNB 工厂情报系统 — 概念数据模型（P0）

- 状态：Conceptual / 非物理数据库设计
- 版本：0.1
- 约束：本文件不授权创建数据库表或迁移；先评审字段、关系、隐私和生命周期。

## 1. 建模原则

1. 工厂（Factory）是档案聚合根；同一法人可能有多个生产地点。
2. 企业主体（Enterprise）与生产地点（Facility）分开：企业可以拥有多个工厂/厂区。
3. 能力声明（Capability Claim）与证据（Evidence）分开：声明是“企业具备什么”，证据是“为什么这样认为”。
4. 来源（Source）与证据（Evidence）分开：来源是信息出处，证据是被保存并用于支持声明的具体材料或记录。
5. 文件对象（Document Asset）保存原始资料及版本；解析结果（Extraction）是派生数据，不能替代原文件。
6. 调查活动（Investigation）记录调查过程；调查中产生的来源、证据和能力声明互相关联。
7. AI 输出是派生内容，必须保留模型/时间/引用，不得作为独立核验证据。

## 2. 概念实体

### 2.1 Enterprise — 企业主体
建议属性：
- enterprise_id（内部稳定 ID）
- legal_name（法定名称）
- registration_id（注册号/统一社会信用代码，按国家/地区）
- country_or_region
- aliases（别名/历史名称）
- website_domains
- business_status（未知/存续/注销/其他/待核实）
- created_at / updated_at

### 2.2 Factory / Facility — 工厂或生产地点
建议属性：
- facility_id
- enterprise_id（可暂缺，待确认主体）
- facility_name
- address_text、country、region、city
- geo_point（可选，后续）
- facility_type（总部/工厂/分厂/仓库/研发中心/其他/未知）
- main_products_summary
- operational_status（运营/停产/搬迁/未知/待核实）
- first_discovered_at、last_investigated_at

产品界面以“工厂档案”为入口；若尚不清楚法人主体，允许先建立待识别档案，后续再关联 Enterprise，避免因主体信息不完整而无法记录。

### 2.3 Product Capability — 产品能力
- product_capability_id
- facility_id / enterprise_id
- category_id
- product_name、model_or_specification、material
- application、customization_scope
- claim_status、source/evidence links
- valid_from / valid_to（适用时）

### 2.4 Equipment Asset — 设备记录
- equipment_id
- facility_id
- equipment_category、brand、model
- quantity、unit
- key_parameters
- equipment_status、installed_at（未知可空）
- source/evidence links

### 2.5 Production Line — 生产线
- production_line_id
- facility_id
- line_name、process_scope、product_scope
- line_status、capacity_claims
- source/evidence links

### 2.6 Process Capability — 工艺能力
- process_capability_id
- facility_id
- process_category、process_name
- material_scope、size_range、precision_range、technical_constraints
- source/evidence links

### 2.7 Capacity Claim — 产能声明
- capacity_claim_id
- facility_id / production_line_id / product_capability_id（按适用关联）
- metric_name、value、unit、period
- conditions（班次、良率、产品规格、人员等边界条件）
- claim_time、validity_period
- source/evidence links

产能不能只保存一个数值；必须记录单位、周期、口径和条件。

### 2.8 Technical / Quality / Certification Records
按具体数据复杂度拆分：
- R&D capability：研发领域、设计能力、成果。
- Quality capability：质量体系、流程和控制点。
- Testing capability：检测项目、方法、设备、范围。
- Certification：证书编号、签发机构、范围、有效期、查验状态。

### 2.9 Source — 信息来源
- source_id
- source_type（官网/公开目录/企业提供/电话访谈/现场调查/第三方机构/其他）
- source_name、source_url、publisher
- collected_at、published_at（可空）
- source_notes、reliability_notes

### 2.10 Evidence — 证据材料
- evidence_id
- evidence_type（照片/视频/文件/网页快照/访谈记录/现场观察/检测报告/其他）
- asset_id（关联文件资产，可空）
- source_id
- captured_at、received_at
- verification_method、verification_scope
- verification_status
- notes、sensitivity_level

### 2.11 Investigation — 调查记录
- investigation_id
- facility_id / enterprise_id
- investigation_type（公开研究/电话/视频/现场/第三方）
- occurred_at、recorded_at
- investigator_notes、findings、limitations
- follow_up_notes

### 2.12 Document Asset / Document Version — 知识资料
- asset_id
- owner_scope（个人私有；当前单人阶段）
- file_name、media_type、size_bytes、checksum
- storage_key、created_at
- document_category、tags
- versions：版本号、文件校验和、上传时间、变更说明
- extracted_text、extraction_status、parser_version（派生信息）

## 3. 关键关系

- Enterprise 1:N Facility
- Facility 1:N Product Capability
- Facility 1:N Equipment Asset
- Facility 1:N Production Line
- Facility 1:N Process Capability
- Facility 1:N Capacity Claim
- Facility 1:N Investigation
- Source N:M Capability Claim（经由声明来源关联）
- Evidence N:M Capability Claim（经由证据关联）
- Document Asset 1:N Document Version
- Document Asset N:M Facility / Capability / Investigation（经由关联实体）
- Evidence 可引用 Document Version
- AI Extraction N:1 Document Version，并可提出一个或多个候选声明

## 4. 生命周期与状态

- 资料记录允许 incomplete / pending_review，不要求第一次建档就填满。
- 企业主体未确认时允许暂存；后续通过人工判重合并，合并需保留旧 ID 映射。
- 事实变化新增记录或版本，不静默覆盖历史证据。
- 证书、设备状态、产能等有时效性的数据需保存有效期或最近核验时间。
- 文件删除应区分逻辑归档、保留策略和物理删除；不能因档案删除而无意丢失调查审计记录。

## 5. 暂不建模的领域

客户、联系人销售关系、商机、询价、订单、交易、付款、员工移动采集、企业自助注册、多租户组织、公开 API 订阅均不属于当前模型。

## 6. 进入物理设计前必须解决

- Enterprise 与 Facility 的去重规则。
- 国家/地区地址与企业注册标识规范。
- 每类能力的最小字段集和单位字典。
- 来源、证据、声明之间的关联与引用策略。
- 文件版本、存储、备份、校验和与删除策略。
- 个人数据与敏感商业资料的保密级别。
- 历史记录是否采用事件表、版本表或审计日志的明确方案。
