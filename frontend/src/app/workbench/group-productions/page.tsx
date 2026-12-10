"use client";

import { Alert, Table, Tag, Typography } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useEffect, useState } from "react";
import { apiErrorMessage, apiFetch } from "@/lib/api";
import { useAuth } from "@/components/auth-provider";

interface GroupRow {
  group_production_id: string;
  title: string;
  product_name_snapshot: string;
  target_quantity: string | number;
  confirmed_quantity: string | number;
  quantity_unit: string;
  status: string;
  visibility_scope: string;
  cutoff_at?: string | null;
}

interface GroupState {
  enterpriseId: string | null;
  items: GroupRow[];
  error: string;
}

const statusLabels: Record<string, string> = {
  draft: "草稿", open: "开放参与", target_reached: "已达目标",
  confirmed: "已确认", in_production: "生产中", completed: "已完成",
  cancelled: "已取消", expired: "已过期",
};

export default function GroupProductionsPage() {
  const { selectedEnterpriseId } = useAuth();
  const [state, setState] = useState<GroupState>({ enterpriseId: null, items: [], error: "" });

  useEffect(() => {
    if (!selectedEnterpriseId) return;
    let active = true;
    apiFetch<{ items: GroupRow[] }>(`workbench/group-productions?enterprise_id=${encodeURIComponent(selectedEnterpriseId)}`)
      .then((data) => { if (active) setState({ enterpriseId: selectedEnterpriseId, items: data.items || [], error: "" }); })
      .catch((reason: unknown) => {
        if (active) setState({ enterpriseId: selectedEnterpriseId, items: [], error: apiErrorMessage(reason) });
      });
    return () => { active = false; };
  }, [selectedEnterpriseId]);

  const current = state.enterpriseId === selectedEnterpriseId;
  const items = current ? state.items : [];
  const loading = Boolean(selectedEnterpriseId && !current);
  const error = current ? state.error : "";
  const columns: ColumnsType<GroupRow> = [
    { title: "拼单主题", dataIndex: "title", key: "title", render: (value: string, row) => <><strong>{value}</strong><div className="table-subtext">{row.product_name_snapshot}</div></> },
    { title: "已确认数量", dataIndex: "confirmed_quantity", key: "confirmed_quantity", render: (value, row) => `${value} / ${row.target_quantity} ${row.quantity_unit}` },
    { title: "状态", dataIndex: "status", key: "status", render: (value: string) => <Tag>{statusLabels[value] || value}</Tag> },
    { title: "可见范围", dataIndex: "visibility_scope", key: "visibility_scope", render: (value: string) => value === "platform" ? "平台可见" : "仅参与企业" },
    { title: "截止时间", dataIndex: "cutoff_at", key: "cutoff_at", render: (value?: string) => value ? new Date(value).toLocaleString() : "未设置" },
  ];

  return (
    <>
      <div className="page-heading">
        <div>
          <Typography.Title level={2}>生产拼单</Typography.Title>
          <Typography.Paragraph>查看企业发起的拼单，以及当前企业可参与的生产需求。</Typography.Paragraph>
        </div>
      </div>
      {error && <Alert className="page-error" type="error" showIcon message={error} />}
      <div className="content-panel">
        <div className="panel-toolbar"><strong>拼单列表</strong><span className="page-note">共 {items.length} 项</span></div>
        <Table rowKey="group_production_id" columns={columns} dataSource={items} loading={loading} pagination={{ pageSize: 10 }} scroll={{ x: 900 }} />
      </div>
    </>
  );
}
