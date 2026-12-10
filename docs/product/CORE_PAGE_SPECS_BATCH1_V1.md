# NOMI 核心页面规格 V1.0（第一批）

- 依据：当前 main 后端请求模型及产品基线
- 对应页面 ID：WB-01、WB-02、WB-04~07、WB-08~10、WB-14~17、ENR-01~11、ADM-02~08
- 本文只定义第一批关键页面的可设计内容；字段仍需通过响应模型/数据库约束及浏览器联调最终验收。
- 后端未提供的能力明确标为“接口待开发”，不允许用静态假数据伪装。

## 1. WB-01 工作台首页

### 目标与角色
企业 owner/admin/editor/viewer 登录后的业务入口。首页展示当前企业权限范围内的真实业务状态。

### 页面结构
1. 顶栏：NOMI 标识、当前企业选择器、通知/账号入口。
2. 左侧：九个一级模块导航。
3. 主区：欢迎区（当前企业名）、待处理事项、近期合作消息、产品/工厂摘要、快捷入口。
4. 页面底部/侧栏：数据更新时间与必要提示。

### 数据与交互
- 数据源：`GET /workbench/summary`。
- 当前企业上下文来自 `GET /workbench/organizations`。
- 快捷入口：企业搜索、创建产品、查看合作消息、查看工厂档案。
- 仅展示 API 返回且当前用户有权查看的数据；缺少某个汇总字段时隐藏该区块或显示“暂无数据”，不得自行计算虚假 KPI。

### 状态
首次加载、空企业、无成员权限、接口失败、部分模块无数据。viewer 不显示写操作快捷入口。

### 验收
切换企业后首页摘要必须重新加载；用户不能看到其他企业的数据。

## 2. WB-02 企业搜索列表

### 目标与角色
企业成员在 NOMI 内部发现已入驻且授权披露的企业、工厂和产品。

### 页面结构
- 页面标题与说明：“搜索 NOMI 平台内可发现的企业与产品”。
- 搜索框：关键词（后端要求 q 至少 2 字，最多 160 字）。
- 实体类型筛选：all 及后端 SearchEntityType 实际枚举值。
- 结果列表：实体名称、实体类型、可见摘要、位置（若允许披露）、相关产品/工艺摘要（仅当 API 返回）。
- 行操作：查看详情、收藏、发起合作（仅在 API/权限支持时显示）。
- 分页：limit 最大 50，offset 分页。

### API
`GET /workbench/search?enterprise_id=...&q=...&entity_type=...&limit=...&offset=...`
`POST /workbench/partners` 收藏，字段：enterprise_id、target_enterprise_id、可选 note（最多 500 字）。
`DELETE /workbench/partners/{target_enterprise_id}` 取消收藏（以实际路由为准）。

### 规则
- 搜索仅查询 NOMI 平台内部记录。
- 后端必须先按目录可见性和当前成员权限过滤。
- 搜索结果不能泄露未授权联系人、商业价格、文件或内部产能。
- 搜索命中不自动建立合作关系。

### 验收
测试公开、平台可见、指定伙伴可见和私有记录；viewer 可以搜索/查看授权数据但不能收藏/发起写操作（以 API 权限实际配置为准）。

## 3. WB-04~07 产品中心

### 产品列表
- 数据源：`GET /workbench/products?enterprise_id=...`。
- 列建议：产品名称、分类、品牌、实际生产工厂数、型号数、更新时间、操作。
- 搜索/分页/筛选只在 API 支持时开放；不得前端伪造总数。
- 空状态提供“创建产品”入口（仅写角色）。

### 新建/编辑产品
后端请求模型可确认的字段：
- enterprise_id（必需）
- product_name（必填，1–300 字）
- category_name（可选，最多 160 字）
- description（可选）
- material（可选，最多 240 字）
- brand_name（可选，最多 240 字）
- factory_relations（至少 1 个实际工厂关系）
- models（可多个）
- moqs（可多个）
- price_tiers（可选；价格默认 private，可设 platform 或 selected_partners）

### 型号、规格与 MOQ
- ProductModel：model_code、model_name。
- ProductVariant：variant_code、variant_name。
- Specification：attribute_name、attribute_value、unit_code、sort_order。
- MOQ：minimum_quantity、unit_code，支持 model_index/variant_index 关联具体型号或规格。
- 价格阶梯：数量区间、币种、价格、计价单位、可见范围、有效期。
- 页面必须让用户清楚看到 MOQ/价格关联到哪个型号/规格，避免把产品级与型号级 MOQ 混为一谈。

### 重要边界
- 至少关联一个实际生产工厂。
- 产品登记不是生产真实性认证。
- 价格默认私有，披露需显式选择授权范围。
- 图片上传能力需单独核实；现有产品请求模型中不能仅凭产品图片字段推断上传接口已存在。

### 验收
创建一个产品、两个型号、每个型号多个规格组合，设置不同 MOQ 并关联不同工厂；保存后重新读取，关系保持一致。

## 4. WB-08~10 合作消息

### 收件箱
- API：`GET /workbench/messages?enterprise_id=...&box=inbox|sent|all&unread_only=...`。
- 列表展示主题、发送/接收企业、消息来源/会话类型、最后更新时间、未读状态、处理状态（仅 API 返回字段）。
- 不把 AI 外部线索、爬虫结果放进内部收件箱。

### 发起合作
请求模型字段：
- enterprise_id
- recipient_enterprise_id
- conversation_type（使用后端枚举值）
- subject（必填，最多 240 字）
- body（必填，最多 10000 字）

### 会话详情与动作
- `GET /workbench/messages/{conversation_id}`
- `POST /{conversation_id}/read`
- `POST /{conversation_id}/decision`，decision 为 accept/decline
- `POST /{conversation_id}/replies`，body 最多 10000 字

### 验收
检查发送方、接收方、当前企业、未读状态、已读、接受/拒绝和回复的真实闭环；防止非参与企业读取或回复会话。

## 5. WB-14~17 工厂档案、设备和产能

### 工厂创建/编辑
已确认请求字段包括：
- enterprise_id
- profile_name（必填）
- profile_description（可选）
- relation_type：owner/operator/authorized_manager/partner/other
- facility_name、facility_kind
- country_code、admin_area_1、city、admin_area_2、address_line、postal_code
- production_status 与 facility_relation_type（使用后端实际枚举）

页面分区：工厂基本信息、场地地址、企业与工厂关系、生产状态。

### 设备登记
字段：equipment_category、equipment_name、brand、model、quantity、equipment_source、equipment_status、可选 facility_id、notes。
- 不采集购买年份。
- 不要求每台设备填理论产能。
- 不根据设备数量推算实际产能。

### 产能申报
字段：可选 product_id、capacity_type、quantity、quantity_unit、period_type（day/month/year/period）、period_start、period_end、statistic_date。
- 产能必须标注单位、周期、统计日期。
- 页面醒目标注“企业自主申报”。
- 不将申报值呈现为 NOMI 已核验数据。

### 验收
同一企业创建两个工厂，分别登记设备和产品产能；切换工厂时不串数据。设备表单没有购买年份字段。

## 6. ENR-01~11 企业入库申请

### 申请总览
- `POST/GET /supplier-applications` 创建/列出申请。
- `GET /supplier-applications/{application_id}` 读取申请。
- 显示申请类型、当前状态、步骤完成度、最后更新时间和下一步操作（以 API 返回为准）。

### 六步资料
- 步骤内容以 `StepCode` 和 `application_steps.py` 的字段级校验为准。
- 保存：`PUT /supplier-applications/{id}/steps/{step_code}`，body 包含 payload 和 step_status（in_progress/complete）。
- 保存反馈：未保存、保存中、已保存、保存失败。
- 允许返回修改；已提交修订快照不能被覆盖。

### 附件
- 先创建一次性 upload intent，再上传附件。
- 展示文件名、大小、类型、版本和扫描状态。
- 扫描 unavailable/scanning/infected 时禁止下载；只有可信 clean 才可下载。
- 失败上传需明确告知并允许安全重试。

### 提交与历史
- 提交：`POST /supplier-applications/{id}/submit`。
- 修订历史：`GET /supplier-applications/{id}/revisions`。
- 提交前展示声明和资料完整性检查。
- 提交后明确显示“已提交，等待平台审核”，不能显示“已入库”。

### 补充资料
平台要求补充后，显示平台意见、对应资料步骤和重新提交入口。页面不得允许用户修改历史提交快照。

## 7. ADM-02~08 平台审核工作区

### 审核队列
- API：`GET /platform/supplier-applications`，limit 25 默认、最大 100，offset 分页。
- 列建议：申请主体、申请类型、提交时间、状态、当前处理人（若 API 返回）。
- 只有具备 `supplier_application.read` 的平台用户可访问。

### 审核详情
- API：`GET /platform/supplier-applications/{application_id}`。
- 主区展示提交时不可变修订快照；右侧/顶部展示当前状态、提交时间、审核历史和允许的动作。
- 附件区通过平台附件 API 读取，下载必须 clean。

### 审核动作
- 开始审核：要求 `supplier_application.review`。
- 要求补充：要求 `supplier_application.request_supplement`。
- 通过/拒绝：要求 `supplier_application.decide`。
- 动作请求可包含 comment（最多 5000 字）；拒绝/补充意见是否必填以实际接口校验为准。
- 每次操作前显示对象、动作和后果，成功后刷新申请状态和审核时间线。

### 验收
用无权限平台账号验证页面不可访问；用只有 read 权限的账号验证不能执行审核动作；对同一申请重复提交状态动作时，显示后端冲突而非假成功。

## 8. 页面规格未覆盖的项目

生产拼单、组织成员邀请/管理、通用文件中心、平台供应商 CRUD、平台统计首页、审计查询等页面必须先完成 API 需求和权限设计，当前不得作为已实现页面验收。
