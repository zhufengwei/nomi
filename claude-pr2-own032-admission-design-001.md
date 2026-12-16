## OWN-032 — NOMI-001 supplier_admission 原子准入映射设计（Claude 交付）

**对应审查:** PR #2 #7606716243；Issue #9 AUDIT-001 NOMI-001。
**起始基线:** PR #2 HEAD `a58d424637d867a5e0cc77ff6b8e08c51d610390`；base `main` @ `57ae9a9ef90917c6cb01f4427f6b19d9c8eea946`。提交前重读，未漂移。
**新 HEAD:** `4610327fa8f9c47b57696e0370f18be96603bfa2`。
**交付物:** `docs/product/SUPPLIER_ADMISSION_TRANSACTION_DESIGN_V1.md`（205 行）。
**性质:** 仅设计交付。未改 API/DDL/迁移/测试，未执行 SQL/PG16/API/E2E；未合并、未部署。

### 1. 已确认的现状

- `platform_supplier_applications.py:21-138` 的 approve 事务只写 review event、申请状态与 audit；**没有 `supplier_admission`，也没有创建/关联正式企业、工厂或关系**。
- `supplier_application`：`new_supplier` 的 `enterprise_id` 可空；`existing_factory` 必须有 enterprise + target factory；创建时只要求已有 active `enterprise_factory_relation`（`supplier_applications.py:126-170`）。
- `supplier_admission`：enterprise 必填、factory 可空；当前两个唯一索引都**没有状态谓词**，撤销后同一企业—工厂无法再次准入。
- `enterprise_claim_request`：`approved` 必须有 enterprise 和已批准的 relation，并由 0020 的复合 FK/触发器校验身份（`0020_claim_evidence.py:80-165`）。
- 工作台 `create_factory` 可自行创建 relation（`workbench_factories.py:228-307`），因此“存在 active relation”不能证明认领已独立通过。

### 2. 设计内容

1. **业务不变量**：三条流程分离；未批准数据不入正式表；审批、admission、审计同事务；existing_factory 必须有独立通过的认领；重复/并发审批只产生一条 admission。
2. **三条路径**：
   - `new_supplier` + 已有 enterprise：锁申请 → 锁 enterprise → 物化工厂（按确认规则）→ 插入 admission → 状态/审计同事务。
   - `new_supplier` + NULL enterprise：仅在产品确认“审批时创建企业”后实现；按注册身份查重，0 条创建、1 条要求人工合并并返回 409、**不静默复用**；企业/工厂/owner membership/admission 全部同事务。
   - `existing_factory`：申请行锁 → approved claim `FOR SHARE` → approved relation `FOR SHARE`（身份与有效性）→ enterprise/factory 锁 → admission；仅有 active relation 不足。
3. **字段映射**：enterprise step 的 legal_name/country_code/registration_* 等 → `enterprise`；factory step → `factory_profile` + `facility` + `factory_profile_facility` + `enterprise_factory_relation`；products/equipment/quality/site_media 首期保留为申请证据，列出后续目标表与未决字典映射。
4. **事务/并发**：统一锁顺序（application → claim → relation → enterprise → factory）；顺序重复 409；并发审批串行于申请行锁；跨申请同一企业—工厂由唯一索引兜底并映射为 409；不使用 `ON CONFLICT DO NOTHING` 伪装成功；非 approve 动作不进入物化分支。
5. **建议 schema/权限**：`source_revision_id`；按 application/active 状态的 partial unique；admission 身份校验（企业/工厂与申请一致、申请必须 approved）；受控 SECURITY DEFINER 写入并撤销 runtime 直接 DML；审计 metadata。
6. **历史回填**：先只读清单；NULL enterprise 的历史 approved 申请逐条人工确认；不猜测映射；幂等回填。
7. **PG16 测试矩阵**：14 个场景，覆盖企业已存在/需创建、注册身份冲突、claim 资格、关系失效、重复/并发、非 approve、audit 回滚、受控写权限与回填幂等。

### 3. 未确定的业务规则（D1–D10，阻塞实现）

| ID | 未决问题 | 建议（未确认） |
|---|---|---|
| D1 | new_supplier + NULL enterprise 是否在审批时创建企业 | 创建；注册身份已存在则 409 + 人工合并 |
| D2 | 审批是否允许更换申请上的 enterprise | 不允许 |
| D3 | existing_factory 是否必须有 approved claim + 有效 relation | 必须；仅 active relation 不足 |
| D4 | 一个申请是否允许多条 admission（多工厂） | 首期一条；多工厂另设计 |
| D5 | 是否物化 factory/facility/relation | 是，关系类型需确认 |
| D6 | admission 唯一性是否仅 active 状态 | 改为 active 的 partial unique |
| D7 | 重复/并发审批响应 | 409 + 已有 admission id；23505 → 409 |
| D8 | 是否物化产品/设备/质量/现场资料 | 首期不物化 |
| D9 | 新企业申请人是否自动 owner | 是；代办后续引入授权 |
| D10 | 历史 approved 无 admission 如何处理 | 不自动回填，人工确认后受控回填 |

在 D1–D10 确认前，设计明确不授权任何代码/DDL 实现。

### 4. CI 结果（新 HEAD `4610327`）

| 工作流 | 运行 | 结果 |
|---|---|---|
| database-schema | https://github.com/zhufengwei/nomi/actions/runs/48700709515 | success |
| Compose Configuration CI | https://github.com/zhufengwei/nomi/actions/runs/48700709401 | success |
| Backend CI | https://github.com/zhufengwei/nomi/actions/runs/48700709502 | success |
| Frontend CI | https://github.com/zhufengwei/nomi/actions/runs/48700709417 | success |

本次提交仅为 `docs/product/` 新增设计文档，四条 CI 均为常规回归，不执行该设计中的 DDL。

### 5. PASS / FAIL / NOT RUN

| 项 | 结果 |
|---|---|
| 现状证据（approve 无 admission、表约束、claim 身份） | PASS |
| new_supplier（enterprise 空/非空）映射与事务 | PASS（设计） |
| existing_factory claim/relation 资格与顺序 | PASS（设计） |
| 唯一性/重复/并发/非 approve 语义 | PASS（设计） |
| 字段映射与未决字典 | PASS（设计） |
| 建议 schema/权限与回填策略 | PASS（设计） |
| PG16 测试矩阵（14 项） | 已列出，**NOT RUN** |
| API/DDL/迁移/测试修改 | 未做（任务禁止） |
| HTTP/API/E2E、真实迁移/部署 | NOT RUN |

### 6. 自检

| 检查项 | 结果 |
|---|---|
| 起始 SHA 重读 = `a58d424` | PASS |
| 仅新增 PR #2 设计文档 | PASS |
| 未改 `platform_supplier_applications.py`、DDL、迁移、测试 | PASS |
| 未把 `approved` 当作 admission，未把 claim 通过当作准入 | PASS |
| 未猜测历史企业/工厂映射 | PASS |
| 未合并、未部署、未执行真实迁移 | PASS |

**结论:** OWN-032 设计已交付。关键映射、事务与冲突策略可审查；D1–D10 未确认前不得实现。PR #2 新 HEAD `4610327`，仅为 docs 变更。
