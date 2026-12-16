## CLAUDE-PR6-REPAIR-002 — 收口共享历史版本越权、并发夹具与 409 冲突交互报告

**Task ID:** CLAUDE-PR6-REPAIR-002
**负责人:** Claude（唯一负责人）
**完成日期:** 2026-12-11（UTC 2026-12-10）
**目标 PR:** #6 `fix/nomi-core-acceptance-v1`
**起始 HEAD:** `8fcb02e9f3d392f3f47344421dda32b779ca540e`
**新 HEAD:** `569ea27a267a26bc0af42a4d52124cdba8fc2c9a`
**Base:** `design/page-inventory-v1` @ `2e40d6261fa408ab2f6070c1145cb94410404a4b`
**推送方式:** 普通 `git push`（`8fcb02e..569ea27`），无 force-push。

**边界：** 未合并、未部署、未连接真实/NAS/生产数据库；未新增或执行 migration；未修改 PR #2、PR #8 或 `main`；未删除 legacy 表；未实施 PR #8 的 canonical 设计。

---

### 1. 文件变更清单

```text
backend/app/api/workbench_files.py                 | 174 +++++++++++++-----
backend/tests/test_workbench_files_shared_versions.py | new
backend/tests/test_workbench_product_configuration.py | 210 +++++++--------
frontend/src/app/workbench/products/page.tsx       |  43 ++++-
frontend/src/lib/product-conflict.ts               | new
frontend/tests/product-conflict.test.mts           | new
6 files changed, 968 insertions(+), 146 deletions(-)
```

无 Alembic、schema、`docker-compose`、`main`、PR #2/PR #8 改动。

---

### 2. A. 共享文件历史版本访问控制

所有共享读取判定仍由 `workbench_files.py` 现有的 `SHARED_FILE_READER_SQL` 完成（共享标记 + 双方 active 工厂关系 + active 合作关系），每次详情/下载请求都会重新执行，无缓存。

| 要求 | 实现 | 测试 |
|---|---|---|
| A1 owner/同企业保留历史版本读取 | owner 分支保留原查询与 `_require_clean_version`：`workbench_files.py:410-441`、`:751-771` | owner detail 返回 v2/v1；owner 显式下载 v1 成功 |
| A2 合作方只可见/下载当前最高 version | `SHARED_READER_LATEST_VERSION_SQL` 取 `ORDER BY version_no DESC, id DESC LIMIT 1`（`:206-231`）；详情只投影该行（`:407-421`） | partner detail 仅返回 v2，响应文本不含 v1 id；下载返回 v2 内容 |
| A3 最新版本非 clean/available 时不回退 | 同一语句取最新版本 + 最近附件状态；`attachment_status != 'available'` 或 `scan_status != 'clean'` 或 `deleted_at` 非空 → 409（`:731-750`） | v3 pending → 409；infected → 409；deleted → 409；显式 v2 → 404 |
| A4 合作方显式旧 version_id 由服务端拒绝 | 显式 `version_id` 与当前最新 id 不等 → 404（`:738-739`） | partner `?version_id=v1` → 404 |
| A5 每次请求重新校验共享/合作/工厂关系 | `_get_enterprise_asset` 每次执行 `SHARED_FILE_READER_SQL`（`:164-198`） | 关闭共享 → 404；结束合作 → 404；合作方工厂关系 ended → 404 |
| A6 并发发布与下载的 TOCTOU 语义 | 最新版本与其扫描状态在同一 SQL 语句内解析（statement snapshot）；版本内容以 `storage_key` 固定，不会下载到别的版本；已开始的请求按解析结果完成，提交后的下一次请求解析新版本 | 未提交事务中插入 v3 时 partner 下载仍返回 v2；提交后同一请求路径返回 v3 |
| A7 owner 语义与 schema 不变 | owner 分支代码路径未改；本次 diff 无 migration | 全量 pytest 与既有 shared 测试通过 |

**TOCTOU 明确选择：** 授权与版本解析在单条语句内完成（READ COMMITTED 的语句级快照）。并发提交的新版本不会改变已解析的在途请求；请求返回的是解析时刻的最新版本内容。下一次请求重新解析并看到新版本。测试用未提交事务验证这一点，不依赖时序运气。

**附带加固：** 共享读取者看到的 asset 级内容标识（`original_name`/`mime_type`/`byte_size`/`sha256`）改为当前最高版本的值，避免通过 asset 行泄露初始版本摘要（`:412-418`）。

---

### 3. B. 并发乐观锁测试夹具

`backend/tests/test_workbench_product_configuration.py:407`
`test_concurrent_product_structure_updates_allow_one_winner`

- 改为单一事件循环中的 `asyncio.run` + `httpx.AsyncClient(ASGITransport)`，两个请求在同一 app/同一 async engine 上通过 `asyncio.Barrier(2)` 同时发起（`:507`）；每个请求仍由依赖注入获得独立 `AsyncSession`。
- 不再跨线程创建 `TestClient`，不再跨 event loop 复用 asyncpg pool。
- 测试结束调用 `dispose_engine()`（`:525`），避免把本循环的连接留给后续用例。
- 真实断言：`sorted(status_codes) == [200, 409]`；`configuration_version == expected + 1`；`product_factory_relation` 只写入 1 行。
- 未 skip/xfail、未吞异常、未改成串行。

---

### 4. C. 产品配置 409 前端冲突处理

- 匹配器 `frontend/src/lib/product-conflict.ts:27`：仅接受 `ApiError` 且 `status === 409` 且 `detail.code === "product_version_conflict"`；其他 409（如被引用型号不可删除）返回 `null`，继续走通用错误提示。
- 页面 `frontend/src/app/workbench/products/page.tsx:297` `confirmProductVersionReload`：
  - 明确提示“产品资料已被其他成员修改”，并显示服务端返回的当前 `configuration_version`；
  - 提供显式“放弃草稿并重新加载”操作；取消时保留当前草稿；
  - 重新加载后 `openProduct` 以最新 `configuration_version` 作为新编辑基线；
  - structure 保存（`:494`）与 commercial terms 保存（`:374`）均已接入。
- 单测 `frontend/tests/product-conflict.test.mts` 覆盖：版本冲突识别、其他 409 不误判、非 409/非 ApiError 不识别、缺失 current version 的容错。
- **未声称浏览器 E2E**：未执行浏览器交互测试，仅逻辑单测与 typecheck/lint/build。

---

### 5. 测试与构建证据

环境：PostgreSQL **16.15**（隔离容器 `nomi-pr2-postgres`，数据库 `nomi_pr6_repair_002_test`，`alembic upgrade head` → `0024_file_visibility_shared`，单 head）。

后端定向：

```text
$ pytest tests/test_workbench_files_shared_versions.py tests/test_workbench_product_configuration.py \
         tests/test_workbench_files_shared_factory.py tests/test_file_streaming.py -q
10 passed
```

后端全量：

```text
$ pytest tests -q
125 passed, 2 skipped
```

（2 skipped 为既有跳过项；本次未新增 skip。）

Ruff：

```text
$ ruff check app tests alembic
All checks passed!
```

前端（Node 24.16.0 / npm 11.13.0）：

| 命令 | 结果 |
|---|---|
| `npm ci --no-audit --no-fund` | added 417 packages |
| `npm test` | 8 passed / 0 failed |
| `npm run typecheck` | PASS |
| `npm run lint` | PASS |
| `npm run build` | PASS（Next.js production build 成功） |

**回归有效性验证：** 将 `backend/app/api/workbench_files.py` 临时 stash 回旧实现后，新测试 `test_shared_reader_only_sees_and_downloads_the_current_version` 立即失败；恢复修复后通过。证明测试确实覆盖旧越权行为，而不是空跑。

新测试完整名称：

- `backend/tests/test_workbench_files_shared_versions.py::test_shared_reader_only_sees_and_downloads_the_current_version`
- `backend/tests/test_workbench_product_configuration.py::test_concurrent_product_structure_updates_allow_one_winner`（重写）
- `frontend/tests/product-conflict.test.mts`（4 个用例）

---

### 6. 失败路径、并发与撤销风险

| 场景 | 行为 |
|---|---|
| 最新版本 pending / infected / deleted / 附件缺失 | partner 下载 409，不回退旧 clean 版本 |
| partner 显式请求旧 version_id | 404（不泄露存在性） |
| 共享关闭 / 合作结束 / 合作方工厂关系 ended / 关联移除 | 下一次请求即 404（详情与下载） |
| 新版本与下载并发 | 已解析请求返回旧最新版本内容；提交后的下一次请求返回新版本 |
| owner 在最新版本 pending 时 | 保留原语义：可列出全部版本，默认下载仍取最新 clean 版本 |
| 前端 409 其他类型 | 不弹版本冲突对话框，走通用错误提示 |

残余风险（不在本任务范围）：

- 扫描状态仍来自 `supplier_application_attachment` 投影，尚无 PR #8 的 canonical `file_asset_version_scan_state`；
- 同一版本存在多条附件时按 `created_at DESC` 取最近一条，与既有实现一致，DB 层未强制唯一；
- async 并发用例在 Windows 使用 SelectorEventLoop（`tests/conftest.py` 既有策略），Linux CI 结果见下节；
- 浏览器 E2E 未运行。

---

### 7. GitHub CI（最终 HEAD `569ea27`）

| Workflow | 事件 | 结果 | Run |
|---|---|---|---|
| Backend CI | pull_request | **success** | `48600417016` |
| Backend CI | push | **success** | `48600395802` |
| Frontend CI | pull_request | **success** | `48600416826` |
| Frontend CI | push | **success** | `48600395391` |
| database-schema | pull_request | **success** | `48600416585` |

---

### 8. 自检清单

| 检查项 | 结果 |
|---|---|
| 开工前重新读取实际 base/HEAD | **PASS**（base `design/page-inventory-v1` @ `2e40d62`；HEAD `8fcb02e`） |
| 新 HEAD / base SHA / 文件清单 | **PASS** |
| A1–A7 逐项映射到文件/行号/测试 | **PASS** |
| B 并发用例真实并发、真实验证 one-winner | **PASS**（10 passed 定向；125 passed 全量） |
| C 409 仅识别 `product_version_conflict` | **PASS**（4 个前端单测） |
| 全量后端 pytest | **PASS**（125 passed / 2 skipped） |
| Ruff | **PASS** |
| 前端 npm ci / test / typecheck / lint / build | **PASS** |
| 未新增 migration / schema / 生产改动 | **PASS** |
| 未修改 PR #2 / PR #8 / main | **PASS** |
| 工作区干净（仅测试产物 `backend/var/` 未跟踪） | **PASS** |
| HEAD 稳定、已推送 | **PASS**（`origin/fix/nomi-core-acceptance-v1` = `569ea27`） |
| 浏览器 E2E | **NOT RUN** |
| 合并 / 部署 | **NOT RUN**（禁止） |

---

### 9. 结论

A（共享历史版本越权）、B（并发夹具跨 event loop）、C（409 版本冲突交互）均已在 PR #6 内实现并有真实测试证据；共享读取者只能看到并下载当前最高版本，最新版本不可用时 fail closed，不再回退旧 clean 版本。本报告不构成合并批准，等待豆包、Workbuddy 与 ChatGPT 的独立复核。
