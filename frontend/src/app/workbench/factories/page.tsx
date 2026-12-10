"use client";

import { Alert, Descriptions, Drawer, List, Spin, Table, Tag, Typography } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useEffect, useState } from "react";
import { apiErrorMessage, apiFetch } from "@/lib/api";
import { useAuth } from "@/components/auth-provider";

interface Facility {
  facility_id: string;
  facility_name: string;
  facility_kind: string;
  city?: string | null;
  country_code: string;
  address_line?: string | null;
  production_status: string;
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
interface EquipmentRow {
  equipment_id: string;
  equipment_category: string;
  equipment_name: string;
  brand?: string | null;
  model?: string | null;
  quantity: number;
  equipment_source: string;
  equipment_status: string;
  notes?: string | null;
}
interface CapacityRow {
  capacity_record_id: string;
  product_name?: string | null;
  capacity_type: string;
  quantity: string | number;
  quantity_unit: string;
  period_type: string;
  period_start?: string | null;
  period_end?: string | null;
  statistic_date: string;
}
interface FactoryDetail {
  factory_id: string;
  profile_name: string;
  profile_description?: string | null;
  profile_status: string;
  facilities: Facility[];
}
interface FactoryState {
  enterpriseId: string | null;
  items: FactoryRow[];
  error: string;
}

export default function FactoriesPage() {
  const { selectedEnterpriseId } = useAuth();
  const [state, setState] = useState<FactoryState>({ enterpriseId: null, items: [], error: "" });
  const [selectedFactory, setSelectedFactory] = useState<{ enterpriseId: string; factoryId: string } | null>(null);
  const [detailState, setDetailState] = useState<{
    enterpriseId: string | null;
    factoryId: string | null;
    detail: FactoryDetail | null;
    equipment: EquipmentRow[];
    capacity: CapacityRow[];
    loading: boolean;
    error: string;
  }>({ enterpriseId: null, factoryId: null, detail: null, equipment: [], capacity: [], loading: false, error: "" });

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

  async function openFactory(factoryId: string) {
    if (!selectedEnterpriseId) return;
    const enterpriseId = selectedEnterpriseId;
    setSelectedFactory({ enterpriseId, factoryId });
    setDetailState({ enterpriseId, factoryId, detail: null, equipment: [], capacity: [], loading: true, error: "" });
    try {
      const [detail, equipment, capacity] = await Promise.all([
        apiFetch<FactoryDetail>(`workbench/factories/${factoryId}?enterprise_id=${encodeURIComponent(enterpriseId)}`),
        apiFetch<{ items: EquipmentRow[] }>(`workbench/factories/${factoryId}/equipment?enterprise_id=${encodeURIComponent(enterpriseId)}`),
        apiFetch<{ items: CapacityRow[] }>(`workbench/factories/${factoryId}/capacity?enterprise_id=${encodeURIComponent(enterpriseId)}`),
      ]);
      setDetailState((current) => current.enterpriseId === enterpriseId && current.factoryId === factoryId
        ? { ...current, detail, equipment: equipment.items || [], capacity: capacity.items || [], loading: false }
        : current);
    } catch (reason) {
      setDetailState((current) => current.enterpriseId === enterpriseId && current.factoryId === factoryId
        ? { ...current, error: apiErrorMessage(reason), loading: false }
        : current);
    }
  }

  const current = state.enterpriseId === selectedEnterpriseId;
  const items = current ? state.items : [];
  const loading = Boolean(selectedEnterpriseId && !current);
  const error = current ? state.error : "";
  const detailMatches = Boolean(selectedFactory
    && selectedFactory.enterpriseId === selectedEnterpriseId
    && detailState.enterpriseId === selectedEnterpriseId
    && detailState.factoryId === selectedFactory.factoryId);
  const detail = detailMatches ? detailState.detail : null;
  const detailLoading = detailMatches && detailState.loading;
  const detailError = detailMatches ? detailState.error : "";
  const columns: ColumnsType<FactoryRow> = [
    { title: "工厂名称", dataIndex: "profile_name", key: "profile_name", render: (value: string, row) => <><strong>{value}</strong><div className="table-subtext">{row.profile_description || "暂无简介"}</div></> },
    { title: "关系", dataIndex: "relation_type", key: "relation_type" },
    { title: "生产地点", dataIndex: "facilities", key: "facilities", render: (values: Facility[]) => values.map((item) => `${item.facility_name} · ${item.city || item.country_code}`).join("、") || "未登记" },
    { title: "设备", dataIndex: "equipment_count", key: "equipment_count" },
    { title: "产能记录", dataIndex: "capacity_record_count", key: "capacity_record_count" },
    { title: "状态", dataIndex: "profile_status", key: "profile_status", render: (value: string) => <Tag>{value}</Tag> },
  ];

  const equipmentColumns: ColumnsType<EquipmentRow> = [
    { title: "设备名称", dataIndex: "equipment_name", key: "equipment_name" },
    { title: "类别", dataIndex: "equipment_category", key: "equipment_category" },
    { title: "品牌/型号", key: "model", render: (_, row) => [row.brand, row.model].filter(Boolean).join(" / ") || "—" },
    { title: "数量", dataIndex: "quantity", key: "quantity" },
    { title: "使用状态", dataIndex: "equipment_status", key: "equipment_status" },
  ];

  const capacityColumns: ColumnsType<CapacityRow> = [
    { title: "产品", dataIndex: "product_name", key: "product_name", render: (value?: string) => value || "未关联产品" },
    { title: "类型", dataIndex: "capacity_type", key: "capacity_type" },
    { title: "数量", key: "quantity", render: (_, row) => `${row.quantity} ${row.quantity_unit}` },
    { title: "周期", dataIndex: "period_type", key: "period_type" },
    { title: "统计日期", dataIndex: "statistic_date", key: "statistic_date" },
  ];

  return (
    <>
      <div className="page-heading">
        <div>
          <Typography.Title level={2}>工厂档案</Typography.Title>
          <Typography.Paragraph>查看当前企业关联的工厂、生产地点、设备登记与企业申报的产能记录。</Typography.Paragraph>
        </div>
      </div>
      {error && <Alert className="page-error" type="error" showIcon message={error} />}
      <div className="content-panel">
        <div className="panel-toolbar"><strong>工厂列表</strong><span className="page-note">共 {items.length} 家 · 点击工厂查看详情</span></div>
        <Table rowKey="factory_id" columns={columns} dataSource={items} loading={loading} pagination={{ pageSize: 10 }} scroll={{ x: 950 }}
          onRow={(record) => ({ onClick: () => void openFactory(record.factory_id), style: { cursor: "pointer" } })} />
      </div>
      <Drawer
        title={detail?.profile_name || "工厂详情"}
        open={Boolean(selectedFactory && selectedFactory.enterpriseId === selectedEnterpriseId)}
        onClose={() => setSelectedFactory(null)}
        width={780}
      >
        {detailLoading ? <Spin /> : detailError ? <Alert type="error" showIcon message={detailError} /> : detail ? (
          <>
            <Descriptions size="small" bordered column={1} items={[
              { key: "name", label: "工厂名称", children: detail.profile_name },
              { key: "status", label: "状态", children: detail.profile_status },
              { key: "description", label: "简介", children: detail.profile_description || "未填写" },
            ]} />
            <section className="detail-section">
              <Typography.Title level={5}>生产地点</Typography.Title>
              <List size="small" dataSource={detail.facilities} renderItem={(item) => (
                <List.Item>
                  <div><strong>{item.facility_name}</strong><div className="table-subtext">{[item.address_line, item.city, item.country_code].filter(Boolean).join(" · ")}</div></div>
                  <Tag>{item.production_status}</Tag>
                </List.Item>
              )} locale={{ emptyText: "未登记生产地点" }} />
            </section>
            <section className="detail-section">
              <Typography.Title level={5}>设备登记</Typography.Title>
              <Table rowKey="equipment_id" size="small" columns={equipmentColumns} dataSource={detailState.equipment} pagination={false} scroll={{ x: 620 }} />
              <Typography.Paragraph className="page-note">设备资料由企业自行登记；系统不根据设备清单自动推算产能。</Typography.Paragraph>
            </section>
            <section className="detail-section">
              <Typography.Title level={5}>产能记录</Typography.Title>
              <Table rowKey="capacity_record_id" size="small" columns={capacityColumns} dataSource={detailState.capacity} pagination={false} scroll={{ x: 620 }} />
              <Typography.Paragraph className="page-note">产能数据为企业申报记录，不代表平台认证或第三方检验结论。</Typography.Paragraph>
            </section>
          </>
        ) : null}
      </Drawer>
    </>
  );
}
