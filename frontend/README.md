# NOMI Web 前端

正式前端采用 Next.js App Router、React、TypeScript 与 Ant Design。历史 prototype 仅作设计参考，不直接发布。

## 本地运行

```powershell
cd D:\nomi\frontend
Copy-Item .env.example .env.local
# 填写 NOMI_API_BASE_URL 与 OIDC 配置
npm install
npm run lint
npm run typecheck
npm run build
npm run dev
```

默认访问 http://localhost:3000。

## 环境变量

- NOMI_API_BASE_URL：FastAPI 后端根地址，不包含 /api/v1。
- NOMI_OIDC_AUTHORIZATION_ENDPOINT：OIDC 授权端点。
- NOMI_OIDC_TOKEN_ENDPOINT：OIDC Token 端点。
- NOMI_OIDC_END_SESSION_ENDPOINT：Logto 的 end_session_endpoint，用于 RP 发起登出。
- NOMI_OIDC_CLIENT_ID：OIDC 公共客户端 ID（Logto SPA 应用）。
- NOMI_OIDC_CLIENT_SECRET：可选，仅机密客户端需要；NOMI 的 Logto SPA 使用 PKCE，不需要。
- NOMI_OIDC_ISSUER：预期 issuer；BFF 使用 jose 与 JWKS 完整校验 ID Token（签名/issuer/audience/expiry/nonce），并对访问令牌做 claims 预检；后端负责访问令牌验签与完整校验。
- NOMI_OIDC_JWKS_URL：身份提供方 JWKS 地址，用于 BFF 校验 ID Token；缺省为 `${NOMI_OIDC_ISSUER}/jwks`。
- NOMI_PUBLIC_ORIGINS：规范公开 origin 白名单（逗号分隔，精确匹配）；未设置时退回 `NOMI_OIDC_REDIRECT_URI` 的 origin。未知 Host/协议的请求会被拒绝。
- NOMI_TRUST_PROXY_HEADERS：默认/必须为 false；仅在可信反向代理拓扑经验证后才可设为 true。代理拓扑验证前部署门禁保持 OPEN。
- NOMI_OIDC_REDIRECT_URI：必须与身份提供商登记的回调地址完全一致。
- NOMI_OIDC_POST_LOGOUT_REDIRECT_URI：登出后回到的站内地址。
- NOMI_OIDC_SCOPE：默认 openid profile email access；必须包含 API 资源上定义的权限名（本仓库为 access）。
- NOMI_OIDC_RESOURCE：请求的 API 资源标识（audience），必须与后端 OIDC_AUDIENCE 完全一致。

## 已实现的前端页面与流程

- OIDC Authorization Code + PKCE 登录跳转、回调、state/nonce 校验。
- HttpOnly 访问令牌 cookie（API 凭据）；ID Token 仅作为 HttpOnly 登出提示保存。浏览器不接触 token，不将 token 写入 localStorage/sessionStorage。
- 访问令牌临近过期时，BFF 使用 Logto 旋转刷新令牌静默续期；刷新失败才要求重新登录。
- Next.js BFF 将授权请求转发至 FastAPI；后端验证 Logto 访问令牌签名、issuer、audience 与有效期。
- RP 发起登出：同时结束 Logto 会话并清除 NOMI cookie。
- 企业工作台框架、企业上下文切换、退出登录；没有企业的账号可在站内查看并接受/拒绝成员邀请。
- 供应商入库申请向导：创建申请、填写六个资料步骤、保存草稿/标记完成、上传附件、查看修订历史并提交不可变版本。
- 工作台概览。
- 平台审核工作台：仅对拥有 supplier_application.read 平台权限的账号显示入口；查看待审申请、不可变资料快照、clean 附件、审核事件，并按平台权限执行开始审核/补充/通过/拒绝。
- 平台管理后台（同一 Next.js 应用内的 `/platform-admin/**` 路由组，共享 `/api/auth/*` 与 `/api/backend/*` BFF，无独立工程或 `/api/platform-admin/*` 私有 BFF）：平台总览、企业审核/归档恢复、入驻与权限审核（自助创建企业资料审核 + 企业权限申请审核）、用户管理与窄权限运营离岗（先撤销平台角色再停用账号）、审核中心、工厂/产品/文件只读列表、安全审计只读查询（API 无删除路由）、系统配置只读摘要；企业 Owner/Admin 在 UI 与 API 均被拒绝，企业角色不会映射为平台角色。
- 自助创建企业：无企业账号显示「创建企业」入口（幂等键防重复），创建者成为 Owner，企业进入「待平台审核（非认证）」状态并显示待审横幅；审核不阻塞登录，审核通过仅代表资料审核通过（非认证）。重复名称/注册号或输入已有企业名称无法获得访问权；加入/认领已有企业需提交受控申请并由平台审核，相关拒绝与决定写入审计。登录会话返回 `account.email_verified`：为 false 时工作台显示「当前账号未完成邮箱验证」提示，创建企业请求由后端返回 403 `verified_email_required`，前端显示明确错误；系统不支持短信/手机号验证。
- 脱敏/安全：BFF 写请求强制同源 Origin 校验；OIDC 回调完整验签 ID Token；登录回跳仅允许 `/workbench/**` 与 `/platform-admin/**`。
- 企业搜索：按企业/工厂/产品搜索，仅返回企业允许平台检索的字段；企业结果可加入合作伙伴收藏。
- 客户与合作伙伴：收藏企业列表、企业内部备注编辑、合作关系列表、企业资料详情抽屉与取消收藏；目标企业撤回目录披露后，公开名称/地区/产品字段不再展示。
- 产品目录：创建产品档案、编辑基本字段/工厂关联/型号/规格/MOQ/价格阶梯、产品列表/详情、图片上传绑定、型号/规格关联、主图/说明/排序编辑与删除。
- 工厂列表与详情抽屉：新增工厂与生产地点、设备登记、企业申报产能记录。
- 合作消息：收件箱/已发送、详情、已读、回复、接受/拒绝请求。
- 生产拼单：创建草稿、发布、参与意向、确认/拒绝/撤回、独立订单创建/买方确认/取消/完成、生产进度记录。
- 组织成员：成员列表、邀请已注册且邮箱验证的 NOMI 账号、撤销待处理邀请、站内接受/拒绝邀请、角色/状态调整（最后一个 owner 由后端保护）。
- 企业文件：选择当前企业可编辑的供应商申请上传 PDF/JPEG/PNG，查看版本/扫描状态、下载 clean 版本、关联企业/工厂/产品、修改披露范围。
- 上传限制：产品图片和企业文件当前复用入库申请附件上传与扫描通道，必须存在草稿或待补充申请；独立企业文件上传、版本替换和完整历史恢复尚未实现。

## 尚未开放或仍待验收

- 产品目录核心编辑流程已接入；仍需真实浏览器 E2E 和并发冲突验收。
- 工厂/生产地点新增、设备新增/编辑、产能新增/编辑已接入；删除流程待做。
- 企业搜索高级筛选、产品图片相似搜索、伙伴联系人/更完整合作资料。
- 文件版本替换与完整历史恢复界面。
- 平台角色管理员（`platform_access.manage`）页面仍仅保留服务端既有能力，不在本后台开放；平台后台的窄离岗仅撤销非受保护平台角色，`platform_access_manager` 只能线下变更。
- 工厂/产品/文件平台的编辑、下架、隔离或清理操作尚无平台 API（当前只读）；企业资料字段级修订未开放。
- 入库向导已具备六步草稿/附件/提交快照流程；产品、设备、产能、资质和现场图片说明使用结构化列表，企业/工厂基础字段的联动校验、后端逐步骤 Pydantic schema、完整浏览器 E2E 仍待完善。
- 真实浏览器 E2E 由 GitHub Actions 工作流 `OIDC Browser Integration` 与 `Platform Auth Integration E2E` 覆盖；移动端仅覆盖基本布局无横向溢出，完整视觉验收仍待进行。
- 生产 OIDC、对象存储和可信扫描器配置。

列表页和详情页不代表全部页面完成。OIDC 未配置时登录入口会明确提示配置阻塞，不提供假登录或模拟业务数据。
