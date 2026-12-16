## CLAUDE-ACCEPTANCE-004 — PR #10 验收规范 Revision 6（修复 COORD-006 A–D）

**任务来源:** Issue #7 `CHATGPT-COORD-006`（2026-12-11 04:51Z）派单 `CLAUDE-ACCEPTANCE-004`。
**派单前重读的四个 SHA:** PR #2 `4610327`；PR #6 `71a1342ac4e037726832fcb3749ec7626006d340`；PR #8 `381d3dadf1f41b72b8570a3ae5a3bada9c60e275`；PR #10 `f5ae09ebd633e854020b707fae8ebf68c9d487ad`。PR #10 tip 未漂移，本次为快进更新。
**新 HEAD:** `d78d612`（1 file changed, +59/−23；PR 对 base 的 diff 为 +770 行）。
**PR #10 状态:** base `381d3da`（= PR #8 HEAD），Open / **Draft**，未合并。
**性质:** 仅修订 PR #10 验收规范。未改 PR #8 设计语义；未写业务代码；未执行 SQL / DDL / Alembic / PG16 / API / E2E；未连接或修改数据库；未改 PR #2/#6/#8/main 与 secrets；未合并、未部署。

### 1. A — 漂移数字自相矛盾（已修）

§3 末段原写 “F.4b by +27 / F.5b by +52”，与 §7、开头和交付回执的 +22/+38 冲突。已按两个真实版本的**代码锚点**统一：

| 锚点 | `dfcb8e2` | `381d3da` | 偏移 |
|---|---|---|---|
| F.4b `FOREACH e11_signature` | L4115 | **L4137** | **+22** |
| F.5b `IF to_regclass(public.enterprise_membership)` | L4449 | **L4487** | **+38** |
| 对应注释行 | L4110 / L4435 | L4132 / L4473 | +22 / +38 |

全文已无 +27/+52；§3、§7、§10 与 PR 描述使用同一组数字。

### 2. B — legacy pending/error 映射（测试 115–116）

**AC-05.6** 扩展为：legacy `supplier_application_attachment` 的 `pending` / `error` 行迁移后分别映射到 canonical `pending` / `error`，绝不升级为 clean/available；legacy 投影与 canonical `file_asset_version_scan_state` 一致；映射确定性可重跑；两种状态均拒绝读取/下载。AC-05.3 的通用规则不再被当作 legacy 映射测试。

- **#115** legacy pending/error 回填 → canonical 状态与源状态逐一相等（pending→pending、error→error），投影一致，never clean，重跑确定性。
- **#116** legacy pending/error 读取/下载 → 稳定错误、零字节；同时 #105–#106 的 clean 正向对照仍通过。

### 3. C — shared 正向控制与三条件矩阵（测试 117–120）

新增 **AC-04.8**：跨租户读取仅在 `visibility='shared'` **且** 双方 factory relation active **且** enterprise cooperation active 时允许；必须给出正向控制，并逐项撤销条件验证拒绝；合作企业 admin 在 `restricted` 下不豁免。

- **#117** 三条件同时成立 → 外企业读取允许（正向控制）。
- **#118** 资产改为 `restricted`（cooperation 仍 active）→ 拒绝，包括合作企业 admin。
- **#119** 任一方 factory relation 停用 → 拒绝。
- **#120** cooperation 停用/不存在 → 拒绝。

### 4. D — owner 变更授权正反控制（测试 121–122）

新增 **AC-04.9**：`nomi_maintenance` 变更 owner 仅在维护授权行有效且审批人身份符合 §11.16/§11.22 时成功；未授权、授权缺失/过期或审批人不匹配必须失败，owner 不变，且不写成功审计事件。

- **#121** 合法授权行 + 匹配审批人 → owner 更新，写审计事件。
- **#122** 无/过期授权或审批人不匹配 → 拒绝，owner 不变，无成功审计。

### 5. 同步更新

- 覆盖表 AC-04/AC-05 测试号；§5 测试清单；§9 退出标准（含新编号）；
- §10 自检增加 Revision 6 条目；
- §6.1 证据表增加 `f5ae09e`（Revision 5）与 `d78d612`（Revision 6）均为 **0 workflow runs**；
- PR #10 描述已更新到 Revision 6。

### 6. 静态核对（本次实际执行）

| 项 | 结果 |
|---|---|
| 四个 PR SHA 重读 | 已执行：`4610327` / `71a1342` / `381d3da` / `f5ae09e`，PR #10 tip 未漂移 |
| 漂移重算（两版本逐行打印） | 已执行：L4115→L4137（+22）、L4449→L4487（+38）、注释 L4110→L4132 / L4435→L4473 |
| 全部 AC 锚点在 `381d3da` | 已执行：L308/L560/L701/L835/L1067/L1111/L1131/L1316/L1318/L1611/L1655/L1688/L1717/L3293/L3309/L3315/L3384/L3454/L3513/L3683/L3847/L3854/L3859/L4137/L4382/L4389/L4394/L4487 |
| PR #6 文件事实 | 已执行：grant 28,106 B、init 5,896 B、fixture 7,038 B，行号同 Revision 5 |
| PR #10 @ `d78d612` CI | 已用 Actions API 核对：**0 workflow runs**；`gh pr checks` 无 check，不宣称通过 |
| PG16 / SQL / Alembic / API / E2E | **NOT RUN** |
| 设计 DDL 执行 | **未执行** |

### 7. PASS / FAIL / NOT RUN

| 项 | 结果 |
|---|---|
| A 漂移数字统一（+22/+38） | PASS（静态） |
| B legacy pending/error（115–116） | PASS（规范定义，NOT RUN） |
| C shared 正向 + 三条件（117–120） | PASS（规范定义，NOT RUN） |
| D maintenance owner 变更（121–122） | PASS（规范定义，NOT RUN） |
| 覆盖表/清单/退出标准/自检同步 | PASS（静态） |
| 任何测试执行或 `VERIFIED` | NOT RUN（0 个 VERIFIED） |
| 合并 / 部署 / 修改设计语义 | 未做 |

**结论:** COORD-006 的 A–D 已全部修复；Revision 6 推送为 `d78d612`，PR #10 base 保持 `381d3da`、Draft。所有新增测试仍为 **TEST DEFINED — NOT RUN**，无任何 AC 为 `VERIFIED`。Issue #7 继续 **BLOCKED**，等待总协调与 Doubao 的增量复核。
