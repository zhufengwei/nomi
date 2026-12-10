"use client";

import {
  Alert, Button, DatePicker, Descriptions, Drawer, Input, InputNumber, List, Modal,
  Select, Space, Spin, Table, Tag, Typography,
} from "antd";
import { App as AntApp } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useEffect, useRef, useState } from "react";
import { apiErrorMessage, apiFetch } from "@/lib/api";
import { ProductDetailRequestTracker } from "@/lib/product-detail-tracker";
import { useAuth } from "@/components/auth-provider";

interface FactoryOption { factory_id: string; factory_name: string; production_relation_type: string; }
interface ProductOption { product_id: string; product_name: string; factories: FactoryOption[]; }
interface VariantOption { variant_id: string; variant_code?: string | null; variant_name?: string | null; }
interface ModelOption { model_id: string; model_code?: string | null; model_name?: string | null; variants: VariantOption[]; }
interface ProductDetail { models: ModelOption[]; }
interface GroupRow {
  group_production_id: string;
  enterprise_id: string;
  factory_profile_id: string;
  product_id: string;
  model_id?: string | null;
  variant_id?: string | null;
  title: string;
  product_name_snapshot: string;
  target_quantity: string | number;
  minimum_quantity: string | number;
  confirmed_quantity: string | number;
  quantity_unit: string;
  status: string;
  visibility_scope: string;
  cutoff_at?: string | null;
  expected_delivery_date?: string | null;
  my_participation_status?: string | null;
}
interface Participation {
  participant_id: string;
  status: string;
  requested_quantity: string | number;
  quantity_unit: string;
}
interface ProgressRow {
  progress_code: string;
  quantity_completed?: string | number | null;
  quantity_unit?: string | null;
  note?: string | null;
  created_at: string;
}
interface GroupDetail extends GroupRow {
  my_participation?: Participation | null;
  progress: ProgressRow[];
}
interface ParticipantRow {
  participant_id: string;
  buyer_enterprise_id: string;
  buyer_enterprise_name: string;
  requested_quantity: string | number;
  quantity_unit: string;
  status: string;
  note?: string | null;
}
interface OrderRow {
  order_id: string;
  participant_id: string;
  buyer_enterprise_id: string;
  order_quantity: string | number;
  quantity_unit: string;
  order_status: string;
}
interface DetailState {
  enterpriseId: string | null;
  groupId: string | null;
  detail: GroupDetail | null;
  participants: ParticipantRow[];
  orders: OrderRow[];
  error: string;
  loading: boolean;
}
interface ListState {
  enterpriseId: string | null;
  items: GroupRow[];
  error: string;
}

const statusLabels: Record<string, string> = {
  draft: "草稿", open: "开放参与", target_reached: "已达目标",
  confirmed: "已确认", in_production: "生产中", completed: "已完成",
  cancelled: "已取消", expired: "已过期",
};
const progressOptions = [
  { value: "planning", label: "生产计划" },
  { value: "material_preparation", label: "物料准备" },
  { value: "production", label: "生产中" },
  { value: "quality_check", label: "质量检查" },
  { value: "ready_to_ship", label: "待发货" },
  { value: "shipped", label: "已发货" },
  { value: "completed", label: "已完成" },
];

export default function GroupProductionsPage() {
  const { selectedEnterpriseId, organizations } = useAuth();
  const { message } = AntApp.useApp();
  const [state, setState] = useState<ListState>({ enterpriseId: null, items: [], error: "" });
  const [detailState, setDetailState] = useState<DetailState>({
    enterpriseId: null, groupId: null, detail: null, participants: [], orders: [], error: "", loading: false,
  });
  const [selectedGroupId, setSelectedGroupId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [createOpen, setCreateOpen] = useState(false);
  const [productsState, setProductsState] = useState<{ enterpriseId: string | null; items: ProductOption[] }>({ enterpriseId: null, items: [] });
  const products = productsState.enterpriseId === selectedEnterpriseId ? productsState.items : [];
  const [createContextEnterpriseId, setCreateContextEnterpriseId] = useState<string | null>(null);
  const [joinContextEnterpriseId, setJoinContextEnterpriseId] = useState<string | null>(null);
  const [progressContextEnterpriseId, setProgressContextEnterpriseId] = useState<string | null>(null);
  const [productLoading, setProductLoading] = useState(false);
  const [selectedProductId, setSelectedProductId] = useState<string>();
  const productDetailTrackerRef = useRef<ProductDetailRequestTracker<ProductDetail> | null>(null);
  if (productDetailTrackerRef.current === null) {
    productDetailTrackerRef.current = new ProductDetailRequestTracker<ProductDetail>();
  }
  const productDetailTracker = productDetailTrackerRef.current;
  useEffect(() => {
    productDetailTracker.activate();
    return () => productDetailTracker.dispose();
  }, [productDetailTracker]);
  const [productDetailState, setProductDetailState] = useState<{ productId: string | null; detail: ProductDetail | null }>({ productId: null, detail: null });
  const productDetail = productDetailState.productId === selectedProductId ? productDetailState.detail : null;
  const [factoryId, setFactoryId] = useState<string>();
  const [modelId, setModelId] = useState<string>();
  const [variantId, setVariantId] = useState<string>();
  const [groupTitle, setGroupTitle] = useState("");
  const [targetQuantity, setTargetQuantity] = useState<number | null>(null);
  const [minimumQuantity, setMinimumQuantity] = useState<number | null>(null);
  const [quantityUnit, setQuantityUnit] = useState("pieces");
  const [visibility, setVisibility] = useState<"platform" | "private">("platform");
  const [cutoffAt, setCutoffAt] = useState<string | null>(null);
  const [deliveryDate, setDeliveryDate] = useState<string | null>(null);
  const [notes, setNotes] = useState("");

  const [joinOpen, setJoinOpen] = useState(false);
  const [joinGroup, setJoinGroup] = useState<GroupRow | null>(null);
  const [joinQuantity, setJoinQuantity] = useState<number | null>(null);
  const [joinNote, setJoinNote] = useState("");

  const [progressOpen, setProgressOpen] = useState(false);
  const [progressCode, setProgressCode] = useState("production");
  const [progressQuantity, setProgressQuantity] = useState<number | null>(null);
  const [progressNote, setProgressNote] = useState("");

  async function loadGroups(enterpriseId: string) {
    const data = await apiFetch<{ items: GroupRow[] }>(
      `workbench/group-productions?enterprise_id=${encodeURIComponent(enterpriseId)}`,
    );
    setState({ enterpriseId, items: data.items || [], error: "" });
  }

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
  const detailMatches = detailState.enterpriseId === selectedEnterpriseId && detailState.groupId === selectedGroupId;
  const detail = detailMatches ? detailState.detail : null;
  const detailLoading = detailMatches && detailState.loading;
  const detailError = detailMatches ? detailState.error : "";
  const isOwner = Boolean(detail && detail.enterprise_id === selectedEnterpriseId);
  const currentOrganization = organizations.find((item) => item.enterprise_id === selectedEnterpriseId);
  const canWrite = ["owner", "admin", "editor"].includes(currentOrganization?.membership_role || "viewer");

  async function openGroup(groupId: string) {
    if (!selectedEnterpriseId) return;
    const enterpriseId = selectedEnterpriseId;
    setSelectedGroupId(groupId);
    setDetailState({
      enterpriseId, groupId, detail: null, participants: [], orders: [], error: "", loading: true,
    });
    try {
      const [group, orders] = await Promise.all([
        apiFetch<GroupDetail>(`workbench/group-productions/${groupId}?enterprise_id=${encodeURIComponent(enterpriseId)}`),
        apiFetch<{ items: OrderRow[] }>(`workbench/group-productions/${groupId}/orders?enterprise_id=${encodeURIComponent(enterpriseId)}`),
      ]);
      let participants: ParticipantRow[] = [];
      if (group.enterprise_id === enterpriseId) {
        try {
          const result = await apiFetch<{ items: ParticipantRow[] }>(
            `workbench/group-productions/${groupId}/participants?enterprise_id=${encodeURIComponent(enterpriseId)}`,
          );
          participants = result.items || [];
        } catch {
          participants = [];
        }
      }
      setDetailState((currentState) =>
        currentState.enterpriseId === enterpriseId && currentState.groupId === groupId
          ? { ...currentState, detail: group, participants, orders: orders.items || [], loading: false }
          : currentState,
      );
    } catch (reason) {
      setDetailState((currentState) =>
        currentState.enterpriseId === enterpriseId && currentState.groupId === groupId
          ? { ...currentState, error: apiErrorMessage(reason), loading: false }
          : currentState,
      );
    }
  }

  async function refreshSelected() {
    if (!selectedEnterpriseId) return;
    await loadGroups(selectedEnterpriseId);
    if (selectedGroupId) await openGroup(selectedGroupId);
  }

  async function runGroupAction(action: string) {
    if (!selectedGroupId || !selectedEnterpriseId) return;
    setBusy(true);
    try {
      await apiFetch(`workbench/group-productions/${selectedGroupId}/${action}?enterprise_id=${encodeURIComponent(selectedEnterpriseId)}`, { method: "POST" });
      await refreshSelected();
      message.success("拼单状态已更新");
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setBusy(false);
    }
  }

  async function openCreate() {
    if (!selectedEnterpriseId) return;
    const enterpriseId = selectedEnterpriseId;
    setCreateContextEnterpriseId(enterpriseId);
    setProductsState({ enterpriseId, items: [] });
    setSelectedProductId(undefined);
    setFactoryId(undefined);
    setModelId(undefined);
    setVariantId(undefined);
    setGroupTitle("");
    setTargetQuantity(null);
    setMinimumQuantity(null);
    setQuantityUnit("pieces");
    setCutoffAt(null);
    setDeliveryDate(null);
    setNotes("");
    setProductDetailState({ productId: null, detail: null });
    productDetailTracker.reset();
    setCreateOpen(true);
    setProductLoading(true);
    try {
      const result = await apiFetch<{ items: ProductOption[] }>(
        `workbench/products?enterprise_id=${encodeURIComponent(enterpriseId)}`,
      );
      setProductsState((currentState) => currentState.enterpriseId === enterpriseId ? { enterpriseId, items: result.items || [] } : currentState);
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setProductLoading(false);
    }
  }

  async function chooseProduct(productId: string) {
    productDetailTracker.select(productId);
    setSelectedProductId(productId);
    setFactoryId(undefined);
    setModelId(undefined);
    setVariantId(undefined);
    const product = products.find((item) => item.product_id === productId);
    setGroupTitle(product?.product_name || "");
    if (!selectedEnterpriseId) return;
    try {
      const result = await apiFetch<ProductDetail>(
        `workbench/products/${productId}?enterprise_id=${encodeURIComponent(selectedEnterpriseId)}`,
      );
      const nextState = productDetailTracker.resolve(productId, result);
      if (!nextState) return;
      setProductDetailState(nextState);
    } catch (reason) {
      if (!productDetailTracker.fail(productId)) return;
      setProductDetailState({ productId, detail: null });
      message.error(apiErrorMessage(reason));
    }
  }

  async function submitCreate() {
    if (!selectedEnterpriseId || createContextEnterpriseId !== selectedEnterpriseId || !selectedProductId || !factoryId || !groupTitle.trim() || !targetQuantity || !minimumQuantity) {
      message.warning("请填写产品、工厂、主题和数量要求");
      return;
    }
    setBusy(true);
    try {
      await apiFetch("workbench/group-productions", {
        method: "POST",
        body: JSON.stringify({
          enterprise_id: selectedEnterpriseId,
          factory_profile_id: factoryId,
          product_id: selectedProductId,
          model_id: modelId || null,
          variant_id: variantId || null,
          title: groupTitle.trim(),
          target_quantity: targetQuantity,
          minimum_quantity: minimumQuantity,
          quantity_unit: quantityUnit,
          visibility_scope: visibility,
          cutoff_at: cutoffAt,
          expected_delivery_date: deliveryDate,
          notes: notes.trim() || null,
        }),
      });
      setCreateOpen(false);
      setCreateContextEnterpriseId(null);
      setSelectedProductId(undefined);
      setProductDetailState({ productId: null, detail: null });
      productDetailTracker.reset();
      await loadGroups(selectedEnterpriseId);
      message.success("拼单草稿已创建");
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setBusy(false);
    }
  }

  function openJoin(group: GroupRow) {
    setJoinContextEnterpriseId(selectedEnterpriseId);
    setJoinGroup(group);
    setJoinQuantity(null);
    setJoinNote("");
    setJoinOpen(true);
  }

  async function submitJoin() {
    if (!joinGroup || !selectedEnterpriseId || joinContextEnterpriseId !== selectedEnterpriseId || !joinQuantity) return;
    setBusy(true);
    try {
      await apiFetch(
        `workbench/group-productions/${joinGroup.group_production_id}/participants?enterprise_id=${encodeURIComponent(selectedEnterpriseId)}`,
        {
          method: "POST",
          body: JSON.stringify({
            requested_quantity: joinQuantity,
            quantity_unit: joinGroup.quantity_unit,
            note: joinNote.trim() || null,
          }),
        },
      );
      setJoinOpen(false);
      setJoinContextEnterpriseId(null);
      await loadGroups(selectedEnterpriseId);
      await openGroup(joinGroup.group_production_id);
      message.success("参与意向已提交");
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setBusy(false);
    }
  }

  async function decideParticipant(participantId: string, decision: "confirm" | "reject") {
    if (!selectedGroupId || !selectedEnterpriseId) return;
    setBusy(true);
    try {
      await apiFetch(
        `workbench/group-productions/${selectedGroupId}/participants/${participantId}/${decision}?enterprise_id=${encodeURIComponent(selectedEnterpriseId)}`,
        { method: "POST" },
      );
      await refreshSelected();
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setBusy(false);
    }
  }

  async function createOrder(participant: ParticipantRow) {
    if (!selectedGroupId || !selectedEnterpriseId) return;
    setBusy(true);
    try {
      await apiFetch(
        `workbench/group-productions/${selectedGroupId}/participants/${participant.participant_id}/orders?enterprise_id=${encodeURIComponent(selectedEnterpriseId)}`,
        { method: "POST", body: JSON.stringify({ order_quantity: Number(participant.requested_quantity) }) },
      );
      await refreshSelected();
      message.success("订单记录已创建，等待买方确认");
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setBusy(false);
    }
  }

  async function orderAction(orderId: string, action: "confirm" | "cancel" | "complete") {
    if (!selectedGroupId || !selectedEnterpriseId) return;
    setBusy(true);
    try {
      await apiFetch(
        `workbench/group-productions/${selectedGroupId}/orders/${orderId}/${action}?enterprise_id=${encodeURIComponent(selectedEnterpriseId)}`,
        { method: "POST" },
      );
      await refreshSelected();
      message.success("订单状态已更新");
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setBusy(false);
    }
  }

  async function submitProgress() {
    if (!selectedGroupId || !selectedEnterpriseId || progressContextEnterpriseId !== selectedEnterpriseId) return;
    setBusy(true);
    try {
      await apiFetch(
        `workbench/group-productions/${selectedGroupId}/progress?enterprise_id=${encodeURIComponent(selectedEnterpriseId)}`,
        {
          method: "POST",
          body: JSON.stringify({
            progress_code: progressCode,
            quantity_completed: progressQuantity,
            quantity_unit: detail?.quantity_unit || null,
            note: progressNote.trim() || null,
          }),
        },
      );
      setProgressOpen(false);
      setProgressContextEnterpriseId(null);
      setProgressQuantity(null);
      setProgressNote("");
      await refreshSelected();
      message.success("生产进度已记录");
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setBusy(false);
    }
  }

  const selectedProduct = products.find((item) => item.product_id === selectedProductId);
  const selectedModel = productDetail?.models.find((item) => item.model_id === modelId);
  const columns: ColumnsType<GroupRow> = [
    { title: "拼单主题", dataIndex: "title", key: "title", render: (value: string, row) => <><strong>{value}</strong><div className="table-subtext">{row.product_name_snapshot}</div></> },
    { title: "已确认数量", dataIndex: "confirmed_quantity", key: "confirmed_quantity", render: (value, row) => `${value} / ${row.target_quantity} ${row.quantity_unit}` },
    { title: "状态", dataIndex: "status", key: "status", render: (value: string) => <Tag>{statusLabels[value] || value}</Tag> },
    { title: "可见范围", dataIndex: "visibility_scope", key: "visibility_scope", render: (value: string) => value === "platform" ? "平台可见" : "仅参与企业" },
    { title: "截止时间", dataIndex: "cutoff_at", key: "cutoff_at", render: (value?: string) => value ? new Date(value).toLocaleString() : "未设置" },
    { title: "我的意向", dataIndex: "my_participation_status", key: "my_participation_status", render: (value?: string | null) => value ? <Tag>{value}</Tag> : "—" },
  ];

  return (
    <>
      <div className="page-heading">
        <div>
          <Typography.Title level={2}>生产拼单</Typography.Title>
          <Typography.Paragraph>发起同款产品拼单、提交参与意向，并跟踪订单与企业申报的生产进度。</Typography.Paragraph>
        </div>
        {canWrite && <Button type="primary" onClick={() => void openCreate()}>发起拼单</Button>}
      </div>
      {error && <Alert className="page-error" type="error" showIcon message={error} />}
      <div className="content-panel">
        <div className="panel-toolbar"><strong>拼单列表</strong><span className="page-note">共 {items.length} 项 · 点击查看详情</span></div>
        <Table rowKey="group_production_id" columns={columns} dataSource={items} loading={loading} pagination={{ pageSize: 10 }} scroll={{ x: 1050 }}
          onRow={(record) => ({ onClick: () => void openGroup(record.group_production_id), style: { cursor: "pointer" } })} />
      </div>

      <Modal title="发起生产拼单" open={createOpen && createContextEnterpriseId === selectedEnterpriseId} onCancel={() => { setCreateOpen(false); setCreateContextEnterpriseId(null); }} onOk={() => void submitCreate()} confirmLoading={busy} width={680} okText="创建草稿">
        <div className="invite-field">
          <Typography.Text strong>选择产品</Typography.Text>
          <Select
            showSearch optionFilterProp="label" loading={productLoading} value={selectedProductId}
            placeholder="选择企业产品目录中的产品" options={products.map((item) => ({ value: item.product_id, label: item.product_name }))}
            onChange={(value) => void chooseProduct(value)}
          />
        </div>
        <div className="invite-field">
          <Typography.Text strong>实际生产工厂</Typography.Text>
          <Select
            value={factoryId} placeholder="选择该产品已关联的工厂"
            options={(selectedProduct?.factories || []).map((item) => ({ value: item.factory_id, label: item.factory_name }))}
            onChange={setFactoryId} disabled={!selectedProduct}
          />
        </div>
        <div className="invite-field">
          <Typography.Text strong>拼单主题</Typography.Text>
          <Input value={groupTitle} onChange={(event) => setGroupTitle(event.target.value)} maxLength={240} />
        </div>
        <div className="form-grid-two">
          <div className="invite-field">
            <Typography.Text strong>型号</Typography.Text>
            <Select allowClear value={modelId} placeholder="可选" options={(productDetail?.models || []).map((item) => ({ value: item.model_id, label: [item.model_code, item.model_name].filter(Boolean).join(" · ") }))} onChange={(value) => { setModelId(value); setVariantId(undefined); }} />
          </div>
          <div className="invite-field">
            <Typography.Text strong>规格</Typography.Text>
            <Select allowClear value={variantId} placeholder="可选" disabled={!modelId} options={(selectedModel?.variants || []).map((item) => ({ value: item.variant_id, label: [item.variant_code, item.variant_name].filter(Boolean).join(" · ") }))} onChange={setVariantId} />
          </div>
          <div className="invite-field">
            <Typography.Text strong>目标数量</Typography.Text>
            <InputNumber min={0.000001} style={{ width: "100%" }} value={targetQuantity} onChange={setTargetQuantity} />
          </div>
          <div className="invite-field">
            <Typography.Text strong>最低成团数量</Typography.Text>
            <InputNumber min={0.000001} style={{ width: "100%" }} value={minimumQuantity} onChange={setMinimumQuantity} />
          </div>
          <div className="invite-field">
            <Typography.Text strong>数量单位</Typography.Text>
            <Input value={quantityUnit} onChange={(event) => setQuantityUnit(event.target.value)} maxLength={48} />
          </div>
          <div className="invite-field">
            <Typography.Text strong>可见范围</Typography.Text>
            <Select value={visibility} onChange={setVisibility} options={[{ value: "platform", label: "平台可见" }, { value: "private", label: "仅企业可见" }]} />
          </div>
          <div className="invite-field">
            <Typography.Text strong>报名截止时间</Typography.Text>
            <DatePicker showTime style={{ width: "100%" }} onChange={(value) => setCutoffAt(value ? value.toDate().toISOString() : null)} />
          </div>
          <div className="invite-field">
            <Typography.Text strong>预计交期</Typography.Text>
            <DatePicker style={{ width: "100%" }} onChange={(value) => setDeliveryDate(value ? value.format("YYYY-MM-DD") : null)} />
          </div>
        </div>
        <div className="invite-field">
          <Typography.Text strong>补充说明</Typography.Text>
          <Input.TextArea rows={3} value={notes} onChange={(event) => setNotes(event.target.value)} maxLength={2000} />
        </div>
        <Typography.Paragraph className="page-note">拼单创建后先保存为草稿；发布后才会进入平台可见的开放参与列表。参与意向不是订单，订单需另行确认。</Typography.Paragraph>
      </Modal>

      <Modal title="提交参与意向" open={joinOpen && joinContextEnterpriseId === selectedEnterpriseId} onCancel={() => { setJoinOpen(false); setJoinContextEnterpriseId(null); }} onOk={() => void submitJoin()} confirmLoading={busy} okText="提交意向">
        <Typography.Paragraph>{joinGroup?.title}</Typography.Paragraph>
        <div className="invite-field">
          <Typography.Text strong>意向数量（{joinGroup?.quantity_unit}）</Typography.Text>
          <InputNumber min={0.000001} style={{ width: "100%" }} value={joinQuantity} onChange={setJoinQuantity} />
        </div>
        <div className="invite-field">
          <Typography.Text strong>备注</Typography.Text>
          <Input.TextArea rows={3} value={joinNote} onChange={(event) => setJoinNote(event.target.value)} maxLength={1000} />
        </div>
      </Modal>

      <Modal title="记录生产进度" open={progressOpen && progressContextEnterpriseId === selectedEnterpriseId} onCancel={() => { setProgressOpen(false); setProgressContextEnterpriseId(null); }} onOk={() => void submitProgress()} confirmLoading={busy} okText="保存进度">
        <div className="invite-field">
          <Typography.Text strong>进度阶段</Typography.Text>
          <Select style={{ width: "100%" }} value={progressCode} options={progressOptions} onChange={setProgressCode} />
        </div>
        <div className="invite-field">
          <Typography.Text strong>已完成数量（可选）</Typography.Text>
          <InputNumber min={0} style={{ width: "100%" }} value={progressQuantity} onChange={setProgressQuantity} />
        </div>
        <div className="invite-field">
          <Typography.Text strong>进度说明</Typography.Text>
          <Input.TextArea rows={3} value={progressNote} onChange={(event) => setProgressNote(event.target.value)} maxLength={2000} />
        </div>
      </Modal>

      <Drawer
        title={detail?.title || "拼单详情"}
        open={Boolean(selectedGroupId && detailState.enterpriseId === selectedEnterpriseId)}
        onClose={() => setSelectedGroupId(null)}
        width={760}
      >
        {detailLoading ? <Spin /> : detailError ? <Alert type="error" showIcon message={detailError} /> : detail ? (
          <Space direction="vertical" size={20} style={{ width: "100%" }}>
            <Descriptions size="small" bordered column={1} items={[
              { key: "product", label: "产品", children: detail.product_name_snapshot },
              { key: "status", label: "状态", children: <Tag>{statusLabels[detail.status] || detail.status}</Tag> },
              { key: "quantity", label: "目标数量", children: `${detail.target_quantity} ${detail.quantity_unit}（最低 ${detail.minimum_quantity}）` },
              { key: "confirmed", label: "已确认意向", children: detail.confirmed_quantity ?? "0" },
              { key: "cutoff", label: "截止时间", children: detail.cutoff_at ? new Date(detail.cutoff_at).toLocaleString() : "未设置" },
              { key: "delivery", label: "预计交期", children: detail.expected_delivery_date || "未设置" },
            ]} />
            <Space wrap>
              {isOwner && canWrite && detail.status === "draft" && <Button type="primary" loading={busy} onClick={() => void runGroupAction("publish")}>发布拼单</Button>}
              {isOwner && canWrite && detail.status === "target_reached" && <Button type="primary" loading={busy} onClick={() => void runGroupAction("confirm")}>确认成团</Button>}
              {isOwner && canWrite && detail.status === "confirmed" && <Button type="primary" loading={busy} onClick={() => void runGroupAction("start-production")}>开始生产</Button>}
              {isOwner && canWrite && detail.status === "in_production" && <Button type="primary" loading={busy} onClick={() => void runGroupAction("complete")}>标记拼单完成</Button>}
              {isOwner && canWrite && ["draft", "open", "target_reached", "confirmed"].includes(detail.status) && <Button danger loading={busy} onClick={() => void runGroupAction("cancel")}>取消拼单</Button>}
              {!isOwner && canWrite && detail.status === "open" && !detail.my_participation && <Button type="primary" onClick={() => openJoin(detail)}>提交参与意向</Button>}
              {!isOwner && canWrite && detail.my_participation?.status === "pending" && <Button danger loading={busy} onClick={() => void runGroupAction(`participants/${detail.my_participation?.participant_id}/withdraw`)}>撤回意向</Button>}
              {isOwner && canWrite && ["confirmed", "in_production", "completed"].includes(detail.status) && <Button onClick={() => { setProgressContextEnterpriseId(selectedEnterpriseId); setProgressOpen(true); }}>记录生产进度</Button>}
            </Space>
            {isOwner && canWrite && (
              <section>
                <Typography.Title level={5}>参与企业意向</Typography.Title>
                <List
                  dataSource={detailState.participants}
                  locale={{ emptyText: "暂无参与意向" }}
                  renderItem={(participant) => (
                    <List.Item
                      actions={[
                        ...(participant.status === "pending" ? [
                          <Button key="confirm" type="link" loading={busy} onClick={() => void decideParticipant(participant.participant_id, "confirm")}>确认</Button>,
                          <Button key="reject" type="link" danger loading={busy} onClick={() => void decideParticipant(participant.participant_id, "reject")}>拒绝</Button>,
                        ] : []),
                        ...(participant.status === "confirmed" && ["target_reached", "confirmed"].includes(detail.status) && !detailState.orders.some((order) => order.participant_id === participant.participant_id)
                          ? [<Button key="order" type="link" loading={busy} onClick={() => void createOrder(participant)}>创建订单</Button>]
                          : []),
                      ]}
                    >
                      <List.Item.Meta
                        title={<Space><strong>{participant.buyer_enterprise_name}</strong><Tag>{participant.status}</Tag></Space>}
                        description={`${participant.requested_quantity} ${participant.quantity_unit}${participant.note ? " · " + participant.note : ""}`}
                      />
                    </List.Item>
                  )}
                />
              </section>
            )}
            <section>
              <Typography.Title level={5}>订单记录</Typography.Title>
              <List
                dataSource={detailState.orders}
                locale={{ emptyText: "尚无独立订单记录" }}
                renderItem={(order) => (
                  <List.Item
                    actions={[
                      ...(canWrite && order.order_status === "pending_confirmation" && order.buyer_enterprise_id === selectedEnterpriseId ? [
                        <Button key="confirm" type="link" loading={busy} onClick={() => void orderAction(order.order_id, "confirm")}>确认订单</Button>,
                        <Button key="cancel" type="link" danger loading={busy} onClick={() => void orderAction(order.order_id, "cancel")}>取消</Button>,
                      ] : []),
                      ...(isOwner && canWrite && order.order_status === "pending_confirmation" ? [
                        <Button key="cancel-by-owner" type="link" danger loading={busy} onClick={() => void orderAction(order.order_id, "cancel")}>撤销待确认订单</Button>,
                      ] : []),
                      ...(isOwner && canWrite && order.order_status === "confirmed" && ["in_production", "completed"].includes(detail.status)
                        ? [<Button key="complete" type="link" loading={busy} onClick={() => void orderAction(order.order_id, "complete")}>标记订单完成</Button>]
                        : []),
                    ]}
                  >
                    <List.Item.Meta title={<Space><strong>{order.order_quantity} {order.quantity_unit}</strong><Tag>{order.order_status}</Tag></Space>} description={`订单号：${order.order_id}`} />
                  </List.Item>
                )}
              />
            </section>
            <section>
              <Typography.Title level={5}>生产进度记录</Typography.Title>
              <List
                dataSource={detail.progress || []}
                locale={{ emptyText: "暂无生产进度记录" }}
                renderItem={(item) => <List.Item><List.Item.Meta title={<strong>{progressOptions.find((option) => option.value === item.progress_code)?.label || item.progress_code}</strong>} description={<>{item.quantity_completed != null ? `${item.quantity_completed} ${item.quantity_unit || detail.quantity_unit} · ` : ""}{item.note || ""}<div className="table-subtext">{new Date(item.created_at).toLocaleString()}</div></>} /></List.Item>}
              />
              <Typography.Paragraph className="page-note">生产进度由企业自行填报，不代表平台或第三方认证、检验或履约担保。</Typography.Paragraph>
            </section>
          </Space>
        ) : null}
      </Drawer>
    </>
  );
}
