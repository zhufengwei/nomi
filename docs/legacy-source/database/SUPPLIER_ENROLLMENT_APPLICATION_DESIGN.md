# 诺米供应商入库申请与审核闭环：数据库设计决策稿

- 状态：设计提案，待评审；不是已执行迁移
- 范围：企业新供应商入库申请、草稿、提交、补充资料、审核、批准入库
- 基线：现有企业/工厂/产品 37 张 DDL 草案；本文件不修改既有 DDL
- 数据库目标：PostgreSQL 16
- 核心原则：申请数据与正式供应商主数据隔离；只有审核批准后才创建/关联正式档案并进入供应商搜索范围

## 1. 首要业务边界：入库申请不等于档案认领

当前设计中“企业入库申请”和“认领已有工厂档案”容易被同一个入口混淆，但它们是两种不同业务：

| 流程 | 适用情形 | 申请前正式档案 | 批准结果 |
|---|---|---|---|
| 新供应商入库（enrollment） | 企业首次向诺米提交资料，希望成为供应商 | 可以没有 | 审核通过后创建或关联 enterprise、factory_profile、facility 等正式档案 |
| 已有档案认领（claim） | 诺米已建立企业/工厂档案，企业用户要求取得管理权限 | 必须已有 | 只建立/变更账号与既有档案的管理关系，不重复创建企业/工厂 |

不得用一张 claim 表承载新供应商入库，也不得因账号注册、草稿保存或申请提交自动创建正式供应商档案。

## 2. 推荐的申请数据模型

首期建议新增以下 5 张核心表。命名可在实施前按仓库既有命名约定统一，但职责边界应保持不变。

### 2.1 supplier_enrollment_application

一条记录代表一次新供应商入库申请的流程主单。

建议字段：

- `id UUID PK`
- `application_no VARCHAR(40) UNIQUE NOT NULL`：对外展示的申请编号
- `applicant_account_id UUID NOT NULL`：提交账号；关联未来统一账号表，当前账号体系未定时先保留外键设计占位，不应臆造现有表名
- `applicant_enterprise_id UUID NULL`：仅当申请人已关联正式企业主体时填写
- `target_enterprise_id UUID NULL`、`target_factory_profile_id UUID NULL`：可选，表示申请关联既有正式主体；不代表认领已获批准
- `application_kind VARCHAR(32) NOT NULL`：首期限定 `new_supplier`、`add_factory`；既有档案认领走独立 claim 流程
- `status VARCHAR(32) NOT NULL`：状态机见第 4 节
- `current_revision_id UUID NULL`：当前有效提交版本
- `submitted_at TIMESTAMPTZ NULL`、`review_started_at TIMESTAMPTZ NULL`、`decided_at TIMESTAMPTZ NULL`
- `created_at`、`updated_at`、`version INTEGER NOT NULL DEFAULT 1`：用于并发更新控制

约束：
- 申请单只表达流程，不作为正式企业/工厂档案。
- 申请提交时不得向正式供应商搜索索引写入记录。
- 同一申请可多次修订/补充，但必须保留每次提交快照。
- 对重复提交的防重策略以账号、主体标识及未结申请状态组合实现；不以姓名相同作为唯一性判断。

### 2.2 supplier_enrollment_revision

保存每次提交/补充时的不可变业务快照，避免审核期间申请人修改资料导致审核依据漂移。

建议字段：

- `id UUID PK`
- `application_id UUID NOT NULL FK`
- `revision_no INTEGER NOT NULL`
- `section_basic JSONB NOT NULL DEFAULT '{}'`
- `section_factory JSONB NOT NULL DEFAULT '{}'`
- `section_products JSONB NOT NULL DEFAULT '{}'`
- `section_equipment_capacity JSONB NOT NULL DEFAULT '{}'`
- `section_quality_qualification JSONB NOT NULL DEFAULT '{}'`
- `section_photos_materials JSONB NOT NULL DEFAULT '{}'`
- `section_declaration JSONB NOT NULL DEFAULT '{}'`
- `submitted_by_account_id UUID NOT NULL`
- `submitted_at TIMESTAMPTZ NOT NULL`
- `payload_checksum CHAR(64) NULL`
- `created_at TIMESTAMPTZ NOT NULL DEFAULT now()`

约束：
- `UNIQUE(application_id, revision_no)`。
- 已提交 revision 不允许原位修改；补充资料生成新 revision。
- JSONB 是首期申请快照/暂存载体，不代表正式主数据永久采用无结构 JSONB。批准入库时必须按正式领域表映射、校验和写入。
- 七个 section 的字段字典另行维护，不能让前端任意字段直接成为正式数据结构。

### 2.3 supplier_enrollment_attachment

申请材料与文件资产之间的业务关联表，不自行重复实现文件存储。

建议字段：

- `id UUID PK`
- `application_id UUID NOT NULL FK`
- `revision_id UUID NOT NULL FK`
- `file_asset_id UUID NULL`：待统一文件资产实体确定后建立外键
- `storage_key TEXT NOT NULL`：若文件资产表尚未落地，临时保留受控存储键；正式实施时优先复用统一文件资产
- `section_code VARCHAR(40) NOT NULL`
- `attachment_kind VARCHAR(40) NOT NULL`：如营业执照、工厂外观、车间、设备、产品、认证证书、其他
- `original_filename VARCHAR(500)`、`mime_type VARCHAR(160) NOT NULL`、`size_bytes BIGINT`、`checksum_sha256 CHAR(64)`
- `uploaded_by_account_id UUID NOT NULL`、`uploaded_at TIMESTAMPTZ NOT NULL`
- `visibility_scope VARCHAR(32) NOT NULL`：至少区分申请审核可见与企业可见；运营者私有调查材料不得挂在此表
- `created_at TIMESTAMPTZ NOT NULL DEFAULT now()`

约束：
- 文件上传不等于资料核验通过。
- 企业申请附件与运营者私有调查笔记/私有证据隔离。
- 原图不得被水印图覆盖；现场拍摄记录领域成熟后应关联统一文件资产，不再复制文件本体。

### 2.4 supplier_enrollment_review_event

审核事件流水，保留谁在何时基于哪个版本做了什么判断。

建议字段：

- `id UUID PK`
- `application_id UUID NOT NULL FK`
- `revision_id UUID NULL FK`：明确本次审核针对哪个快照
- `event_type VARCHAR(40) NOT NULL`：assigned、review_started、commented、supplement_requested、approved、rejected、withdrawn、reopened
- `from_status VARCHAR(32)`、`to_status VARCHAR(32)`
- `actor_account_id UUID NOT NULL`
- `reason_code VARCHAR(80)`、`comment TEXT`
- `event_payload JSONB NOT NULL DEFAULT '{}'`
- `created_at TIMESTAMPTZ NOT NULL DEFAULT now()`

约束：
- 审核事件只追加，不允许更新/删除历史事件。
- 关键审核决定必须有操作者和理由；批准/拒绝必须指向具体 revision。
- 申请人可见评论与内部审核备注应分字段/分权限，不能通过同一个 comment 字段无差别返回给企业端。

### 2.5 supplier_enrollment_conversion

记录批准申请向正式主数据转换的结果，保证批准动作可重试且不重复建档。

建议字段：

- `id UUID PK`
- `application_id UUID NOT NULL UNIQUE FK`
- `revision_id UUID NOT NULL FK`
- `enterprise_id UUID NOT NULL FK`
- `factory_profile_id UUID NULL FK`
- `conversion_status VARCHAR(24) NOT NULL`：pending、succeeded、failed
- `idempotency_key VARCHAR(120) NOT NULL UNIQUE`
- `converted_at TIMESTAMPTZ NULL`
- `failure_code VARCHAR(80) NULL`、`failure_detail TEXT NULL`
- `created_at TIMESTAMPTZ NOT NULL DEFAULT now()`

约束：
- 只有 application.status = approved 才能执行转换。
- 转换必须在单一数据库事务中完成正式档案写入、企业/工厂关系建立、转换结果记录；外部文件存储不纳入同一数据库事务。
- 失败可重试，但不得重复创建 enterprise、factory_profile、facility 或产品。
- 转换成功后再触发供应商搜索索引更新；索引更新失败可异步重试，不回滚已完成的主数据事务。

## 3. 与现有 37 张表的关系

现有两份 SQL 的企业/工厂主体和产品档案表是“正式主数据层”，新申请表属于“入库流程暂存层”。两层不应混用。

| 现有正式表/领域 | 申请阶段处理方式 | 批准后处理方式 |
|---|---|---|
| enterprise | 基本信息保存在 revision.section_basic | 新主体则创建；已存在则关联并检查重复主体 |
| factory_profile | 工厂信息保存在 revision.section_factory | 新建或关联正式工厂档案 |
| facility | 生产地址/场所信息保存在申请快照 | 校验后创建/关联物理场所 |
| enterprise_factory_relation / enterprise_facility_relation / factory_profile_facility | 不在草稿阶段建立正式关系 | 批准时按确认关系写入 |
| product、product_model、product_variant、product_moq、product_image | 产品信息先保存在申请快照，附件通过申请附件关联 | 按正式产品目录规则转换 |
| product_factory_relation | 申请阶段只保存申报关系 | 审核确认后建立正式生产关系 |
| 来源、变更、证照版本相关表 | 申请来源和附件元数据留在申请层 | 转换时建立正式来源/证照记录，并保留申请版本引用 |

注意：现有产品图片表目前有自己的存储元数据；统一文件资产是否作为底层实体仍是待评审事项。实施前必须解决文件资产复用方式，避免同一文件出现两套存储、权限和删除规则。

## 4. 申请状态机

首期建议状态：

- `draft`：草稿，可编辑
- `submitted`：已提交，等待受理
- `under_review`：审核中
- `supplement_required`：待补充，申请人可按要求修订并重新提交
- `approved`：审核通过，等待/已完成正式档案转换（转换结果单独记录）
- `rejected`：审核拒绝；如允许重申，应创建新申请或明确 reopen 事件，不覆盖历史决定
- `withdrawn`：申请人主动撤回

允许的主要迁移：

| 当前状态 | 目标状态 | 操作人 | 必要条件 |
|---|---|---|---|
| draft | submitted | 申请人 | 七步最低必填校验通过、声明确认 |
| submitted | under_review | 审核员 | 已受理并分配审核责任 |
| under_review | supplement_required | 审核员 | 记录需补充内容及对申请人可见说明 |
| supplement_required | submitted | 申请人 | 新 revision、补充项满足提交校验 |
| under_review | approved | 有权限审核员 | 指定审核 revision、审核意见/决定依据 |
| under_review | rejected | 有权限审核员 | 指定审核 revision、拒绝原因 |
| draft/submitted/under_review/supplement_required | withdrawn | 申请人或授权运营者 | 记录撤回原因 |
| approved | 不允许回退 | — | 更正正式档案走主数据变更/审计，不篡改申请审批历史 |

批准和正式档案转换分开记录。用户界面可显示“审核通过，正在建立正式档案”，只有 conversion.succeeded 后显示“已入库”。

## 5. 七步申请数据分区

首期 revision 采用七个固定 section，不将七步误建成七张彼此独立、无法形成一致快照的流程主表：

1. 企业基本信息：法律名称、国家/地区、登记识别信息（按国家差异允许为空）、企业类型、网站/公开联系方式、联系人。
2. 工厂信息：工厂名称、所在国家/地区、行政区划、地址、场所用途、企业与工厂关系说明。
3. 产品信息：产品名称、图片引用、型号、规格组合、自定义规格参数、MOQ、品牌及实际生产工厂关系。
4. 设备与生产能力：设备类别/名称/数量、设备来源/状态（选填）、工艺、生产线概况、产能口径及统计期间。
5. 质量与资质：质量检验环节、质量管理概况、认证/许可/资质声明及证书附件。
6. 现场照片及资料：现场照片、证照、产品/设备/场所资料；文件本体复用统一文件资产底座。
7. 提交声明：信息真实性声明、授权/隐私告知确认、提交人确认、提交时间。

企业端字段保持轻量；空缺信息不等于能力不存在。企业自述、运营者调查、现场采集、第三方材料和 AI 推断必须保留来源差异；AI 推断不得自动成为核验事实。

## 6. 账号、企业主体和权限

- 账号是登录身份；enterprise 是法律/业务主体；factory_profile 是工厂情报档案；facility 是实际物理场所。四者不能合并为一个“用户企业”对象。
- 申请人只能读取/修改自己有权限的申请；企业管理员只能访问其已建立授权关系的企业数据。
- 审核员权限应基于明确的运营者权限/权限包，不使用硬编码 admin 角色判断。
- 所有申请查询、附件下载、修订、提交、审核、批准和转换接口执行后端对象级权限检查，防止 IDOR。
- 运营者私有调查笔记不存入申请快照，不向申请企业返回。
- 申请附件采用私有存储和短时授权下载；不能将永久公开 URL 写入 API 响应。
- 所有状态迁移和关键权限操作记录审计事件。

账号外键的真实表名、登录体系和统一文件资产表尚需从仓库现有实现/ADR 确认；本提案不预设不存在的表已经存在。

## 7. 首期 API 边界（设计建议，不代表已实现）

企业端：
- `POST /api/v1/supplier-applications`：创建草稿
- `GET /api/v1/supplier-applications/{id}`：读取本人有权访问的申请
- `PATCH /api/v1/supplier-applications/{id}/sections/{section}`：保存单个 section 草稿
- `POST /api/v1/supplier-applications/{id}/attachments`：申请附件上传
- `POST /api/v1/supplier-applications/{id}/submit`：提交并生成不可变 revision
- `POST /api/v1/supplier-applications/{id}/withdraw`：撤回

运营端：
- `GET /api/v1/operator/supplier-applications`：申请队列
- `GET /api/v1/operator/supplier-applications/{id}`：查看申请及审核可见材料
- `POST /api/v1/operator/supplier-applications/{id}/assign`：分配审核员
- `POST /api/v1/operator/supplier-applications/{id}/request-supplement`：要求补充
- `POST /api/v1/operator/supplier-applications/{id}/approve`：批准
- `POST /api/v1/operator/supplier-applications/{id}/reject`：拒绝

接口必须使用服务端状态机校验；前端按钮显隐不能替代后端权限。批准接口应使用幂等键，并返回 conversion 状态。

## 8. 暂不纳入本次申请闭环的领域

以下领域仍按全库建设计划独立设计，不应为了让七步表单“看起来完整”而塞入申请主表：

- 完整生产制造能力、质量控制、研发能力和全球产业地理标准库
- 统一文件资产、完整现场拍照记录与水印处理
- 完整来源证据与核验工作台
- 企业认领、授权、冲突、撤销及账号成员管理
- 运营者私有研究工作台
- AI 供应商搜索索引和检索权限

本次可通过申请快照和附件引用承接必要的首期填报数据；对应正式领域表应在独立设计评审后建立。

## 9. 实施前必须通过的设计门禁

1. 核对账号表真实名称、主键类型及现有认证实现；不得先写错误外键。
2. 确认文件资产统一模型和存储服务；避免申请附件、产品图片、证照各自实现一套文件管理。
3. 对现有 37 张 DDL 进行 PostgreSQL 16 实际执行测试；当前静态 SQL 文件不等于建表成功。
4. 完成申请表 DDL、索引、CHECK/UNIQUE/FK、状态迁移事务和幂等约束评审。
5. 测试未批准申请不会产生正式 enterprise/factory/product 记录，也不会进入供应商搜索。
6. 测试跨账号/跨企业访问、附件越权下载、审核员权限和运营者私有数据隔离。
7. 测试批准转换重复调用、事务失败重试、部分文件上传失败和索引更新失败。
8. 建立 Alembic migration；不把 Docker 首次初始化 SQL 当作生产迁移体系。
9. 在空 PostgreSQL 16 实例和已有 37 张表的实例分别执行迁移测试；记录实际命令、版本、表数量和结果。

## 10. 当前状态声明

本文件是数据库设计提案。写入仓库不代表数据库表已创建、SQL 已验证、API 已实现或前端申请闭环已完成。下一步先核对账号/文件资产既有实现并完成 37 张 DDL 的 PostgreSQL 16 测试，再把评审通过的申请模型转为 Alembic migration。
