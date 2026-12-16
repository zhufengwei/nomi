import { Tag, Typography, type TableProps } from "antd";

import { formatDateTime, statusColor, statusText } from "@/lib/format";
import type { AuditEvent } from "@/lib/platform-admin-types";

export function auditColumns(
  showActor = false,
): NonNullable<TableProps<AuditEvent>["columns"]> {
  const columns: NonNullable<TableProps<AuditEvent>["columns"]> = [
    {
      title: "时间",
      dataIndex: "occurred_at",
      width: 180,
      render: (value: string) => formatDateTime(value),
    },
    {
      title: "操作",
      dataIndex: "action",
      render: (value: string) => <code className="pa-code">{value}</code>,
    },
    {
      title: "对象",
      dataIndex: "resource_type",
      width: 210,
      render: (value: string, row: AuditEvent) => (
        <span>
          {value}
          {row.resource_id ? (
            <Typography.Text type="secondary" style={{ marginLeft: 6 }}>
              {String(row.resource_id).slice(0, 8)}…
            </Typography.Text>
          ) : null}
        </span>
      ),
    },
    {
      title: "结果",
      dataIndex: "outcome",
      width: 100,
      render: (value: string) => (
        <Tag color={statusColor(value)}>{statusText(value)}</Tag>
      ),
    },
  ];

  if (showActor) {
    columns.splice(1, 0, {
      title: "操作人",
      key: "actor",
      width: 220,
      render: (_: unknown, row: AuditEvent) =>
        row.actor_display_name || row.actor_email || row.actor_account_id || "系统",
    });
  }

  return columns;
}
