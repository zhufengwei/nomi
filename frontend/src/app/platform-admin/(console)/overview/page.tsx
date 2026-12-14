"use client";

import { Alert, Button, Card, Spin, Table, Tag, Typography } from "antd";

import { auditColumns } from "@/components/audit-columns";
import { PageHeader } from "@/components/platform-page-header";
import { usePlatformGet } from "@/hooks/use-platform";
import { formatDateTime, statusColor, statusText } from "@/lib/format";
import type { AuditEvent, OverviewResponse } from "@/lib/platform-admin-types";

const STATS: Array<{ key: string; label: string }> = [
  { key: "enterprise_total", label: "企业总数" },
  { key: "enterprise_active", label: "启用企业" },
  { key: "user_total", label: "用户总数" },
  { key: "user_active", label: "活跃用户" },
  { key: "pending_review", label: "待审核申请" },
  { key: "pending_enterprise_registrations", label: "待审核企业入驻" },
  { key: "awaiting_supplement", label: "待补材料" },
  { key: "approved_last_30d", label: "近 30 天通过" },
  { key: "rejected_last_30d", label: "近 30 天拒绝" },
  { key: "audit_events_last_24h", label: "近 24 小时审计事件" },
];

export default function PlatformOverviewPage() {
  const { data, loading, error, reload } = usePlatformGet<OverviewResponse>(
    "platform/admin/overview",
  );
  const counts = data?.counts ?? {};

  return (
    <>
      <PageHeader
        title="平台总览"
        description="展示 FastAPI 实际返回的平台运营指标。所有数字来自数据库聚合查询，不使用静态示例数据。"
        status="real"
        apis={["GET /api/v1/platform/admin/overview"]}
      />

      {error ? (
        <Alert
          type="error"
          showIcon
          message="平台总览加载失败"
          description={error.message}
          action={<Button onClick={reload}>重试</Button>}
        />
      ) : null}

      {loading && !data ? (
        <Spin tip="加载平台指标…">
          <div style={{ height: 160 }} />
        </Spin>
      ) : null}

      {data ? (
        <>
          <div className="pa-stat-grid">
            {STATS.map((stat) => (
              <Card key={stat.key} className="pa-stat-card" bordered>
                <div className="pa-stat-label">{stat.label}</div>
                <div className="pa-stat-value" data-testid={`stat-${stat.key}`}>
                  {counts[stat.key] ?? 0}
                </div>
              </Card>
            ))}
          </div>

          <div className="pa-section">
            <h3 className="pa-section-title">
              待处理申请
              <Tag>{data.pending_applications.length}</Tag>
            </h3>
            <Table
              rowKey="id"
              size="small"
              pagination={false}
              dataSource={data.pending_applications as unknown as Array<
                Record<string, unknown>
              >}
              scroll={{ x: 720 }}
              locale={{ emptyText: "当前没有待处理申请" }}
              columns={[
                {
                  title: "企业",
                  dataIndex: "enterprise_name",
                  render: (value: string | null, row) =>
                    value || (
                      <Typography.Text type="secondary">
                        未关联企业（{String(row.id).slice(0, 8)}…）
                      </Typography.Text>
                    ),
                },
                {
                  title: "类型",
                  dataIndex: "application_kind",
                  width: 150,
                  render: (value: string) =>
                    value === "new_supplier" ? "新供应商" : "既有工厂",
                },
                {
                  title: "状态",
                  dataIndex: "status",
                  width: 130,
                  render: (value: string) => (
                    <Tag color={statusColor(value)}>{statusText(value)}</Tag>
                  ),
                },
                {
                  title: "提交时间",
                  dataIndex: "submitted_at",
                  width: 180,
                  render: (value: string | null) => formatDateTime(value),
                },
              ]}
            />
          </div>

          <div className="pa-section">
            <h3 className="pa-section-title">
              最近审计事件
              <Tag color="blue">只读</Tag>
            </h3>
            <Table<AuditEvent>
              rowKey="id"
              size="small"
              pagination={false}
              dataSource={data.recent_audit_events}
              scroll={{ x: 900 }}
              columns={auditColumns()}
            />
          </div>
        </>
      ) : null}
    </>
  );
}
