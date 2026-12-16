"use client";

import { Alert, Button, DatePicker, Input, Select, Table, Tag, Typography } from "antd";
import type { Dayjs } from "dayjs";
import { useMemo, useState } from "react";

import { auditColumns } from "@/components/audit-columns";
import { PageHeader } from "@/components/platform-page-header";
import { usePlatformTable } from "@/hooks/use-platform";
import type { AuditEvent } from "@/lib/platform-admin-types";

const { RangePicker } = DatePicker;

export default function AuditPage() {
  const [action, setAction] = useState("");
  const [submittedAction, setSubmittedAction] = useState("");
  const [resourceType, setResourceType] = useState<string | undefined>();
  const [outcome, setOutcome] = useState<string | undefined>();
  const [range, setRange] = useState<[Dayjs | null, Dayjs | null] | null>(null);

  const filters = useMemo(
    () => [
      { field: "action", operator: "contains" as const, value: submittedAction },
      { field: "resource_type", operator: "eq" as const, value: resourceType },
      { field: "outcome", operator: "eq" as const, value: outcome },
      {
        field: "occurred_from",
        operator: "eq" as const,
        value: range?.[0]?.toISOString(),
      },
      {
        field: "occurred_to",
        operator: "eq" as const,
        value: range?.[1]?.toISOString(),
      },
    ],
    [submittedAction, resourceType, outcome, range],
  );

  const table = usePlatformTable<AuditEvent>("audit-events", filters, 50);

  return (
    <>
      <PageHeader
        title="安全审计"
        description="查询登录与平台管理操作事件。审计记录由 FastAPI 写入，后台只读；系统不提供删除审计记录的接口或按钮。"
        status="real"
        statusNote="只读查询；审计写入发生在各管理操作事务内。"
        apis={["GET /api/v1/platform/admin/audit-events（无 DELETE 路由）"]}
      />

      <div className="pa-toolbar">
        <Input.Search
          placeholder="操作代码（模糊匹配）"
          allowClear
          value={action}
          onChange={(event) => setAction(event.target.value)}
          onSearch={(value) => setSubmittedAction(value.trim())}
          style={{ maxWidth: 300 }}
        />
        <Select
          allowClear
          placeholder="对象类型"
          style={{ width: 180 }}
          value={resourceType}
          onChange={setResourceType}
          options={[
            { value: "enterprise", label: "enterprise" },
            { value: "user_account", label: "user_account" },
            { value: "user_platform_role", label: "user_platform_role" },
            { value: "supplier_application", label: "supplier_application" },
            { value: "supplier_application_attachment", label: "attachment" },
          ]}
        />
        <Select
          allowClear
          placeholder="结果"
          style={{ width: 130 }}
          value={outcome}
          onChange={setOutcome}
          options={[
            { value: "success", label: "成功" },
            { value: "denied", label: "拒绝" },
            { value: "failure", label: "失败" },
          ]}
        />
        <RangePicker
          showTime
          value={range}
          onChange={(value) => setRange(value as [Dayjs | null, Dayjs | null] | null)}
        />
        <Button onClick={() => void table.refetch()} loading={table.loading}>
          查询
        </Button>
        <Button
          onClick={() => {
            setAction("");
            setSubmittedAction("");
            setResourceType(undefined);
            setOutcome(undefined);
            setRange(null);
          }}
        >
          重置
        </Button>
        <Tag color="blue">只读 · 不可删除</Tag>
      </div>

      {table.error ? (
        <Alert type="error" showIcon message="审计查询失败" description={table.error.message} />
      ) : null}

      <Table<AuditEvent>
        rowKey="id"
        loading={table.loading}
        dataSource={table.rows}
        scroll={{ x: 1100 }}
        pagination={{
          current: table.current,
          pageSize: table.pageSize,
          total: table.total,
          showSizeChanger: false,
          showTotal: (total) => `共 ${total} 条审计事件`,
          onChange: table.setCurrent,
        }}
        columns={auditColumns(true)}
        expandable={{
          expandedRowRender: (row) => (
            <div>
              <Typography.Paragraph style={{ marginBottom: 6 }}>
                请求 ID：{row.request_id || "—"} · 操作人类型：{row.actor_type}
              </Typography.Paragraph>
              <pre
                style={{
                  background: "#eef2f5",
                  padding: 10,
                  fontSize: 12,
                  overflow: "auto",
                  margin: 0,
                }}
              >
                {JSON.stringify(row.metadata ?? {}, null, 2)}
              </pre>
            </div>
          ),
        }}
      />
    </>
  );
}
