## OWN-029 — PR #8 rebase 与 E.11 四函数完整集合门禁（Claude 执行报告）

**对应审查:** PR #8 #7606845335（OWN-029 允许按新 SHA rebase）、#7606689313；前置任务 `CLAUDE-PR8-E11-FUNCTION-COMPLETENESS-GATE-FIX-001` / `CLAUDE-PR6-E11-FUNCTION-COMPLETE-SWITCH-GATE-002`。
**起始双 SHA（rebase 前重读）:** PR #6 `f5d6c639ae3c8fc5b66541636314ee72bde6ea8a`，PR #8 `d94573335ef9ca946016a63237f92c6f81f312c5`，PR #2 `a58d424637d867a5e0cc77ff6b8e08c51d610390`。均未漂移。
**性质:** 仅 PR #8 分支 rebase 与已批准的 F.4b/F.5b 设计门禁；未合并、未部署、未执行真实数据库迁移、未改 PR #6/#2/main。

> **状态：已推送到远端。** PR #8 HEAD `3c0de0f383ff086d44c847c3895161687ff0a09e`，base `f5d6c639ae3c8fc5b66541636314ee72bde6ea8a`（`fix/nomi-core-acceptance-v1`），22 个提交，OPEN/Draft，mergeable。更新以 `--force-with-lease`（旧 tip `d945733`）完成，未使用 merge 或伪造提交替代 rebase。

### 1. rebase 结果

- 原 PR #8 的 21 个设计提交全部按原顺序重放到 PR #6 `f5d6c63` 上，无 squash、无丢失；未产生冲突。
- 新 HEAD：`3c0de0f383ff086d44c847c3895161687ff0a09e`（第 22 个提交为本次 F.4b/F.5b 修复）。
- 旧 tip `d945733` 与新 HEAD 的差异仅为 PR #6 的 6 个文件（fixture、checker、grant 脚本、两条 workflow、部署文档）；`docs/architecture/` 树与旧 tip 完全一致（`git diff --quiet d945733 0b68696 -- docs/architecture` 通过）。
- GitHub PR 元数据：head `3c0de0f`、base `f5d6c63`、baseRef `fix/nomi-core-acceptance-v1`、state OPEN、draft、mergeable=MERGEABLE。

```bash
git push --force-with-lease=design/enterprise-upload-lifecycle-v1:d94573335ef9ca946016a63237f92c6f81f312c5 \
  origin 3c0de0f383ff086d44c847c3895161687ff0a09e:design/enterprise-upload-lifecycle-v1
#  + d945733...3c0de0f HEAD -> design/enterprise-upload-lifecycle-v1 (forced update)
```

### 2. F.4b / F.5b 变更

两个部署门禁现在各自独立执行同一份完整契约（不再只检测 invite）：

1. **完整集合**：`to_regprocedure` 逐个解析四个精确签名，任一缺失立即失败：
   - `nomi_invite_enterprise_member(uuid,uuid,uuid,varchar)`
   - `nomi_respond_membership_invitation(uuid,uuid,boolean)`
   - `nomi_revoke_membership_invitation(uuid,uuid,uuid)`
   - `nomi_update_enterprise_member(uuid,uuid,uuid,varchar,varchar)`
2. **函数属性**：`SECURITY DEFINER`、owner = `nomi_migration`、`proconfig` 规范化后必须等于 `search_path=pg_catalog, public`。
3. **授权**：runtime `EXECUTE` 必须为 true；PUBLIC 不得持有 EXECUTE（检查 `proacl`/`acldefault`，不依赖角色属性）。
4. **签名漂移**：四个函数名下出现任何非规范重载（例如 3 参数 invite）即失败。
5. F.5b 的 membership 表 DML/PUBLIC 写入检查保持不变；只要 `enterprise_membership` 存在，就先执行完整集合校验，避免“函数缺失但两端都没有写路径”被当成 hardened。

设计文档 §11.27 与 Revision 5 addendum 同步更新，测试表新增 #85–#91。

### 3. PG16.15 实测（一次性容器，已删除）

环境：`postgres:16-alpine`；以 `nomi_migration` 执行 Alembic `upgrade head`（到 `0024_file_visibility_shared`），创建 `nomi_runtime` / `nomi_maintenance` / `nomi_scanner` / `nomi_operator`，再执行 PR #6 `grant_runtime_role.sql` 与 PR #8 修改后的完整 DDL。

```text
PR #8 DDL（含新 F.4b/F.5b）rc=0
F.4b baseline rc=0
F.5  baseline rc=0
```

负向矩阵（每项分别运行 F.4b 与 F.5，均 exit 3）：

```text
== missing nomi_invite_enterprise_member(...)
  F.4b: ERROR: E.11 writer set incomplete: public.nomi_invite_enterprise_member(...) is missing
  F.5 : ERROR: F.5: E.11 writer set incomplete: ...
== missing nomi_respond_membership_invitation(...)
  ... is missing（同上）
== missing nomi_revoke_membership_invitation(...)
  ... is missing（同上）
== missing nomi_update_enterprise_member(...)
  ... is missing（同上）
== signature drift: 3-argument invite overload
  F.4b: ERROR: E.11 writer signature drift: unexpected overload
  F.5 : ERROR: F.5: E.11 writer signature drift: unexpected overload
== runtime EXECUTE revoked
  F.4b: ERROR: runtime cannot EXECUTE E.11 writer: public.nomi_respond_membership_invitation(...)
  F.5 : ERROR: F.5: runtime cannot EXECUTE E.11 writer: ...
== PUBLIC EXECUTE granted
  F.4b: ERROR: PUBLIC can EXECUTE E.11 writer: ...
  F.5 : ERROR: F.5: PUBLIC can EXECUTE E.11 writer: ...
== SECURITY INVOKER
  F.4b: ERROR: E.11 writer is not SECURITY DEFINER: ...
  F.5 : ERROR: F.5: E.11 writer is not SECURITY DEFINER: ...
== wrong owner (nomi_maintenance)
  F.4b: ERROR: E.11 writer is not owned by nomi_migration: ...
  F.5 : ERROR: F.5: E.11 writer is not owned by nomi_migration: ...
== search_path reset
  F.4b: ERROR: E.11 writer lacks the fixed search_path: ...
  F.5 : ERROR: F.5: E.11 writer lacks the fixed search_path: ...
== restore full set after each scenario
  F.4b rc=0, F.5 rc=0（最终复跑同样 rc=0）
```

（以上每条只列出关键 ERROR 行；完整输出保留了 `rc4=3 rc5=3` 与恢复后的 `rc4=0 rc5=0`。）

### 4. PASS / FAIL / NOT RUN

| 项 | 结果 |
|---|---|
| rebase 前双 SHA 重读 | PASS（未漂移） |
| 21 个设计提交按序重放、无 squash | PASS（本地） |
| 旧 tip 与新 HEAD 的 docs 树一致 | PASS |
| F.4b/F.5b 完整集合、属性、授权、重载检查 | PASS |
| 完整 DDL 在 PG16 上正向应用（含两门禁） | PASS |
| 四个函数逐一缺失 → 两门禁失败 | PASS（4/4） |
| 3 参数 invite → 两门禁失败 | PASS |
| runtime EXECUTE 撤销 / PUBLIC EXECUTE / SECURITY INVOKER / 错误 owner / search_path 重置 | PASS（各 1/1） |
| 恢复完整集合后两门禁通过 | PASS |
| 远端 PR #8 分支更新 | PASS（`d945733` → `3c0de0f`，force-with-lease） |
| PR #8 CI | 见 §6 |
| HTTP/API/E2E、真实迁移/部署 | NOT RUN |

### 5. 自检

| 检查项 | 结果 |
|---|---|
| 仅修改 PR #8 两个设计文档 | PASS |
| 未改 PR #6/#2/main | PASS |
| 未合并、未部署、未连真实库、未改 secrets | PASS |
| 探针容器与临时 venv 已删除 | PASS |
| 未触碰 `frontend/src/app/enroll/page.tsx` | PASS |
| 未用合并/伪造提交替代 rebase | PASS |

### 6. GitHub Actions（HEAD `3c0de0f`）

| 工作流 | 运行 | 结果 |
|---|---|---|
| database-schema | https://github.com/zhufengwei/nomi/actions/runs/48697014005 | success |
| Compose Configuration CI | https://github.com/zhufengwei/nomi/actions/runs/48697014210 | success |
| Backend CI | https://github.com/zhufengwei/nomi/actions/runs/48697014201 | success |

新步骤均实际执行：`postgres16-schema` step 4（fixture drift gate）/ 9（upload_session ACL 含 `consumed_scan_job_id` 负向探针）/ 10（membership 四函数切换矩阵）；`compose-config` step 3 / 12 / 13 对应相同门禁。PR #8 是 docs-only，仓库内没有 workflow 应用 PR #8 DDL，因此 F.4b/F.5b 的正反向证据只能来自 §3 的 PG16 实测；CI 证明 rebase 后的分支仍完整通过 PR #6 的 fixture 漂移、upload_session 与 membership 门禁。

**结论:** rebase 与 OWN-029 门禁修复已推送到 PR #8，新 HEAD `3c0de0f`、base `f5d6c63`、22 个提交、OPEN/Draft/mergeable，diff 仅为两个设计文档。PG16 正向应用与 12 个负向场景全部符合 fail-closed 预期；三条相关 CI success。远端已无旧 tip `d945733` 作为 HEAD。
