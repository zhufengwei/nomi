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
- NOMI_OIDC_CLIENT_ID：OIDC 公共客户端 ID。
- NOMI_OIDC_ISSUER：预期 ID Token issuer；BFF 检查 issuer/audience/nonce/expiry，后端负责验签和完整 claims 校验。
- NOMI_OIDC_REDIRECT_URI：必须与身份提供商登记的回调地址完全一致。
- NOMI_OIDC_SCOPE：默认 openid profile email。

## 已实现的前端页面与流程

- OIDC Authorization Code + PKCE 登录跳转、回调、state/nonce 校验。
- HttpOnly ID Token cookie；浏览器不接触 token，不将 token 写入 localStorage/sessionStorage。
- Next.js BFF 将授权请求转发至 FastAPI；后端继续验证 ID Token 签名、issuer、audience 与有效期。
- 企业工作台框架、企业上下文切换、退出登录；没有企业的账号可在站内查看并接受/拒绝成员邀请。
- 供应商入库申请向导：创建申请、填写六个资料步骤、保存草稿/标记完成、上传附件、查看修订历史并提交不可变版本。
- 工作台概览。
- 平台审核工作台：仅对拥有 supplier_application.read 平台权限的账号显示入口；查看待审申请、不可变资料快照、clean 附件、审核事件，并按平台权限执行开始审核/补充/通过/拒绝。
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
- 平台运营统计、审计检索与角色授权管理页面；供应商入库审核工作台已实现，待平台账号浏览器 E2E。
- 入库向导已具备六步草稿/附件/提交快照流程；产品、设备、产能、资质和现场图片说明使用结构化列表，企业/工厂基础字段的联动校验、后端逐步骤 Pydantic schema、完整浏览器 E2E 仍待完善。
- 真实浏览器 E2E、移动端视觉验收。
- 生产 OIDC、对象存储和可信扫描器配置。

列表页和详情页不代表全部页面完成。OIDC 未配置时登录入口会明确提示配置阻塞，不提供假登录或模拟业务数据。
