# NOMI 研发状态与风险台账

状态基准：2026-12-10。GitHub 状态已在本次整理时重新读取；代码细节需在后续工作中再次核对。

## 1. 仓库与当前 PR
- 官方仓库：https://github.com/zhufengwei/nomi
- 默认分支：main；仓库当前公开可见。
- PR #2：https://github.com/zhufengwei/nomi/pull/2，分支 design/page-inventory-v1，Draft/open/未合并，HEAD 622c9d1185d9fdf7a1bfebaa2e41bdbb9d362e97。一期正式前端、API 与页面/数据文档。
- PR #3：https://github.com/zhufengwei/nomi/pull/3，分支 chore/ai-team-bridge-v1，Draft/open/未合并，HEAD 86566bd3a526c6c5cbe93172d156f297a467174c。ChatGPT/Claude 协作协议。
- 两个 PR 当时 base SHA 均为 57ae9a9ef90917c6cb01f4427f6b19d9c8eea946。继续开发前重新获取最新 PR HEAD 与 main SHA。
- 旧 GNB 仓库保持不动；NOMI 是当前产品名称。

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
提交 622c9d1185d9fdf7a1bfebaa2e41bdbb9d362e97 上，GitHub Actions 返回：
- Frontend CI：completed / success。
- Backend CI：completed / success。
- database-schema：completed / success。
PR 描述进一步记录 Frontend CI 包含 ESLint、TypeScript、Next.js production build；Backend CI 包含 Alembic head、108 项 API 测试、Ruff；PostgreSQL 16 schema CI 成功。
限制：
- 只对指定 SHA 的 CI 记录有效；新提交后必须重新验证。
- 不代表真实浏览器 E2E、移动端视觉、生产 OIDC、对象存储、可信文件扫描器或端到端业务流程已验收。
- PR 描述提及历史提交 8660d2dbefbbd6fb20cc4ecd7226d31882b77367 的 CI 记录；历史结果不能自动代表后续代码。

## 4. 已登记的 P1 审查问题
### P1-A：企业目录搜索结果绕过字段级披露授权
PR #2 已发布正式 COMMENTED review：
- Review ID：PRR_kwDOWN139s8AAAABdk1vlg
- 标题：P1：目录搜索结果绕过字段级披露授权。
审查时基于 PR #2 HEAD 622c9d1... 的代码证据：
- backend/app/api/workbench.py 的 visible_enterprises 读取 searchable_fields。
- enterprise_matches 筛选阶段检查 name/location/business_types 授权，但 SELECT 投影仍无条件返回 e.legal_name AS name 和 e.legal_name AS enterprise_name。
- factory_matches 筛选阶段检查 name/location 授权，但投影仍无条件返回 fp.profile_name AS name 和 e.legal_name AS enterprise_name。
- product_matches 可能允许只公开 products 的企业被搜索，但投影仍无条件返回 e.legal_name AS enterprise_name。
影响：仅授权位置、产品或业务类型的企业可能通过目录搜索结果泄露企业/工厂名称。
建议：
- SELECT 投影按授权条件脱敏，不只是 WHERE 过滤。
- 企业名称和工厂名称分别检查对应授权；企业自有数据按内部权限处理。
- 对只公开 location、products、business_types 增加集成测试，验证未授权名称不会出现在任何字段中。
- 修复后检查搜索列表、详情、收藏、消息预览等派生响应是否有同类泄露。

### P1-B：前端依赖未锁定
PR #2 已发布正式 COMMENTED review：
- Review ID：PRR_kwDOWN139s8AAAABdkzN2g
- 问题：前端 CI 未锁定依赖版本，构建结果不可稳定复现。
证据：
- 前端依赖使用 caret 范围（例如 ^16.1.0、^19.2.0）。
- 未发现 frontend/package-lock.json。
- CI 使用 npm install --no-audit --no-fund，而非 npm ci。
建议：
- 提交 frontend/package-lock.json。
- CI 改用 npm ci --no-audit --no-fund。
- 使用项目规定的 Node 版本重新运行 lint、typecheck、build，并记录 SHA。
两项是否被后续代码修复，必须重新检查最新 PR HEAD；不要仅因 review 仍存在就断言当前最新代码仍有问题。

## 5. 其他代码审查观察（非最终结论）
- 文件下载 API 当前检查企业成员、资产归属、附件 available 状态和 scan_status=clean；仍需补跨租户负向测试、资产关系完整性、版本替换和实际存储测试。
- 拼单订单读取区分发起企业和 buyer 企业；订单完成路径由发起企业 writer 操作。需结合产品规则检查参与企业是否需要独立完成确认，以及 participant_id/buyer_enterprise_id 关系是否在写入路径保持一致。
- 企业成员管理已有邀请、角色及最后一个 Owner 保护初版；需端到端覆盖。
- 入库申请 steps payload 曾使用通用 dict；需逐步骤 Pydantic schema 和服务端完成态校验。
- 产品图片通过 file_asset_version.storage_key 关联，但历史审计发现 product_image 到 file_asset/version 缺少直接 FK，旧图片迁移待做。
- 工厂/设备/产能删除、文件版本替换、伙伴联系人维护、平台运营统计和审计检索仍在待完善范围。

## 6. 真实环境/部署验收（历史状态，须现场重新核对）
截至 2026-12-10 的交接记录：
- 曾在 NAS 的 /vol2/nomi/deployment/fnos 执行 Docker Compose 构建和启动；api、frontend、postgres 容器运行，api/postgres healthy。
- health 与 DB health 检查成功；Alembic 版本为 0014 head。
- 后端 pytest、独立前端 lint/typecheck 未运行；Next.js build 的 TypeScript 检查通过。
- 登录仍不可用：OIDC 未配置；曾有 BFF 跳转到 0.0.0.0 和 HTTP Secure Cookie 等问题。
- 用户已明确暂缓登录配置；不得擅自改变该决定。
- 曾报告 NAS /vol1 磁盘故障，Docker data-root 切换到 /vol2；硬件问题需用户实际处理。
以上是历史交接信息，不是本次 NAS 实时检查，也不代表当前容器仍运行。

## 7. 技术栈与历史原型线索
当前仓库交付线索显示：
- 后端为 Python / FastAPI。
- 前端为 Next.js（PR #2 的 CI 和页面代码对应 Next.js 项目）。
- 数据库为 PostgreSQL；历史 NAS 部署记录使用 PostgreSQL 16。
- 容器化使用 Docker Compose。
具体依赖版本、目录结构和部署参数以当前仓库文件为准，不以本段替代代码检查。

历史原型交接记录（2026-12-09，需核对对应 PR/分支后再视为当前实现）：
- 曾有提交 483322e，新增 prototype/api.js，覆盖企业身份、入库申请、六步资料、提交/历史版本、审核队列和审核动作。
- 该原型说明中记录 OIDC 内存令牌、HTTPS、禁止跨域自动携带 Cookie。
- 当时 PR #22/#23 未合并、CI 未验收；原型不代表真实申请已可正式接收。
- 历史 Vercel 项目名称为 nomi-supplier-portal，曾部署到 Vercel 免费子域名；用户偏好先使用免费子域名，不购买或自动续费域名。该历史部署当前是否存在、是否公开可访问，必须重新核对。
- 用户明确要求：真实申请、资料保存、审核闭环才算完成；未完成认证、真实页面集成和审核验收前，不应宣称系统可正式接收申请。

## 8. 未完成验收清单
安全与权限：
- [ ] 修复并验证目录搜索字段级脱敏 P1。
- [ ] 覆盖部分字段授权组合和撤回授权后的所有输出路径。
- [ ] 覆盖跨企业资源 ID 篡改、成员角色不足、失效成员、文件关联越权。
- [ ] 验证所有写操作的服务端租户/角色/资源归属检查。
- [ ] 检查消息、收藏、文件、产品图片、拼单订单的间接数据泄露。

构建与质量：
- [ ] 锁定前端依赖，使用 lockfile + npm ci。
- [ ] 重新运行前后端完整 CI。
- [ ] 验证 Alembic migration 从空库和既有库升级。
- [ ] 对入库每一步使用严格 schema 和服务端状态校验。

产品闭环：
- [ ] 企业注册/认证/企业关联真实闭环。
- [ ] 六步申请草稿、提交快照、补充、重新提交、审核通过/拒绝完整闭环。
- [ ] 通过后进入核心供应商池，未通过/未提交申请不可进入。
- [ ] 企业搜索披露、详情、收藏、合作消息权限一致。
- [ ] 产品、型号、规格、MOQ、实际工厂与图片完整联动。
- [ ] 文件上传、扫描、下载、版本替换、历史恢复完整闭环。
- [ ] 拼单发起、参与、订单确认、取消、完成、进度完整闭环。
- [ ] 成员邀请、加入、角色变更、撤销、最后 Owner 保护完整闭环。

真实验收：
- [ ] 真实浏览器桌面 E2E。
- [ ] 移动端布局和关键流程视觉验收。
- [ ] OIDC 生产配置和回调安全验收（须用户明确批准后再推进）。
- [ ] 生产对象存储、可信扫描器部署与演练。
- [ ] NAS/生产部署状态由实际环境重新检查。

## 9. 建议推进顺序
1. 重读最新 PR #2 HEAD，复核两个 P1 当前状态。
2. 优先修复字段披露漏洞并添加部分授权回归测试。
3. 锁定依赖并恢复可复现构建。
4. 完成入库步骤强 schema 与服务端校验。
5. 继续文件资产、产品媒体和跨租户安全审查。
6. 完成拼单/消息/成员端到端业务规则测试。
7. 最后做浏览器 E2E、移动端验收和部署准备。

任何阶段都不能未经用户批准合并 main、部署生产、执行破坏性数据库操作或产生付费行为。


## 10. 数据库静态审计（2026-12-10）
- 详细记录见 `docs/project-memory/DATABASE_STATUS.md`。
- 当前 `main` SHA：`57ae9a9ef90917c6cb01f4427f6b19d9c8eea946`；Alembic head 为 `0013_group_production`（13 个连续 revision）。
- PR #2 HEAD：`622c9d1185d9fdf7a1bfebaa2e41bdbb9d362e97`，额外包含 `0014_asset_ownership_scope`，因此与 main 的迁移 head 不同；PR #2 未合并。
- 五份基础 SQL 的静态表数为 88；后续 Alembic revision 新增 13 张表，按静态定义预计 101 张。不是实时数据库 catalog 计数。
- `backend/alembic/env.py` 的 `target_metadata = None`，当前没有 ORM metadata drift 检查；实际 schema 主要由 SQL bootstrap + 显式 Alembic revision 管理。
- 多数 revision 的 downgrade 明确禁止，采用前向修复/备份恢复策略。
- 主要待审：拼单订单与参与者的复合关联一致性、字段披露授权的所有响应投影、产品图片与统一文件资产关联、最终 Alembic head 的 catalog 断言。
- 本次只读 GitHub 源码；未连接本地 D 盘、NAS 或生产 PostgreSQL，未运行迁移或修改任何数据库。


## 11. PR #6 与第二轮独立验收审查（2026-12-10）

### 11.1 PR 状态与提交边界

- PR #6：https://github.com/zhufengwei/nomi/pull/6
- 标题：TEAM-005: core workbench acceptance fixes。
- 分支：`fix/nomi-core-acceptance-v1`；base 为 PR #2 的 `design/page-inventory-v1`，不是 main。
- PR #6 HEAD：`bc9614aba69258a7eae1c67eab2deb86d24cf682`；base SHA：`622c9d1185d9fdf7a1bfebaa2e41bdbb9d362e97`。
- 对比结果：PR #6 相对 PR #2 base ahead 1、behind 0；9 个变更文件。
- PR #6 当前 open、未合并。PR #2 仍是 Draft/open/未合并。必须先审查 PR #2，再按堆叠分支顺序处理 PR #6；不可把 PR #6 当成独立 main 分支交付。
- 本次 ChatGPT 只读 GitHub 代码审查；未修改业务代码、未运行真实数据库迁移、未部署、未合并。

### 11.2 PR #6 CI 证据

- Commit `bc9614a...` 有一个 GitHub Actions workflow run：Backend CI，run ID `48551198426`，completed / success。
- 本次未检索到该 SHA 对应的 Frontend CI workflow run。PR 描述提到本地 `npm run lint`、`npm run typecheck`、`npm run build` 通过，但当前尚缺少该 SHA 可核实的前端 CI 记录。
- Codex review bot 评论显示 review 因使用额度限制未能运行；这是审查服务未执行，不是代码测试失败，也不能作为通过证据。
- 不将单个 Backend CI 成功等同于全量验收通过。

### 11.3 PR #6 已核实的修复方向

- 企业目录搜索：搜索可见性检查增加了名称字段授权约束，并新增回归测试；仍需继续逐一核对搜索、列表、详情及派生响应的实际字段投影。
- 文件中心：共享工厂合作方可读取共享资产元数据、版本和 clean 内容；本次新增测试覆盖合作方不能修改可见性、创建关系或删除所有方关系。
- 文件流：产品图片内容下载使用生成器 `finally: file_obj.close()` 关闭底层文件句柄；目前未看到正常完成、客户端提前断开、读取异常三种路径的专门测试。
- 拼单产品切换：前端通过 latest-selection ref 丢弃过期产品详情响应；尚缺快速 A→B 延迟响应及组件卸载专项测试。
- 产品配置：当前以 `SELECT ... FOR UPDATE` 锁定产品，并把 `updated_at` 截断到毫秒比较；写入后使用 `updated_at = now()`。两个串行更新若落在同一毫秒内，旧令牌仍可能匹配，不能保证乐观锁令牌唯一。应改用递增 revision/version 或等效无碰撞令牌，并补并发集成测试。

### 11.4 新发现：产品图片上传生命周期限制

证据来源：
- `docs/product/PRODUCT_MEDIA_API_CONTRACT_V1.md` 明确记载，产品图片上传必须引用同一企业的供应商申请，并注明未来需将上传意图与申请上下文解耦。
- `backend/app/api/workbench_product_media.py` 的图片上传意图 API 复用 `create_supplier_upload_intent`。
- `backend/app/api/supplier_attachments.py` 在创建和实际消费上传意图时，都要求申请状态为 `draft` 或 `supplement_required`；其他状态分别拒绝创建或上传。
- 图片绑定又要求文件必须来自该企业的 `supplier_application_attachment`，且 clean/available。因此不能通过普通文件资产绕过上述限制。

影响：
- 企业入库申请提交或审核通过后，无法通过现有产品图片上传链路新增图片；已存在的 clean 图片仍可绑定/读取。
- 这会限制供应商通过产品中心持续维护已入库产品的图片，属于产品生命周期功能缺口，不是 PR #6 新提交单独引入的问题。
- 建议后续将企业文件上传意图从“可编辑供应商申请”解耦，仍保留企业 writer 权限、enterprise ownership、一次性 token、大小/MIME 校验、扫描 clean/available、资产版本和审计；不要放宽为未扫描文件可绑定。
- 该项目前记录为待产品/工程验收，不应宣称产品媒体上传已覆盖入库后的完整生命周期。

### 11.5 协作记录

- ChatGPT 已在 PR #6 发布任务评论（comment ID `7586862767`），要求 Claude 补齐版本令牌、并发测试、前端竞态测试、文件句柄关闭测试和前端 CI 证据，并核查目录与共享文件授权。
- 该评论要求只在 `fix/nomi-core-acceptance-v1` 分支提交，不修改 main，不执行真实数据库迁移，不合并 PR。
- 后续如追加产品媒体生命周期修复，应先确认修复应落在 PR #2 基础分支还是堆叠 PR #6 分支，避免破坏 PR 堆叠关系。

### 11.6 下一轮验收顺序

1. 等 Claude 对 PR #6 补交后的最新 SHA 和 CI 证据，再重读 diff，不沿用旧 SHA 结论。
2. 验证递增 revision/version 对两个并发写请求的 1 成功、1 个 409 行为。
3. 验证 A→B 延迟响应、组件卸载及错误响应处理。
4. 验证文件流正常关闭、中断关闭和异常关闭。
5. 为产品图片上传生命周期缺口确定独立企业上传意图设计与迁移/兼容方案。
6. 继续核对 PR #2 其他业务 API、租户隔离和跨实体关联约束。



### 11.7 P1 文件权限验收补充（2026-12-10）

审查基准：PR #6 HEAD `bc9614aba69258a7eae1c67eab2deb86d24cf682`。

独立核对 `backend/app/api/workbench_files.py` 后发现：共享工厂文件读取路径以当前请求企业的成员角色计算 `is_manager`，`_require_file_visibility` 也只检查当前请求企业的 role。对通过 active factory relation 访问的资产，这意味着合作企业自己的 owner/admin 角色可能被当成文件所有方的管理权限。

影响范围：`list_enterprise_files()`、`get_enterprise_file()`、`download_enterprise_file()`。当前新增共享工厂测试只覆盖了 partner 读取 private 文件，没有覆盖 owner enterprise 将同一资产设为 restricted 后 partner owner/admin 的读取边界。

验收要求：
- restricted 的管理权限必须按资产所有企业判断；合作企业自己的 owner/admin 不能自动获得文件所有方的管理权限。
- 同企业 owner/admin 保留读取能力；同企业普通成员不得读取；跨企业共享关系不得覆盖 restricted。
- 增加 owner enterprise 与 partner enterprise 两边均为 owner 的集成测试，验证 partner 的列表、详情和内容下载均不可读取 restricted 资产，而 owner 仍可读取。
- 对 private 文件是否因 factory_document 关系而共享，需在 `FILE_CENTER_API_CONTRACT_V1.md` 明确授权语义；任何共享规则都不能覆盖 restricted。

ChatGPT 已在 PR #6 发布审查评论，comment ID `7586977306`。待 Claude 新提交后，必须以最新 SHA 复查代码和测试。


### 11.8 Backend CI 日志明细

对 run `48551198426` 的 job steps 与日志复核：
- 唯一 job：`backend`，completed / success。
- 在空 PostgreSQL 容器上执行 `alembic upgrade head`，随后 `alembic current` 确认 `0014_asset_ownership_scope (head)`。
- `pytest -q`：**109 passed, 1 warning**（日志中的 StarletteDeprecationWarning：当前使用 httpx + starlette.testclient 的方式已弃用）。
- `ruff check app tests alembic`：All checks passed。
- PR #6 描述当时写的 `107 passed, 2 skipped` 与本次 CI 日志当前实际结果不同，应以 run 日志为准并更新 PR 描述。
- 该 CI 只覆盖后端构建、空库迁移、API 测试和 Ruff；没有前端 lint/typecheck/build job，也没有浏览器 E2E。
