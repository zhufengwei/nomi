"use client";

import { Alert, Table, Tag, Typography } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useEffect, useState } from "react";
import { apiErrorMessage, apiFetch } from "@/lib/api";
import { useAuth } from "@/components/auth-provider";

interface Facility {
  facility_id: string;
  facility_name: string;
  city?: string | null;
  country_code: string;
}
interface FactoryRow {
  factory_id: string;
  profile_name: string;
  profile_description?: string | null;
  profile_status: string;
  relation_type: string;
  facilities: Facility[];
  equipment_count: number;
  capacity_record_count: number;
}
interface FactoryState {
  enterpriseId: string | null;
  items: FactoryRow[];
  error: string;
}

export default function FactoriesPage() {
  const { selectedEnterpriseId } = useAuth();
  const [state, setState] = useState<FactoryState>({ enterpriseId: null, items: [], error: "" });

  useEffect(() => {
    if (!selectedEnterpriseId) return;
    let active = true;
    apiFetch<{ items: FactoryRow[] }>(`workbench/factories?enterprise_id=${encodeURIComponent(selectedEnterpriseId)}`)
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
  const columns: ColumnsType<FactoryRow> = [
    { title: "工厂名称", dataIndex: "profile_name", key: "profile_name", render: (value: string, row) => <><strong>{value}</strong><div className="table-subtext">{row.profile_description || "暂无简介"}</div></> },
    { title: "关系", dataIndex: "relation_type", key: "relation_type" },
    { title: "生产地点", dataIndex: "facilities", key: "facilities", render: (values: Facility[]) => values.map((item) => `${item.facility_name} · ${item.city || item.country_code}`).join("、") || "未登记" },
    { title: "设备", dataIndex: "equipment_count", key: "equipment_count" },
    { title: "产能记录", dataIndex: "capacity_record_count", key: "capacity_record_count" },
    { title: "状态", dataIndex: "profile_status", key: "profile_status", render: (value: string) => <Tag>{value}</Tag> },
  ];

  return (
    <>
      <div className="page-heading">
        <div>
          <Typography.Title level={2}>工厂档案</Typography.Title>
          <Typography.Paragraph>查看当前企业关联的工厂、生产地点、设备登记与产能记录。</Typography.Paragraph>
        </div>
      </div>
      {error && <Alert className="page-error" type="error" showIcon message={error} />}
      <div className="content-panel">
        <div className="panel-toolbar"><strong>工厂列表</strong><span className="page-note">共 {items.length} 家</span></div>
        <Table rowKey="factory_id" columns={columns} dataSource={items} loading={loading} pagination={{ pageSize: 10 }} scroll={{ x: 950 }} />
      </div>
    </>
  );
}
