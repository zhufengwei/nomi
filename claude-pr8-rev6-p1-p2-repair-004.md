## CLAUDE-PR8-REV6-P1-P2-REPAIR-004 — 关系类型与通用申请附件受控完成路径（设计修复）

**对应任务:** `CLAUDE-PR8-REV6-P1-P2-REPAIR-004`；审查 OWN-013 INT-3、OWN-014 P1-1 / P1-2 / P2、OWN-015。
**修复前 HEAD:** `c3e4439329fc2848b83e8b1ebe930469423b6129`
**新 HEAD:** `6ede927764c6e21d18238ec835c488f051ca7b31`
**Base:** PR #6 `93bf5e616b611f8b0d806a40eb545a4282ca3737`；PR #6 base / PR #2 HEAD `a58d424637d867a5e0cc77ff6b8e08c51d610390`
**性质:** 仅 PR #8 两份设计文档；未写应用代码、未连数据库、未执行 DDL/Alembic、未合并/部署。

### 1. 基线证据刷新

`git diff --name-only 569ea27..93bf5e6` 只返回：

```text
.github/workflows/compose-ci.yml
.github/workflows/database-schema.yml
backend/scripts/grant_runtime_role.sql
backend/scripts/postgres-init-roles.sh
docker-compose.yml
docs/deployment/DATABASE_ROLES_V1.md
docs/product/PAGE_API_DATA_MATRIX_V1.md
```

`backend/app`、`backend/alembic`、`backend/tests` 零变化，所以文档中所有 API/迁移行号证据在新基线上仍然成立。F.3b、§11.17 的 default ACL 描述已改为 `93bf5e6` 的已加固事实（init 默认 SELECT-only、grant 脚本对象 allowlist），F.3b 保留为数据库侧幂等兜底。

### 2. OWN-014 P1-1 — `product_image` 关系类型

- PR #2 `workbench_product_media.py:337-358` 实际写入 `file_asset_relation(relation_type='product_image', product_id)`。
- C.6 `ck_file_asset_relation_exactly_one_target` 增加 `product_image + product_id`；B.6 预检同步接受该类型（否则现有产品图片行会阻断迁移）。
- 不合并为 `product_document`：现有 API、读/删路径和历史数据都使用 `product_image`，无需数据映射。
- 必测 #38–#40（NOT RUN）。

### 3. OWN-014 P2 — relation 目标/owner 租户一致性

新增 E.10 `nomi_validate_file_asset_relation_target`：

| relation_type | 目标企业推导 | 要求 |
|---|---|---|
| `enterprise_document` | `enterprise_id` | = `file_asset.owner_enterprise_id` |
| `factory_document` | 该 factory 与 owner 的 active `enterprise_factory_relation` | 必须存在且相等 |
| `product_document` / `product_image` | `product.enterprise_id` | = owner |

API 预检查保留；数据库触发器使该租户不变量不再依赖 runtime 自觉。共享仍走显式 cooperation/factory reader 路径，插入 relation 不会扩大访问。新增只读对账 G.5 列出目标与 owner 不一致的历史行。

### 4. OWN-014 P1-2 — 通用供应商申请附件受控完成路径

将 `enterprise_upload_session` 泛化为 `upload_session`（设计工作名变更，尚未实施）：

| 维度 | 设计 |
|---|---|
| owner | `owner_kind = enterprise | applicant`；enterprise 有 owner_enterprise_id + membership；applicant 无 enterprise、无 membership，owner 为申请账号 |
| purpose | `product_image` 或 `supplier_application_attachment` |
| 目标 | product/model/variant；或 application_id + step_code + attachment_category |
| 创建守卫 E.3a | 按 purpose 分支：writer membership / applicant account、申请可编辑、MIME 集合、意图不可变 |
| 完成 E.4 | 同一函数完成两种 purpose：asset（enterprise_owned / applicant_owned）、version、canonical pending、附件投影（pending_validation/pending）、绑 attachment 的 scan job、会话消费，全部同事务；精确重放返回原 id |
| 修订绑定 E.4b | `revision_id` 只能 NULL → 同一申请 revision，禁止清空/重绑；0019 复合 FK 提供同申请证明 |
| Stage 3 F.1a | runtime 对附件仅 SELECT + `UPDATE(revision_id)`；INSERT/其他 UPDATE/DELETE 撤销 |

覆盖：new_supplier（enterprise_id NULL，applicant_owned）、existing enterprise（enterprise_owned）、PDF/JPEG/PNG、revision 绑定、重放、回滚、扫描回调更新 canonical + legacy 投影。新增 `0035_application_attachment_completion` 与 `0036_attachment_projection_cutover`，要求 API/回调切换与权限撤销同发布，消除“旧路径失效、新路径只支持产品图片”的空窗。测试 #42–#50（NOT RUN）。

### 5. OWN-013 INT-3 — caller matrix 与投影漂移

§10.10 / §9.5 新增或细化行：

- 附件 intent 创建（`supplier_attachments.py:173-239`）；
- 附件上传完成（`supplier_attachments.py:252-472`）；
- 提交/revision 绑定（`supplier_applications.py:406`, `:465-472`）；
- 产品图片上传 intent 与专用上传路由；
- 产品图片 bind relation（`workbench_product_media.py:337-358`）；
- 产品详情聚合 images（`workbench_products.py:632-667`，现依赖 attachment clean 的 `EXISTS`，目标改 canonical join）；
- 平台审核附件读取（`platform_supplier_attachments.py:98-148`）；
- 文件 relation 创建/删除（`workbench_files.py:515-628`）。

每条都标注 owner 判定、canonical/legacy 数据源与兼容窗口；测试 #51（NOT RUN）。

### 6. 静态验证（实际执行）

| 检查 | 结果 |
|---|---|
| pglast（PostgreSQL 解析器）解析整个 DDL | PASS，148 条语句 |
| `$$` 定界符 | 72，成对 |
| 20 个函数体 BEGIN/END/IF/LOOP 平衡 | PASS（静态脚本） |
| Markdown 表格列数一致性 | PASS |
| `git diff --check` | PASS（仅 CRLF 提示） |
| diff 仅两份设计文档 | PASS |

### 7. 未运行（NOT RUN）

- PG16 从真实 0024 基线执行全量 DDL、C.6/E.3a/E.4/E.4b/E.10 正向/负向探针。
- 迁移链执行、Alembic、任何真实/隔离数据库连接。本任务保持 PR #8 design-only 边界；隔离 PG16 探针的授权仅覆盖已完成的 `CLAUDE-PR6-RUNTIME-ACL-HARDENING-001`。
- HTTP/API/E2E、scanner worker/provider（仍不存在）。
- 测试 #1–#52 全部 NOT RUN。

### 8. 自检

| 检查项 | 结果 |
|---|---|
| 起始 SHA 重读，无漂移 | PASS（c3e4439 / 93bf5e6） |
| 未改 PR #2 / PR #6 / 应用代码 | PASS |
| 未连库/未执行/未合并/未部署 | PASS |
| `product_image` 与 B.6/C.6 一致 | PASS（静态） |
| 通用附件路径覆盖 enterprise/applicant | PASS（设计） |
| Stage 3 前所有现有写调用方有受控入口 | PASS（设计，见 §11.24 顺序约束） |
| 权限矩阵含 attachment 列级授权 | PASS（设计 F.1a/F.4b/F.5） |

### 9. 结论

OWN-014 P1-1/P1-2/P2 与 OWN-013 INT-3 已在设计层闭合；PR #8 新 HEAD `6ede927`。PG16 与 E2E 仍需在获得独立运行授权后用真实 0024 基线验收；本报告不宣称这些测试已通过。
