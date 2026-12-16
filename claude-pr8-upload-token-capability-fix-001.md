## CLAUDE-PR8-UPLOAD-TOKEN-CAPABILITY-FIX-001 — token_hash bearer 暴露与 replay job id

**对应任务:** PR #8 #7605590609 / Issue #7 #7605590609；审查 CHATGPT-OWN-018。
**起始 HEAD:** `6ede927764c6e21d18238ec835c488f051ca7b31`
**新 HEAD:** `50e4e74b3b4da7c7a7473e315abd380105b1d6d0`
**新 Base:** PR #6 `21554b08aa5b84b33dc4cfa6bd01d0fc3456f0d4`
**性质:** 仅 PR #8 设计文档/DDL；未执行真实迁移、未合并/部署。

### 1. P1 — token_hash 不再是 bearer（方案 A）

旧设计：完成函数 `nomi_complete_upload_session(p_token_hash, ...)` 直接以存储的 `token_hash` 作为查找值；runtime 有 SELECT，因此读到 hash 即可消费他人会话。

修复：

- 函数参数改为 `p_raw_token text`，格式校验 `^[A-Za-z0-9_-]{20,200}$`；
- 函数内部执行 `encode(sha256(convert_to(p_raw_token,'UTF8')),'hex')`，只把摘要与 `upload_session.token_hash` 比较；
- 把存储 hash 当 token 传入会再哈希一次，不匹配，因此读取 `token_hash` 不再等于持有 bearer；
- 原始 token 不落库、不由任何函数返回、不得写日志；
- 授权不变：runtime 仍需 SELECT/INSERT/UPDATE(revoked_at) 创建会话和读取意图；F.4b/F.5 验证该最小面。

### 2. 威胁模型（明确边界）

| 场景 | 数据库结果 |
|---|---|
| runtime 可读 `upload_session`，但不掌握客户端原始 token | 不能消费他人会话 |
| 错误/已消费/已撤销/已过期 token | 拒绝，无新行 |
| 正确 raw token + 错误 `p_account_id` | 拒绝（与 `created_by_account_id` 不一致） |
| 完全失陷的 runtime 能读取入站 HTTP token | 可代表该会话完成；DB 无法区分，属于 runtime 隔离/密钥/审计问题，本设计不宣称能防 |
| 数据库日志 | 应用使用参数绑定；禁止开启会记录参数值的日志模式；文档列为部署门禁 |

`p_account_id` 仍然只是**应用层断言**，不是数据库认证的终端用户身份；共享 `nomi_runtime` principal 无法证明终端用户。该边界写入 §11.25（并与 §11.18 的 scanner actor 边界一致）。

### 3. P2 — replay 返回一致 scan_job_id

- `upload_session` 新增 `consumed_scan_job_id UUID REFERENCES supplier_attachment_scan_job(id)`；
- `ck_upload_session_consumed` 要求 `consumed_at` 非空时 `consumed_scan_job_id` 非空；
- E.4 首次完成写入该值，精确重放返回该值，不再返回 `NULL::uuid`；
- API 重试合同：`scan_job_id` 在首次与重放均为非空；不得把 NULL 解释为“无扫描任务”。

### 4. 新增负向测试（设计，NOT RUN）

| # | 测试 | 预期 |
|---|---|---|
| 53 | 正确 raw token + 绑定账号 + 内容一致 | 成功，一组资产/版本/附件（适用时）/job |
| 54 | 把存储 `token_hash` 当作 `p_raw_token` | `upload session not found`，无新行 |
| 55 | runtime SELECT hash 后调用完成函数 | 拒绝，不能消费他人会话 |
| 56 | 成功后精确重放 | 相同 asset/version/job/attachment id；`scan_job_id` 非空 |
| 57 | 正确 raw token + 错误账号 | 拒绝，无新行 |
| 58 | 并发两次完成 | 最多一组资产/版本/附件/job |
| 59 | token 值出现在数据库日志 | 不得出现；参数绑定 + 日志配置验证，否则阻断部署 |
| 60 | 重跑 grant + F.5a 后 runtime 权限矩阵 | 仅 SELECT/INSERT/UPDATE(revoked_at)，其余 42501 |

### 5. 证据与状态

- pglast 解析整份 DDL：PASS（148 条语句）；`$$` 72 成对；函数体平衡 PASS。
- 共享 PG16 16.15 隔离探针（由 `CLAUDE-PR6-UPLOAD-SESSION-ACL-FIX-001` 任务执行，使用本修订后的原始 DDL）：DDL 建表/建函数 rc=0；**未调用**完成函数进行 token 行为测试。
- PR #8 本任务未新增 SQL 执行；token 负向矩阵与 HTTP 重试仍为 **NOT RUN**。
- 未合并、未部署、未连接真实数据库。

**结论:** OWN-018 P1/P2 已在设计层闭合；PR #8 新 HEAD `50e4e74`，base `21554b0`。需在 REV7 复测中用真实 DDL 执行 #53–#59，并独立验证原始 token 不出现在日志。
