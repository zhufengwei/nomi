"use client";

import { Alert, Table, Tag, Typography } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useEffect, useState } from "react";
import { apiErrorMessage, apiFetch } from "@/lib/api";
import { useAuth } from "@/components/auth-provider";

interface MemberRow {
  membership_id: string;
  email?: string | null;
  display_name?: string | null;
  membership_role: string;
  membership_status: string;
  joined_at?: string | null;
}

interface MemberState {
  enterpriseId: string | null;
  items: MemberRow[];
  error: string;
}

const roleLabels: Record<string, string> = { owner: "所有者", admin: "管理员", editor: "编辑者", viewer: "查看者" };
const statusLabels: Record<string, string> = { active: "已加入", invited: "待接受", suspended: "已暂停", revoked: "已撤销" };

export default function MembersPage() {
  const { selectedEnterpriseId } = useAuth();
  const [state, setState] = useState<MemberState>({ enterpriseId: null, items: [], error: "" });

  useEffect(() => {
    if (!selectedEnterpriseId) return;
    let active = true;
    apiFetch<{ items: MemberRow[] }>(`workbench/members?enterprise_id=${encodeURIComponent(selectedEnterpriseId)}`)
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
  const columns: ColumnsType<MemberRow> = [
    { title: "成员", key: "member", render: (_, row) => <><strong>{row.display_name || "未设置姓名"}</strong><div className="table-subtext">{row.email || "未公开邮箱"}</div></> },
    { title: "角色", dataIndex: "membership_role", key: "membership_role", render: (value: string) => roleLabels[value] || value },
    { title: "状态", dataIndex: "membership_status", key: "membership_status", render: (value: string) => <Tag>{statusLabels[value] || value}</Tag> },
    { title: "加入时间", dataIndex: "joined_at", key: "joined_at", render: (value?: string) => value ? new Date(value).toLocaleDateString() : "—" },
  ];

  return (
    <>
      <div className="page-heading">
        <div>
          <Typography.Title level={2}>组织成员</Typography.Title>
          <Typography.Paragraph>查看当前企业成员、角色和邀请状态。</Typography.Paragraph>
        </div>
      </div>
      {error && <Alert className="page-error" type="error" showIcon message={error} />}
      <div className="content-panel">
        <div className="panel-toolbar"><strong>成员列表</strong><span className="page-note">共 {items.length} 人</span></div>
        <Table rowKey="membership_id" columns={columns} dataSource={items} loading={loading} pagination={{ pageSize: 10 }} />
      </div>
    </>
  );
}
