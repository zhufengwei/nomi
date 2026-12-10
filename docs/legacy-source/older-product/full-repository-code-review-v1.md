# GNB 全仓库代码与架构审查报告 V1.0

- 审查日期：2026-12-06
- 审查对象：`zhufengwei/GNB`，`main` 分支
- 审查方式：GitHub 仓库只读检查；读取目录树、关键源文件、治理文档、CI 工作流、PR 元数据与工作流 Job 结果
- 审查范围：工程结构、后端、前端、数据库迁移、调查/证据治理、身份权限、安全、测试、部署、AI 客户方向
- 本报告性质：审查记录与整改建议；不是业务模型批准、不是安全认证、不是生产上线验收
- 代码变更：无
- 数据库变更：无
- 冻结标准/139 实体变更：无

## 1. 执行摘要

**总体结论：工程基础已建立，正式业务系统尚未实现；当前不具备正式业务上线条件。**

仓库结构清晰，Phase 0 工程基础包含 FastAPI、Next.js、PostgreSQL、Alembic、基础安全中间件和 CI。正式后端目前只有健康检查接口；正式数据库迁移只有 `platform_metadata`；前端是产品介绍首页；销售 CRM 是独立 SQLite 原型，不属于正式业务系统。

P0.1 冻结基线与 P1-B 门禁明确禁止在未批准前生成正式业务表、SQL 和迁移。该约束应继续遵守，不能把“没有业务表”直接判定为代码缺陷，也不能为了赶进度绕过治理门禁。

本次同时发现若干文档状态不一致，以及产品方向演进后尚未进入正式需求基线的 AI 机器客户能力。

## 2. 审查证据与范围

本次检查了以下关键区域：

- 根目录：`README.md`、`.env.example`、`.gitignore`
- 后端：`backend/app/main.py`、`api/v1`、`core`、`db`、`alembic`、`tests`
- 前端：`frontend/src/app`、`components`、`lib/api/client.ts`、`next.config.ts`
- 基础设施：`infrastructure/docker/docker-compose.yml`、初始化脚本、CI
- 治理与数据：`docs/00-governance`、`docs/01-product`、`docs/02-database`、`docs/03-architecture`、`docs/04-security`、`docs/05-development`、`docs/06-survey-standards`
- 原型：`prototype/sales_crm`
- GitHub：main 分支保护状态、最近工作流 Job、PR #17、PR #18

未执行本地容器启动、动态渗透测试、真实企业数据测试或生产环境验证；报告不对这些未执行事项作通过声明。

## 3. 当前实现状态

| 层面 | 已实现 | 尚未实现 |
|---|---|---|
| 后端 | FastAPI 应用工厂、配置校验、日志、统一错误、请求 ID、安全响应头、CORS、请求体限制、PostgreSQL 会话与事务基础 | 正式认证、企业/工厂业务 API、调查 API、证据 API、能力检索/匹配 API、机器客户 API |
| 数据库 | PostgreSQL 连接、Alembic、最小权限运行账号初始化、platform_metadata | 正式业务表、正式身份/授权/审计/工厂能力/调查证据数据模型 |
| 前端 | Next.js 首页、站点导航、国际化、API 请求封装、错误/加载页面 | 注册登录、企业认证、调查员 PWA、企业档案、工厂能力工作台、采购搜索、询盘 |
| CRM 原型 | SQLite 隔离原型、销售工作台流程与原型回归测试 | 正式 PostgreSQL 持久化、正式身份认证、正式租户隔离；原型身份头不可作为安全授权 |
| CI | 后端/前端检查、PostgreSQL 迁移与漂移检查、原型回归、依赖审计步骤 | 浏览器 E2E、PWA 离线/同步、上传链路、并发/恢复、跨租户安全验收 |

### 3.1 后端

关键文件：`backend/app/main.py`、`backend/app/core/config.py`、`middleware.py`、`exceptions.py`、`db/session.py`、`db/models.py`。

审查判断：

- 模块化单体结构适合当前阶段，没有必要提前拆微服务。
- 数据库连接池、连接预检、连接超时、语句超时和显式事务提交机制已经建立。
- 错误响应统一，数据库异常日志避免输出可能包含行数据的驱动错误详情。
- 请求 ID 字符集限制、访问日志字段白名单、安全响应头与 CORS 白名单均有实现。
- `models.py` 只有 `PlatformMetadata`，符合当前禁止提前创建业务表的治理要求。
- 当前 API 路由只有健康检查，不应对外宣称已经具备企业业务能力。

### 3.2 前端

关键文件：`frontend/src/app/page.tsx`、`frontend/src/lib/api/client.ts`、`frontend/next.config.ts`。

审查判断：

- 首页为产品介绍/定位展示，不是业务控制台。
- API 封装能够处理统一错误结构、请求参数与 no-store 请求。
- 安全响应头已设置；生产 CSP 仍使用 `unsafe-inline`，属于后续加固项。
- 未发现正式登录、成员管理、企业认证、调查任务、档案、搜索、询盘等业务页面和交互。
- 目前不能把前端展示页描述为已经交付的企业调查或采购系统。

### 3.3 数据库与治理

关键文件：`GNB_PROJECT_BASELINE.md`、`GNB_DEVELOPMENT_STATUS.md`、`GNB_REMEDIATION_STATUS_2026-12-05.md`、P1-B 阻断登记与就绪评估。

审查判断：

- P0.1 冻结了九大域、139 个实体及核心事实/证据/核验/版本/报告/授权边界。
- P1-B 当前登记为 BLOCKED；U01 三个实体仅找到名称，215 指标完整性门禁未满足。
- 物理字段映射、主外键、索引、RLS、业务迁移和业务表均未进入实施。
- 当前不应创建业务表，也不应通过临时 JSONB 大字段、SQLite 正式化或旁路数据库绕过门禁。

## 4. 问题与整改登记

严重级别说明：

- **BLOCKER**：阻止进入正式业务实施/上线的门禁或缺失能力。
- **HIGH**：正式业务开发前必须完成的安全、数据或产品设计。
- **MEDIUM**：正式试点前应完成的工程质量与运维事项。
- **DOC**：文档事实、版本或状态需要统一。

| 编号 | 级别 | 发现 | 证据位置 | 建议整改/放行条件 |
|---|---|---|---|---|
| GNB-AUD-001 | BLOCKER | P1-B 仍为 BLOCKED；U01 三实体原始定义未找到，215 指标门禁未满足 | `docs/02-database/P1-B_READINESS_ASSESSMENT_V0.1.md`、`P1-B_BLOCKER_REGISTER_V0.1.md` | 按既有治理决策关闭硬门禁或取得正式书面豁免；另行批准物理设计；不得用代码绕过 |
| GNB-AUD-002 | BLOCKER | 正式业务系统尚未实现；无正式业务表、业务 API 或业务前端 | `backend/app/api/v1`、`backend/app/db/models.py`、`backend/alembic/versions`、`frontend/src/app` | 等待数据模型门禁批准后，按业务域分阶段实现并逐阶段验收 |
| GNB-AUD-003 | HIGH | 正式认证、会话、机器身份、企业成员授权与租户/行级权限未实现 | `docs/00-governance/GNB_REMEDIATION_STATUS_2026-12-05.md` R-01/R-02；`docs/04-security/SECURITY_BASELINE.md` | 设计人类用户与机器客户身份；服务端授权；租户/企业/资源范围；跨租户负向测试；凭证轮换与撤销 |
| GNB-AUD-004 | HIGH | 新的“AI 是采购客户”方向尚未纳入已批准需求。现有 CR-01 是 AI 辅助公开企业发现，不是外部 AI Agent 作为 GNB 客户查询工厂能力 | `docs/01-product/GNB_AI_ENTERPRISE_DISCOVERY_CHANGE_APPROVAL_2026-12-05.md` | 单独提交产品变更：机器客户身份、API 契约、授权字段范围、证据返回、调用计量、速率限制、审计和撤销；不得把 CR-01 扩大解释 |
| GNB-AUD-005 | HIGH | 工厂能力分类/参数、客户采购需求与工厂能力的匹配契约尚未形成可实施的数据/API设计 | `docs/00-governance/GNB_PROJECT_BASELINE.md`、`docs/02-database` | 先形成行业能力本体与参数字典；区分工厂事实、企业声明、现场观察、客户需求和模型推测；未知值保持未知 |
| GNB-AUD-006 | HIGH | 原型使用请求头模拟角色/客户/调查员身份；不能用于正式认证或权限 | `prototype/sales_crm/README.md`、`GNB_REMEDIATION_STATUS_2026-12-05.md` §4 | 原型继续隔离；正式系统不得信任客户端角色头；由服务端认证上下文和权限策略决定访问 |
| GNB-AUD-007 | HIGH | 正式审计防篡改、保留、备份与恢复策略尚未建立 | `docs/04-security/SECURITY_BASELINE.md`、`GNB_REMEDIATION_STATUS_2026-12-05.md` R-06 | 在正式数据库设计中确定追加写、独立审计权限、备份保留、恢复演练和审计查询授权 |
| GNB-AUD-008 | MEDIUM | 当前统一请求体限制默认 1 MiB，不适合直接承载调查照片/视频上传 | `backend/app/core/config.py`、`backend/app/core/middleware.py` | 大文件采用对象存储直传/分段上传与元数据 API；设置文件类型、大小、哈希、恶意文件检测和授权规则；不要简单提高 JSON 请求上限 |
| GNB-AUD-009 | MEDIUM | 当前没有应用级速率限制；安全基线也将其列为剩余风险 | `docs/04-security/SECURITY_BASELINE.md` §2/§7 | 在网关或共享限流层按机器身份、用户、IP、端点实施限流与配额，并记录拒绝原因 |
| GNB-AUD-010 | MEDIUM | 未发现正式浏览器 E2E、PWA 离线草稿/同步、上传、并发、故障恢复和跨租户安全验收 | `.github/workflows/ci.yml`、`backend/tests`、`tests/README.md` | 业务模块实现后补充浏览器 E2E、离线/重试/冲突、幂等、并发、权限负向与备份恢复测试 |
| GNB-AUD-011 | MEDIUM | 生产 CSP 仍允许 `unsafe-inline`；当前安全基线属于 Phase 0，不是生产安全认证 | `frontend/next.config.ts`、`docs/04-security/SECURITY_BASELINE.md` | 生产部署前评估 nonce/hash CSP、第三方脚本来源、上传域名、Cookie/CSRF 与反向代理安全配置 |
| GNB-AUD-012 | DOC | 215 指标冻结数量出现 2/215 与 3/215 的冲突 | `GNB_DEVELOPMENT_STATUS.md`（记载 3/215）与 `GNB_REMEDIATION_STATUS_2026-12-05.md`（记载 2/215） | 以已批准冻结文件和批准记录逐项核对 D01-001/002/003，统一所有状态文件、README、追踪矩阵和审计材料 |
| GNB-AUD-013 | DOC | 安全基线仍称依赖审计未在真实 Runner 执行，但后续整改状态记录 CI 依赖审计通过 | `docs/04-security/SECURITY_BASELINE.md` §7；`GNB_REMEDIATION_STATUS_2026-12-05.md` §1 | 将安全基线更新为带运行日期/工作流链接的状态；区分“已运行扫描”与“持续无漏洞” |
| GNB-AUD-014 | DOC | PR #17、PR #18 均为未合并的开放 PR；其提案/审查内容不能作为 main 已批准或已实施事实 | GitHub PR #17、#18 | 分别完成审查与负责人决定；未合并前 main 状态不应引用其内容为已实施 |
| GNB-AUD-015 | HIGH | main 分支当前未启用 GitHub branch protection | GitHub main 分支元数据：`protected=false` | 启用 PR 合并门禁、CI 必须通过、至少一项审查/负责人批准、禁止强推与删除；规则需匹配团队实际协作方式 |

## 5. AI 机器客户方向的架构结论

未来的人类采购客户与外部 AI Agent 应访问同一套正式工厂能力数据，不应建立两套业务数据库。

建议逻辑边界如下（仅为需求建议，不构成物理表设计授权）：

1. **调用主体**：人类用户、企业采购系统、第三方 AI Agent 均有独立身份。
2. **授权对象**：企业、工厂场所、字段类别、证据级别、用途、有效期和调用方范围。
3. **查询接口**：机器可读的分类编码、参数单位、范围查询、分页、排序和版本信息。
4. **证据响应**：每项能力返回来源类别、采集/核验时间、状态、证据引用权限及限制，不只返回自然语言结论。
5. **可信边界**：区分企业声明、现场观察、文件核验、第三方核验；不能把“潜在可生产”描述成“已验证能力”。
6. **数据主权**：按企业授权范围过滤；撤销授权后停止后续访问；对私有资料的读取、导出与转发进行审计。
7. **运营计量**：调用配额、速率限制、成本计量、账单与争议追踪；收费是数据服务，不意味着平台取得企业数据所有权。

AI 采购 Agent 的询价、报价、产能确认、订单承诺应作为独立业务动作，不能由“能力匹配成功”自动推导。

## 6. 建议整改顺序

### Gate 0：先修正项目事实基线

- 核对 215 项冻结数量冲突。
- 更新安全基线中依赖扫描的过期陈述。
- 审核 PR #17、#18 的状态和边界。
- 确认 main 分支保护策略。

### Gate 1：完成产品与数据模型治理

- 不改变现有 139 实体冻结基线。
- 关闭 P1-B 既有硬门禁与设计条件，或取得正式书面豁免。
- 单独评审 AI 机器客户产品变更。
- 定义工厂制造能力分类与参数模型、证据状态和数据授权规则。

### Gate 2：正式业务底座

在 Gate 1 批准后再实施：

- 正式身份认证与机器身份；
- 企业/工厂档案与成员授权；
- 调查任务、证据上传、企业确认与核验；
- 制造能力参数管理与版本；
- 授权查询 API、审计、配额和计量。

### Gate 3：业务应用与试点

- 调查员 PWA：拍摄、草稿、离线、同步、冲突处理。
- 人工采购搜索：参数筛选、证据查看、候选工厂比较。
- AI 接口：结构化检索、授权字段返回、证据引用、调用审计。
- 端到端验收：权限、上传、离线、并发、故障恢复、备份恢复。

## 7. 本轮 CI 与 GitHub 状态

本次读取的 GitHub Actions 运行中，backend 与 frontend Job 均为 success；后端包含迁移、漂移检查、lint/format、正式后端测试、隔离 CRM 原型测试和依赖审计步骤；前端包含依赖安装、lint、build 和 npm audit 步骤。

**CI 通过只代表当前已覆盖的工程与原型测试通过，不代表上述正式业务能力已经实现。**

main 分支当前未启用保护。PR #17 与 PR #18 在本次审查时仍处于 OPEN、未合并状态。

## 8. 最终结论

- **工程底座：已建立。**
- **正式业务系统：未实现。**
- **正式数据库业务模型：受 P1-B 门禁阻断，尚未实施。**
- **销售 CRM：仅为隔离 SQLite 原型。**
- **AI 机器客户：属于新的产品需求方向，尚未正式批准或开发。**
- **生产上线：当前不具备条件。**

本报告不建议立即写业务代码。首先统一状态事实、完成治理门禁，并单独批准 AI 机器客户需求；随后再依据批准的数据模型建设正式业务系统。

---
审查范围限制：本报告是基于 GitHub 当前可读取内容的静态仓库审查。未运行用户本地环境、未执行真实业务流程、未做渗透测试、未审查生产部署与真实数据，因此不能替代上线前动态安全评估。
