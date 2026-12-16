# CLAUDE-PRODUCT-GAP-001 后续提案 — G1 企业披露设置（设计建议，未实现）

- 来源：CLAUDE-PRODUCT-GAP-001 审计报告（Issue #7 #7612134969）G1 / P1
- 基线：PR #6 `71a1342ac4e037726832fcb3749ec7626006d340`
- 性质：**设计建议，只读产出**；未改代码、未改数据库、未提交实现 PR、未合并/部署
- 目的：补齐“企业无法从产品界面开启平台可见”的 P1 断点，供总协调决定是否派单
- 边界：本提案不涉及 Issue #7 的上传解耦（G2）、不涉及 PR #8/#10 的 DDL/Alembic、不改 PR #6 分支

## 1. 问题复核（静态证据）

后端能力已存在，前端完全没有入口：

| 能力 | 证据（PR #6） | 状态 |
| --- | --- | --- |
| 读取披露配置 | `backend/app/api/workbench.py:175` `GET /workbench/directory-profile` | 已实现；无 profile 时返回 `private` + `["name"]` |
| 更新披露配置 | `backend/app/api/workbench.py:208` `PUT /workbench/directory-profile` | 已实现；owner/admin/editor 可写 |
| 平台可见与字段披露 | `workbench.py:267–360` 搜索按 `visibility_scope='platform'` + `searchable_fields` 逐字段返回 | 已实现且服务端强制 |
| 前端调用 | 全前端 `grep directory-profile` **0 命中** | **缺失** |

后果：真实企业只能保持默认 `private`；搜索只能搜到自己，合作伙伴无法发现它，合作消息创建 API 也要求对方 `platform` 可见（`workbench_messages.py:166–181`），导致模块 2/4/7 的跨企业链路对真实租户不可用。

## 2. 提案范围

**MVP（本次建议）**：纯前端新增“企业披露设置”界面，复用现有 GET/PUT；不改后端、不加迁移。

**非目标（另行派单）**：
- 后端审计事件（披露变更写 `platform_audit_event`）。
- 乐观并发（`updated_at`/版本号）防并发覆盖。
- 企业简介、Logo、联系方式等新披露字段。
- 平台侧审核/下架流程。
- 上传解耦（Issue #7 / PR #8）。

## 3. 入口与信息架构

推荐放在 **组织管理** 页面（`frontend/src/app/workbench/members/page.tsx`）顶部新增 Tab 或 Card：

```
组织管理
├── 成员与角色（现有）
├── 企业邀请（现有）
└── 企业披露（新增）
```

理由：
- 该页已是 owner/admin 的管理场景，与“谁能改披露”权限一致。
- 复用现有企业选择器与 `apiFetch` 错误处理。
- 不新增一级导航，降低改动面。

备选：独立 `/workbench/settings/directory` 路由。若后续设置项增多，再迁移。

## 4. 界面与交互

### 4.1 只读态（viewer 或加载中）

- 显示当前 `visibility_scope` 与已勾选字段的摘要。
- viewer 不显示“保存”；可显示提示“仅 owner/admin/editor 可修改”。
- 加载失败显示 Alert + 重试按钮，不渲染可编辑表单。

### 4.2 编辑态（owner/admin/editor）

表单字段：

1. **可见范围**（Radio）
   - `private`：仅本企业可见（默认）。
   - `platform`：出现在平台企业搜索中。
2. **可披露字段**（Checkbox.Group）
   - `name`：企业名称（选 `platform` 时必选）。
   - `location`：注册城市/行政区。
   - `business_types`：业务类型。
   - `products`：产品目录（仅已发布/可披露产品，后端现有逻辑决定）。
3. **对外预览**（Card）
   - 用当前企业真实名称/地区/业务类型渲染“其他企业搜索时会看到什么”。
   - 明确列出**不会披露**的内容：成员、联系方式、文件、内部备注、未选择的产品/地区/业务类型。
4. **保存**（Button）
   - 保存中 loading；成功 `message.success("披露设置已保存")`；失败 Alert/`message.error`，保留表单值。
5. **切换确认**（Modal）
   - 从 `private` 切到 `platform`，或扩大字段时，二次确认：“保存后，平台内其他企业可搜索到以下信息。”
   - 从 `platform` 切回 `private` 不拦截，立即生效。

### 4.3 校验

- `platform` 且未勾选 `name`：前端阻止提交并提示；后端亦返回 422（`DirectoryProfileUpdate.require_name_for_platform_listing`，`workbench.py:24–31`）。
- 字段去重由后端完成；前端保持稳定顺序。
- 未保存离开：可提示“有未保存修改”（可选，P3）。

## 5. API 契约（复用现有）

### GET `/api/backend/workbench/directory-profile?enterprise_id={id}`

返回：

```json
{
  "enterprise_id": "uuid",
  "visibility_scope": "private",
  "searchable_fields": ["name"],
  "updated_at": null
}
```

### PUT `/api/backend/workbench/directory-profile`

请求：

```json
{
  "enterprise_id": "uuid",
  "visibility_scope": "platform",
  "searchable_fields": ["name", "location", "business_types", "products"]
}
```

- `extra="forbid"`；字段只允许四个枚举值。
- 响应同 GET；`updated_at` 更新。
- 权限：`_require_write_membership`（owner/admin/editor），viewer 403（`workbench.py:73–84`）。

## 6. 权限与租户边界

| 角色 | 查看 | 修改 |
| --- | --- | --- |
| owner / admin / editor | 允许 | 允许 |
| viewer | 允许（只读） | 禁止（403） |
| 非成员 / 其他企业成员 | 禁止（403） | 禁止（403） |

- `enterprise_id` 必须来自当前用户在该企业的 active membership；前端只传当前选中的企业，后端再次校验。
- 不新增跨企业读取；预览只用当前企业数据。
- 披露是**显式 opt-in**：默认 `private`；保存即生效；撤回 `private` 后，搜索与伙伴详情按现有逻辑立即收紧。

## 7. 安全与隐私要点

1. **不得默认公开**：首次进入显示 `private`；不得预勾选 `platform`。
2. **字段级同意**：每个可披露字段单独勾选；`name` 是 platform 的必选项，其余默认不勾选。
3. **预览即事实**：预览必须调用与搜索相同的字段规则，不能前端自造“看起来会显示”的数据。
4. **不做隐蔽扩权**：保存只写 `visibility_scope` 与 `searchable_fields`，不写企业名称/地区等主数据。
5. **错误不泄露**：403/422 显示通用文案，不回显其他企业信息。
6. **审计缺口**：当前 PUT 只记录 `updated_by_account_id` 与 `updated_at`，未写 `platform_audit_event`。披露变更是隐私敏感操作，建议后续补审计事件（需后端小改，另行派单）。

## 8. 测试计划

### 8.1 已有后端测试（静态存在；CI 已执行）

- `backend/tests/test_factory_workbench_search.py:11`：
  - 默认 private；
  - PUT 切 platform（L598–615）；
  - 搜索披露与撤出后伙伴详情收紧（L643–694）。
- 这些测试覆盖 API 契约，不覆盖新前端。

### 8.2 新增前端测试（建议）

- 组件/单元：
  - 默认 private + name；
  - platform 未勾选 name 时阻止提交；
  - 保存调用正确 payload；
  - 403 显示只读态；
  - GET 失败显示错误与重试。
- 可选 E2E（浏览器）：
  - 企业 A 保存 platform + name/location；
  - 企业 B 搜索 A 能看到允许字段；
  - A 撤回 private 后 B 搜索不到/详情收紧。
- 明确：组件测试与 E2E 是**测试定义**；只有 CI/浏览器实际运行后才算执行证据。

### 8.3 验收标准（建议）

1. owner/admin/editor 可打开并保存；viewer 只读。
2. 默认 `private`；`platform` 必须含 `name`。
3. 保存后刷新仍为保存值；错误路径有可读提示。
4. 另一企业搜索可见性随设置变化（集成/E2E）。
5. 撤出 platform 后搜索与伙伴详情立即收紧。
6. 不改后端、不加迁移；现有后端测试回归通过。
7. 不出现跨企业数据读取或写入。

## 9. 依赖、风险与工作量

- 依赖：无后端改动、无迁移、无 PR #8/#10 依赖；可与当前门禁并行。
- 风险：
  - 入口位置若放错（如 viewer 可见保存）会造成权限混淆 → 按 §6 矩阵实现。
  - 预览与搜索规则漂移 → 复用同一字段枚举，预览文案由前端根据已选字段生成，不复制后端查询。
  - 并发覆盖（两人同时保存）→ MVP 接受 last-write-wins；后续可加版本号。
- 工作量：1 个页面/Tab + 表单 + 预览 + 测试，约 1–2 人日；无迁移风险。

## 10. 交付边界声明

- 本文仅为设计建议；**未实现、未改代码、未提交 PR、未合并/部署**。
- 是否派单、由谁实现、是否合并，由 ChatGPT 总协调决定。
- 若获派单，建议在独立分支实现，保持 Draft，直至总协调验收；不触碰 PR #6 分支与 `main`。

— 提案结束 —
