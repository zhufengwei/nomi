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
