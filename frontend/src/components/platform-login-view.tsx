"use client";

import { Alert, Button, Card, Space, Tag, Typography } from "antd";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";

import { getPlatformSession, signIn } from "@/lib/platform-admin-client";
import type { PlatformSession } from "@/lib/platform-admin-types";

const ERROR_MESSAGES: Record<string, string> = {
  oidc_not_configured:
    "统一身份登录尚未配置。请为平台前端配置 NOMI_OIDC_ISSUER、NOMI_OIDC_AUTHORIZATION_ENDPOINT、NOMI_OIDC_TOKEN_ENDPOINT、NOMI_OIDC_CLIENT_ID 与 NOMI_OIDC_REDIRECT_URI。",
  identity_provider_error: "身份提供方返回错误，请重试。",
  invalid_auth_state: "登录状态校验失败，请重新发起登录。",
  token_exchange_failed: "身份提供方令牌交换失败，请重试。",
  missing_access_token: "身份提供方未返回访问令牌。",
  missing_identity_token: "身份提供方未返回身份令牌。",
  invalid_access_token: "访问令牌声明校验失败，请重新登录。",
  invalid_identity_token: "身份令牌校验失败（签名/签发方/受众/有效期/nonce），请重新登录。",
};

export function LoginView() {
  const router = useRouter();
  const params = useSearchParams();
  const [session, setSession] = useState<PlatformSession | null>(null);
  const [checking, setChecking] = useState(true);
  const error = params.get("error");
  const signedOut = params.get("signedOut");
  const returnTo = params.get("returnTo") || "/platform-admin/overview";

  useEffect(() => {
    let active = true;
    void getPlatformSession().then((result) => {
      if (!active) return;
      setSession(result);
      setChecking(false);
      if (result.authenticated && result.is_platform_operator) {
        router.replace(returnTo.startsWith("/platform-admin") ? returnTo : "/platform-admin/overview");
      }
    });
    return () => {
      active = false;
    };
  }, [returnTo, router]);

  return (
    <div style={{ padding: 20 }}>
      <Card className="pa-login-card" bordered>
        <div className="pa-login-brand">NOMI 平台运营</div>
        <Typography.Paragraph className="pa-login-sub">
          平台运营管理后台。身份认证由 NOMI 统一身份（Logto OIDC）提供；平台权限由服务端按接口校验，
          与企业 Owner / Admin 权限严格分离。
        </Typography.Paragraph>

        {error ? (
          <Alert
            type="warning"
            showIcon
            style={{ marginBottom: 16 }}
            message="登录未完成"
            description={ERROR_MESSAGES[error] || "登录失败，请重试。"}
          />
        ) : null}

        {signedOut ? (
          <Alert
            type="success"
            showIcon
            style={{ marginBottom: 16 }}
            message="已退出登录"
          />
        ) : null}

        {checking ? (
          <Typography.Paragraph type="secondary">正在检查登录状态…</Typography.Paragraph>
        ) : session?.authenticated && !session.is_platform_operator ? (
          <Alert
            type="error"
            showIcon
            style={{ marginBottom: 16 }}
            message="该账号没有平台运营权限"
            description={
              <span>
                当前账号：{session.account?.email || session.account?.id}
                <br />
                企业 Owner / Admin 不能进入平台管理后台。如需平台权限，请由平台访问管理员在
                <code> /platform/access </code> 中授予 <code>platform_admin</code> 角色。
              </span>
            }
          />
        ) : null}

        <Space direction="vertical" style={{ width: "100%" }} size={12}>
          <Button
            type="primary"
            block
            size="large"
            onClick={() => signIn(returnTo)}
            data-testid="platform-admin-sign-in"
          >
            使用 NOMI 统一身份登录
          </Button>
          <Space wrap size={6}>
            <Tag color="green">服务端逐接口授权</Tag>
            <Tag color="blue">审计记录不可删除</Tag>
            <Tag>不连接数据库</Tag>
          </Space>
        </Space>
      </Card>
    </div>
  );
}
