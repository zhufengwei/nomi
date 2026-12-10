# NOMI Web 前端

正式前端采用 Next.js App Router、React、TypeScript 与 Ant Design。历史 prototype 仅作设计参考，不直接发布。

## 本地运行

```powershell
cd D:\nomi\frontend
Copy-Item .env.example .env.local
# 填写 NOMI_API_BASE_URL 与 OIDC 配置
npm install
npm run dev
```

默认访问 http://localhost:3000。

## 环境变量

- NOMI_API_BASE_URL：FastAPI 后端根地址，不包含 /api/v1。
- NOMI_OIDC_AUTHORIZATION_ENDPOINT、NOMI_OIDC_TOKEN_ENDPOINT、NOMI_OIDC_CLIENT_ID：OIDC 公共客户端配置。
- NOMI_OIDC_REDIRECT_URI：必须与身份提供商登记的回调地址完全一致。
- NOMI_OIDC_SCOPE：默认 openid profile email。

前端使用 Next.js 服务端 BFF 代理后端请求，access token 放在 HttpOnly cookie 中，不写入 localStorage/sessionStorage。OIDC 未配置时登录入口明确提示配置阻塞，不提供假登录或模拟业务数据。

## 已实现页面范围

- 登录入口与 OIDC Authorization Code + PKCE 流程。
- 企业工作台应用框架、企业上下文切换。
- 工作台概览、产品中心、生产拼单、组织成员、企业文件中心初版页面。

其余页面按页面清单逐批迁入；无 API 支撑的交互不得用虚构数据代替。
