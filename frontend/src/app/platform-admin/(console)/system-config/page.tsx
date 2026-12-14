"use client";

import { Alert, Button, Card, Descriptions, Spin, Tag, Typography } from "antd";
import { useState } from "react";

import { PageHeader } from "@/components/platform-page-header";
import { usePlatformGet } from "@/hooks/use-platform";
import { formatBytes, formatDateTime } from "@/lib/format";
import type { SystemConfigResponse } from "@/lib/platform-admin-types";

function flag(value: boolean) {
  return <Tag color={value ? "green" : "red"}>{value ? "已配置" : "未配置"}</Tag>;
}

export default function SystemConfigPage() {
  const { data, loading, error, reload } = usePlatformGet<SystemConfigResponse>(
    "platform/admin/system-config",
  );
  const [refreshedAt, setRefreshedAt] = useState<string | null>(null);

  const refresh = () => {
    reload();
    setRefreshedAt(new Date().toISOString());
  };

  return (
    <>
      <PageHeader
        title="系统配置"
        description="只读展示身份、存储、扫描与附件限制的「已配置状态」。本页面不返回数据库连接串、OIDC 密钥、Token、Webhook 密钥或任何敏感环境变量值。"
        status="real"
        statusNote="只读；修改配置需通过部署环境变量并进行变更审批。"
        apis={["GET /api/v1/platform/admin/system-config"]}
      />

      {error ? (
        <Alert
          type="error"
          showIcon
          message="系统配置加载失败"
          description={error.message}
          action={<Button onClick={refresh}>重试</Button>}
        />
      ) : null}

      {loading && !data ? (
        <Spin tip="加载系统配置…">
          <div style={{ height: 160 }} />
        </Spin>
      ) : null}

      {data ? (
        <>
          <div className="pa-toolbar">
            <Button onClick={refresh} loading={loading}>
              刷新
            </Button>
            <Tag color="blue">只读</Tag>
            <Typography.Text type="secondary">
              读取时间：{formatDateTime(refreshedAt || data.generated_at)}
            </Typography.Text>
          </div>

          <Card title="运行环境" bordered style={{ marginBottom: 16 }}>
            <Descriptions column={{ xs: 1, md: 2 }} size="small">
              <Descriptions.Item label="APP_ENV">{data.app_env}</Descriptions.Item>
              <Descriptions.Item label="API 前缀">{data.api_v1_prefix}</Descriptions.Item>
              <Descriptions.Item label="CORS 允许来源数">
                {data.cors.origin_count}
              </Descriptions.Item>
              <Descriptions.Item label="私有存储适配器">
                {data.private_storage.adapter} · {flag(data.private_storage.configured)}
              </Descriptions.Item>
            </Descriptions>
          </Card>

          <Card title="统一身份（Logto OIDC）" bordered style={{ marginBottom: 16 }}>
            <Descriptions column={{ xs: 1, md: 2 }} size="small">
              <Descriptions.Item label="Provider ID">
                {data.identity.provider_id}
              </Descriptions.Item>
              <Descriptions.Item label="生效状态">
                {flag(data.identity.configured)}
              </Descriptions.Item>
              <Descriptions.Item label="Issuer">{flag(data.identity.issuer_configured)}</Descriptions.Item>
              <Descriptions.Item label="Audience">
                {flag(data.identity.audience_configured)}
              </Descriptions.Item>
              <Descriptions.Item label="JWKS">
                {flag(data.identity.jwks_configured)}
              </Descriptions.Item>
            </Descriptions>
            <Typography.Text type="secondary">
              为避免泄露配置细节，本页面不展示 Issuer / Audience / JWKS 的具体 URL。
            </Typography.Text>
          </Card>

          <Card title="附件与恶意文件扫描" bordered style={{ marginBottom: 16 }}>
            <Descriptions column={{ xs: 1, md: 2 }} size="small">
              <Descriptions.Item label="单文件上限">
                {formatBytes(data.supplier_attachments.max_bytes)}
              </Descriptions.Item>
              <Descriptions.Item label="上传意图有效期">
                {data.supplier_attachments.upload_intent_ttl_seconds} 秒
              </Descriptions.Item>
              <Descriptions.Item label="扫描 Provider">
                {flag(data.malware_scanner.provider_configured)}
              </Descriptions.Item>
              <Descriptions.Item label="Webhook 密钥">
                {flag(data.malware_scanner.webhook_secret_configured)}
              </Descriptions.Item>
            </Descriptions>
            <Alert
              type="info"
              showIcon
              style={{ marginTop: 12 }}
              message="扫描 Provider 未配置时段，附件下载保持关闭；不可用不等于安全。"
            />
          </Card>
        </>
      ) : null}
    </>
  );
}
