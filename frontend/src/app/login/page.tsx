"use client";

import { Alert, Button, Typography } from "antd";
import { LockOutlined } from "@ant-design/icons";
import { Suspense, useState } from "react";
import { useSearchParams } from "next/navigation";

function LoginContent() {
  const params = useSearchParams();
  const [starting, setStarting] = useState(false);
  const error = params.get("error") || "";

  return (
    <main className="auth-screen">
      <section className="auth-panel">
        <div className="auth-logo">NOMI</div>
        <Typography.Text type="secondary">SUPPLIER NETWORK</Typography.Text>
        <h1>登录企业工作台</h1>
        <p>使用企业账号安全登录，访问当前企业授权的产品、工厂、合作与文件资料。</p>
        {error === "oidc_not_configured" && (
          <Alert type="warning" showIcon message="身份认证尚未配置"
            description="请先配置 OIDC Authorization Endpoint、Token Endpoint、Client ID 和回调地址，再开放登录。"
            style={{ margin: "20px 0" }} />
        )}
        {error && error !== "oidc_not_configured" && (
          <Alert type="error" showIcon message="登录未完成"
            description="认证流程未能完成，请重新尝试；如持续失败，请联系平台管理员。"
            style={{ margin: "20px 0" }} />
        )}
        <Button
          type="primary"
          size="large"
          block
          href="/api/auth/login"
          icon={<LockOutlined />}
          loading={starting}
          onClick={() => setStarting(true)}
        >
          使用企业账号登录
        </Button>
        <p className="page-note" style={{ marginTop: 22 }}>
          登录使用 OIDC Authorization Code + PKCE。NOMI 不收集或保存你的企业账号密码。
        </p>
      </section>
    </main>
  );
}

export default function LoginPage() {
  return <Suspense fallback={<main className="auth-screen"><div className="auth-panel">正在加载登录页面…</div></main>}><LoginContent /></Suspense>;
}
