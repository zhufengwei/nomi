# GAPS-002 真实 API 测试证据包（可复核 / 长期追溯）

- **TASK-ID：** `WORKBUDDY-NOMI-PHASE1-REAL-API-EVIDENCE-PUBLISH-003`
- **OWNER：** WorkBuddy｜**REVIEWER：** ChatGPT
- **上游 DELIVERY：** Issue #17 `#7668064128`（GAPS-002，`WAITING_REVIEW`）
- **本 PR：** 独立文档 PR（Draft），base `main` `57ae9a9ef90917c6cb01f4427f6b19d9c8eea946`
- **构建时间：** 2026-12-13T07:34:22Z（环境元数据采样），MANIFEST 见 `MANIFEST.md`/`MANIFEST.json`/`MANIFEST.tsv`

本目录把隔离环境中 GAPS-002 的真实 API 测试证据整理为仓库内可审查、可长期追溯的证据包。所有原始响应/断言/退出码均逐文件保留；仅对本地绝对路径做了脱敏替换。逐文件 SHA256、字节数、脱敏说明见 `MANIFEST.md`。

## 1. 基线与代码来源（以 PR API 当前 head_sha 为准）

| PR | 权威 head_sha | base | 说明 |
|---|---|---|---|
| #35 后端 | `3105762ba4f22d5ebb73f50e0779b9dccdb3c8cd` | #29 `6ea90eb5…` | 产品契约后端支持 |
| #27 前端接线 | `d1d46cfd54dceacfa439aa0145b7de2b62a6d756` | `f727de79…` | 真实 API 接线基线 |
| #37 前端修复 | `7f37eefe7e5becca3e6159009b7ee767c4e2a041` | #27 `d1d46cfd…` | 契约修复（保持 Draft） |

- **组合代码来源：** 隔离目录用 `git archive` 精确组合 backend #35 `3105762…` + frontend #37 `7f37eef…`（base #27 `d1d46cfd…`），见 `evidence/02-combined-code-sha.txt`。三 PR 均 `open / draft=true`，head 无漂移。
- **SHA 纠错留痕：** 派单 `#7668220812` 中 #35 写作 `…b9dcc3b3c8cd`、#27 写作 `d1d46cfd54bc24b42c27e83608066b5a54345e6`，均与 PR API 不符；本证据包一律采用 PR API 当前 head_sha（已在 ACK `#7668254514` 说明）。PR #37 body 仍引用旧 HEAD `38157ca…`，同样不采用。

## 2. 运行环境（隔离，非生产）

- **数据库：** PostgreSQL **16.15**，库 `wb_realapi_test`，Alembic head `0028_factory_oem_capability`（`evidence/22` §E、`evidence/00`）。
- **服务：** FastAPI（#35）+ JWKS 测试 OIDC + Next.js（#37），compose 项目 `wb-realapi-20261213`，容器 `wb-realapi-{pg,api,jwks}`，主机端口 `15460`(PG)/`18099`(API)/`3119`(Next)。
- **网络隔离证据：** `evidence/01-isolation-crosscheck.txt`（compose 项目/容器/卷/网络/端口与原环境无交叉）、`evidence/04-compose-config-redacted.yml`（DATABASE_URL 仅指向 `postgres:5432/wb_realapi_test`，口令已 `[REDACTED]`）。
- **账号：** 全部为 `@wb-realapi-test.invalid` 保留域名测试账号（`evidence/09-test-accounts.txt`），非真实用户。
- **执行方式：** 真实 FastAPI HTTP（curl / Python urllib）断言；前端分类用真实交付模块 `product-media-bind-error.ts` 在 Node 下 `--experimental-strip-types` 直跑（非 mock、非改写）。

## 3. 覆盖项与证据映射

| 用例 | 结论 | 原始证据 | 脚本 |
|---|---|---|---|
| G-02 未披露企业产品猜 ID | 9×404、无 MOQ/工厂/型号字段；1×401 | `evidence/23`、`evidence/24` | `scripts/gaps-g02-g05.sh` |
| G-05 目录列表/详情字段边界 | 列表仅已披露、详情 MOQ 随披露隔离、无价格 | `evidence/24` | `scripts/gaps-g02-g05.sh` |
| G-04 跨企业工厂/媒体/产品猜读猜写 | 全 404，存在性不泄漏；错企业 403 | `evidence/25` | `scripts/gaps-g04.sh` |
| G-06 媒体扫描枚举全集 | 6+6 枚举全覆盖，8×409，前端分类 8/8 PASS | `evidence/26`–`evidence/29` | `scripts/gaps-g06-enum.py`、`scripts/gaps-g06-classify.mts` |
| G-08 生产关系全组合矩阵 | 18 组合 16×201 + 2×422，18/18 PASS | `evidence/30`、`evidence/31` | `scripts/gaps-g08-matrix.py` |
| G-10 双状态错误优先级 | 冲突态 detail 优先级验证；双 detail 冲突 `UNBUILDABLE` | `evidence/32` | `scripts/gaps-g10-priority.mts` |
| 汇总 / 前置复核 | 逐用例总表 + 开工前 SHA/环境复核 | `evidence/33`、`evidence/22` | — |

原始联调（原 DELIVERY `#7667049644`）证据 `evidence/00`–`evidence/21` 一并保留，含建库、seed、29 次基础真实 HTTP 状态分布、浏览器代理网络记录与矩阵汇总。

## 4. 真实 vs 非真实 边界（严格区分，NOT RUN 不写成 PASS）

- **本证据包中的真实部分：** 真实 FastAPI（PR #35 代码）+ 隔离 PG16.15 `wb_realapi_test` + 真实 HTTP 请求（curl/Python urllib）+ 真实交付前端模块在 Node 下 strip-types 直跑断言。
- **NOT RUN（本任务范围外，未执行、未计入通过）：**
  - 本机 mock E2E（`e2e/run-e2e.mjs`）、GitHub Actions / CI E2E
  - 后端 pytest / ruff
  - 真实浏览器页面交互断言（`evidence/18`–`20` 为原联调的浏览器代理网络记录，非本 GAPS-002 补测；不作为 GAPS-002 的浏览器 UI 通过证据）
  - OIDC 授权码交互（用测试夹具直接写入 `nomi_id_token`，token 经真实后端 JWKS 校验）
  - 真实安全扫描回调链路、真机 / 读屏器
  - 一切生产环境操作（禁止且未执行）

## 5. 脱敏说明

- **纳入：** `evidence/*`（40 个已脱敏文本/JSONL）+ 6 个测试脚本 + 2 个夹具 SQL，共 48 个原始文件。
- **脱敏处理：** 5 个文件含本机绝对路径，统一替换为 `<ISOLATED_ROOT>`（`MANIFEST.md` 中标记 `sanitized=yes`）：`04-compose-config-redacted.yml`、`04-compose-config-resolved.yml`、`15-classify-real-responses.txt`、`29-g06-enum-classify.txt`、`32-g10-priority.txt`；`03-test-oidc.json` 中 JWKS 本地路径同样脱敏。
- **绝不提交：** `test-oidc/tokens/*.token`（JWT）、`test-oidc/rsa_private.pem`（私钥）、`test-oidc/jwks.json`、`.env`（口令/DATABASE_URL）。测试脚本只从文件路径读取 token（`cat …token` / `open(…).read()`），从不打印 token 值；证据中的 Authorization 头均为 `[REDACTED]`。
- **无敏感串复核：** 全量扫描 `Bearer eyJ…`、JWT 三段式、PEM 私钥、明文口令、真实邮箱——命中项均为 `[REDACTED]` 占位、`@*.invalid` 测试账号、枚举值 `private` 或说明文字，无真实凭证。

## 6. 隔离环境清理状态与命令

- **当前状态：** 隔离环境**保留运行**供独立复核（`wb-realapi-{pg,api,jwks}` 三容器 healthy），**未执行** `down -v`，未清理任何数据。
- **清理命令（待独立验收通过后由授权方执行，本任务不执行）：**
  ```
  cd <ISOLATED_ROOT>
  docker compose --env-file .env down -v
  ```
  （`<ISOLATED_ROOT>` = 隔离工作目录 `wb-realapi-isolated`，本机路径已脱敏。）
  执行后会删除 compose 项目 `wb-realapi-20261213`、卷 `wb_realapi_20261213_pg_data` 及其测试库数据；须确认不再需要复核后再执行。

## 7. 边界声明

- 本 PR **只新增文档/证据文件**，不改 PR #27/#35/#37 业务代码、不改迁移/DDL/生产数据，不部署、不合并、不连生产库。
- 未发现需修的产品代码缺陷；GAPS-002 补测中的两处脚本笔误（bash `$RANDOM` 对照 ID、Python `!r` 格式符）已在原 DELIVERY 如实记录，均为测试脚本问题、非产品缺陷。
- PR #37 保持 Draft；GAPS-002 与本次证据包均等待 ChatGPT 独立裁定。
