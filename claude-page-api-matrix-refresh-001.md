## NOMI-PAGE-API-MATRIX-REFRESH-001 — 产品页面/API/数据域矩阵刷新报告

**Task ID:** NOMI-PAGE-API-MATRIX-REFRESH-001
**负责人:** Claude（唯一负责人）
**完成日期:** 2026-12-11（UTC 2026-12-10）
**固定基线（执行前重读，无漂移）:**
- PR #2 `design/page-inventory-v1` @ `2e40d6261fa408ab2f6070c1145cb94410404a4b`（base `main`）
- PR #6 `fix/nomi-core-acceptance-v1` @ `569ea27a267a26bc0af42a4d52124cdba8fc2c9a`（base PR #2）
- PR #8 `design/enterprise-upload-lifecycle-v1` @ `52d1a2ac6276d635ba93bd8a17cedb480fa6133f`（Draft / BLOCKED，仅设计）

**交付分支:** `design/page-inventory-v1`（PR #2）
**新 HEAD:** `73a11537af5bb1ea42d2f62781b1b8b7e2d6a24e`
**性质:** 仅文档更新。未修改应用代码、数据库、迁移、workflow、compose 或 PR #8 设计；未合并、未部署；未执行数据库操作。

---

### 1. 执行前基线核对

```text
PR #2 origin/design/page-inventory-v1      = 2e40d6261fa408ab2f6070c1145cb94410404a4b
PR #6 origin/fix/nomi-core-acceptance-v1   = 569ea27a267a26bc0af42a4d52124cdba8fc2c9a
PR #8 origin/design/enterprise-upload-...  = 52d1a2ac6276d635ba93bd8a17cedb480fa6133f
```

与派单基线一致，无 SHA 漂移，按当前基线出具现状。运行代码以 PR #6 HEAD 为准（PR #6 叠加在 PR #2 上）。

### 2. 文件变更

```text
$ git diff --name-only 2e40d62..73a1153
docs/product/PAGE_API_DATA_MATRIX_V1.md
```

- 提交：`73a1153 docs: refresh page/API matrix against PR #2 and PR #6 baselines`
- diff：1 file changed, 201 insertions(+), 164 deletions(-)
- 文档从 V1.0 更新为 V2.0：审计基线、状态口径、页面矩阵、独立业务域、对象边界、最小交付范围、未验证项全部重写。
- 未触碰 `frontend/src/app/enroll/page.tsx` 的工作区改动。

### 3. 刷新后的页面/API 覆盖结论

状态口径：**已实现且有 API** / **仅 API** / **仅 UI** / **部分实现** / **未实现**；另用“配置阻塞”标记依赖外部配置的代码路径。

#### 3.1 公共与身份

| 页面 | 状态 | 关键证据 |
|---|---|---|
| PUB-01~04、06~07 官网 | 仅 UI（静态） | `marketing-site/index.html`、`zh.html` |
| PUB-05 联系入口 | 未实现 | 仅 `marketing-site/index.html:4` 的 `mailto:`；无提交 API |
| AUTH-01~02 登录/回调 | 已实现且有 API（配置阻塞） | `frontend/src/app/login/page.tsx`、BFF `api/auth/*`、`routes.py:26`；OIDC 配置见 `config.py:18-21` |
| AUTH-03 企业选择 | 已实现且有 API | `workbench.py:139`、`components/workbench-shell.tsx:227` |
| AUTH-04~05 无权限/退出 | 部分实现 | `components/workbench-shell.tsx:237` 退出；无独立 403 页面 |

#### 3.2 入库门户

| 页面 | 状态 | 关键证据 |
|---|---|---|
| ENR-01 总览 | 已实现且有 API | `supplier_applications.py:126/210/245`、`enroll/page.tsx:132` |
| ENR-02~07 六步资料 | 已实现且有 API | `supplier_applications.py:270`、`enroll/page.tsx:407` |
| ENR-08 附件 | 部分实现（配置阻塞） | `supplier_attachments.py:169/252/529/552`；默认 `UnavailableMalwareScanner`（`storage/scanning.py:31`） |
| ENR-09 提交 | 已实现且有 API | `supplier_applications.py:336`、`enroll/page.tsx:463` |
| ENR-10 修订历史 | 已实现且有 API | `supplier_applications.py:245/508`、`enroll/page.tsx:479` |
| ENR-11 补充资料 | 已实现且有 API | `supplement_required` 可编辑（`enroll/page.tsx:493`） |

#### 3.3 工作台

| 页面 | 状态 | 关键证据 |
|---|---|---|
| WB-01 首页 | 已实现且有 API | `workbench.py:86`、`workbench/page.tsx:39` |
| WB-02 搜索 | 已实现且有 API | `workbench.py:249`、`workbench/search/page.tsx:45` |
| WB-03 搜索详情 | 部分实现 | 企业详情：`workbench.py:532` + `components/partner-detail-drawer.tsx:46`；工厂/产品无聚合详情 |
| WB-04~07 产品/配置/图片 | 已实现且有 API | `workbench_products.py:225/280/507/671`、`workbench_product_configuration.py:342/566`、`workbench_product_media.py:202/253/367/417/458/508` |
| WB-08~09 消息收件箱/详情 | 已实现且有 API | `workbench_messages.py:229/340/378`、`messages/page.tsx:64/79` |
| WB-10 发起合作请求 | 仅 API | `workbench_messages.py:150/475`；前端无新建会话表单 |
| WB-11~13 生产拼单 | 已实现且有 API | `workbench_group_productions.py:335/387/456/493/552/585`、`group-productions/page.tsx:155/302` |
| WB-14~15 工厂档案 | 已实现且有 API | `workbench_factories.py:168/227/307`、`factories/page.tsx:123/150` |
| WB-16 设备登记 | 已实现且有 API | `workbench_factories.py:352/377/434`、`factories/page.tsx:212` |
| WB-17 产能申报 | 已实现且有 API | `workbench_factories.py:502/529/612`、`factories/page.tsx:299` |
| WB-18 伙伴列表 | 已实现且有 API | `workbench.py:460/683/749`、`partners/page.tsx:50/81` |
| WB-19 伙伴详情 | 已实现且有 API | `workbench.py:532`、`components/partner-detail-drawer.tsx` |
| WB-20~21 文件中心 | 部分实现 | `workbench_files.py:319/359/397/514/627/680/720`、`files/page.tsx:98/174/206/245/349`；上传仍要求 `application_id`（`workbench_files.py:27,336`） |
| WB-22~24 成员/邀请/角色 | 已实现且有 API | `workbench_members.py:118/154/291/352/376/417/459`、`members/page.tsx:68/99/117`、`workbench-shell.tsx:68/81` |
| WB-25 上下文切换 | 部分实现 | 企业切换已实现；无全局工厂切换 |

#### 3.4 平台后台

| 页面 | 状态 | 关键证据 |
|---|---|---|
| ADM-01 运营首页 | 未实现 | 无平台聚合 API/页面 |
| ADM-02~08 审核队列/详情/附件/动作 | 已实现且有 API（附件下载受扫描器配置阻塞） | `platform_supplier_applications.py:148/172/213/233/254/274`、`platform_supplier_attachments.py:64/119`、`platform/review/page.tsx:80/107/108/130/203` |
| ADM-09~12 平台目录管理 | 未实现 | 无平台企业/工厂/产品目录 CRUD/检索；`supplier_admission` 表未被代码引用 |
| ADM-13 平台角色权限 | 仅 API | `platform_access.py:34/65/185`；无前端页面 |
| ADM-14 平台审计 | 部分实现（仅写入） | 写入：`platform_access.py:158/236`、`platform_supplier_applications.py:116`、`platform_supplier_attachments.py:43`、`supplier_attachments.py:149`；无查询 API |
| ADM-15 平台账号运营 | 未实现 | 仅 `GET /auth/me` 与授权查询 |

### 4. 六个独立业务域（不并入相邻功能）

| 业务域 | 状态 | 结论 |
|---|---|---|
| 采购寻源与采购需求 | 未实现 | 无 `procurement` / `sourcing` 表、路由、页面；`purchase_inquiry` / `sourcing_request` 只是消息类型（`workbench_messages.py:14-20`） |
| 官网客户线索中心 / CRM | 未实现 | 官网仅 `mailto:`；无 lead 表、路由、页面 |
| 平台供应商目录管理 | 未实现 | 平台侧只有入库审核；审核通过只改 application 状态，不写 `supplier_admission`，不形成平台目录 |
| 平台审计检索 | 部分实现（仅写入） | `platform_audit_event` 有写入点，无检索端点 |
| 平台运营统计 | 未实现 | 无平台聚合 API；`/workbench/summary` 仅企业维度（`workbench.py:86`） |
| 文件中心与独立生命周期 | 部分实现 | 文件中心 API/UI 已存在，但上传绑定供应商申请；PR #8 仅为设计提案，Draft/BLOCKED |

### 5. 业务对象边界

| 对象 | 事实 | 明确不是 |
|---|---|---|
| 供求/合作消息 | `platform_conversation`、`platform_message`；四类消息（`workbench_messages.py:14-20`）；接受后创建合作关系（`workbench_messages.py:413-474`、`0012_cooperation_relationships.py:20`） | 不是采购订单、需求单或 CRM 线索 |
| 采购订单 | 无 NOMI 采购订单表/路由 | `group_production_order`（`0013_group_production.py:164`，状态 `pending_confirmation/confirmed/cancelled/completed`）是拼单内单方订单，不是通用采购订单 |
| 拼单参与意向 | `group_production_participant`（`0013_group_production.py:115`，状态 `pending/confirmed/rejected/withdrawn`） | 意向不是订单；确认后仍需单独创建订单（`workbench_group_productions.py:888`） |
| 客户线索 | 无表/路由 | 不是供应商申请、企业收藏或合作消息 |
| 企业供应商档案 | `supplier_application` + steps/revisions（`0003_003_supplier_enrollment_capability_extension.sql:9-46`）、`enterprise_directory_profile`（`workbench.py:175/208`） | 审核通过 ≠ 入库；`supplier_admission` 表存在但代码未使用；档案不是线索，也不是平台维护目录 |
| 文件资产 | `file_asset`、`file_asset_version`、`file_asset_relation`（`0003_003...sql:119-137`） | 文件存在 ≠ 可下载；仅 clean + available 可下载 |

### 6. 未实现能力的最小可交付范围与建议顺序

1. **平台审计检索**（最低风险）：只读 `GET /platform/audit-events`，按 actor/action/resource/time 过滤 + 分页；复用 `platform_audit_event`；不做导出。
2. **平台运营统计**：只读真实计数与状态分布（待审数量、状态分布、平均审核时长），不显示虚构 KPI。
3. **平台供应商目录（只读）**：检索已通过申请的企业/工厂/产品摘要；不编辑企业自报数据，不新增核验结论；先定义 `supplier_admission` 语义。
4. **独立文件生命周期**：按 PR #8 设计实现上传会话、canonical scan state、版本替换；须先完成 PR #8 独立复审，并具备 scanner worker 与对象存储。
5. **官网线索中心**：提交 API（反垃圾、隐私告知、留存期限）+ 平台只读线索列表；不做销售漏斗/营销自动化。
6. **采购寻源**：需求记录 + 列表/详情 + 关联会话；须另立采购方产品范围；不做报价、撮合、合同、支付。

顺序理由：1–3 复用现有表和权限；4 依赖外部扫描/存储与 PR #8；5–6 需要新产品范围与合规确认，不应借供应商工作台实现。

### 7. 未验证项（不得视为已验收）

| 项目 | 状态 | 依据 |
|---|---|---|
| 真实浏览器 E2E | **NOT RUN** | 本轮仅源码静态审计，未启动前后端 |
| 生产 OIDC | **未配置** | `config.py:18-21` issuer/audience/JWKS 为空 |
| 对象存储 | **未接入** | 本地 `private_storage_root`（`config.py:22`）、`storage/local.py` |
| 扫描器/worker | **NOT IMPLEMENTED** | 默认 `UnavailableMalwareScanner`（`storage/scanning.py:31`）；compose 无 worker |
| PG16/迁移测试 | **NOT RUN** | 本任务仅文档，未执行 SQL/Alembic |
| 平台权限实配 | **未验证** | 仅有 `require_platform_permission` 代码路径 |

### 8. CI 状态

新 HEAD `73a1153` 上的 PR #2 检查全部通过：

| Workflow / check | 结果 | 时长 | Run |
|---|---|---|---|
| Backend CI | **success** | 50s | `48610056471` |
| Frontend CI | **success** | 39s | `48610056675` |
| database-schema | **success** | 31s | `48610057146` |
| Compose Configuration CI | **success** | 44s | `48610056467` |

CI 通过仅代表静态检查与既有测试通过，不代表浏览器 E2E、生产 OIDC、对象存储或 scanner worker 已验证。

### 9. 自检清单

| 检查项 | 结果 |
|---|---|
| 执行前重读 PR #2/#6/#8 HEAD | **PASS**（无漂移） |
| 每个页面/业务域有状态与代码路径或“未实现”证据 | **PASS** |
| UI 存在未等同业务闭环 | **PASS**（WB-10、ADM-13 仅 API；PUB 静态） |
| 合作消息/拼单未冒充采购订单或 CRM | **PASS**（§5） |
| 工商/企查查数据未冒充工厂核验 | **PASS**（本文不涉及外部工商数据） |
| 六个指定业务域独立列出 | **PASS**（§4） |
| 未实现能力有最小范围、依赖与顺序 | **PASS**（§6） |
| 未修改应用代码/数据库/迁移/PR #8 | **PASS** |
| 未合并、未部署、未执行迁移 | **PASS** |
| PR #8 保持 Draft/BLOCKED | **PASS** |
| 浏览器 E2E/OIDC/对象存储/scanner 未验证已声明 | **PASS**（§7） |

### 10. 结论

页面/API/数据域矩阵已按 PR #2 + PR #6 当前基线刷新，运行代码事实与旧 `main @ 57ae9a9` 审计已脱钩。当前真实可用的是入库门户、工作台产品/工厂/消息/拼单/成员/文件（文件上传仍绑定供应商申请）与平台入库审核；采购寻源、客户线索/CRM、平台供应商目录、平台审计检索、平台运营统计、独立文件生命周期均未形成业务闭环。所有未验证项与最小可交付范围已单列。
