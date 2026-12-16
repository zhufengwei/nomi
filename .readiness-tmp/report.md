# CLAUDE-UPLOAD-LIFECYCLE-READINESS-001 — 实现就绪度只读审查报告

TASK-ID: CLAUDE-UPLOAD-LIFECYCLE-READINESS-001
OWNER: Claude
REVIEWER: ChatGPT
状态: WAITING_REVIEW

## 0. 基线与方法

- 派单：Issue #7 `#7623747046`；ACK：Issue #7 `#7623776197`
- 工作树：N/A（只读，未检出、未修改任何文件/分支）
- 固定基线（开工前重新读取，与派单逐项一致）：
  - PR #2 `4610327fa8f9c47b57696e0370f18be96603bfa2` / main `57ae9a9ef90917c6cb01f4427f6b19d9c8eea946`
  - PR #6 `71a1342ac4e037726832fcb3749ec7626006d340`（记录 base `a58d424637d867a5e0cc77ff6b8e08c51d610390`）
  - PR #8 `2c4911793bd0eea350436aa9e28fce2097a34613` / base `9de9b201d3a9c046060f8c5f0fad9e09fd2dbedb`
  - PR #10 `5ef73cba15bcdc8b09e47348ae82fd17db45307d` / base `2c4911793bd0eea350436aa9e28fce2097a34613`
- 证据：`[S]` 固定 SHA 文件逐行读取；`[E]` GitHub compare / Actions API；其余一律 `NOT RUN`。

## 1. 依赖链与过期 base（实测）

| 关系 | compare 结果 | 含义 |
|---|---|---|
| PR #2 HEAD ↔ PR #6 HEAD | diverged，ahead 29 / **behind 1** | PR #6 的 merge-base 是 `a58d424`，缺 PR #2 最新 1 个提交 |
| `a58d424..4610327` | ahead 1，1 文件 +205/−0 | 缺的是 docs-only：`docs/product/SUPPLIER_ADMISSION_TRANSACTION_DESIGN_V1.md` |
| PR #8 base `9de9b20` → PR #6 HEAD `71a1342` | ahead 1，5 文件 +108/−4 | OWN-044：2 个 workflow、2 个 role 脚本、1 份部署文档；`backend/app`、`backend/alembic`、`backend/tests` 未变 |
| PR #8 `9de9b20..2c49117` | ahead 30，3 文件（+6800） | 全部 `docs/architecture/**`，无代码/迁移 |
| PR #8 HEAD → PR #10 HEAD | ahead 9，1 文件 +918 | PR #10 base 恰为 PR #8 当前 HEAD，**PR #10 不落后** |

结论：**两条过期边**——PR #6 落后 PR #2 一个 docs 提交；PR #8 落后 PR #6 一个 OWN-044 提交（该提交只含脚本/workflow/文档，不含应用代码）。PR #10 相对 PR #8 是当前基线。

## 2. 设计假设与当前代码基线对照（全部 [S]，在 `71a1342` 复核）

| 设计假设（§2 / §2.1 / §10.1） | 实测证据（`71a1342`） | 结论 |
|---|---|---|
| 产品图上传强制 `application_id` | `workbench_product_media.py:28` `application_id: UUID`；`:216-220` 校验 application 属于企业 | 仍成立 |
| 产品图干净校验依赖 attachment→application | 同文件 `:139-140`、`:396-397`、`:533-534` 均 JOIN `supplier_application_attachment` + `supplier_application` | 仍成立 |
| supplier intent 仅 `draft`/`supplement_required` | `supplier_attachments.py:193`、`:388` | 仍成立 |
| 上传消费直接写 attachment/asset/version 并入队 | `:445` INSERT attachment、`:474` `enqueue_scan_job()` | 仍成立 |
| 回调以 attachment 为第一主体 | `scanner_callbacks.py:26-27` 要求 `attachment_id` + `file_asset_version_id`；`:127-128`、`:189-190` 按 attachment 更新 | 仍成立 |
| 扫描器是 fail-closed 桩 | `scanning.py` `UnavailableMalwareScanner` 返回 `UNAVAILABLE` | 仍成立 |
| 队列已有幂等键 / 租约 / attempt | `scan_jobs.py:16-25` 幂等键含 attachment+version+attempt；`:37-64` enqueue；lease/attempt 已有 | 仍成立，设计复用而非新建 |
| `file_asset_version` 无扫描列 | `0021` 迁移只给 `product_image` 增加 `enterprise_id`/`file_asset_id`/`file_asset_version_id`，未给版本加扫描列 | 仍成立（需新增 canonical 表） |
| `0021` 触发器强制 clean/available attachment | `0021_product_image_asset.py:100-109`、`:206-218` 均要求 `available`+`clean` attachment | 仍成立；设计要替换该触发器 |
| 文件中心读取依赖 attachment | `workbench_files.py:73-75`、`:100-103`、`:206-247`（`SHARED_READER_LATEST_VERSION_SQL`）、`:262`、`:299`、`:758` | 仍成立 |
| 迁移链到 `0024` 为单头 | `backend/alembic/versions` 最新为 `0024_file_visibility_shared.py` | 仍成立 |
| PR #6 role 脚本含 OWN-033/OWN-044 预检 | `grant_runtime_role.sql`（28,106 B）：OWN-033 目录预检、`has_schema_privilege(..., 'CREATE')` 拒绝点、`nomi_membership_writers_complete()` 与受保护表清单均在；`postgres-init-roles.sh`（5,896 B）`REVOKE CREATE ON SCHEMA public` 收敛 | 仍成立 |
| fixture 与 C.1 由 `SOURCE_SHA` 漂移闸门约束 | `check_upload_session_fixture.py:136-173` 校验 fixture 与 SOURCE_SHA 对应 C.1；fixture 7,038 B | 仍成立 |

**设计假设没有过期**：所有被引用的耦合点、扫描桩、迁移链与 role 脚本行为在当前 `71a1342` 上逐项可见。设计文档未声称执行过任何运行时行为。

## 3. Issue #7 要求映射

| Issue #7 安全边界 | 设计/规范对应 | 状态 |
|---|---|---|
| 1. 上传人必须是 active writer | §4.1、§3.1 创建守卫、AC-02 | DESIGN ADDRESSED；测试 NOT RUN |
| 2. 意图绑定企业/创建人/用途/目标/MIME/大小/SHA/过期/一次性凭证 | §3.1 `upload_session` 字段清单、§11.25 | DESIGN ADDRESSED |
| 3. 服务端重检内容/MIME/大小/摘要；凭证不可猜、短时、不跨账号/企业、幂等重试 | §4.4、§3.1、AC-01、AC-03、§11.26 | DESIGN ADDRESSED |
| 4. 上传后 pending；仅 clean+available 可绑定/读取 | §3.2、§10.5 state machine、AC-05 | DESIGN ADDRESSED |
| 5. failed/timeout/revoked/expired/archived/deleted 一律阻断 | §4.7、AC-05、tests 105–108/115–116 | TEST DEFINED — NOT RUN |
| 6. 企业私有资产、无永久公开 URL | §4.5、AC-04 | DESIGN ADDRESSED |
| 7. 产品图绑定校验产品企业/型号规格/资产所有权/版本匹配/clean 状态 | §10.7、AC-04 | DESIGN ADDRESSED |
| 8. 删除产品图只解除绑定，不删资产/对象 | §4.10 | DESIGN ADDRESSED |
| 9. 不改既有供应商附件流程；旧数据/旧扫描任务兼容 | §3.3、Phase D2/E、AC-05 legacy | DESIGN ADDRESSED；兼容测试 NOT RUN |

| Issue #7 验收标准 | 覆盖 | 状态 |
|---|---|---|
| 已通过/已提交申请的企业仍可上传产品图 | Phase D | **GAP**（未实现） |
| 同企业 writer 可上传；viewer/非成员/他企业拒绝 | AC-02（tests 61–70） | TEST DEFINED — NOT RUN |
| 申请可编辑性不再决定上传资格 | Phase D | **GAP**（未实现） |
| 过期/撤销/重放/跨账号/跨企业/大小/MIME/摘要负向测试 | AC-01/AC-03 | NOT RUN |
| 非 clean 状态不可绑定/读取 | AC-05 | NOT RUN |
| 扫描任务可恢复、幂等；旧链路回归 | §10.6、AC-07 | NOT RUN；**且无 worker** |
| 产品图绑定/主图/排序/型号规格/删除/受控读取集成测试 | AC-04/AC-05 | NOT RUN |
| PG16 空库升级 + Alembic head + 前后端 CI | AC-07/AC-13 | **GAP**（迁移不存在） |
| 不接入第三方认证/现场考察、不宣称已核验 | §8 non-goals | 符合 |

## 4. 七个关键维度是否闭合

| 维度 | 结论 | 说明 |
|---|---|---|
| canonical owner | **设计闭合，实现 GAP** | `file_asset.owner_enterprise_id` + 触发器/权限分离方案完整；`nomi_complete_upload_session` 尚未存在 |
| 用途关系（purpose/target） | **设计闭合** | `product_image` 与 `supplier_application_attachment` 两分支守卫完整；无第三用途 |
| 扫描事实源 | **设计闭合，运行证据为零** | `file_asset_version_scan_state` 单行/版本 + 状态映射确定；无迁移、无 worker、无回调实现 |
| 幂等/重试 | **设计闭合（复用现有队列原语）** | 幂等键改为 provider+version+policy+attempt；现有 `scan_jobs.py` 的租约/attempt 已存在 |
| 旧申请附件兼容 | **设计闭合，实现 GAP** | D2 双写/投影 + 单事务完成函数；未实现 |
| pending/failed/archived 读取阻断 | **设计闭合，测试 NOT RUN** | AC-05 + 105–108/115–116 已定义 |
| 产品型号/规格绑定与删除语义 | **设计闭合** | 组合 FK + 目标所有权守卫 + 仅解除关系；`file_asset_relation` 唯一性在 DDL |

## 5. 是否可以进入实现阶段

**结论：可以进入“分层实现”，但不能宣称实现就绪。** 设计侧已足够支撑实现拆分；实现侧存在四个硬缺口：

1. **没有迁移**：`0024` 之后无任何 Alembic revision；DDL draft（4,922 行、5 张新表、24 个函数、12 处 ALTER）明确标注 DESIGN ONLY、NOT ALEMBIC-MANAGED。
2. **E.11 四个 membership writer 函数未实现**（仅设计 + PR #6 的 predicate/fixture）：AC-11 未闭合前，加固 ACL 一旦部署会切断现有成员写入路径。
3. **没有可运行的扫描 worker / provider**：只有 fail-closed 桩，CI 也没有 worker 服务；E2E 扫描链路不可能通过。
4. **122 条编号测试全部 NOT RUN**；PR #8 `2c49117` 与 PR #10 `5ef73cb` 均 **0 个 workflow run**（[E] API 实测）；AC-12 schema CREATE 闸门从未执行。

另外 PR #6 自身仍是未合并 Draft，且比 PR #2 最新提交落后一个 docs 提交。

## 6. 最小实现拆分（建议）

| 阶段 | 内容 | 依赖 | 出口证据 |
|---|---|---|---|
| M0 | 冻结 PR #6 OWN-044 → rebase PR #8 → 重放 PR #10 → 全量重 grep 锚点 | OWN-044 通过 | 新 SHA + 锚点清单 |
| M1 | 迁移 `0025`：5 张新表 + 12 处 ALTER + 约束/索引；空库升级通过 | M0 | PG16 空库 + 有遗留数据升级 run id |
| M2 | 迁移 `0026`：守卫/完成/回调/队列函数 + 回填（fail-closed、可重跑） | M1 | 回填 preview 计数 = 实际效果（tests 98–104） |
| M3 | E.11 四个 writer 函数 + API 切换（AC-11 先于 ACL 收紧） | M2 | tests 85–91 |
| M4 | 上传会话 API（product_image 用途）+ 完成函数接入 | M2 | AC-01/02/03 测试 53–70 |
| M5 | 扫描 worker（领取/校验摘要/回调签名/租约）+ 版本级回调 | M2 | AC-05/07 运行时证据 |
| M6 | 产品图切换（去掉 `application_id`）+ 文件中心 reader 契约 | M3–M5 | AC-04/05、旧链路回归 |
| M7 | 旧申请附件切换 + 断言投影 + ACL 收紧（同发布） | M6 | tests 71–84 |
| M8 | 全量验收（122 项）+ CI 证据链接到精确 SHA | 全部 | VERIFIED 清单 |

## 7. rebase 建议（只读结论，不执行）

- **不是启动实现的硬前提**：PR #8 变更仅 `docs/architecture/**`，与 OWN-044 的 5 个文件不相交，rebase 预计无冲突。
- **但建议在 OWN-044 被接受/冻结后立即 rebase**：否则 PR #8 的基线声明与 PR #10 的 base 会在 OWN-044 冻结时再漂移一次，所有 DDL/文档锚点需要重 grep 两次。
- **PR #10 必须随之重放**（当前 base 恰为 PR #8 HEAD；PR #8 一动，PR #10 的 base 与 §7 的“当前基线”声明即失效）。
- 具体步骤按 PR #10 §7.1：`git merge-base`/`git log 9de9b20..<PR #6 tip>` → 在冻结 tip 上重放 PR #8 → 原地更新基线声明并重 grep 锚点 → 重放 PR #10 并更新 §7/§10。
- 另需决定 PR #6 是否补上 PR #2 的 1 个 docs 提交（`a58d424..4610327`，纯文档，风险低）。

## 8. 风险与未验证项

- **风险 1**：E.11 与 ACL 收紧顺序错误会切断现有成员写入（设计已写明 hard gate，实现时必须验证）。
- **风险 2**：迁移前必须先跑 PR #6 `71a1342` 的 role bootstrap 与 grant 预检；跳过则 F.4/F.5 会 fail-closed，数据库不是合法基线。
- **风险 3**：回填 fail-closed 会在存在多值 attachment 对时阻断升级；需先用 §11.28 preview 在静默库上取数。
- **风险 4**：无 worker 时“扫描完成→绑定”链路无法端到端验证，M5 必须单独立项。
- **NOT RUN**：数据库连接、SQL/Alembic 执行、应用启动、API、真实扫描器、OIDC、前端构建；本报告全部结论为静态证据。

## 9. 建议的后续任务

1. `CLAUDE-PR6-OWN044-FREEZE`（总协调）：确认 OWN-044 冻结点。
2. `CLAUDE-PR8-REBASE-AND-REPLAY`：按 §7.1 重放 PR #8 / PR #10 并重 grep 锚点。
3. `CLAUDE-UPLOAD-M1-SCHEMA`：迁移 0025 与其空库/遗留库升级证据。
4. `CLAUDE-UPLOAD-M3-E11`：E.11 四函数与切换顺序。
5. `CLAUDE-UPLOAD-M5-SCANNER`：扫描 worker 独立设计/实现（当前最大外部依赖）。
