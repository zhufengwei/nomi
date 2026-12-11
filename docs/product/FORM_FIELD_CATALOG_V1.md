# NOMI 关键表单字段目录 V1.0

- 目的：统一页面字段、校验、数据来源、权限与披露边界。
- 重要说明：本目录是产品字段规格，不是数据库 schema。实际 API payload、数据库列名和约束必须逐项对照后端代码；未完成核对的字段标记为“待 schema 核对”，禁止据此直接生成迁移。
- 原则：企业自主申报；平台审核申请流程，不替企业制造或认证事实。

## 1. 字段定义约定

| 属性 | 含义 |
|---|---|
| 页面/实体 | 字段所属页面与业务对象 |
| 字段标识 | 建议稳定的业务键；不代表数据库列名 |
| 类型 | text、textarea、number、decimal、date、enum、file、boolean、relation、json |
| 必填 | 必填/条件必填/选填/待规则确认 |
| 来源 | 企业填写、用户选择、系统生成、后端计算 |
| 可编辑者 | 企业 Owner/Admin/Editor、平台审核人员或只读 |
| 默认披露 | 私有、按授权披露、公开（V1 不默认公开） |
| 校验 | 格式、范围、关联和跨字段约束 |

## 2. 入库申请表单（ENR-01~11）

### 2.1 申请主信息
| 字段标识 | 标签 | 类型 | 必填 | 来源/编辑者 | 披露 | 校验/说明 |
|---|---|---|---|---|---|---|
| application_id | 申请编号 | system | 系统生成 | 系统/只读 | 私有 | 不允许客户端指定 |
| application_status | 申请状态 | enum | 系统维护 | 后端 | 按申请参与权限 | 申请状态与供应商入库状态分离 |
| revision_no | 修订版本 | integer | 系统生成 | 后端 | 私有 | 提交时形成不可变修订快照 |
| submitted_at | 提交时间 | datetime | 条件必填 | 后端 | 私有 | 仅提交后存在 |
| review_status | 审核状态 | enum | 系统维护 | 后端 | 按权限 | 由平台审核动作流转 |
| applicant_declaration | 申报声明 | boolean | 提交时必填 | 企业申报人 | 私有/审核可见 | 必须明确资料真实性和授权责任 |

### 2.2 企业基本资料（ENR-02）
| 字段标识 | 标签 | 类型 | 必填 | 来源/编辑者 | 披露 | 校验/说明 |
|---|---|---|---|---|---|---|
| legal_name | 企业法定名称 | text | 必填 | 企业填写 | 按授权 | 去除首尾空格；保留原文 |
| registration_country | 注册国家/地区 | enum/text | 必填 | 企业选择 | 按授权 | 使用受控国家/地区字典 |
| registration_number | 注册编号 | text | 条件必填 | 企业填写 | 默认私有 | 仅在确有业务需要时采集 |
| business_address | 注册/经营地址 | textarea | 条件必填 | 企业填写 | 默认私有 | 区分注册地址与工厂地址 |
| website_url | 企业官网 | text/url | 选填 | 企业填写 | 按授权 | 仅允许 http/https |
| business_description | 企业简介 | textarea | 选填 | 企业填写 | 按授权 | 不自动补写未经确认的事实 |
| contact_name | 联系人 | text | 条件必填 | 企业填写 | 默认私有 | 不默认向搜索用户披露 |
| contact_email | 联系邮箱 | text/email | 条件必填 | 企业填写 | 默认私有 | 格式校验；避免页面公开泄露 |
| contact_phone | 联系电话 | text | 选填 | 企业填写 | 默认私有 | 国家区号与号码分开存储可后续评估 |

### 2.3 工厂资料（ENR-03）
| 字段标识 | 标签 | 类型 | 必填 | 来源/编辑者 | 披露 | 校验/说明 |
|---|---|---|---|---|---|---|
| factory_name | 工厂名称 | text | 必填 | 企业填写 | 按授权 | 允许与企业主体名称不同 |
| factory_country_region | 工厂国家/地区 | enum/text | 必填 | 企业选择 | 按授权 | 地址联动为辅助，须企业确认 |
| factory_address | 工厂地址 | textarea | 必填 | 企业填写 | 默认私有 | 精确地址默认不公开 |
| facility_type | 场地/工厂类型 | enum/text | 待规则确认 | 企业填写 | 按授权 | 不预设未经确认的分类 |
| manufacturing_mode | 制造模式 | enum/text | 选填 | 企业填写 | 按授权 | 如自有生产、委外等，枚举需产品确认 |
| factory_description | 工厂介绍 | textarea | 选填 | 企业填写 | 按授权 | 企业自述 |
| factory_photos | 工厂图片 | file[] | 选填 | 企业上传 | 默认私有 | 文件扫描 clean 且授权后才可下载/展示 |

### 2.4 产品/型号/规格/MOQ（ENR-04、WB-04~07）
| 字段标识 | 标签 | 类型 | 必填 | 来源/编辑者 | 披露 | 校验/说明 |
|---|---|---|---|---|---|---|
| product_name | 产品名称 | text | 必填 | 企业填写 | 按授权 | 一个产品可关联多个型号 |
| product_images | 产品图片 | file[] | 选填 | 企业上传 | 按授权 | 仅展示获授权且扫描 clean 的文件 |
| product_category | 产品分类 | relation/enum | 选填 | 企业选择 | 按授权 | 分类字典需确认 |
| product_description | 产品说明 | textarea | 选填 | 企业填写 | 按授权 | 不以图片识别结果自动覆盖 |
| brand_name | 品牌 | text | 选填 | 企业填写 | 按授权 | 区分自有品牌/代工品牌需后续确认 |
| actual_factory_id | 实际生产工厂 | relation | 条件必填 | 企业选择 | 按授权 | 必须指向当前企业有权管理的工厂 |
| model_name | 型号名称 | text | 条件必填 | 企业填写 | 按授权 | 一个产品多个型号 |
| specification_name | 规格名称 | text | 条件必填 | 企业填写 | 按授权 | 一个型号可有多个规格组合 |
| specification_attributes | 规格参数 | json/object | 选填 | 企业填写 | 按授权 | 自定义参数名、值、单位；限制大小与结构 |
| moq_quantity | 最小起订量 | decimal/integer | 选填 | 企业填写 | 按授权 | 必须大于 0，数量单位必填 |
| moq_unit | MOQ 单位 | text/enum | 条件必填 | 企业填写 | 按授权 | 与数量配对 |
| moq_model_spec_relation | MOQ 适用型号/规格 | relation | 条件必填 | 企业选择 | 按授权 | 明确适用范围，不能只挂在产品上含糊展示 |

### 2.5 设备登记（ENR-05、WB-16）
| 字段标识 | 标签 | 类型 | 必填 | 来源/编辑者 | 披露 | 校验/说明 |
|---|---|---|---|---|---|---|
| equipment_name | 设备名称 | text | 必填 | 企业填写 | 按授权 | 不要求 AI 识别 |
| equipment_brand | 品牌 | text | 选填 | 企业填写 | 按授权 | 原样保存 |
| equipment_model | 型号 | text | 选填 | 企业填写 | 按授权 | 原样保存 |
| equipment_quantity | 数量 | integer | 必填 | 企业填写 | 按授权 | 大于 0 |
| equipment_status | 使用状态 | enum | 必填 | 企业选择 | 按授权 | 枚举值需与后端 schema 核对 |
| equipment_photos | 设备照片/铭牌 | file[] | 选填 | 企业上传 | 默认私有 | 不要求购买年份；不由设备推算产能 |

### 2.6 企业申报产能（ENR-05、WB-17）
| 字段标识 | 标签 | 类型 | 必填 | 来源/编辑者 | 披露 | 校验/说明 |
|---|---|---|---|---|---|---|
| capacity_factory_id | 所属工厂 | relation | 必填 | 企业选择 | 按授权 | 当前企业可管理工厂 |
| capacity_product_id | 关联产品 | relation | 条件必填 | 企业选择 | 按授权 | 产品产能需关联具体产品 |
| capacity_process | 工序/能力说明 | text/textarea | 选填 | 企业填写 | 按授权 | 企业自述，不是平台校准 |
| capacity_quantity | 申报数量 | decimal | 必填 | 企业填写 | 按授权 | 大于 0 |
| capacity_unit | 数量单位 | text/enum | 必填 | 企业填写 | 按授权 | 与数量配对 |
| capacity_period | 申报周期 | enum/text | 必填 | 企业选择 | 按授权 | 如日/周/月；受控值待核对 |
| capacity_updated_at | 更新时间 | datetime | 系统生成 | 后端 | 按授权 | 系统记录，不允许客户端回填 |

### 2.7 质量与资质资料（ENR-06）
| 字段标识 | 标签 | 类型 | 必填 | 来源/编辑者 | 披露 | 校验/说明 |
|---|---|---|---|---|---|---|
| quality_system_description | 质量管理说明 | textarea | 选填 | 企业填写 | 默认私有 | 明确为企业自述 |
| certificate_name | 证书/资质名称 | text | 选填 | 企业填写 | 默认私有 | 不显示为 NOMI 认证 |
| certificate_issuer | 签发机构 | text | 选填 | 企业填写 | 默认私有 | 企业填写，不代表平台背书 |
| certificate_validity | 有效期 | date range | 选填 | 企业填写 | 默认私有 | 仅作为申报资料 |
| quality_attachments | 质量相关附件 | file[] | 选填 | 企业上传 | 默认私有 | 扫描与授权控制 |

## 3. 产品工作台表单

### 3.1 产品创建/编辑
字段沿用 2.4；编辑页面必须展示产品归属工厂和型号规格关系。更换实际生产工厂时需二次确认，并记录服务端变更历史（如支持）。

### 3.2 生产能力申报
字段沿用 2.6。UI 必须显式标注“企业申报”，不得出现“平台核验产能”“AI 校准产能”等措辞。

## 4. 合作消息表单（WB-10）

| 字段标识 | 标签 | 类型 | 必填 | 来源/编辑者 | 披露 | 校验/说明 |
|---|---|---|---|---|---|---|
| target_organization_id | 合作对象 | relation | 必填 | 用户选择 | 仅双方 | 必须是可见且允许联系的企业 |
| related_product_id | 关联产品 | relation | 选填 | 用户选择 | 仅双方 | 必须属于有权访问的对象 |
| related_factory_id | 关联工厂 | relation | 选填 | 用户选择 | 仅双方 | 受披露授权限制 |
| request_subject | 合作主题 | text | 必填 | 用户填写 | 仅双方 | 长度限制待 API schema 核对 |
| request_message | 合作需求 | textarea | 必填 | 用户填写 | 仅双方 | 禁止系统自动生成并冒充用户确认 |
| attachment_ids | 附件 | relation[] | 选填 | 用户选择/上传 | 仅双方 | 文件 clean 且会话双方有权访问 |

## 5. 生产拼单表单（WB-13，待 API 开发）

| 字段标识 | 标签 | 类型 | 必填 | 来源 | 披露 | 校验/说明 |
|---|---|---|---|---|---|---|
| group_title | 拼单标题 | text | 必填 | 企业填写 | 按发布可见范围 | 长度上限待定义 |
| product_id | 产品 | relation | 必填 | 企业选择 | 按授权 | 必须属于当前企业可管理范围 |
| model_id | 型号 | relation | 条件必填 | 企业选择 | 按授权 | 属于所选产品 |
| specification_id | 规格组合 | relation | 条件必填 | 企业选择 | 按授权 | 属于所选型号 |
| target_quantity | 目标数量 | decimal | 必填 | 企业填写 | 按拼单范围 | 大于 0 且单位必填 |
| quantity_unit | 数量单位 | text/enum | 必填 | 企业填写 | 按拼单范围 | 统一计量 |
| delivery_region | 交付地区 | text/relation | 待规则确认 | 企业填写 | 按拼单范围 | 地区精度待产品确认 |
| expected_delivery | 期望交付窗口 | date/range | 待规则确认 | 企业填写 | 按拼单范围 | 不得暗示平台承诺交付 |
| expires_at | 截止时间 | datetime | 必填 | 企业填写 | 按拼单范围 | 晚于发布时刻 |
| participation_quantity | 参与意向数量 | decimal | 条件必填 | 参与企业填写 | 参与方/发起方 | 每家参与方独立记录 |
| participation_status | 参与状态 | enum | 系统维护 | 后端 | 参与方/发起方 | 状态机待设计与 API 实现 |

## 6. 组织成员表单（WB-23/24，待 API 核对）

| 字段标识 | 标签 | 类型 | 必填 | 来源 | 披露 | 校验/说明 |
|---|---|---|---|---|---|---|
| invitee_identifier | 受邀账号/邮箱 | text | 必填 | 邀请人填写 | 当前企业管理员 | 唯一标识格式需身份系统确认 |
| invited_role | 企业成员角色 | enum | 必填 | 邀请人选择 | 当前企业管理员 | 只能授予邀请人有权授予的角色 |
| invitation_message | 邀请说明 | textarea | 选填 | 邀请人填写 | 受邀人 | 不包含密码或敏感凭据 |
| member_status | 成员状态 | enum | 系统维护 | 后端 | 当前企业成员 | 不允许客户端直接设定 |
| role_change_reason | 角色变更原因 | textarea | 条件必填 | 管理员填写 | 管理审计 | 敏感变更需审计 |

## 7. 联系需求表单（PUB-05）

| 字段标识 | 标签 | 类型 | 必填 | 来源 | 披露 | 校验/说明 |
|---|---|---|---|---|---|---|
| contact_person | 联系人 | text | 必填 | 访客填写 | 平台内部 | 长度与字符校验 |
| company_name | 公司名称 | text | 选填 | 访客填写 | 平台内部 | 不用于自动创建企业档案 |
| contact_email | 联系邮箱 | text/email | 必填 | 访客填写 | 平台内部 | 格式校验 |
| inquiry_topic | 需求主题 | enum/text | 必填 | 访客选择 | 平台内部 | 选项需内容确认 |
| inquiry_message | 需求内容 | textarea | 必填 | 访客填写 | 平台内部 | 长度限制待 API 定义 |
| privacy_consent | 隐私同意 | boolean | 必填 | 访客勾选 | 平台内部 | 未同意不得提交 |

## 8. 全局字段与安全规则

1. 所有 ID、租户归属、审核状态、创建者、更新时间、扫描状态等系统字段由服务端生成或控制。
2. 默认不公开企业联系人、精确地址、设备细节、附件和质量文件；披露必须有明确授权。
3. 文件字段只允许引用服务端签发的上传意图/文件 ID，不接受任意外部 URL 作为可信附件。
4. 数量必须与单位一起呈现；日期时间统一时区处理并明确显示。
5. 错误消息不得回显 token、签名 URL、内部路径或完整敏感 payload。
6. 每个字段的 API schema、数据库列、长度、枚举和约束需由实现阶段复核；发现不一致时更新目录而不是猜测数据库。
