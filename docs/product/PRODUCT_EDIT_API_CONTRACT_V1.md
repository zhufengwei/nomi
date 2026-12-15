# NOMI 产品目录编辑 API 契约 V1.2

- 代码：`backend/app/api/workbench_product_configuration.py`
- 数据表：product、product_factory_relation、product_model、product_variant、product_variant_specification、product_moq
- 状态：MOQ-only 契约（2026-12-15 按已接受的 MOQ-only 产品政策修订）；后端与前端产品基本资料/型号规格/MOQ 编辑器已实现；浏览器 E2E 待验收
- 设计目标：创建后的产品型号、规格、MOQ 可完整维护；保持稳定 ID、租户隔离和并发保护。

> 产品政策：NOMI 产品中心为 MOQ-only。产品 API 不收集、存储、暴露、渲染、筛选、排序、导出或返回任何产品价格/价格档位（含币种、金额、计价单位、披露范围、有效期等价格档位字段）。历史迁移遗留的 `product_price_tier` 表仅保留弃用，不在产品 API/UI 契约中，不新增迁移或 DROP；删除被历史价格档位行引用的 model/variant 时仍由服务端返回受控 409。

## 1. 当前代码事实

- 原 `POST /workbench/products` 支持嵌套创建工厂关联、型号、variant、规格、MOQ。
- 原 `PUT /workbench/products/{product_id}` 只更新产品基础字段和分类。
- 产品详情 GET 返回 models、variants、specifications、moqs 和 images。
- 新增两个完整配置写接口，避免一个巨型 PUT 混合结构数据与 MOQ 商业条款。
- 产品写请求模型使用 `extra="forbid"`：提交任何价格/价格档位字段返回 422。

## 2. 当前 API

| 方法 | 路径 | 职责 |
|---|---|---|
| PUT | `/workbench/products/{product_id}` | 产品基础字段和分类（原接口） |
| PUT | `/workbench/products/{product_id}/structure` | 工厂关联、型号、variant、规格 |
| PUT | `/workbench/products/{product_id}/commercial-terms` | MOQ（保留既有端点名，仅维护 MOQ） |

两个新接口都必须提交：
- enterprise_id：服务端校验当前账号 active membership 和产品归属。
- expected_configuration_version：来自产品详情 GET 的 `configuration_version`，是单调递增整数。
- structure 还要求 factory_relations 至少一条；models 可为空。
- commercial-terms 接收完整 moqs 目标集合；不接受任何价格/价格档位字段。

## 3. 保存语义

### structure
- 已有 model/variant 携带稳定 ID；新对象不传 ID，由服务端创建并返回新 ID。
- 每个 variant 的 specifications 在事务内整体替换。
- factory_relations 在事务内整体替换，factory 必须是该企业 active factory relation；每条关系同时持久化 `enterprise_id` 与 `enterprise_factory_relation_id`，数据库复合外键校验产品归属和关系身份。
- 关系写入时仍检查 active；后续关系 ended/disputed 不会自动改写历史产品关系，且历史引用不允许删除关系身份。
- 未提交的 variant/model 视为待删除对象；如被 group_production、product_image、product_moq 或历史遗留 `product_price_tier` 行引用，则返回 409，不做物理删除。
- 由于商业条款引用 model/variant，新增型号后如需绑定 MOQ，先提交 structure 获取新 ID，再提交 commercial-terms。
- 产品更新使用单调递增 `configuration_version` 和事务内原子条件更新；旧版本返回 409，不能静默覆盖。

### commercial-terms
- 每条已有 MOQ 携带自己的稳定 ID；新条目不传 ID。
- 请求是完整目标集合：已有 ID 更新、新条目插入、未提交的旧条目删除。
- model_id/variant_id 必须属于当前产品，variant 必须属于指定 model。
- MOQ 数量必须大于零，计量单位不能为空；提交任何价格/价格档位字段返回 422。
- 更新也使用 expected_configuration_version，避免覆盖并发修改。

## 4. 前端交互要求

1. 先保存产品基础信息。
2. 再保存工厂、型号、variant、规格；成功后使用响应返回的 model_id/variant_id 更新本地状态。
3. 最后保存 MOQ，并引用稳定 ID。
4. 任一请求返回 409，提示刷新和重新合并；不得自动用旧数据重试覆盖。
5. 图片媒体 API 已实现；前端支持上传/绑定、型号/variant 关联、主图设置、说明/排序编辑、删除与受控读取。
6. 产品中心只展示 MOQ；不得渲染任何价格/价格档位字段，也不得在公共搜索结果中暴露商业条款。

## 5. 测试要求

- editor 可编辑，viewer 无写权限。
- 跨企业 product/model/variant/factory ID 拒绝。
- 重复 model/variant/factory ID 拒绝。
- variant 必须关联同产品 model。
- 被拼单、图片、MOQ（或历史遗留 `product_price_tier` 行）引用的 model/variant 不可删除，返回受控 409 且不暴露价格值。
- MOQ ID 不能跨产品更新。
- MOQ 数量、单位校验；产品写路径提交价格/价格档位字段返回 422，读取响应不包含价格字段。
- 旧 expected_configuration_version 返回 409；两个并发请求只能一个成功。
- 保存后 GET 返回完整嵌套配置。
- 事务失败回滚，不产生半套结构。

## 6. 当前实现限制

- structure 与 commercial-terms 是两个有版本保护的保存阶段，前端需按顺序调用。
- 当前正式前端已支持产品创建、基本字段编辑、型号/规格、MOQ 编辑、图片上传/绑定/主图设置/说明/排序/删除与受控读取；仍待浏览器 E2E。
- 产品中心为 MOQ-only：不提供价格/价格档位编辑、展示或披露。
- 产品媒体 API 已实现，但上传依赖同企业 supplier_application；生产对象存储/scanner 与浏览器上传 E2E 尚未完成。
- product_image 与 file_asset/version 通过 storage_key 和 file_asset_relation 关联，尚未引入直接 FK；历史图片数据迁移策略需单独评估。
