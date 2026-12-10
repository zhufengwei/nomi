# NOMI 产品目录编辑 API 契约草案 V1.0

- 依据：`backend/app/api/workbench_products.py` 与产品目录 SQL/migrations
- 当前状态：设计草案，尚未实现
- 目标：补齐产品创建后型号、规格、MOQ、价格阶梯的编辑闭环，避免 UI 出现无法保存的编辑控件。

## 1. 当前代码事实

- `ProductCreate` 支持产品基础字段、factory_relations、models/variants/specifications、moqs、price_tiers。
- `ProductUpdate` 只支持 enterprise_id、product_name、category_name、description、material、brand_name。
- 当前 PUT 只更新 product 基础字段和分类关系。
- 当前 PUT 不更新工厂关联、型号、variant、规格、MOQ、价格阶梯。
- 产品详情 GET 可返回上述子对象和图片元数据。
- 产品图片表存在，但当前没有图片写入 API。

因此，产品详情页可以展示已有子对象，但当前不能承诺这些子对象可编辑保存。

## 2. 推荐 API 设计

保留现有基础信息接口兼容：
- `PUT /workbench/products/{product_id}`：继续负责基础字段与分类。
- 新增 `PUT /workbench/products/{product_id}/configuration`：负责完整目录结构（工厂关联、型号、variant、规格、MOQ、价格阶梯）。

避免让现有基础 PUT 悄悄执行全量子对象删除/重建。

## 3. Configuration 请求契约

请求包含：
- enterprise_id：必填；服务端校验 active membership 和 product 归属。
- expected_updated_at 或 version：必填，用于防止旧页面覆盖新编辑。
- factory_relations：完整目标集合。
- models：完整目标集合；每个 model 可含 variants，每个 variant 可含 specifications。
- moqs：完整目标集合，可按 model/variant ID 关联。
- price_tiers：完整目标集合，可按 model/variant ID 关联。

**建议采用显式稳定 ID，不使用创建接口中的数组 index 作为持久化引用。**
- 已有子对象携带 id；新建对象 id 为空。
- model_id/variant_id 引用必须属于当前 product。
- 不接受客户端指定其他产品的子对象 ID。
- 删除对象前检查 FK 引用；被拼单、图片、历史记录引用的对象不得物理删除，应使用业务归档/停用策略（若现有 schema 不支持，先评估 migration）。

## 4. 保存语义

1. 采用单事务保存完整 configuration。
2. 先锁定 product 行或执行 version compare-and-swap。
3. expected version 不匹配返回 409 conflict，并返回最新 updated_at/version。
4. 先校验所有 factory、model、variant、MOQ、price tier 关联，再写入。
5. 对现有子对象按 ID 更新；新对象插入；未出现在目标集合中的对象仅在无引用且符合删除规则时处理。
6. 不得简单 DELETE 全部子表后重建，因为拼单表、产品图片和其他业务记录可能持有外键。
7. 对 price_tier 的披露范围保持 private/platform/selected_partners；不得在公开搜索结果泄露 private tier。
8. MOQ 和价格阶梯数量必须大于 0；币种必须为三位大写代码；有效期起止合法。
9. 每次保存写入可追踪变更事件（至少记录操作者、产品、时间和字段组）；不将敏感价格值写入不必要的日志。

## 5. 前端交互规则

- 基础信息与目录配置分区编辑。
- 型号/variant/规格使用嵌套编辑器；新增和删除有明确确认。
- MOQ 可关联产品、型号或 variant；价格阶梯同理。
- 未保存离开提示；409 冲突提示刷新/对比，不静默覆盖。
- 目录编辑失败时保留本地草稿；服务端返回最新版本。
- 产品图片编辑控件只有在媒体 API 完成后才启用。
- 页面明确区分“未填写”“企业未披露”“无权限”，不把空数据当成零产能或零价格。

## 6. 必测用例

- editor 可编辑；viewer 无写权限。
- enterprise_id 与 product 不匹配拒绝。
- 跨产品 model/variant 引用拒绝。
- 同一 variant 不能关联到另一 model。
- MOQ/price tier 数值与币种/日期校验。
- 被 group_production 或 product_image 引用的 model/variant 删除受保护。
- 两个编辑者同时保存，后提交的旧版本返回 409。
- price tier private 信息不会进入未授权搜索/伙伴响应。
- 保存后 GET 返回完整 configuration，刷新页面不丢失。
- 保存失败事务回滚，不产生半套子对象。

**交付门槛：后端 configuration API、迁移（如确有必要）、权限与并发测试、OpenAPI 契约和浏览器 E2E 全部通过后，才能将产品型号/规格/MOQ/价格阶梯编辑标记为可用。**
