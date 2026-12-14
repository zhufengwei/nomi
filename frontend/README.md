# Frontend

NOMI 的 Next.js 16 App Router 应用。本分支从 `main` 新建，目前只承载平台运营管理后台 `/platform-admin`；企业工作台前端仍由独立分支交付。

## 结构

- `src/app/platform-admin/`：平台管理路由（`(console)` 路由组提供 Refine + antd 外壳，`login` 独立于外壳）。
- `src/app/api/platform-admin/`：console 局部 BFF。`auth/*` 完成 OIDC 授权码 + PKCE；`backend/[...path]` 以白名单转发 FastAPI 请求；`session` 返回当前平台授权。
- `src/components/`、`src/hooks/`、`src/lib/`：Refine 数据/认证 Provider、antd 页面组件、类型与格式化。
- `e2e/`：真实 Chromium E2E（测试 OIDC 提供方 + 真实 FastAPI + 生产构建）。

## 命令

```bash
npm ci
npm run dev        # 开发
npm run lint
npm run typecheck
npm run build
npm run start
npm run e2e        # 需先 build，且准备隔离开发数据库
```

环境变量见 `.env.example` 与 `docs/platform-admin-console.md`。所有 OIDC / API 配置只放服务端；浏览器不接触数据库或 FastAPI 凭据。

## 边界

- 不直连 PostgreSQL，不创建第二套用户/企业/权限模型。
- 页面显式标注「真实 API / 部分实现 / 缺少 API」，不用 mock 数据冒充完成。
- 与共享 Logto BFF（PR #47）合并前需统一 session cookie 与 OIDC client；见 `docs/platform-admin-console.md`。
