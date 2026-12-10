# NOMI 后端 API 开发任务清单 V1.0

- 基线：`API_PAGE_COVERAGE_AUDIT_V1.md` 静态源码审计
- 目标：把页面规格中的后端缺口变成可排期、可验收的开发任务
- 状态：需求/接口草案；不是已实现 API，不可直接视为 OpenAPI 合约
- 原则：复用现有企业成员校验、平台权限体系、文件资产和审计机制；禁止重复造已有产品/工厂/消息能力。

## 0. 实施前统一约束

1. 所有企业业务请求显式传入 enterprise_id 时，服务端必须校验当前账号 active membership、资源归属和操作权限；不能信任客户端传来的租户 ID。
2. 所有文件下载/公开展示必须同时满足对象授权与可信扫描状态 clean；扫描器 unavailable、pending、failed 均禁止下载。
3. 平台运营 API 使用细粒度 platform permission code，不使用硬编码 admin 角色判断。
4. 所有写操作采用事务；关键状态变化写审计事件；并发更新使用状态/版本冲突保护。
5. 响应不得返回未授权企业字段、私密联系人、精确地址或内部文件存储路径。
6. 统一分页、排序、过滤、错误结构和 request ID；写操作成功必须以数据库提交结果为准。
7. 新增端点先写 schema/权限/服务层测试，再开放前端入口；不得用 mock 数据冒充接口。

## 1. P0 — 产品媒体/图片 API

**原因**：产品详情读取 product_image 元数据，但当前没有可用的产品媒体上传/绑定路由；产品图片搜索/产品目录无法形成完整企业自助流程。

### 建议接口
| 方法 | 路径 | 用途 |
|---|---|---|
| POST | `/workbench/products/{product_id}/images/upload-intents` | 创建产品图片上传意图 |
| POST | `/workbench/products/{product_id}/images` | 将已扫描 clean 的文件版本绑定到产品/型号/variant |
| GET | `/workbench/products/{product_id}/images` | 获取当前产品图片列表 |
| PATCH | `/workbench/products/{product_id}/images/{image_id}` | 更新 caption、sort_order、is_primary |
| DELETE | `/workbench/products/{product_id}/images/{image_id}` | 解绑产品图片，不直接删除原始文件资产 |

### 请求与规则
- 上传意图需声明企业、产品、文件名、媒体类型、大小；服务端校验 MIME/大小白名单。
- 绑定时校验 file asset 属于当前企业、扫描状态 clean、文件未被隔离/删除。
- 可选 model_id/variant_id 必须属于当前 product。
- 每个产品最多一个主图；排序由服务端校验。
- 图片披露范围继承产品目录授权，不允许绕过企业目录可见性。
- 图片 URL 使用短期授权下载或受控媒体代理；不返回对象存储永久公开地址。

### 验收
跨企业产品 ID 无法绑定；pending/failed/unavailable 文件无法绑定或展示；主图唯一；解绑不破坏其他业务附件引用；图片元数据刷新后与服务端一致。

## 2. P0 — 企业成员管理 API

**原因**：当前只有企业列表查询，没有成员邀请/成员管理端点；WB-22~24 无法完整启用。

### 建议接口
| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/workbench/organizations/{enterprise_id}/members` | 当前企业成员列表 |
| POST | `/workbench/organizations/{enterprise_id}/invitations` | 创建邀请 |
| GET | `/workbench/organizations/{enterprise_id}/invitations` | 邀请列表 |
| POST | `/organization-invitations/{token}/accept` | 接受邀请 |
| POST | `/workbench/organizations/{enterprise_id}/invitations/{id}/revoke` | 撤销邀请 |
| PATCH | `/workbench/organizations/{enterprise_id}/members/{account_id}` | 变更成员角色/状态 |
| DELETE | `/workbench/organizations/{enterprise_id}/members/{account_id}` | 移除成员 |

### 规则
- 角色建议先沿用现有 owner/admin/editor/viewer，不在本任务中扩展角色矩阵。
- 只有 owner/admin 可管理成员；操作者不得授予高于自身可授予范围的角色。
- 最后一个 active owner 不得被移除或降级。
- 邀请令牌一次性、限时、不可明文写日志；重复邀请有幂等处理。
- 邀请接受后需确认目标账号身份；邀请不能让用户自动加入未授权企业。
- 角色/状态变更写平台/企业审计事件，记录操作者、目标、前后值和原因。
- 平台人员的 platform role assignment 与企业成员关系严格分离。

### 验收
viewer 无写权限；跨企业成员不可见；邀请过期/撤销不可接受；最后 Owner 保护；重复提交不产生重复成员；并发角色变更返回 conflict。

## 3. P1 — 通用企业文件中心 API

**原因**：供应商申请附件 API 绑定 application，不是企业任意文件中心。

### 建议接口
| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/workbench/files` | 按企业、对象类型、分类、扫描状态分页 |
| POST | `/workbench/files/upload-intents` | 创建企业文件上传意图 |
| POST | `/workbench/files/{file_id}/bindings` | 关联工厂/产品/业务对象 |
| GET | `/workbench/files/{file_id}` | 文件元数据、授权与版本 |
| GET | `/workbench/files/{file_id}/versions` | 版本历史 |
| POST | `/workbench/files/{file_id}/versions` | 上传新版本 |
| PATCH | `/workbench/files/{file_id}/disclosure` | 调整披露范围 |
| GET | `/workbench/files/{file_id}/download` | 安全下载 |

### 规则
- 文件资产与业务对象绑定分离；一个文件可按产品规则允许多对象引用，但不得跨租户引用。
- 分类、来源、上传人、更新时间、版本、扫描状态、披露范围均可追踪。
- 默认 private；公开/平台/指定合作伙伴范围必须由企业有权限成员明确授权。
- 替换版本不覆盖历史版本；下载只允许当前有效且 clean 的版本。
- 不提供客户端任意路径或任意 URL 作为文件来源。

### 验收
租户隔离、授权隔离、版本不可篡改、扫描失败阻断、撤销披露后旧下载链接失效。

## 4. P1 — 生产拼单 API

**原因**：现有消息类型 group_production_invitation 不是拼单对象和参与意向状态机。

### 建议接口
| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/workbench/group-productions` | 列表与筛选 |
| POST | `/workbench/group-productions` | 创建草稿/发布 |
| GET | `/workbench/group-productions/{id}` | 详情 |
| PATCH | `/workbench/group-productions/{id}` | 编辑 |
| POST | `/workbench/group-productions/{id}/publish` | 发布 |
| POST | `/workbench/group-productions/{id}/close` | 关闭 |
| POST | `/workbench/group-productions/{id}/participations` | 提交参与意向 |
| PATCH | `/workbench/group-productions/{id}/participations/{participation_id}` | 修改/撤回意向 |
| GET | `/workbench/group-productions/{id}/participations` | 发起方查看参与方（受权限控制） |

### 状态建议
拼单：draft → published → closed/expired/cancelled。
参与意向：submitted → accepted/declined/withdrawn。
上述为产品状态建议，最终需对照已有迁移中的状态字段与约束，不得重复定义冲突枚举。

### 规则
- 数量必须有单位；参与方意向逐企业独立保存。
- 汇总必须标注“意向数量”，不能表述为订单量或已承诺交付。
- 拼单不处理支付、资金托管、合同、质量保证和平台履约担保。
- 仅允许发起企业编辑/关闭；截止后不可新增意向。
- 通知可复用现有消息基础设施，但消息只是通知，不是拼单主记录。

## 5. P1 — 平台供应商目录只读 API

**原因**：平台审核队列仅代表申请处理，不等于核心供应商管理目录。

### 建议接口
| 方法 | 路径 | 用途 |
|---|---|---|
| GET | `/platform/suppliers` | 已入库核心供应商列表 |
| GET | `/platform/suppliers/{enterprise_id}` | 企业入库档案 |
| GET | `/platform/suppliers/{enterprise_id}/factories` | 关联工厂摘要 |
| GET | `/platform/suppliers/{enterprise_id}/products` | 产品目录摘要 |
| GET | `/platform/suppliers/{enterprise_id}/history` | 申请、审核、企业更新历史 |

### 规则
- 默认只读；不得允许运营人员直接代企业改写申报事实。
- 展示来源、申报时间、最近更新时间和授权披露摘要。
- 企业纠错应走有原因、有操作者、有前后值的专门流程。
- 平台审核通过状态不显示为工厂质量认证或实地核验。

## 6. P2 — 平台运营统计与审计查询

### 建议接口
| 方法 | 路径 | 权限 |
|---|---|---|
| GET | `/platform/dashboard/summary` | `platform.dashboard.read` |
| GET | `/platform/audit-events` | `platform.audit.read` |

统计 API 返回明确统计口径、时间范围和 generated_at；不以空值伪造 0。
审计 API 支持 actor/action/resource/outcome/time/request_id 分页筛选，敏感 metadata 脱敏，只读，不提供删除/编辑。

## 7. 与现有 API 的复用清单

不应重写：
- 产品基础 CRUD、型号/variant/规格/MOQ/价格阶梯数据模型。
- 工厂、设备、产能列表/新增。
- 企业目录可见性与企业/工厂/产品搜索。
- 合作消息收件箱、详情、回复、接受/拒绝。
- 入库申请分步骤草稿、提交修订快照、平台审核状态迁移。
- 平台角色授权与申请附件扫描链。

新 API 应在这些既有能力上补足缺口，并通过回归测试保护已有行为。

## 8. 实施顺序与交付门槛

1. P0 产品媒体 API 与企业成员管理 API：先完善契约、权限、测试，再开发。
2. P1 文件中心与拼单：先核对现有迁移表结构和约束，再确定 API schema，避免重复建表。
3. P1 平台供应商目录：明确“入库供应商”查询口径和授权披露。
4. P2 dashboard 与审计检索。
5. 每个阶段要求：Alembic upgrade head、pytest、Ruff、PostgreSQL 16 schema CI、权限/租户隔离测试全部通过；前端联调后再标记可用。
