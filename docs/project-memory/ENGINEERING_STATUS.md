# NOMI 研发状态与风险台账

状态基准：2026-12-10。当前事实以 GitHub PR/CI 最新读取为准；历史快照保留但必须按标注的 SHA/日期理解。

## 1. 仓库与当前 PR

- 官方仓库：https://github.com/zhufengwei/nomi
- 默认分支：main，SHA `57ae9a9ef90917c6cb01f4427f6b19d9c8eea946`；仓库公开可见。
- 旧 GNB 仓库保持不动；NOMI 是当前产品名称。
- PR #1：已合并（`migration/legacy-source-audit`，2026-12-10）。
- PR #2：`design/page-inventory-v1`，Draft/open/未合并，HEAD `622c9d1185d9fdf7a1bfebaa2e41bdbb9d362e97`，base main。一期正式前端、API 与页面/数据文档。
- PR #3：`chore/ai-team-bridge-v1`，Draft/open/未合并，HEAD `86566bd3a526c6c5cbe93172d156f297a467174c`，base main。ChatGPT/Claude 协作协议。
- PR #4：`chore/ai-team-actions-v1`，Draft/open/未合并，HEAD `94d67a41e0e0240d1997bc56584f0ecb3d0a4193`，base main。GitHub Actions AI 桥接；安全整改仍未完成。
- PR #5：`docs/project-memory-v1`，Draft/open/未合并，base main。项目记忆文档；本行 HEAD `b43a5bf15732abafeb1e3c9c38fd2ac608551773` 是本次同步前的基线，同步后以 PR #5 最新 commit 为准。
- PR #6：`fix/nomi-core-acceptance-v1`，Open/非 Draft/未合并，HEAD `196467768dfd86fcd508540a5c44d6d12c93158e`，base `design/page-inventory-v1`。TEAM-005 验收修复。
- PR #8：`design/enterprise-upload-lifecycle-v1`，Draft/open/未合并，HEAD `b42c47d9ac3a4f0ab6b0ee4533b41b243f7899d6`，base `design/page-inventory-v1`。企业上传生命周期设计提案。
- PR #6 相对 PR #2 base：11 commits ahead / 0 behind，26 个文件变更；不可当成独立 main 分支交付。

## 2. PR #2 实现快照（须持续核验）

PR #2 描述声称包含以下初版能力：
- OIDC Authorization Code + PKCE、state/nonce 校验、HttpOnly cookie、同源 BFF。
- 企业工作台框架、企业上下文切换、成员邀请处理。
- 六步入库向导、草稿、附件、修订历史、不可变提交快照。
- 产品、型号、规格、MOQ、价格阶梯、产品图片和实际生产工厂关联。
- 工厂、生产地点、设备和企业申报产能。
- 企业搜索、伙伴收藏、合作关系、伙伴详情。
- 合作消息、生产拼单、成员管理、企业文件中心初版。
- 平台审核队列、提交快照、附件、审核事件及开始/补充/通过/拒绝动作。

PR 描述是提交者交付说明，不替代代码审查、浏览器联调或生产验收。

## 3. CI 验证记录

### 3.1 当前 PR #6（2026-12-10，HEAD `1964677...`）

- Backend CI：run `48557129440`，completed/success。
  - PostgreSQL 16 空库 `alembic upgrade head`，`alembic current` = `0016_file_visibility_shared (head)`。
  - `pytest -q`：**113 passed**（Linux CI；本机 Windows 为 111 passed + 2 skipped，跳过目录符号链接/POSIX 权限测试）。
  - `ruff check app tests alembic`：All checks passed。
- Frontend CI：run `48557129446`，completed/success。
  - Install、Lint、Type check、Unit tests（4 passed）、Production build（19 routes）全部通过。
- 代码提交 `1ec79aa...`：Backend run `48555482348`、Frontend run `48555482399` 均 success。
- 限制：CI 只代表对应 SHA 的构建/测试；不代表真实浏览器 E2E、生产 OIDC、对象存储、可信扫描器或真实业务闭环已验收。

### 3.2 历史记录（不代表当前 HEAD）

- 提交 `622c9d1...`：Frontend/Backend/database-schema CI success；PR 描述记录 108 项 API 测试。历史结果不能自动代表后续代码。
- 提交 `bc9614a...`：Backend CI run `48551198426` success，日志为 109 passed；当时尚无该 SHA 的 Frontend CI。

## 4. 已登记的 P1 审查问题

### P1-A：企业目录搜索结果绕过字段级披露授权

- 状态：**已在 PR #6 修复并验证**（代码已改、CI 已验证、专项测试已补；生产未验证）。
- 原审查：PR #2 正式 COMMENTED review `PRR_kwDOWN139s8AAAABdk1vlg`。
- 修复提交：`bc9614a` 起，最新 HEAD `1964677`。
- 修复内容：搜索的 `visible_enterprises` 允许至少一个已授权字段；企业名、工厂名、产品名、位置、业务类型全部在 SELECT 投影按 `searchable_fields` 脱敏。
- 测试：仅 location、仅 products、仅 business_types 三类部分授权组合；未授权名称返回 `null`。
- 历史证据：审查时基于 PR #2 HEAD `622c9d1`，`enterprise_matches`/`factory_matches`/`product_matches` 的 WHERE 检查授权但 SELECT 无条件返回名称。

### P1-B：前端依赖未锁定

- 状态：**仍未解决**。
- 原审查：PR #2 正式 COMMENTED review `PRR_kwDOWN139s8AAAABdkzN2g`。
- 证据：前端依赖使用 caret 范围；仓库无 `frontend/package-lock.json`；CI 使用 `npm install` 而非 `npm ci`。
- 影响：构建结果不可逐字节复现。
- 注意：PR #6 的 CI 已运行并通过，但不改变该可复现性缺口。

## 5. 其他代码审查观察（状态更新）

- 文件下载：已在 PR #6 增加正常完成、客户端中断、读取异常三种 handle 关闭测试；版本替换、物理删除、实际对象存储仍未验收。
- 文件共享：PR #6 要求 `visibility='shared'` + 双方 active factory relation + active 企业级 cooperation；restricted/private 不进入共享读取。合作方 list/detail/content 拒绝与 owner 可见已有集成测试。
- 拼单订单与参与者的数据库复合约束：PR #2 新增 P1/P2 审查（评论 `7587648016`、`7587709182`），仍待 PR #2 分支处理。
- 价格阶梯区间重叠与 `selected_partners` 接收方模型：PR #2 新增 P2 审查（评论 `7587737119`），仍待 PR #2 分支处理。
- 企业成员管理已有邀请、角色及最后一个 Owner 保护初版；仍需浏览器 E2E。
- 入库申请 steps payload 仍需逐步骤 Pydantic schema 和服务端完成态校验。
- 产品图片与 file_asset/version 仍通过 storage_key/关系关联，缺少直接 FK；历史图片迁移待评估。
- 工厂/设备/产能删除、文件版本替换、伙伴联系人维护、平台运营统计和审计检索仍待完善。

## 6. 真实环境/部署验收（历史状态，已最小化）

- 曾有 NAS 上的 Docker Compose 部署记录；具体目录、卷和磁盘布局不在公开项目记忆中保留。
- 历史记录中 api/frontend/postgres 容器曾运行，health 检查成功；当前是否仍运行必须现场重新核对。
- 登录仍不可用：OIDC 未配置；曾有 BFF 回调地址和 HTTP Secure Cookie 问题。
- 用户已明确暂缓登录配置；不得擅自改变该决定。
- 历史部署曾有磁盘故障记录；当前硬件/存储状态需用户实际处理，公开记忆不保留内部路径细节。
- 以上均为历史交接信息，不是实时环境检查。

## 7. 技术栈与历史原型线索

- 后端：Python / FastAPI。
- 前端：Next.js。
- 数据库：PostgreSQL；历史部署记录使用 PostgreSQL 16。
- 容器化：Docker Compose。
- 具体依赖版本、目录结构和部署参数以当前仓库文件为准。

历史原型交接（2026-12-09，需核对对应分支）：
- 曾有提交 `483322e` 新增 `prototype/api.js`，覆盖企业身份、入库申请、六步资料、提交/历史版本、审核队列和审核动作。
- 原型说明记录 OIDC 内存令牌、HTTPS、禁止跨域自动携带 Cookie。
- 历史 Vercel 项目名称与免费子域名部署需重新核对；不代表当前可访问。
- 用户明确要求：真实申请、资料保存、审核闭环才算完成。

## 8. 未完成验收清单

安全与权限：
- [x] 修复并验证目录搜索字段级脱敏 P1（PR #6，代码 + 测试 + CI）。
- [x] 覆盖部分字段授权组合（location/products/business_types）。
- [x] 覆盖合作方对 restricted 文件的 list/detail/content 拒绝及 owner 读取。
- [x] 覆盖共享文件 relation 明细的逐工厂授权投影。
- [ ] 覆盖跨企业资源 ID 篡改、成员角色不足、失效成员、文件关联越权的全部路径。
- [ ] 检查消息、收藏、文件、产品图片、拼单订单的间接数据泄露。

构建与质量：
- [ ] 锁定前端依赖，使用 lockfile + npm ci。
- [x] 前后端完整 CI（PR #6 当前 HEAD）。
- [x] 验证 Alembic 从空库升级（PR #6 CI 到 `0016`）。
- [ ] 对入库每一步使用严格 schema 和服务端状态校验。

产品闭环：
- [ ] 企业注册/认证/企业关联真实闭环。
- [ ] 六步申请草稿、提交快照、补充、重新提交、审核通过/拒绝完整闭环。
- [ ] 通过后进入核心供应商池。
- [ ] 企业搜索披露、详情、收藏、合作消息权限一致（代码已改，浏览器未验收）。
- [x] 产品→型号→规格→MOQ→实际工厂与图片初版联动；浏览器 E2E 未做。
- [ ] 文件上传、扫描、下载、版本替换、历史恢复完整闭环。
- [ ] 拼单发起、参与、订单确认、取消、完成、进度完整闭环。
- [ ] 成员邀请、加入、角色变更、撤销、最后 Owner 保护完整闭环。

真实验收：
- [ ] 真实浏览器桌面 E2E。
- [ ] 移动端布局和关键流程视觉验收。
- [ ] OIDC 生产配置和回调安全验收（须用户明确批准）。
- [ ] 生产对象存储、可信扫描器部署与演练。
- [ ] NAS/生产部署状态现场重新检查。

## 9. 建议推进顺序

1. 完成 PR #2 数据库 P1/P2 约束审查（订单/participant/buyer、group/product 归属、价格阶梯重叠与 selected_partners）。
2. 处理 PR #5 项目记忆同步（本文件）并保持事实快照更新。
3. 锁定依赖并恢复可复现构建。
4. 完成入库步骤强 schema 与服务端校验。
5. 继续文件资产、产品媒体和跨租户安全审查。
6. 完成拼单/消息/成员端到端业务规则测试。
7. 最后做浏览器 E2E、移动端验收和部署准备。

任何阶段都不能未经用户批准合并 main、部署生产、执行破坏性数据库操作或产生付费行为。

## 10. 数据库静态审计（2026-12-10）

- 详细记录见 `docs/project-memory/DATABASE_STATUS.md`。
- `main` SHA：`57ae9a9...`；Alembic head `0013_group_production`。
- PR #2 HEAD：`622c9d1...`，额外包含 `0014_asset_ownership_scope`。
- PR #6 HEAD：`1964677...`，额外包含 `0015_product_config_version`、`0016_file_visibility_shared`，head 为 `0016`；未合并。
- 五份基础 SQL 静态表数 88；main 静态估算约 101 张。PR #6 隔离 PostgreSQL 16 实测 head `0016` 为 102 张 public 表；差异以实际 catalog 和后续审计为准。
- `backend/alembic/env.py` 的 `target_metadata = None`，没有 ORM metadata drift 检查。
- 多数 revision 的 downgrade 禁止，采用前向修复/备份恢复策略。
- PR #6 的 0015/0016 只在隔离测试库执行；未对真实/NAS/生产数据库执行迁移。

## 11. PR #6 与第二轮独立验收审查（2026-12-10）

### 11.1 当前状态与提交边界

- PR #6：https://github.com/zhufengwei/nomi/pull/6
- 标题：TEAM-005: core workbench acceptance fixes。
- 分支：`fix/nomi-core-acceptance-v1`；base 为 PR #2 的 `design/page-inventory-v1`。
- 当前 HEAD：`196467768dfd86fcd508540a5c44d6d12c93158e`；base SHA `622c9d1185d9fdf7a1bfebaa2e41bdbb9d362e97`。
- 对比：11 commits ahead / 0 behind，26 个文件变更；Open、非 Draft、未合并。
- 本次只读/隔离测试；未修改真实数据库、未部署、未合并。

### 11.2 当前 CI 证据

- Backend CI run `48557129440`：success；head `0016`；pytest 113 passed（Linux CI）；Ruff 通过。
- Frontend CI run `48557129446`：success；Lint、Type check、Unit tests 4 passed、Production build 19 routes。
- 旧快照 `bc9614a` 的 Backend run `48551198426`（109 passed）仅作历史记录，不再代表当前 HEAD。

### 11.3 已修复并验证

- 搜索字段投影：三类部分授权测试；未授权名称/位置返回 null。
- 文件共享：shared-only + 双方工厂关系 + 企业级 cooperation；restricted/private 不可共享。
- 文件下载：生成器统一 `iter_file_chunks`；正常、中断、异常三条关闭路径有测试。
- 产品配置：`configuration_version` 单调递增 + 事务内原子条件 UPDATE；两并发请求 1×200、1×409，版本只 +1。
- 拼单产品切换：`ProductDetailRequestTracker` 覆盖 A→B 延迟、卸载、失败抑制、Strict Mode 重放。
- relation 明细：owner 全部可见；合作方逐条工厂关系要求双方 active factory relation + active cooperation；多工厂测试覆盖 A 可见/B 不可见。

### 11.4 仍存在的产品图片上传生命周期限制

- 证据：`docs/product/PRODUCT_MEDIA_API_CONTRACT_V1.md` 记载上传必须引用同企业供应商申请；`backend/app/api/workbench_product_media.py` 复用 `create_supplier_upload_intent`；`backend/app/api/supplier_attachments.py` 要求申请状态为 `draft`/`supplement_required`。
- 产品图片上传仍必须引用同一企业的 supplier_application，且申请状态需 `draft`/`supplement_required`；申请提交或通过后无法新增图片。
- 这是 PR #2 既有限制，不是 PR #6 引入；PR #8 正在做解耦设计，尚未实现。
- 解耦设计仍须保留 enterprise writer 权限、enterprise ownership、一次性 token、大小/MIME 校验、扫描 clean/available、资产版本和审计；不得放宽为未扫描文件可绑定。
- 不应宣称产品媒体上传已覆盖入库后的完整生命周期。

### 11.5 协作记录

- 第一轮审查评论 `7586862767` 要求版本令牌、并发测试、前端竞态、文件关闭、前端 CI 和授权核查。
- 后续 P1 评论 `7586977306` 指出合作方管理员可能绕过 restricted；已由 shared-only 规则和集成测试修复。
- 复审评论 `7587238595`/`7587252438` 要求补 restricted list 断言；已在 `ec03887`、`6061cbe` 补齐。
- 复审评论 `7587345706` 要求限制 relation 明细并更新 PR 描述；已在 `1ec79aa` 修复。
- 复审评论 `7587615904` 要求只修正 cooperation 文案；已在 `1964677` 完成。
- 所有提交只在 `fix/nomi-core-acceptance-v1`；未改 main/PR #2/#5/#8。

### 11.6 下一轮验收顺序

1. 等待 PR #6 最终复审；不要沿用旧 SHA 结论。
2. 核对 PR #2 新数据库审查 P1/P2（订单复合归属、group/product 复合 FK、价格阶梯重叠/selected_partners）。
3. 保持 PR #6 与 PR #2 的堆叠关系；PR #6 不可先于 PR #2 合并。
4. 产品图片上传解耦按 PR #8 设计推进，另行评审实现。
5. 完成依赖锁定、浏览器 E2E、生产 OIDC/扫描器/存储验收。

### 11.7 P1 文件权限验收补充（已关闭）

历史审查基于 `bc9614a` 认为合作企业 owner/admin 可能通过共享工厂关系读取 restricted 文件。

当前状态（HEAD `1964677`）：
- `SHARED_FILE_READER_SQL` 只接受 `visibility='shared'`，restricted/private 不满足共享读取。
- partner owner 的 list/detail/content 对 restricted 均拒绝；owner 的 list/detail/content 仍可读。
- 测试：`backend/tests/test_workbench_files_shared_factory.py` 的 restricted 阶段断言。
- 该 P1 的代码修复、集成测试和 CI 均已验证；生产环境未验证。

### 11.8 历史 Backend CI 日志（bc9614a，仅历史）

- run `48551198426`：job `backend` success；空库迁移到 `0014_asset_ownership_scope`；`pytest -q` 109 passed, 1 warning；Ruff 通过。
- 该 warning 为 StarletteDeprecationWarning（httpx + starlette.testclient 用法弃用提示），不是测试失败。
- 当时没有该 SHA 的 Frontend CI 记录；后续已在 `fix/**`/`design/**` 触发并验证。
