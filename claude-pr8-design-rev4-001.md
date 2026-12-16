## CLAUDE-PR8-DESIGN-REV4-001 — Revision 4 设计修订报告

**Task ID:** CLAUDE-PR8-DESIGN-REV4-001
**负责人:** Claude（唯一负责人）
**完成日期:** 2026-12-11（UTC 2026-12-10）
**目标 PR:** #8 `design/enterprise-upload-lifecycle-v1`
**起始 HEAD:** `fd8cc13db80e932a7f470f71effca86de886222c`
**新 HEAD:** `23d32a12bc4cb7434020db4bbfe4183c81034753`
**Base:** `fix/nomi-core-acceptance-v1`（PR #6）@ `8fcb02e9f3d392f3f47344421dda32b779ca540e`
**PR #2 HEAD:** `2e40d6261fa408ab2f6070c1145cb94410404a4b`
**迁移链:** `0021 → 0022_group_order_integrity → 0023_product_config_version → 0024_file_visibility_shared`（单 head，未改动）

**性质：** 仅两份设计文档修订。未写应用代码、未新增/执行 migration、未连接数据库、未合并、未部署。所有 PG16/HTTP 测试均为 **NOT RUN**。

---

### 1. 变更方式

| 项目 | 结果 |
|---|---|
| 提交 | `23d32a1`（普通 push，`fd8cc13..23d32a1`） |
| diff | 仅 `ENTERPRISE_UPLOAD_LIFECYCLE_V1.md`（+167/−11）与 `..._DDL_DRAFT.sql`（+1014/−436，全文重写） |
| DDL 处理 | 删除全部旧 §0–§11 草稿，重写为单一有序文档（A–H）；每个对象只定义一次 |
| PR 描述 | 已更新 Revision 4 基线、新 HEAD、修订摘要 |

---

### 2. P1-A — owner 权限闭环（DESIGN CLOSED，NOT RUN）

| 要求 | 修订证据 |
|---|---|
| 完整角色拓扑 / runtime 不能 SET ROLE | DDL PART A：角色存在性、maintenance NOLOGIN、runtime 非 superuser、runtime 非 maintenance 成员的断言块 + 幂等 `REVOKE nomi_maintenance FROM nomi_runtime` |
| 函数 owner / search_path / PUBLIC | DDL E.4：`SECURITY DEFINER`、`SET search_path = pg_catalog, public`、`OWNER TO nomi_migration`、`REVOKE ALL … FROM PUBLIC`、仅 `GRANT EXECUTE` 给 runtime |
| BEFORE INSERT / UPDATE owner 防护 | DDL E.1：INSERT 仅接受 migration/maintenance 角色（即受控函数或审计迁移）且 enterprise_owned 必须带 owner；UPDATE 仅 maintenance 可改 owner，且不能把 owner 置空；不再接受 `is_superuser` GUC |
| 完成函数可执行 | DDL E.4 给出完整 PL/pgSQL：`FOR UPDATE` 锁 session、token hash/过期/撤销/已消费校验、对象摘要/大小/MIME/文件名与 intent 比对、活跃 writer membership 校验、asset 锁或插入、version/scan-state/job 插入、session 原子消费并返回三元组 |
| 写入序列事务边界 | 函数运行于调用方事务；任一步失败回滚全部插入与 session 消费 |
| 权限撤销顺序 | DDL PART F：先建函数/会话表 → API 切换 → 再 revoke；revoke 与写入切换同版本或双兼容窗口 |

角色名以部署的 `NOMI_MIGRATION_USER` 为准（compose 默认 `nomi_migration`），迁移需模板化该常量。

---

### 3. P1-B — 可执行 precheck / backfill（DESIGN CLOSED，NOT RUN）

- PART B.1–B.8 均为可执行 `DO` 块，冲突时 `RAISE EXCEPTION` 带计数与样本 id 并中止迁移：owner 候选数、版本 metadata 冲突、扫描状态对冲突、版本摘要缺失/不一致、relation 重复/非法目标、`(asset, version_no)` 重复、同 version+provider 多活跃 job。
- PART D 为真实 `INSERT/UPDATE`：
  - D.1 owner：窗口计数仅写“恰好一个候选”的资产；随后 `CHECK ... NOT VALID` → `VALIDATE`，漏填即失败。
  - D.2 metadata：仅写唯一 `(file_name, mime)` 组合。
  - D.3 scan state：仅映射固定状态对；未知对 → `unknown/unavailable`；无附件无活跃 job → `not_scanned/unavailable`；有活跃 job → `pending/unavailable`；`sha256 IS NULL` 永不 clean；`ON CONFLICT DO NOTHING` 保证重跑幂等。
- 全文无 `min()/max()` 选择扫描状态；`pair_count = 1` 连接在门禁被绕过时也不会重复写入。
- 回填/门禁只考虑 `deleted_at IS NULL` 的附件投影。

---

### 4. P1-C — 活跃 job 唯一性与单写方（DESIGN CLOSED，NOT RUN）

| 项 | 修订 |
|---|---|
| 活跃唯一 | `UNIQUE INDEX (file_asset_version_id, provider_id) WHERE status IN ('queued','submitted')`（DDL C.5）；终态 clean/infected/error/cancelled 后可产生新 attempt |
| 两类 job 并存 | session job `attachment_id IS NULL`；legacy job 保留附件与复合 FK；共享 version FK、摘要触发器、活跃索引，不新增队列 |
| 幂等键 | 新键 `sha256(provider:version:default_v1:attempt)`，不含 attachment_id；旧行保留旧键，新入队两路径收敛到版本键 |
| claim/lease | 复用现有 `FOR UPDATE SKIP LOCKED`、15–900s lease、有界重试与过期重领 |
| 单写方（M2-1） | `nomi_apply_scan_verdict()` 是 `file_asset_version_scan_state` 与 legacy 投影的唯一写入方：锁 job、校验 provider/submitted/live lease、摘要三方相等；精确重放幂等，同 event 不同证据/第二终态事件报错；infected 终态不可被其他 verdict 覆盖（需 maintenance 修复）；同一事务更新 job、canonical state 与所有 `pending_validation/pending` 的非删除附件 |
| 权限 | runtime 对 scan_state 仅 SELECT；job 表仅保留 claim/lease 相关列 UPDATE；verdict 写入经 DEFINER 函数 |

---

### 5. P1-D — 单一 DDL 文档

DDL 草稿已整体重写：

- 无重复 `ADD COLUMN`、无重复建表、无旧 `min()` 回填、无旧 `(version, attempt)` 索引残留、无 `is_superuser` 分支。
- 顺序为 A 前置/角色 → B precheck → C schema → D backfill → E 函数触发器 → F 权限/上线顺序 → G 对账 → H forward-only 说明。
- 每一段标明与其对应的 Alembic 步骤和门禁；复制任一片段不会与本文档其他片段产生重复对象。

---

### 6. P2-E / P2-F / M4 / N3

| 发现 | 修订 |
|---|---|
| P2-E policy 键 | 一期冻结 `policy_code = 'default_v1'` 并加 CHECK；PK 仍为 version_id；多策略需先做 `(version_id, policy_code)` 键迁移（MD §11.5） |
| P2-F relation | `ck_file_asset_relation_exactly_one_target` 按 relation_type 强制恰好一个目标；三个 partial unique index 定义 `(asset, type, target)` 业务键；重复/非法目标由 B.5/B.6 预检中止（MD §11.6） |
| M4 对账 | PART G.1–G.3：canonical↔附件投影、product_image 绑定失效、终态 job 与 canonical 状态不一致（只读，不自动修复） |
| N3 版本序号 | `UNIQUE (file_asset_id, version_no)`；写入时锁 asset 行取下一序号，唯一索引兜底 |

---

### 7. 其他一致性修正

- 修复 revision 3 中“撤销 runtime INSERT 但函数无实现”的断口（P1-A）。
- infected 终态语义写入函数与测试矩阵，避免后续 clean verdict 静默覆盖。
- 回填只考量非删除附件，避免已删除行的陈旧状态阻断迁移。
- §10.5/§10.6/§9.8/§10.14 中与新方案冲突的旧表述已就地标注/替换；§11 明确 supersede。

---

### 8. 测试矩阵（全部 NOT RUN）

MD §10.13（30+ 项）与 §11.10（19 项新增/强化）均为计划项，本任务未执行任何一项，包括：

- runtime 直接 INSERT（即使补回授权）被触发器拒绝；完成函数正向/缺失/过期/撤销/已消费/跨企业 membership 用例；
- 函数 owner/search_path/PUBLIC、runtime `SET ROLE nomi_maintenance`；
- B.1–B.8 每个门禁的失败样本；D.1–D.3 重跑幂等与计数稳定；
- 同 version+provider 双活跃 job、双 worker claim、lease 过期重领、重试新 attempt；
- callback 精确重放、同 event 不同证据、第二终态事件、infected→clean、stale lease、摘要不一致；
- 投影一致性、relation 目标/唯一、version_no 并发、G.1–G.3 对账。

---

### 9. 自检清单

| 检查项 | 结果 |
|---|---|
| 开工前读取 PR #8 实际 HEAD/base | **PASS**（fd8cc13 / 8fcb02e） |
| 新 HEAD、base、PR #2 SHA 记录 | **PASS**（23d32a1 / 8fcb02e / 2e40d62） |
| 仅修改两份设计文档 | **PASS** |
| P1-A…P1-D、P2-E/F、M2/M4/N3 逐项映射 | **PASS** |
| DDL 无重复/废弃片段 | **PASS**（全文重写，单一定义） |
| 无 min()/max() 选择扫描状态 | **PASS** |
| 未写应用代码 / migration / DB / 合并 / 部署 | **PASS** |
| 工作区干净、HEAD 稳定 | **PASS**（`origin/design/enterprise-upload-lifecycle-v1` = 23d32a1） |
| PG16 / HTTP / E2E | **NOT RUN** |
| 实现状态 | **BLOCKED**（无 worker/provider，无执行证据） |

---

### 10. 残余风险与未决

- 扫描服务仍不存在；`WORKER NOT IMPLEMENTED / SCAN E2E NOT RUN` 不变。
- `0018`–`0020` 的 superuser 分支清理仍为后续 forward migration（0033）。
- session 表名/字段、token 生成与轮换、duplicate-relation 响应码仍待实现评审。
- DDL 未执行，可能存在语法/类型细节需在实现阶段用 PG16 校验；本报告不声称其可直接运行。
- 合并与实现仍需独立评审与派单。

---

### 11. 结论

Revision 4 在设计与 DDL 层面关闭了 P1-A…P1-D、P2-E/F 及 M2/M4/N3，并把旧 DDL 整理为单一有序文档。所有测试未运行、无实现证据，PR #8 保持 Draft / **BLOCKED**，等待豆包、Workbuddy 与 ChatGPT 独立复核。
