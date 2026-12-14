# NOMI 文件中心、全局搜索与工作台整合完整性 v1

**任务：** `CLAUDE-NOMI-FILE-CENTER-SEARCH-INTEGRATION-003` / `CLAUDE-NOMI-SECURITY-AND-FILE-SEARCH-CLOSURE-004` 第二阶段
**基线：** 堆叠在 Draft PR #44（`claude/relationships-inbox-closure-002`）之上，继承 #43 的产品修复与共享安全门禁
**性质：** Draft；未合并、未部署、未改 main；未执行生产迁移
**迁移影响：** 无新增 Alembic 迁移；复用现有 `file_asset` / `file_asset_version` / `file_asset_relation` / `supplier_application_attachment` 合同

## 1. 复用与新增边界

### 已复用（未重写业务域）

- `backend/app/api/workbench_files.py`：文件列表、详情、上传意图、下载、企业/工厂/产品关联、披露范围。
- `file_asset`、`file_asset_version`、`file_asset_relation`、`supplier_application_attachment`、扫描状态与共享文件读取合同。
- `DIRECT_FILE_OWNER_SQL` / `SHARED_FILE_READER_SQL`：直接所有权与合作企业共享读取规则。
- `workbench_factories.py`、`workbench_products.py`、`workbench_messages.py` 中的合作伙伴/关系 API。
- 现有工作台 shell、路由、企业切换与角色入口。
- 现有 `/workbench/search` 平台企业目录搜索（企业自主披露）。

### 本次新增

- `GET /api/v1/workbench/global-search`：当前企业范围内的产品、工厂、厂区、文件、客户/伙伴聚合搜索。
- 文件列表服务端搜索、扫描/附件状态筛选、分页与排序；返回 `total`、`is_owner`、`uploaded_by`。
- 文件详情返回上传者、关联对象名称；共享文件仅显示当前最新版本。
- 搜索结果统一入口：`本企业` 与 `平台企业` 两个范围；本企业范围为默认。
- 搜索/文件详情跳转到真实业务详情：`?product_id=`、`?factory_id=`、`?facility_id=`、`?asset_id=`、`?partner_id=`。
- 文件中心与工作台搜索的中英文切换（关键字段完整覆盖；语言写入 `localStorage`）。
- 文件中心移动端抽屉宽度适配（`min(680px, 100vw)`）。

## 2. API 合同

### `GET /api/v1/workbench/global-search`

查询参数：

| 参数 | 说明 |
|---|---|
| `enterprise_id` | 必填；当前用户必须拥有该企业的 active membership |
| `q` | 必填；先去除首尾空白再校验 **2–160 字符**（全空白或去空白后不足 2 字符返回 422，不会退化为 `%%` 全匹配），按名称/描述/备注匹配 |
| `entity_type` | `all` / `product` / `factory` / `facility` / `file` / `partner` |
| `limit` / `offset` | `limit` 1–50 默认 20；`offset` 0–1000 默认 0（超过 1000 返回 422；每个实体查询 `LIMIT offset+limit` 上限 1050，避免无界放大），服务端分页、稳定排序 |

返回：`items[]`（`entity_type`、`entity_id`、`name`、`enterprise_id`、`enterprise_name`、`location`、`summary`、`status`、`created_at`、`parent_id`、`parent_name`）、`total`、`limit`、`offset`、`scope=current_enterprise`。

安全规则（全部在 SQL/服务端执行）：

- 先验证 active membership；无 membership 或跨企业 `enterprise_id` 返回 403。
- 产品：仅 `product.enterprise_id = enterprise_id`。
- 工厂：仅 `enterprise_factory_relation.enterprise_id = enterprise_id` 且 active；`profile_status = archived` 排除。
- 厂区：仅该企业 active `enterprise_facility_relation`；必须能落到该企业一个未归档工厂；返回 `parent_id` 供真实详情跳转。
- 文件：仅 `enterprise_owned`、未归档、符合直接所有权或既有共享读取合同；`restricted` 对非 owner/admin 排除；不返回未 clean 文件的安全可用性。
- 客户/伙伴：仅当前企业已收藏或存在 active 合作关系的企业；目标企业必须 active 且仍处于平台披露（`visibility_scope=platform` 且 `searchable_fields` 含 `name`）；撤回披露即不返回。
- 不查询 `platform_message.body`；消息正文不进入搜索。
- 文件名、路径、storage key 不跨租户返回。

### `GET /api/v1/workbench/files`

新增可选参数：`q`、`scan_status`、`attachment_status`、`visibility`、`sort`（`created_at` / `original_name` / `byte_size`）、`order`、`limit`、`offset`。返回 `items`、`total`、`limit`、`offset`。

- `is_owner=false` 表示当前企业通过共享合同只读访问；前端隐藏关联/披露/删除操作，后端变更接口仍以 `include_shared=False` 拒绝。
- `uploaded_by` 仅对直接所有者返回，共享读者返回 `null`。
- 未归档文件才进入列表；`restricted` 对 viewer 不可见。

## 3. 完整性矩阵

| 能力 | 状态 | 证据/说明 |
|---|---|---|
| 文件列表、详情、服务端搜索/筛选/分页/排序 | PASS | `/workbench/files`、新测试与真实浏览器 |
| 版本、上传者/时间、类型/大小、扫描/附件状态 | PASS | 详情与列表字段；上传成功不等于扫描通过 |
| clean 文件下载/预览合同 | PASS | 仅 `attachment_status=available` 且 `scan_status=clean`；E2E 下载回读 |
| 上传 | PARTIAL | 复用现有供应商申请 → 上传意图 → 扫描链路；独立企业文件上传无合同，未新增 |
| 企业/工厂/产品关联与解除 | PASS | 复用现有 `file_asset_relation` API；未修改产品图片绑定 |
| 客户/伙伴、厂区文件关联 | BLOCKED | 现有 `file_asset_relation` 无 partner/facility 目标列，未新增 polymorphic 关联 |
| 版本更新/淘汰 | BLOCKED | 无既有版本上传/淘汰 API；未自行开放 |
| 删除/归档/保留策略 | BLOCKED | 无明确保留策略；保持只读与保守拒绝，不硬删除历史文件 |
| 文件夹/分类 | BLOCKED | 无既有文件夹模型与权限继承规则，未引入物理目录 |
| 全局搜索：产品/工厂/厂区/文件/伙伴 | PASS | `/workbench/global-search` + 真实详情跳转 |
| 角色/租户/归档/撤回披露过滤 | PASS | 服务端过滤；Web E2E + 后端负向测试 |
| Viewer 只读 | PASS | viewer 被拒绝文件变更；搜索与列表仍可用 |
| 中英文 | PASS（本批页面） | 文件中心、工作台搜索关键字段完整切换；全站 i18n 框架不在本批范围 |
| 移动端 | PASS（本批页面） | 表格横向滚动、文件抽屉 `min(680px, 100vw)`；全站移动导航不在本批重写 |
| 导航整合 | PASS | 文件中心/工作台搜索进入主导航；搜索可打开真实产品/工厂/文件/伙伴详情 |
| 消息正文搜索 | BLOCKED（主动不实现） | 仅允许会话元数据的合同未在本批开放；不索引或返回正文 |

## 4. 测试与证据

### 后端

- 全量 `pytest -q`：**244 passed, 4 skipped**（2 个 symlink 用例在 Windows 无创建权限，CI Linux 执行）。
- 新增 `backend/tests/test_workbench_global_search.py`：
  - 产品/工厂/厂区/文件/伙伴聚合；
  - 其他企业产品、归档工厂、归档文件、未披露伙伴不出现；
  - viewer 不返回 restricted 文件；
  - 无 membership / 跨企业 403；
  - 文件列表 `total`、状态筛选、排序、上传者、`is_owner`；
  - 搜索词 1 字符返回 422。
- `ruff check app tests alembic`：通过。

### 前端

- `npm test`：73 passed。
- `tsc --noEmit`、`eslint .`：通过。
- `npm run build`：通过。

### 真实 Chromium（Next BFF → FastAPI → 隔离 PostgreSQL + 隔离 storage）

- `result: PASS`，新增场景：
  - 文件中心列出、打开详情、下载 clean 文件并回读内容；
  - 跨企业 `asset_id` 返回 404；viewer 读取 restricted 文件返回 403；viewer 搜索不返回 restricted 文件；
  - 本企业全局搜索命中工厂/文件并打开真实详情；
  - 收藏伙伴后，本企业搜索命中客户/伙伴结果。
- 既有产品、合作伙伴、消息中心、Viewer 拒绝场景继续通过。

### CI

见 Draft PR 描述中的精确 run/job；提交后补录。

## 5. 未完成/未决

1. 独立文件上传（不依赖供应商申请）需要新的上传合同与政策确认。
2. 文件版本更新/淘汰、文件夹、审计事件表、删除/保留策略均无明确现有合同，保持 BLOCKED。
3. 客户/伙伴与厂区的文件关联需要数据库关系模型和权限规则，未新增任意 `object_type`。
4. 全站 i18n 框架不存在；本批仅覆盖文件中心与工作台搜索页面。
5. 消息中心正文不进入搜索；如未来开放，只允许现有会话元数据 API 且必须服务端鉴权。

## 6. 边界声明

- 未修改企业准入 Q1–Q10、Owner/法人授权、membership 政策。
- 未合并、未部署、未改 main、未执行生产迁移、未连接生产 DB。
- 未修改产品中心/工厂/设备/产能/OEM-ODM 业务逻辑；仅增加导航定位参数与只读展示。
- 未覆盖或改写 PR #8 / #43 / #44 分支；本分支堆叠在 #44 之上，待依赖合并后可改基。

## 7. 统一认证分支集成说明（PR #49）

- 本能力已合入统一认证/平台后台/企业自助入驻分支（同一 Next.js 应用、共享 `/api/backend` BFF），执行 active membership + active 企业校验；未验证邮箱身份仍可登录查看工作台，但不能创建企业（403 `verified_email_required`，与本能力无关）。
- 复审 P2-1/P2-2 已在集成分支修复：`q` 去首尾空白后校验 2–160 字符（全空白/过短 422）；`offset` 上限 1000（超过 422）；新增对应 API 负向与稳定分页回归测试。
- 统一分支本地验证：`pytest -q` **258 passed, 4 skipped**；`ruff check app tests alembic` 通过；`npm test` **99 passed**、`lint`/`typecheck`/`build` 通过；Chromium OIDC E2E **20 场景 PASS**（文件中心、全局搜索、伙伴/消息/关系、Viewer/跨租户拒绝；清理后 PostgreSQL 无残留企业/产品/文件/会话）；platform-auth Chromium E2E **16 场景 PASS**（含未验证邮箱身份拒绝企业创建与零写入）。
