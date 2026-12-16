## QICHACHA-NOMI-ADAPTER-DESIGN-001 — NOMI 企查查数据源适配层设计报告（仅设计，未接真实服务）

**Task ID:** QICHACHA-NOMI-ADAPTER-DESIGN-001
**负责人:** Claude（唯一负责人）
**完成日期:** 2026-12-11（UTC 2026-12-10）
**固定基线 SHA:** PR #6 `569ea27a267a26bc0af42a4d52124cdba8fc2c9a`；PR #8 Revision 4 `a512e28849c32a3408e20539159d5dda83b2f127`
**性质:** 只读设计与契约；**未调用真实企查查服务、未使用任何 API Key、未创建 Secret、未消耗积分、未导入真实数据、未执行 migration、未改配置、未合并/部署**。

> 凭据说明：本任务收到一枚用户提供的 API Key，但本任务明确禁止调用真实服务与创建 Secret。该 Key 未被写入仓库、未被写入任何文件或审计、未被用于任何请求；仅存在于用户会话中。建议用户在正式接入前轮换该 Key，并通过部署环境的 Secret 管理注入，而不是出现在聊天或代码中。

---

## PART 1 — 读取清单、现状与总体架构

### 1. 实际读取的文件（固定 SHA `569ea27`）

| 文件 | 用途 |
|---|---|
| `backend/app/core/config.py` | Settings 模式、环境变量、Secret 字段写法（`repr=False`） |
| `backend/app/core/auth.py` | Bearer 身份校验、账号落库、依赖注入 |
| `backend/app/main.py` | 路由注册、CORS、lifespan |
| `backend/app/api/routes.py` | `/auth/me` 等基础路由（结构参考） |
| `backend/app/api/workbench_products.py` | `_require_writer`、企业租户校验模式 |
| `backend/app/api/supplier_attachments.py` | 审计写入 `platform_audit_event` 的实际模式 |
| `backend/app/api/platform_supplier_attachments.py` | 平台侧审计模式 |
| `backend/app/storage/scan_jobs.py` | 幂等/重试/租约的现有工程模式（可借鉴，不复用为数据源） |
| `backend/alembic/sql/0001_001_enterprise_factory_base.sql` | `enterprise` 表字段 |
| `backend/alembic/sql/0004_004_identity_geography_research_ai.sql` | `enterprise_membership` 角色/状态 |
| `backend/alembic/sql/0003_003_supplier_enrollment_capability_extension.sql` | `data_sharing_consent`、`platform_audit_event` |
| `backend/alembic/versions/0024_file_visibility_shared.py` | 当前迁移 head 与迁移写法 |
| `docker-compose.yml` | 服务拓扑与 Secret 注入方式 |

未读取任何企查查官方文档或真实返回样本；本报告中所有企查查侧字段名均标记为 **候选/TBD**，不得当作已验证事实。

### 2. 当前模块结构与可复用组件

- **配置**：`pydantic-settings`，`.env` 加载，`Secret` 字段用 `Field(repr=False)`（如 `supplier_scanner_webhook_secret`）。企查查 Key 应沿用同一模式，并优先由部署平台 Secret 注入。
- **鉴权/租户**：`get_current_account` 校验 Bearer 身份；业务路由用 `enterprise_id` + `enterprise_membership`（`owner/admin/editor/viewer`）判定权限；跨企业资源以 404 隐藏存在性。
- **审计**：`platform_audit_event(actor_account_id, actor_type, action, resource_type, resource_id, outcome, request_id, metadata jsonb, occurred_at)` 已存在且被多处使用；企查查查询应复用，不新建审计表。
- **授权/同意**：`data_sharing_consent` 已存在（`enterprise_id`, `grantee_type`, `grantee_ref`, `data_scope`, `purpose`, 有效期/撤销）。企查查查询属于外部数据获取，必须与该表或等价机制绑定。
- **HTTP/重试**：仓库当前没有出站 HTTP 客户端；扫描器通过 webhook 入站，不构成可复用的出站适配层。需新建轻量 Provider 层。
- **幂等/租约**：`scan_jobs.py` 的幂等键、`FOR UPDATE SKIP LOCKED`、lease 模式可借鉴到“批量导入/定时刷新”类后台任务，但**不得**把扫描队列当成企查查查询队列。

### 3. 总体架构

```text
企业成员 (Bearer)
  → API 路由 (workbench, enterprise_id)
  → 成员角色 + 数据同意 (consent) + 功能开关
  → CompanyDataSource (Provider 抽象)
      ├─ QccHttpProvider   (官方授权 API，生产候选)
      ├─ QccCliProvider    (仅本地开发验证，禁止生产)
      └─ QccMcpProvider    (设计候选，不视为生产 SLA)
  → Normalizer / Schema 校验 (canonical payload)
  → 审计 (platform_audit_event，不存 payload/密钥)
  → 统一响应封装
```

原则：

1. 业务代码只依赖 `CompanyDataSource` 协议，不直接依赖任何一家 provider 的 SDK/CLI/字段名。
2. provider 返回的数据是**外部参考数据**，不是 NOMI 核验结论；不得写入 `enterprise.registration_status` 等 NOMI 自有字段，除非经过单独的人工/授权流程。
3. CLI/MCP 只作为开发验证候选，不作为生产服务端接口；生产必须是官方授权、有 SLA/配额/合规约束的 HTTP API。

### 4. Provider 接口定义

```python
class DataOperation(str, Enum):
    COMPANY_REGISTRATION = "company_registration"
    COMPANY_PROFILE = "company_profile"
    TENDER_SEARCH = "tender_search"
    # 后续扩展，不进入企业工商档案：
    REGULATION_SEARCH = "regulation_search"
    JUDICIAL_CASE_SEARCH = "judicial_case_search"
    DOCUMENT_PARSE = "document_parse"


@dataclass(frozen=True)
class SubjectKey:
    unified_social_credit_code: str | None
    company_name: str | None
    region_code: str | None = None


class CompanyDataSource(Protocol):
    provider_code: str          # "qcc_http" / "qcc_cli" / "qcc_mcp"
    provider_kind: str          # "http" / "cli" / "mcp"

    async def execute(
        self,
        operation: DataOperation,
        subject: SubjectKey,
        *,
        request_id: str,
        timeout_seconds: float,
        options: dict[str, Any] | None = None,
    ) -> "ProviderResult": ...
```

统一响应封装（**不得包含密钥、请求头、原始凭证**）：

```text
ProviderResult:
  provider: str                 # qcc_http
  provider_kind: str            # http
  operation: str                # company_registration
  request_id: str               # NOMI 请求 id，用于审计关联
  provider_request_id: str|None # 上游返回的 request id（如有）
  queried_at: datetime          # UTC
  subject_key: {credit_code?, company_name?, region_code?}
  raw_field_names: list[str]    # 仅字段名，用于漂移检测；不含值
  normalized_payload: dict      # 通过 canonical schema 校验
  status: "ok"|"not_found"|"ambiguous"|"unavailable"|"error"
  error_code: str|None          # 稳定错误码，见 §6
```

`normalized_payload` 必须经 Pydantic 模型校验；未知字段丢弃并记录字段名到 `raw_field_names`（仅开发/审计可见），不得原样透传。

### 5. 调用序列

1. `get_current_account` → account。
2. 读取 `enterprise_id`，校验 active membership；查询类接口要求 `owner/admin`（或明确的授权角色）。
3. 校验 `data_sharing_consent`：`enterprise_id` 匹配、`grantee_type='platform'`、`data_scope` 含对应 operation（或新增专用 scope）、`purpose` 有效、未过期/未撤销。
4. 校验功能开关（`QCC_ENABLED_OPERATIONS`）与 provider 状态。
5. 配额/限流检查（企业 + 操作 + 日配额；provider 全局并发）。
6. `CompanyDataSource.execute(...)`，超时 + 有界重试；只对幂等读操作重试。
7. Normalizer + schema 校验；失败按错误码返回，不落库。
8. 写 `platform_audit_event`（success/denied/failure；metadata 仅 provider/operation/status/duration/consent_id，不含 payload）。
9. 返回统一封装。

### 6. Provider 选择与实现约束

| Provider | 用途 | 生产可用 | 约束 |
|---|---|---|---|
| `QccHttpProvider` | 官方授权 API | 候选（需授权确认） | 固定 base URL 白名单；Key 仅服务端 Secret；超时 5–10s；429 尊重 `Retry-After`；2–3 次指数退避 + 抖动；熔断 |
| `QccCliProvider` | 本地开发验证 | **禁止** | 仅 `app_env=development` 且显式开关；固定 argv 白名单，`shell=False`；输出大小/时间上限；结果视为不可信输入 |
| `QccMcpProvider` | 设计候选 | **不视为生产 SLA** | MCP 是工具协议，不是服务端 API 契约；不得作为生产唯一数据源 |

CLI 执行必须使用参数数组而非拼接 shell；禁止把用户输入直接传给命令行；禁止在日志中输出完整命令（可能含凭据）。

---

## PART 2 — 字段映射、数据字典与数据分类

### 7. 数据分类（必须分开建模）

| 类别 | 来源 | 用途 | 不得混同 |
|---|---|---|---|
| 工商公示数据 | 企查查等外部 provider | 参考展示/线索 | 不等于 NOMI 工厂核验、认证或产能证明 |
| 企业自主申报数据 | NOMI 企业填写/上传 | 企业档案 | 不因外部数据而被覆盖 |
| 第三方现场核验数据 | NOMI 审核/现场 | 核验记录 | 与工商状态独立 |
| 招投标线索 | 外部 provider | 需求情报 | 不等于 NOMI 采购订单/合作消息 |

### 8. 字段映射（企查查字段名均为 TBD，待官方授权文档确认）

**企业工商登记**：

| NOMI canonical | 类型 | 企查查候选字段（TBD） | 规范化/约束 |
|---|---|---|---|
| `unified_social_credit_code` | str(18) | TBD | 大写、去空格；`^[0-9A-HJ-NPQRTUWXY]{2}\d{6}[0-9A-HJ-NPQRTUWXY]{10}$` 候选校验 |
| `legal_name` | str(300) | TBD | 去首尾空白；保留原语言 |
| `registration_number` | str(160)? | TBD | 原样 |
| `registration_authority` | str(200)? | TBD | 原样 |
| `legal_form` | str(120)? | TBD | 原样 |
| `established_on` | date? | TBD | ISO 日期；无法解析置空 |
| `registration_status` | enum | TBD | 映射见 §9；未知→`unknown` |
| `registered_country_code` | char(2)? | 固定 `CN` | 仅中国主体 |
| `registered_admin_area_1` | str(160)? | TBD | 省/直辖市 |
| `registered_city` | str(160)? | TBD | 市 |
| `registered_address_line` | text? | TBD | 原样；展示脱敏由前端控制 |
| `registered_postal_code` | str(40)? | TBD | 原样 |
| `registered_capital_amount` | numeric? | TBD | 仅数值；币种单独字段 |
| `registered_capital_currency` | char(3)? | TBD | 默认 `CNY`，需确认 |
| `business_scope` | text? | TBD | 原样，超长截断并标记 |
| `industry_code` / `industry_name` | str? | TBD | 原样 |

**企业画像（仅参考，不进入核验结论）**：`insured_count_range`、`employee_count_range`、`taxpayer_qualification`、`patent_count` 等；字段名 TBD，未经授权不持久化。

**招投标搜索**：

| NOMI canonical | 类型 | 说明 |
|---|---|---|
| `external_id` | str(160) | provider 内唯一 id（TBD 字段） |
| `title` | str(500) | 公告标题 |
| `purchaser_name` | str(300)? | 采购人 |
| `region_code` / `region_name` | str? | 地区 |
| `publish_date` | date? | 发布日 |
| `deadline` | datetime? | 截止时间（时区待确认） |
| `budget_amount` / `budget_currency` | numeric?/char(3)? | 预算 |
| `category` | str? | 行业/品目 |
| `source_url` | str(1000)? | 原始公告链接；仅展示，不抓取 |
| `contact_info` | **不采集** | 联系人/电话等个人敏感信息一律不入库 |

### 9. 状态映射（候选，需业务确认）

| 企查查状态文本（TBD） | NOMI 候选枚举 |
|---|---|
| 存续 / 在业 / 开业 | `active` |
| 注销 | `deregistered` |
| 吊销 | `suspended` |
| 迁出 / 停业 / 清算 | `inactive` |
| 其他/缺失 | `unknown` |

映射表必须集中在一个模块并有单元测试；不得在路由内散落 if/else。

### 10. 数据字典（canonical schema 草案）

```python
class CompanyRegistrationV1(BaseModel):
    model_config = ConfigDict(extra="ignore")
    unified_social_credit_code: str | None
    legal_name: str
    registration_number: str | None
    registration_authority: str | None
    legal_form: str | None
    established_on: date | None
    registration_status: Literal["active","inactive","deregistered","suspended","unknown"]
    registered_country_code: str | None
    registered_admin_area_1: str | None
    registered_city: str | None
    registered_address_line: str | None
    registered_postal_code: str | None
    registered_capital_amount: Decimal | None
    registered_capital_currency: str | None
    business_scope: str | None
    industry_code: str | None
    industry_name: str | None
    schema_version: Literal["company_registration.v1"] = "company_registration.v1"
```

---

## PART 3 — 数据模型、API 契约与安全

### 11. 建议数据库模型（候选，仅设计，不建表）

默认立场：**未确认授权前不持久化**。以下模型仅在授权、留存期限和数据范围明确后启用。

1. `external_tender_lead`（线索，可去重）
   - `id`, `enterprise_id`, `provider_code`, `external_id`, `title`, `purchaser_name`, `region_code`, `region_name`, `publish_date`, `deadline`, `budget_amount`, `budget_currency`, `category`, `source_url`, `fetched_at`, `consent_id`
   - `UNIQUE(provider_code, external_id)`；按 `enterprise_id, publish_date` 索引。
2. `external_company_snapshot`（可选，默认关闭）
   - `id`, `enterprise_id`, `provider_code`, `subject_key_hash`, `normalized_payload jsonb`, `schema_version`, `fetched_at`, `expires_at`, `consent_id`
   - 只存规范化字段，不存原始响应；TTL（如 30 天）；撤销同意后按策略删除或停止展示。
3. `provider_usage_daily`（配额/成本）
   - `enterprise_id`, `provider_code`, `operation`, `usage_date`, `request_count`, `failure_count`, `estimated_cost`
   - `UNIQUE(enterprise_id, provider_code, operation, usage_date)`。
4. 审计复用 `platform_audit_event`，不新建审计表。

**不建模**：不把企查查数据写入 `enterprise` 的核心字段；不建立“已核验”标记；不保存个人敏感信息。

### 12. API 契约草案

**12.1 企业工商登记查询**

```http
POST /api/v1/workbench/enterprises/{enterprise_id}/business-registry/lookup
Authorization: Bearer <identity token>
Content-Type: application/json

{
  "unified_social_credit_code": "9133...",   // 与 company_name 二选一或同时
  "company_name": null,
  "region_code": null
}
```

成功 200：

```json
{
  "data": {
    "provider": "qcc_http",
    "provider_kind": "http",
    "operation": "company_registration",
    "request_id": "...",
    "queried_at": "2026-12-11T09:00:00Z",
    "subject_key": {"unified_social_credit_code": "..."},
    "raw_field_names": ["..."],
    "normalized_payload": {"schema_version": "company_registration.v1", "...": "..."},
    "status": "ok",
    "error_code": null
  },
  "meta": {"consent_id": "...", "cache": "disabled"}
}
```

**12.2 招投标线索搜索**

```http
POST /api/v1/workbench/enterprises/{enterprise_id}/tender-leads/search
{ "keyword": "污水处理", "region_code": null, "published_from": "2026-01-01", "page": 1, "page_size": 20 }
```

返回 `items[]` + `page` + `total?`；`contact_info` 永不返回。

**12.3 集成设置（owner/admin）**

```http
GET  /api/v1/workbench/enterprises/{enterprise_id}/integration-settings
PATCH /api/v1/workbench/enterprises/{enterprise_id}/integration-settings
```

只允许切换“是否允许使用外部工商数据/线索”与同意范围；不得返回 Key、base URL 或 provider 内部凭据。

### 13. 错误码

| HTTP | error_code | 含义 |
|---|---|---|
| 400 | `invalid_query` | 参数组合非法（同时缺失或冲突） |
| 403 | `membership_required` | 无 active membership |
| 403 | `role_forbidden` | 非 owner/admin（按接口） |
| 403 | `consent_required` | 无有效数据同意 |
| 404 | `subject_not_found` | provider 无该主体 |
| 409 | `subject_ambiguous` | 名称匹配多个主体，需信用代码 |
| 422 | `normalization_failed` | 返回无法通过 schema 校验 |
| 429 | `quota_exceeded` / `rate_limited` | 企业配额或 provider 限流 |
| 502 | `provider_error` | provider 返回错误 |
| 503 | `provider_unavailable` / `provider_disabled` | 熔断/未启用 |
| 504 | `provider_timeout` | 超时 |

错误响应不得包含上游原始报文、请求头或 Key。

### 14. 安全、租户、审计、限流与成本

- **密钥**：仅部署 Secret/环境变量；`SecretStr`/`repr=False`；不写 DB、不写日志、不进审计 metadata；错误信息统一脱敏；按季度轮换。
- **SSRF**：provider base URL 固定白名单；不接受用户传入 URL；CLI 只执行固定命令模板。
- **租户**：`enterprise_id` 必须匹配 active membership；跨企业资源 404；平台角色与企业管理角色分离。
- **同意**：每次查询校验 `data_sharing_consent`；撤销后下一次请求即拒绝；同意范围写入审计。
- **审计**：`platform_audit_event`：`action='external_data.query'`，`resource_type='company_registration'|'tender_lead'`，`metadata={provider, operation, status, duration_ms, consent_id}`；不记录 payload、查询到的名称/地址等。
- **限流**：企业维度每分钟 N 次 + 每日配额；provider 全局并发信号量；429 带 `Retry-After`。
- **成本**：`provider_usage_daily.estimated_cost`；达到预算阈值告警并降级为 `provider_disabled`；禁止自动扩容绕过预算。
- **重试**：仅幂等读；指数退避 + 抖动；4xx 不重试；熔断后半开探测。
- **缓存**：默认关闭；如启用，仅规范化字段、绑定 consent、TTL、可撤销、不得二次分发。

---

## PART 4 — 测试、CLI 冒烟、风险与 ADR

### 15. CLI 冒烟测试步骤（全部 NOT RUN）

以下命令**未在 NOMI 环境执行**；本任务未安装/运行 `qcc`，未传入任何 Key。若未来在隔离开发机验证，必须使用专用测试凭据，输出只保存在本地临时目录，不提交、不入库、不贴到 Issue。

```bash
qcc --help
qcc company --help
qcc company get_company_registration_info --help
qcc tender search_tenders --help
```

预期（未验证）：命令存在、帮助可见、参数与官方文档一致；真实调用会消耗配额，**不得**在未授权环境执行。

结论：**CLI SMOKE NOT RUN / CLI AVAILABILITY UNVERIFIED**。不得据此声称 CLI 在 NOMI 服务器可用。

### 16. 测试矩阵（全部 NOT RUN）

| 层级 | 用例 | 预期 |
|---|---|---|
| Unit | 状态文本映射（存续/注销/吊销/未知） | 稳定枚举，未知→unknown |
| Unit | 信用代码/日期/金额规范化 | 非法值置空或拒绝，不抛 500 |
| Unit | 响应封装不包含密钥/请求头 | 断言字段白名单 |
| Contract | fake provider 返回缺字段/多字段/类型漂移 | 丢弃未知字段并记录字段名；schema 失败→422 |
| Contract | 超时/429/5xx/熔断 | 有界重试、正确错误码、无泄漏 |
| API | 非成员/跨企业/低角色 | 403/404 |
| API | 无 consent/撤销 consent | 403，下一次请求即拒绝 |
| API | 配额耗尽 | 429 + Retry-After |
| Security | 日志/审计/响应中无 Key | 断言 |
| Security | CLI provider 在 `app_env=production` | 拒绝启动/拒绝调用 |
| Security | 用户输入进入 CLI argv | 参数白名单拒绝注入 |
| Integration | 真实 provider 授权环境 | **NOT RUN**（未授权） |
| CLI | §15 命令 | **NOT RUN** |

### 17. P0–P3 风险

| 级别 | 风险 | 缓解 |
|---|---|---|
| P0 | 未获授权调用/转售或超范围使用数据 | 授权确认前禁用；consent + 功能开关双重门槛 |
| P0 | API Key 泄漏（聊天/日志/仓库） | Secret 注入、日志脱敏、轮换；本任务未使用该 Key |
| P0 | 把工商数据展示为 NOMI 核验/认证 | UI 与文案强隔离；数据模型分离 |
| P1 | provider 字段漂移导致错误映射 | schema 版本 + 字段名漂移检测 + contract tests |
| P1 | 配额/成本失控 | 日配额、预算告警、熔断、429 |
| P1 | CLI 进入生产 | 环境门禁 + 启动校验 + 代码路径隔离 |
| P2 | 缓存导致过期/越权展示 | 默认关闭；TTL + consent 绑定 |
| P2 | 招投标线索被误读为订单 | 文案与数据分类隔离 |
| P3 | 前端展示密度/脱敏 | 前端脱敏与截断 |

### 18. ADR 记录（草案）

- **ADR-QCC-001**：采用 Provider 抽象，业务层不直接依赖企查查字段/SDK。
- **ADR-QCC-002**：CLI/MCP 仅限本地开发验证，生产只用官方授权 HTTP API。
- **ADR-QCC-003**：未确认授权与留存范围前，默认不持久化任何真实返回。
- **ADR-QCC-004**：工商公示、企业自报、现场核验、招投标线索四类数据分开建模。
- **ADR-QCC-005**：所有外部查询 fail-closed，必须经过 consent、租户校验与审计。

### 19. 未决授权问题

1. 官方 API 的授权范围是否允许服务端代企业查询、缓存与向合作方展示？
2. 是否允许持久化、留存期限、删除义务？
3. 计费/配额/并发限制与生产出口 IP 白名单？
4. 是否允许将招投标线索展示给合作方或用于推荐？
5. 个人敏感信息（联系人/电话）是否必须完全排除？
6. CLI/MCP 的许可条款是否允许服务器端使用（当前按不允许设计）。

### 20. 自检清单

| 检查项 | 结果 |
|---|---|
| 读取实际源码并记录 SHA | **PASS**（569ea27 / a512e28） |
| Provider 抽象与统一封装 | **PASS（设计）** |
| 字段映射/数据字典 | **PASS（候选，字段名标 TBD）** |
| 数据分类与禁止混同 | **PASS** |
| DB 模型/授权留存策略 | **PASS（候选，默认不持久化）** |
| API 契约与错误码 | **PASS（草案）** |
| 安全/租户/审计/限流/成本 | **PASS（设计）** |
| CLI 冒烟步骤且标 NOT RUN | **PASS** |
| 测试矩阵 | **PASS（全部 NOT RUN）** |
| 未调用真实服务/未使用 Key/未建 Secret | **PASS** |
| 未导入真实数据/未迁移/未部署/未合并 | **PASS** |
| 未声称 CLI/MCP 在 NOMI 可用 | **PASS** |

### 21. 结论

本设计给出可替换的数据源适配层、统一响应与字段映射、候选数据模型、API 契约、安全/审计/限流/成本控制、测试矩阵与 ADR。所有外部调用与测试均 **NOT RUN**；在授权、配额、留存范围和合规确认前，不进入实现。**状态：DESIGN ONLY / IMPLEMENTATION BLOCKED。**
