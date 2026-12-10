# GNB P1 技术实施方案（评审稿）

- 版本：0.1
- 日期：2026-12-07
- 状态：待评审；不是已实现系统
- 目标：把 P0 双空间产品边界转成可实施的认证、企业主体、工厂档案和认领审核方案。

## 1. P1 范围与交付

### 本阶段做什么
1. 个人账号注册、登录、退出、邮箱验证和密码重置。
2. 企业主体资料创建与重复主体检查。
3. 运营者创建、编辑、搜索工厂档案。
4. 企业用户提交认领申请、上传认领证明。
5. 运营者审核认领、要求补充、拒绝、批准、冻结/撤销。
6. 审核通过后建立企业管理员关系。
7. 企业管理员只管理其已认领企业允许管理的企业资料。
8. 后端统一授权、审计和跨企业越权负向测试。

### 本阶段明确不做
产品/设备/工艺/产能完整编辑器、知识库全文解析、AI 助手、对外 API、CRM/客户池、商机匹配、手机 APP、复杂成员邀请和多级审批。P1 只建立必要扩展点，不提前开发。

### 交付物
- 可运行的前后端应用和数据库迁移
- 身份认证与会话管理
- 工厂档案基本 CRUD（运营者）
- 企业注册、主体登记、认领申请与人工审核
- 企业管理员资料管理的最小闭环
- OpenAPI 契约、迁移说明、测试报告、部署与备份说明

## 2. 技术栈建议（需评审，不表示仓库已配置）

| 层 | 建议 | 原因 |
|---|---|---|
| 后端 | Python 3.13 + FastAPI | API 清晰、类型约束和 OpenAPI 生成成熟 |
| 数据库 | PostgreSQL 16+ | 关系约束、事务、全文检索和 JSONB 足够支撑早期 |
| ORM/迁移 | SQLAlchemy 2 + Alembic | 显式模型、迁移可审计 |
| 前端 | Next.js + TypeScript | 运营者工作台和企业自助端共用一套 Web 应用 |
| UI | 轻量组件体系，桌面优先、响应式 | 用户主要自己使用，避免先做独立手机 App |
| 文件 | 私有对象存储接口；开发环境可本地私有目录 | 文件不走公开静态目录，未来可切 S3 兼容存储 |
| 检索 | PostgreSQL 全文检索 | 首期不增加向量数据库和额外运维负担 |
| 部署 | Docker Compose 起步 | 单实例部署、便于备份恢复和迁移 |

技术栈选择为建议基线。开始编码前应确认目标部署环境和是否沿用该栈。不得因为历史项目曾使用某个版本，就假定当前仓库已经具备该环境。

## 3. 身份认证与会话设计

### 3.1 推荐首期方案
- 邮箱 + 密码注册；邮箱验证后才可提交企业认领。
- 密码使用 Argon2id 哈希，绝不明文存储或写入日志。
- 登录使用服务端会话，浏览器通过 Secure、HttpOnly、SameSite Cookie 携带会话标识。
- 修改密码、重置密码、退出登录、管理员禁用账号时撤销相关会话。
- 对注册、登录、验证邮件重发、密码重置实施速率限制和反枚举响应。
- 邮件发送通过可替换的 SMTP/邮件服务适配器；开发环境使用本地邮件捕获工具，不把验证链接写入生产日志。
- 生产环境强制 HTTPS；Cookie 配置按部署域名确定。

### 3.2 暂不建议
- 首期不自建第二套密码库，不在 user_account 中增加 password_hash。
- 不允许客户端指定 issuer/JWKS URL，也不允许按相同 email 静默合并不同身份。
- 不在 JWT 中长期固化企业角色；membership 或会话状态变化后必须能及时撤销访问。

### 3.3 认证数据表建议
- user_account：内部账号主键、identity_provider、subject_id、联系邮箱/电话、账号状态；不存密码。
- auth_session：内部 user_account_id、不可复用会话标识哈希/提供方 session 句柄、expires_at、revoked_at、created_at、last_seen_at。
- auth_event：user_id nullable、event_type、必要的安全元数据、created_at。
- 邮箱验证和密码重置令牌首期由身份提供方管理；若未来自建认证，必须另立 ADR。

完整身份与会话边界见 `docs/architecture/ADR-001_IDENTITY_AND_SESSION_BOUNDARY.md`。

## 4. 企业主体、成员和认领模型

### 4.1 核心表建议
- enterprise：法律主体信息；国家/地区、注册机构、注册号、法定名称、状态。
- enterprise_membership：user_id、enterprise_id、role、status、created_at、ended_at。
- factory_profile：工厂研究档案；可在企业未注册时存在。
- factory_enterprise_link：经认领审核确认的主体—工厂关系；包含关系类型、有效期、状态和审核记录，避免直接覆盖 factory_profile.enterprise_id 丢失历史。
- enterprise_claim_request：申请人、目标工厂、拟关联主体、关系说明、状态、提交时间、审核人和审核意见。
- claim_attachment：认领专用附件，不复用企业知识库文档。
- claim_review_event：每次审核动作的追加记录。
- audit_event：身份、档案、认领和授权等关键操作审计。

### 4.2 约束建议
- 企业注册标识唯一键：country_code + registration_authority + registration_number；注册号缺失时不以企业名称做强唯一约束。
- 同一 factory_profile 同一时点只允许一个 active primary claim link；共同运营关系须显式建模。
- 一个企业可管理多个工厂档案。
- 企业账号注册不自动创建 membership。
- 只有 approved 的 claim 才能创建有效 enterprise_membership（首期 role=owner/admin，实际只启用一个主管理员）。
- membership 被禁用/终止后立即失去企业资源访问权。
- 所有状态变化写入不可静默覆盖的事件表。

### 4.3 认领状态机
submitted → under_review → approved / rejected / more_information_required
more_information_required → submitted（补充后重新提交）
submitted / under_review → withdrawn
approved → disputed / revoked（需记录原因和审核人）
disputed → approved / revoked（经复核）

状态变化只能通过服务层命令执行，不允许前端直接提交任意 status。认领申请通过前不授予管理权限。

## 5. P1 API 契约草案

统一前缀：/api/v1。JSON 请求/响应；错误返回稳定的 error_code、message、request_id。具体字段和 OpenAPI schema 在实现阶段固化。

### 5.1 认证
| 方法 | 路径 | 权限 | 用途 |
|---|---|---|---|
| POST | /auth/register | 公开 | 创建账号并发送验证邮件 |
| POST | /auth/login | 公开 | 创建会话 |
| POST | /auth/logout | 已登录 | 撤销当前会话 |
| GET | /auth/me | 已登录 | 当前用户与验证状态 |
| POST | /auth/verify-email | 带一次性令牌 | 验证邮箱 |
| POST | /auth/resend-verification | 已登录 | 重发验证邮件 |
| POST | /auth/password/forgot | 公开 | 发起密码重置，统一响应避免枚举 |
| POST | /auth/password/reset | 带一次性令牌 | 设置新密码 |

### 5.2 企业与档案
| 方法 | 路径 | 权限 | 用途 |
|---|---|---|---|
| POST | /enterprises | 已验证账号 | 提交企业主体资料（待审核/待核验） |
| GET | /enterprises/me | 有有效 membership | 查看当前企业资料 |
| PATCH | /enterprises/me | 企业管理员 | 修改允许自主管理的主体字段 |
| GET | /factory-profiles | 按权限过滤 | 搜索可见工厂档案 |
| POST | /operator/factory-profiles | 运营者 | 新建工厂情报档案 |
| GET | /factory-profiles/{id} | 按资源策略授权 | 查看档案 |
| PATCH | /operator/factory-profiles/{id} | 运营者 | 修改研究侧基础字段 |

### 5.3 认领
| 方法 | 路径 | 权限 | 用途 |
|---|---|---|---|
| POST | /factory-profiles/{id}/claims | 已验证账号 | 创建认领申请 |
| POST | /claims/{id}/attachments | 申请人 | 上传认领证明 |
| GET | /claims/{id} | 申请人/审核员 | 查看申请及状态 |
| POST | /claims/{id}/submit | 申请人 | 提交或补充后重新提交 |
| POST | /operator/claims/{id}/start-review | 运营者审核员 | 开始审核 |
| POST | /operator/claims/{id}/request-information | 运营者审核员 | 要求补充 |
| POST | /operator/claims/{id}/approve | 运营者审核员 | 批准并建立主体关联及管理员关系 |
| POST | /operator/claims/{id}/reject | 运营者审核员 | 拒绝并记录理由 |
| POST | /operator/claims/{id}/revoke | 运营者审核员 | 撤销已批准认领 |

### 5.4 运营者与企业端界面
- 运营者：档案列表、档案详情、创建/编辑、待审核队列、认领审核详情、审计事件查询。
- 企业：注册/验证、企业主体资料、认领申请、申请状态、认领通过后的企业资料基本维护。
- 第一版不向未认领用户开放“直接修改现有档案”；允许提交认领或申请新建主体。

## 6. 统一授权策略

建立单一服务层策略入口（例如 AuthorizationService），所有资源查询和操作必须使用它。

授权判定顺序：
1. 请求者身份有效，账号未禁用，会话未撤销。
2. 资源存在且状态允许访问。
3. 判断资源 owner/data_class。
4. 对企业资源检查有效 membership、角色和企业 ID。
5. 对共享资源检查 grant 的接收者、范围、目的、有效期和撤销状态。
6. 对 operator_private 资源，企业账号一律拒绝。
7. 执行操作并写审计事件。

强制要求：
- 数据库查询先带权限范围，不允许先取全量再在前端过滤。
- 搜索、列表、计数、详情、导出、附件上传/下载/预览、缩略图和后台任务共用授权规则。
- 错误响应不泄露其他企业资源是否存在。
- 会话、缓存和预签名 URL 的有效期必须与撤权策略协调。
- AI 检索后续必须在召回阶段按调用者权限过滤，不允许先跨租户召回再隐藏答案。

## 7. 文件安全（P1 认领附件；企业证照按第一维度模型预留）

- 文件对象私有存储，不放入 web root，不使用永久公开 URL。
- 上传先进入 quarantine 状态，完成大小、扩展名、MIME、文件签名检查；生产环境接入恶意文件扫描。
- 使用随机对象 key，禁止用户提供路径，防止路径穿越。
- 限制文件大小和允许类型；初期只开放 PDF、PNG、JPG、JPEG。
- 下载由后端授权后签发短时 URL，或由后端代理下载。
- claim_attachment 与企业知识库文档分离；认领通过后也不自动公开或转入企业知识库。
- 记录上传者、申请 ID、校验结果、哈希、大小、MIME、存储 key 和删除/保留状态。
- 生产存储介质、区域和备份策略需在部署 ADR 中确认。

## 8. 审计与隐私

至少审计：
- 登录成功/失败、验证、密码重置、会话撤销
- 企业主体创建和修改
- 工厂档案创建、编辑、关联主体
- 认领申请提交、补充、审核、批准、拒绝、争议、撤销
- 企业管理员启用/禁用
- 私有附件访问、下载和删除
- 授权创建、范围变更、撤销

审计事件记录 actor、action、resource、时间、request_id、结果和必要的 before/after 摘要；不得记录密码、完整令牌或不必要的文件内容。日志保留期限和个人数据删除策略在部署前确定。

## 9. P1 自动化测试门禁

### 认证
- 未验证邮箱不能提交认领。
- 错误密码不泄露账号是否存在。
- 过期/已消费令牌不可重复使用。
- 退出登录和重置密码后旧会话不可用。
- 禁用账号会话立即失效。

### 认领
- 注册账号不能直接管理工厂档案。
- pending/rejected/withdrawn claim 不创建有效 membership。
- approved claim 创建唯一有效主体关联和管理员关系。
- 重复申请、冲突申请和已认领档案按规则拒绝或进入人工处理。
- 撤销认领后旧管理员不能继续写入。

### 跨租户安全
- 企业 A 读取/修改企业 B 私有资源均失败。
- 企业 A 通过列表、搜索、计数、导出、附件 URL 也无法获知企业 B 私有资源。
- 企业账号不能读取 operator_private 笔记和内部附件。
- 未认领用户不能通过修改路径 ID 获得写权限。
- 授权撤销后缓存和下载链路失效。

### 数据完整性
- 注册号组合唯一性生效。
- 认领关联有真实外键和唯一约束。
- 删除/撤销不级联抹除审核历史。
- 审计事件与业务事务保持一致或采用可靠 outbox 机制。

P1 合并前要求：迁移可在空数据库完整执行；后端单元/集成测试通过；关键越权负向测试通过；前端构建通过；部署与备份恢复演练有记录。任何一项没有执行证据都标记为未验证。

## 10. 实施顺序与阶段门禁

### P1-A：仓库与运行环境审计
只读检查仓库、默认分支、分支、工具链、部署目标；输出环境事实清单。不得假设本地旧环境仍然存在。

**2026-12-07 GitHub 只读审计结果：** 仓库默认分支为 main；main 当前只有 README.md 与 .gitignore；PR #22 的 Draft 分支包含产品/架构设计文档，没有应用源码、数据库迁移、数据库连接配置、CI 工作流或部署配置。当前无法从 GitHub 证据确认可连接的 PostgreSQL 实例或实际运行环境。

### P1-B：ADR 与物理模型
确认认证、企业标识、claim workflow、存储、备份和数据保留；形成 PostgreSQL 物理表、索引、外键和迁移设计。

第一维度（企业主体、网站/联系方式、品牌、全球工厂/生产场所、来源与变更历史）已形成 PostgreSQL DDL 设计稿，位于 docs/database/。它是待评审的物理结构草案，不是 Alembic migration，也没有在真实数据库执行。

### P1-C：后端基础
应用配置、数据库连接、迁移、认证、会话、错误处理、审计基础。

### P1-D：工厂档案与企业认领
实现运营者档案 CRUD、企业主体提交、认领附件、人工审核和管理员关系。

### P1-E：前端最小闭环
运营者工作台和企业自助端页面；桌面优先，手机浏览器可用，不做独立 App。

### P1-F：安全与交付验证
执行所有测试门禁、构建、部署、备份恢复和权限复核，形成可追溯报告。

## 11. 待确认的决策清单（默认建议）

| 决策 | 默认建议 | 状态 |
|---|---|---|
| 认证 | 邮箱+密码+验证邮件 | 建议，待确认 |
| 企业管理员 | 首期每个企业一个主管理员 | 建议，待确认 |
| 企业主体审核 | 首期人工审核 | 建议，待确认 |
| 文件存储 | 私有存储适配层；部署后选择本地或 S3 兼容 | 建议，待确认 |
| 部署 | Docker Compose 单实例起步 | 建议，待确认 |
| 检索 | PostgreSQL 全文检索 | 建议，待确认 |
| 国家/地区 | 首期先明确中国主体，数据模型保留国际化字段 | 建议，待确认 |

## 12. 当前实现状态

截至 2026-12-08，本分支已更新以下事实：

- P0 产品/安全文档仍是业务与权限设计基线；本文件仍是 P1 技术方案，不代表完整应用已经实现。
- 仓库已有前端静态原型 `prototype/`，并已建立 FastAPI 后端工程骨架：配置加载、应用工厂、`/api/v1/health`、`/api/v1/health/db` 和异步数据库会话。当前尚无真实认证接口、供应商业务 API 或正式前端工程。
- 数据库 DDL 已扩展为 001—004 四份 SQL，合计 84 张表。
- PostgreSQL 16 GitHub Actions 实际执行记录：Run [48081069899](https://github.com/zhufengwei/GNB/actions/runs/48081069899)，四份 SQL 按依赖顺序执行成功；84 张表、外键有效性、准入唯一索引和 operator-private CHECK 断言均通过。
- 上述 CI 使用临时 PostgreSQL 服务容器，不代表本地数据库或生产数据库已部署，也不代表业务 API、租户隔离、对象存储、备份恢复或运行时权限测试通过。
- 已新增 Alembic 配置和 `0001_initial_schema` 空库基线 revision；revision 按 001→004 顺序执行随仓库版本化的 SQL 文件。该迁移链已提交，但截至本文件更新时，Alembic 空库 CI 尚在运行，尚不能宣称迁移验证通过。原 docs/database SQL 仍保留为设计/审计源文件；后续结构变化必须新增 Alembic revision。
- 原 `docker-compose.yml` 仍只挂载 001、002；完整四文件测试使用独立的 `docker-compose.schema-test.yml` 与 CI workflow。不得将现有主 Compose 的首次初始化误认为已加载全部 84 张表。
- `user_account` 当前是外部身份提供方 subject 映射，不存储密码。ADR-001 已明确外部 OIDC 身份与内部账号、企业 membership、服务端会话的边界；具体身份提供方尚未选定。
- 已新增 Backend CI，正在验证 Python 3.13 依赖安装、Alembic 空库初始化、API health 测试和 Ruff lint；测试结论以 GitHub Actions 最终结果为准。
- 目前没有业务运行时、认证、租户权限隔离、对象存储授权或备份恢复测试通过的证据。

下一步门禁：先取得 Backend CI 全绿并修复迁移问题，再实现认证提供方适配器、账号映射和服务端会话；之后才进入企业申请/工厂认领 API。不得在生产数据库执行初始基线。


## 13. 第一维度补充：企业代表人与证照文件

第一维度物理模型新增：
- `enterprise_representative`：企业法定代表人/当地登记制度对应代表人角色。仅保存姓名、角色/职务、有效期和状态；不保存非必要身份证件号码或影像。
- `enterprise_document`：企业营业执照、海外公司注册证书/登记摘录等证照逻辑档案。
- `enterprise_document_version`：证照文件不可变版本及私有对象存储元数据。

文件安全范围相应扩展：P1 的文件安全设计不仅适用于 `claim_attachment`，也适用于企业证照版本。两类文件用途和权限边界不同，不能混表或在认领通过后自动转换。企业证照默认私有；任何下载、预览、文本提取和 AI 读取都必须执行后端权限检查、记录审计并遵守授权撤销。

AI 证照处理只生成待企业确认的字段候选，不得自动覆盖企业主体字段；“文件已上传”“字段已提取”和“证照已核验”是三个不同状态。

该补充属于第一维度数据库设计，不代表已实现文件上传、OCR、核验服务或 AI 读取功能。
