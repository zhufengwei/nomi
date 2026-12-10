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
- NOMI_OIDC_ISSUER：预期 ID Token issuer，用于 BFF 附加校验。
- NOMI_OIDC_REDIRECT_URI：必须与身份提供商登记的回调地址完全一致。
- NOMI_OIDC_SCOPE：默认 openid profile email。

## 已实现

- OIDC Authorization Code + PKCE 登录跳转、回调、nonce/state 校验。
- HttpOnly ID Token cookie；浏览器不接触 token，也不将 token 写入 localStorage/sessionStorage。
- Next.js BFF 将授权请求转发至 FastAPI；后端继续验证 ID Token 签名、issuer、audience 与有效期。
- 企业工作台框架、企业上下文切换、退出登录。
- 工作台概览、产品目录、生产拼单、组织成员、企业文件列表（当前为查询与展示页）。

## 尚未开放

产品创建/编辑表单、图片上传交互、拼单发起与参与操作、成员邀请/角色变更、文件上传与关联管理仍需逐页完成浏览器端交互和 E2E 验收。OIDC 未配置时登录入口会明确提示配置阻塞，不提供假登录或模拟业务数据。
