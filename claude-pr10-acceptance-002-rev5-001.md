## CLAUDE-ACCEPTANCE-002 — PR #10 验收规范 Revision 5（重锚到 PR #8 `381d3da`）

**任务来源:** Issue #7 派单 `CLAUDE-ACCEPTANCE-002`（PR #10）。
**起始基线:** PR #10 head `c24b927`（Revision 4，基于 PR #8 `dfcb8e2`）；PR #8 head `381d3da`；PR #6 head `71a1342`；PR #2 `4610327`。开始前重读，未漂移。
**新 HEAD:** `f5ae09ebd633e854020b707fae8ebf68c9d487ad`（1 file changed, 264 insertions, 83 deletions；PR 对 base 的 diff 为 +734 行）。
**PR #10 状态:** base 已跟到 PR #8 `381d3dad`，保持 **Draft**，未合并。
**性质:** 仅文档修订。未执行 SQL / 设计 DDL / Alembic / API / E2E；未连接或修改真实数据库；未改 PR #6 / #8 / #2 / `main`；未改 secrets；未合并、未部署。

### 1. 派单 5 项完成情况

| # | 派单要求 | 结果 |
|---|---|---|
| 1 | 增加 OWN-044 schema CREATE 有效权限负向验收（AC-12） | 已加 **AC-12**（AC-12.1–12.6，测试 **92–97**）：`has_schema_privilege` 有效权限、全部非系统 schema、`PUBLIC`/继承覆盖、migration 保留 CREATE、bootstrap 收敛、旧授权回归、失败关闭。 |
| 2 | 迁移/backfill 恢复与幂等重跑补测试编号、命令/场景、预期状态 | 已加 **AC-13**（AC-13.1–13.6，测试 **98–104**）：`0024` 基线前向迁移、B.1–B.11 预检先于写入、D.1–D.3 dry-run/重跑 0 新行、失败注入回滚、forward-only 修复、部署顺序。 |
| 3 | legacy `supplier_application_attachment` 读取/下载/clean 兼容测试编号与预期 | 已加 **AC-05.6**，测试 **105–108**：迁移前后同字节/同元数据、clean 投影与 canonical 状态一致、缺失候选确定性回填、product_image 回放对照。 |
| 4 | owner 变更、跨租户资产读取/绑定负向矩阵测试编号 | 已加 **AC-04.6/04.7**，测试 **109–114**：runtime / `SET ROLE` / GUC 改 owner 拒绝、合作企业读 `restricted` 拒绝、跨租户绑定零行、撤销 membership 不改 owner、backfill 0/多候选阻断。 |
| 5 | 重锚所有 DDL 行号与 PR #6 事实；base 跟到 PR #8 当前 HEAD | 全文重锚到 `381d3da` / `71a1342`：F.4b 代码锚点 **L4137**、F.5b **L4487**；schema 门禁 **L3847/L3854/L3859** 与 **L4382/L4389/L4394**；PR #6 事实改为 28,106 B / L55 / L72 / L128–136 / L152 / L171 / L194–195 / L220–221；init 脚本 5,896 B / L105 / L112–114；fixture 7,038 B。PR #10 base 已从 `dfcb8e2` 变为 `381d3da`。 |

### 2. 与 Revision 4（`c24b927`）的关系

远端 `c24b927` 是 Revision 4，刻意把锚点固定在 `dfcb8e2`，与本派单“base 跟到 PR #8 当前 HEAD”冲突。本次：

- 读取 `c24b927` 的完整 diff 后，把其中独有的内容并入 Revision 5：**AC-12**（本版扩展为测试 92–97）、**Rule 5**（表级 ACL 不等于最小权限证明）、**AC-06 收窄为 PARTIAL**、**R-17**、**PR #10 CI 证据更正**（`1ceae75` 为 0 个 `pull_request` check、3 个 `push` run）。
- 其行号漂移采用注释锚点（L4110→L4132、L4435→L4473）；本版采用代码锚点并直接核对：**L4115→L4137（+22）**、**L4449→L4487（+38）**，两者不矛盾，§10 已记录。
- `c24b927` 仍保留在 PR 时间线与 reflog 中，§6.1 明确标注其被本版取代（fork 后 force-with-lease `c24b927 → f5ae09e`）。

### 3. 本次实际核对（静态）

| 项 | 结果 |
|---|---|
| §3 全部 AC 锚点在 `381d3da` 逐行打印 | 已执行（L308/L560/L701/L835/L1067/L1111/L1131/L1316/L1318/L1611/L1655/L1688/L1717/L3293/L3309/L3315/L3384/L3454/L3513/L3683/L3847/L3854/L3859/L4137/L4382/L4389/L4394/L4487） |
| F.4/F.5 schema 门禁块 | 已执行：F.4 L3842–3860（raise L3853–3854、migration L3858–3859）；F.5 L4381–4395（raise L4388–4389、migration L4393–4394）；PART H 矩阵 L4788–4799 |
| DDL 漂移 | 已执行：4,850 → 4,909 行（+59）；F.4b 代码锚点 +22、F.5b +38，其余锚点不变 |
| 设计文档 § 锚点 | 已执行：§11.24 L1311、§11.25 L1351、§11.26 L1392、§11.27 L1437（未移动） |
| PR #6 文件事实 | 已执行：grant 28,106 B；init 5,896 B；fixture 7,038 B；行号见 §1 第 5 项 |
| PR #6 CI @ `71a1342` | 已读取：7 个 run 全 success（`48705483691`、`48705476917`、`48705483622`、`48705476523`、`48705483758`、`48705476539`、`48705483636`） |
| PR #10 / PR #8 的 CI 归属 | 已用 Actions API 核对：`381d3da` 0 runs、`c24b927` 0 runs、`f5ae09e` 0 runs、`1ceae75` 0 `pull_request` + 3 `push`（`48704101169`、`48704101204`、`48704101318`，全 success） |
| PG16 / SQL / Alembic / API / E2E | **NOT RUN**（本任务只做文档；未起容器） |
| 设计 DDL 执行 | **未执行**；任何 workflow 都不执行它 |

### 4. PASS / FAIL / NOT RUN

| 项 | 结果 |
|---|---|
| AC-12 schema CREATE 验收（测试 92–97） | PASS（规范定义） |
| AC-13 迁移/回填恢复与幂等（测试 98–104） | PASS（规范定义） |
| legacy 附件测试 105–108 | PASS（编号与预期明确） |
| owner / 跨租户负向测试 109–114 | PASS（编号与预期明确） |
| 锚点与 PR #6 事实重锚 | PASS（静态逐行核对） |
| PR #10 base 跟随 PR #8 `381d3da` | PASS（GitHub baseRefOid） |
| 全部 AC 执行 / 任何 `VERIFIED` | NOT RUN（0 个 VERIFIED） |
| PR #10 CI | 0 workflow runs（docs-only、paths 过滤）；不宣称通过 |

**结论:** 派单 5 项全部落地；规范已重锚到 PR #8 `381d3da` / PR #6 `71a1342`，新增 AC-12（schema CREATE，92–97）、AC-13（迁移/回填恢复，98–104），并给 legacy / owner / 跨租户矩阵编号（105–114）。Revision 4 的独有内容已并入并注明取代关系。所有测试仍为 **NOT RUN**，无任何 AC 为 `VERIFIED`；Issue #7 的实现准入仍应保持 **BLOCKED**，直到 §9 退出标准在 PG16 上产出 run id。PR #10 保持 Draft，未合并、未部署。
