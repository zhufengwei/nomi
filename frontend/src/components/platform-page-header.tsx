import { Tag, Typography } from "antd";

import type { PageApiStatus } from "@/lib/platform-admin-types";

const STATUS_LABELS: Record<PageApiStatus, string> = {
  real: "真实 API",
  partial: "部分实现",
  missing: "缺少 API",
};

const STATUS_COLORS: Record<PageApiStatus, string> = {
  real: "green",
  partial: "gold",
  missing: "red",
};

export function ApiStatusTag({ status }: { status: PageApiStatus }) {
  return <Tag color={STATUS_COLORS[status]}>{STATUS_LABELS[status]}</Tag>;
}

export function PageHeader({
  title,
  description,
  status,
  statusNote,
  apis,
}: {
  title: string;
  description: string;
  status: PageApiStatus;
  statusNote?: string;
  apis: string[];
}) {
  return (
    <header>
      <h2 className="pa-page-title">
        {title}
        <ApiStatusTag status={status} />
      </h2>
      <Typography.Paragraph className="pa-page-description">
        {description}
      </Typography.Paragraph>
      <div className="pa-page-status">
        <Typography.Text type="secondary">数据来源：</Typography.Text>
        {apis.map((api) => (
          <code className="pa-code" key={api}>
            {api}
          </code>
        ))}
        {statusNote ? <Typography.Text type="secondary">{statusNote}</Typography.Text> : null}
      </div>
    </header>
  );
}
