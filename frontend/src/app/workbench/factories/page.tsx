"use client";

import { Alert, App as AntApp, Button, Descriptions, Drawer, Input, List, Modal, Popconfirm, Select, Space, Spin, Table, Tag, Typography } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useEffect, useState } from "react";
import { apiErrorMessage, apiFetch } from "@/lib/api";
import { useAuth } from "@/components/auth-provider";

interface Facility {
  facility_id: string;
  facility_name: string | null;
  facility_kind: string;
  city?: string | null;
  admin_area_1?: string | null;
  admin_area_2?: string | null;
  country_code: string;
  address_line?: string | null;
  postal_code?: string | null;
  production_status: string;
  relation_type?: string;
  record_status?: string;
  updated_at?: string | null;
}
interface ProductOption { product_id: string; product_name: string; factories: { factory_id: string }[]; }
interface FactoryDraft {
  profile_name: string; profile_description: string; relation_type: string; facility_name: string;
  facility_kind: string; country_code: string; admin_area_1: string; city: string; admin_area_2: string;
  address_line: string; postal_code: string; production_status: string; facility_relation_type: string;
}
interface FactoryProfileDraft {
  profile_name: string; profile_description: string; profile_status: string;
}
interface FacilityDraft {
  facility_name: string; facility_kind: string; country_code: string; admin_area_1: string; city: string;
  admin_area_2: string; address_line: string; postal_code: string; production_status: string; facility_relation_type: string;
}
interface EquipmentDraft {
  equipment_category: string; equipment_name: string; brand: string; model: string; quantity: string;
  equipment_source: string; equipment_status: string; facility_id?: string; notes: string;
}
interface CapacityDraft {
  product_id?: string; capacity_type: string; quantity: string; quantity_unit: string;
  period_type: string; period_start: string; period_end: string; statistic_date: string;
}
interface CapabilityItem {
  capability_code: string;
  note?: string | null;
  updated_at?: string | null;
  declaring_enterprise_id?: string;
  declaring_enterprise_name?: string | null;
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
  updated_at?: string | null;
}
interface EquipmentRow {
  equipment_id: string;
  facility_id?: string | null;
  equipment_category: string;
  equipment_name: string;
  brand?: string | null;
  model?: string | null;
  quantity: number;
  equipment_source: string;
  equipment_status: string;
  notes?: string | null;
  record_status?: string;
  updated_at?: string | null;
  archived_at?: string | null;
}
interface CapacityRow {
  capacity_record_id: string;
  product_id?: string | null;
  product_name?: string | null;
  capacity_type: string;
  quantity: string | number;
  quantity_unit: string;
  period_type: string;
  period_start?: string | null;
  period_end?: string | null;
  statistic_date: string;
  record_status?: string;
  updated_at?: string | null;
  archived_at?: string | null;
}
interface FactoryDetail {
  factory_id: string;
  profile_name: string;
  profile_description?: string | null;
  profile_status: string;
  relation_type: string;
  updated_at?: string | null;
  facilities: Facility[];
}
interface FactoryState {
  enterpriseId: string | null;
  items: FactoryRow[];
  error: string;
}

const FACTORY_STATUS_OPTIONS = [
  { value: "active", label: "正常" },
  { value: "inactive", label: "停用" },
  { value: "under_review", label: "审核中" },
  { value: "disputed", label: "有争议" },
];

const FACILITY_KIND_OPTIONS = [
  { value: "factory", label: "工厂" },
  { value: "office", label: "办公室" },
  { value: "r_and_d", label: "研发中心" },
  { value: "warehouse", label: "仓库" },
  { value: "mixed", label: "综合场所" },
  { value: "other", label: "其他" },
];

const PRODUCTION_STATUS_OPTIONS = [
  { value: "operating", label: "正常生产" },
  { value: "temporarily_stopped", label: "暂时停产" },
  { value: "under_construction", label: "建设中" },
  { value: "closed", label: "已关闭" },
  { value: "unknown", label: "未知" },
];

const FACILITY_RELATION_OPTIONS = [
  { value: "production_site", label: "生产场所" },
  { value: "branch", label: "分支机构" },
  { value: "workshop", label: "车间" },
  { value: "shared_site", label: "共享场地" },
  { value: "other", label: "其他" },
];

const CAPABILITY_CODE_OPTIONS = [
  { value: "oem", label: "OEM 代工" },
  { value: "odm", label: "ODM 设计" },
];

function emptyFacilityDraft(): FacilityDraft {
  return {
    facility_name: "", facility_kind: "factory", country_code: "CN", admin_area_1: "", city: "",
    admin_area_2: "", address_line: "", postal_code: "", production_status: "unknown", facility_relation_type: "production_site",
  };
}

export default function FactoriesPage() {
  const { selectedEnterpriseId, organizations } = useAuth();
  const { message } = AntApp.useApp();
  const [state, setState] = useState<FactoryState>({ enterpriseId: null, items: [], error: "" });
  const [selectedFactory, setSelectedFactory] = useState<{ enterpriseId: string; factoryId: string } | null>(null);
  const [createFactoryOpen, setCreateFactoryOpen] = useState(false);
  const [factoryContextEnterpriseId, setFactoryContextEnterpriseId] = useState<string | null>(null);
  const [factoryBusy, setFactoryBusy] = useState(false);
  const [factoryDraft, setFactoryDraft] = useState<FactoryDraft>({
    profile_name: "", profile_description: "", relation_type: "owner", facility_name: "",
    facility_kind: "factory", country_code: "CN", admin_area_1: "", city: "", admin_area_2: "",
    address_line: "", postal_code: "", production_status: "unknown", facility_relation_type: "production_site",
  });
  const [equipmentOpen, setEquipmentOpen] = useState(false);
  const [editingEquipmentId, setEditingEquipmentId] = useState<string | null>(null);
  const [equipmentContextEnterpriseId, setEquipmentContextEnterpriseId] = useState<string | null>(null);
  const [equipmentBusy, setEquipmentBusy] = useState(false);
  const [equipmentDraft, setEquipmentDraft] = useState<EquipmentDraft>({
    equipment_category: "", equipment_name: "", brand: "", model: "", quantity: "1",
    equipment_source: "unknown", equipment_status: "unknown", notes: "",
  });
  const [capacityOpen, setCapacityOpen] = useState(false);
  const [editingCapacityId, setEditingCapacityId] = useState<string | null>(null);
  const [capacityContextEnterpriseId, setCapacityContextEnterpriseId] = useState<string | null>(null);
  const [capacityContextFactoryId, setCapacityContextFactoryId] = useState<string | null>(null);
  const [capacityBusy, setCapacityBusy] = useState(false);
  const [capacityProducts, setCapacityProducts] = useState<ProductOption[]>([]);
  const [capacityDraft, setCapacityDraft] = useState<CapacityDraft>({
    capacity_type: "normal", quantity: "", quantity_unit: "件", period_type: "month",
    period_start: "", period_end: "", statistic_date: new Date().toISOString().slice(0, 10),
  });
  const [detailState, setDetailState] = useState<{
    enterpriseId: string | null;
    factoryId: string | null;
    detail: FactoryDetail | null;
    equipment: EquipmentRow[];
    capacity: CapacityRow[];
    loading: boolean;
    error: string;
  }>({ enterpriseId: null, factoryId: null, detail: null, equipment: [], capacity: [], loading: false, error: "" });

  // 工厂档案编辑 / 归档（仅 owner 关系可写，后端 403/404 兜底）
  const [factoryEditOpen, setFactoryEditOpen] = useState(false);
  const [factoryEditBusy, setFactoryEditBusy] = useState(false);
  const [factoryProfileDraft, setFactoryProfileDraft] = useState<FactoryProfileDraft>({
    profile_name: "", profile_description: "", profile_status: "active",
  });
  const [factoryExpectedUpdatedAt, setFactoryExpectedUpdatedAt] = useState<string | null>(null);

  // 场所（多厂区）新增 / 编辑 / 归档
  const [facilityOpen, setFacilityOpen] = useState(false);
  const [editingFacilityId, setEditingFacilityId] = useState<string | null>(null);
  const [facilityBusy, setFacilityBusy] = useState(false);
  const [facilityDraft, setFacilityDraft] = useState<FacilityDraft>(emptyFacilityDraft());
  const [facilityExpectedUpdatedAt, setFacilityExpectedUpdatedAt] = useState<string | null>(null);

  // OEM/ODM 能力声明
  const [capabilityItems, setCapabilityItems] = useState<CapabilityItem[]>([]);
  const [capabilityBusy, setCapabilityBusy] = useState(false);
  const [capabilityNote, setCapabilityNote] = useState("");
  const [capabilitySelected, setCapabilitySelected] = useState<string[]>([]);

  // 设备 / 产能编辑时记录的乐观锁时间戳
  const [equipmentExpectedUpdatedAt, setEquipmentExpectedUpdatedAt] = useState<string | null>(null);
  const [capacityExpectedUpdatedAt, setCapacityExpectedUpdatedAt] = useState<string | null>(null);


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

  const organization = organizations.find((item) => item.enterprise_id === selectedEnterpriseId);
  const canWrite = ["owner", "admin", "editor"].includes(organization?.membership_role || "viewer");
  const detailRelation = detailState.detail?.relation_type;
  const canEditFactory = canWrite && detailRelation === "owner";
  const canWriteCapability = canWrite && ["owner", "operator", "authorized_manager"].includes(detailRelation || "");

  async function loadFactories(enterpriseId: string) {
    const data = await apiFetch<{ items: FactoryRow[] }>(`workbench/factories?enterprise_id=${encodeURIComponent(enterpriseId)}`);
    setState({ enterpriseId, items: data.items || [], error: "" });
  }

  function updateFactoryDraft(patch: Partial<FactoryDraft>) {
    setFactoryDraft((current) => ({ ...current, ...patch }));
  }

  async function createFactory() {
    if (!selectedEnterpriseId || factoryContextEnterpriseId !== selectedEnterpriseId || !factoryDraft.profile_name.trim() || !factoryDraft.city.trim() || !factoryDraft.address_line.trim()) {
      message.warning("请填写工厂名称、城市和详细地址");
      return;
    }
    setFactoryBusy(true);
    try {
      const result = await apiFetch<{ factory_id: string }>("workbench/factories", {
        method: "POST",
        body: JSON.stringify({
          enterprise_id: selectedEnterpriseId,
          ...factoryDraft,
          profile_name: factoryDraft.profile_name.trim(),
          profile_description: factoryDraft.profile_description.trim() || null,
          facility_name: factoryDraft.facility_name.trim() || null,
          admin_area_1: factoryDraft.admin_area_1.trim() || null,
          admin_area_2: factoryDraft.admin_area_2.trim() || null,
          postal_code: factoryDraft.postal_code.trim() || null,
        }),
      });
      setCreateFactoryOpen(false);
      setFactoryContextEnterpriseId(null);
      await loadFactories(selectedEnterpriseId);
      await openFactory(result.factory_id);
      message.success("工厂档案已创建");
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setFactoryBusy(false);
    }
  }

  function openEquipmentCreate() {
    setEditingEquipmentId(null);
    setEquipmentDraft({
      equipment_category: "", equipment_name: "", brand: "", model: "", quantity: "1",
      equipment_source: "unknown", equipment_status: "unknown", facility_id: undefined, notes: "",
    });
    setEquipmentContextEnterpriseId(selectedEnterpriseId);
    setEquipmentOpen(true);
  }

  function openEquipmentEdit(row: EquipmentRow) {
    if (!selectedEnterpriseId || !selectedFactory || selectedFactory.enterpriseId !== selectedEnterpriseId) return;
    setEditingEquipmentId(row.equipment_id);
    setEquipmentExpectedUpdatedAt(row.updated_at || null);
    setEquipmentDraft({
      equipment_category: row.equipment_category,
      equipment_name: row.equipment_name,
      brand: row.brand || "",
      model: row.model || "",
      quantity: String(row.quantity),
      equipment_source: row.equipment_source,
      equipment_status: row.equipment_status,
      facility_id: row.facility_id || undefined,
      notes: row.notes || "",
    });
    setEquipmentContextEnterpriseId(selectedEnterpriseId);
    setEquipmentOpen(true);
  }

  async function saveEquipment() {
    if (!selectedEnterpriseId || equipmentContextEnterpriseId !== selectedEnterpriseId || !selectedFactory || selectedFactory.enterpriseId !== selectedEnterpriseId
      || !equipmentDraft.equipment_category.trim() || !equipmentDraft.equipment_name.trim()
      || !equipmentDraft.quantity.trim() || Number(equipmentDraft.quantity) <= 0) {
      message.warning("请填写设备类别、设备名称和大于零的数量");
      return;
    }
    setEquipmentBusy(true);
    try {
      await apiFetch(`workbench/factories/${selectedFactory.factoryId}/equipment${editingEquipmentId ? `/${editingEquipmentId}` : ""}`, {
        method: editingEquipmentId ? "PUT" : "POST",
        body: JSON.stringify({
          enterprise_id: selectedEnterpriseId,
          ...equipmentDraft,
          equipment_category: equipmentDraft.equipment_category.trim(),
          equipment_name: equipmentDraft.equipment_name.trim(),
          brand: equipmentDraft.brand.trim() || null,
          model: equipmentDraft.model.trim() || null,
          quantity: equipmentDraft.quantity,
          facility_id: equipmentDraft.facility_id || null,
          notes: equipmentDraft.notes.trim() || null,
          ...(editingEquipmentId ? { expected_updated_at: equipmentExpectedUpdatedAt } : {}),
        }),
      });
      setEquipmentOpen(false);
      setEquipmentContextEnterpriseId(null);
      setEquipmentExpectedUpdatedAt(null);
      await openFactory(selectedFactory.factoryId);
      await loadFactories(selectedEnterpriseId);
      setEditingEquipmentId(null);
      message.success(editingEquipmentId ? "设备资料已更新" : "设备登记已保存");
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setEquipmentBusy(false);
    }
  }

  async function archiveEquipment(row: EquipmentRow) {
    if (!selectedEnterpriseId || !selectedFactory || selectedFactory.enterpriseId !== selectedEnterpriseId) return;
    setEquipmentBusy(true);
    try {
      await apiFetch(`workbench/factories/${selectedFactory.factoryId}/equipment/${row.equipment_id}/archive`, {
        method: "POST",
        body: JSON.stringify({
          enterprise_id: selectedEnterpriseId,
          expected_updated_at: row.updated_at || null,
        }),
      });
      await openFactory(selectedFactory.factoryId);
      await loadFactories(selectedEnterpriseId);
      message.success("设备资料已归档");
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setEquipmentBusy(false);
    }
  }

  async function loadCapacityProducts(enterpriseId: string, factoryId: string) {
    const result = await apiFetch<{ items: ProductOption[] }>(`workbench/products?enterprise_id=${encodeURIComponent(enterpriseId)}`);
    setCapacityProducts((result.items || []).filter((item) => item.factories?.some((factory) => factory.factory_id === factoryId)));
  }

  async function openCapacityCreate() {
    if (!selectedEnterpriseId || !selectedFactory || selectedFactory.enterpriseId !== selectedEnterpriseId) return;
    setEditingCapacityId(null);
    setCapacityDraft({
      capacity_type: "normal", quantity: "", quantity_unit: "件", period_type: "month",
      period_start: "", period_end: "", statistic_date: new Date().toISOString().slice(0, 10),
    });
    setCapacityContextEnterpriseId(selectedEnterpriseId);
    setCapacityContextFactoryId(selectedFactory.factoryId);
    setCapacityProducts([]);
    setCapacityOpen(true);
    try {
      await loadCapacityProducts(selectedEnterpriseId, selectedFactory.factoryId);
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    }
  }

  async function openCapacityEdit(row: CapacityRow) {
    if (!selectedEnterpriseId || !selectedFactory || selectedFactory.enterpriseId !== selectedEnterpriseId) return;
    setEditingCapacityId(row.capacity_record_id);
    setCapacityExpectedUpdatedAt(row.updated_at || null);
    setCapacityDraft({
      product_id: row.product_id || undefined,
      capacity_type: row.capacity_type,
      quantity: String(row.quantity),
      quantity_unit: row.quantity_unit,
      period_type: row.period_type,
      period_start: row.period_start?.slice(0, 10) || "",
      period_end: row.period_end?.slice(0, 10) || "",
      statistic_date: row.statistic_date?.slice(0, 10) || "",
    });
    setCapacityContextEnterpriseId(selectedEnterpriseId);
    setCapacityContextFactoryId(selectedFactory.factoryId);
    setCapacityProducts([]);
    setCapacityOpen(true);
    try {
      await loadCapacityProducts(selectedEnterpriseId, selectedFactory.factoryId);
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    }
  }

  async function saveCapacity() {
    if (!selectedEnterpriseId || capacityContextEnterpriseId !== selectedEnterpriseId || capacityContextFactoryId !== selectedFactory?.factoryId || !selectedFactory || selectedFactory.enterpriseId !== selectedEnterpriseId
      || !capacityDraft.quantity.trim() || Number(capacityDraft.quantity) < 0 || !capacityDraft.quantity_unit.trim()
      || !capacityDraft.statistic_date) {
      message.warning("请填写产能数量、单位和统计日期");
      return;
    }
    if (capacityDraft.period_start && capacityDraft.period_end && capacityDraft.period_end < capacityDraft.period_start) {
      message.warning("周期结束日期不能早于开始日期");
      return;
    }
    setCapacityBusy(true);
    try {
      await apiFetch(`workbench/factories/${selectedFactory.factoryId}/capacity${editingCapacityId ? `/${editingCapacityId}` : ""}`, {
        method: editingCapacityId ? "PUT" : "POST",
        body: JSON.stringify({
          enterprise_id: selectedEnterpriseId,
          product_id: capacityDraft.product_id || null,
          capacity_type: capacityDraft.capacity_type,
          quantity: capacityDraft.quantity,
          quantity_unit: capacityDraft.quantity_unit.trim(),
          period_type: capacityDraft.period_type,
          period_start: capacityDraft.period_start || null,
          period_end: capacityDraft.period_end || null,
          statistic_date: capacityDraft.statistic_date,
          ...(editingCapacityId ? { expected_updated_at: capacityExpectedUpdatedAt } : {}),
        }),
      });
      setCapacityOpen(false);
      setCapacityContextEnterpriseId(null);
      setCapacityContextFactoryId(null);
      setCapacityExpectedUpdatedAt(null);
      await openFactory(selectedFactory.factoryId);
      await loadFactories(selectedEnterpriseId);
      setEditingCapacityId(null);
      message.success(editingCapacityId ? "产能记录已更新" : "产能记录已保存");
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setCapacityBusy(false);
    }
  }

  async function archiveCapacity(row: CapacityRow) {
    if (!selectedEnterpriseId || !selectedFactory || selectedFactory.enterpriseId !== selectedEnterpriseId) return;
    setCapacityBusy(true);
    try {
      await apiFetch(`workbench/factories/${selectedFactory.factoryId}/capacity/${row.capacity_record_id}/archive`, {
        method: "POST",
        body: JSON.stringify({
          enterprise_id: selectedEnterpriseId,
          expected_updated_at: row.updated_at || null,
        }),
      });
      await openFactory(selectedFactory.factoryId);
      await loadFactories(selectedEnterpriseId);
      message.success("产能记录已归档");
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setCapacityBusy(false);
    }
  }

  async function openFactory(factoryId: string) {
    if (!selectedEnterpriseId) return;
    const enterpriseId = selectedEnterpriseId;
    setSelectedFactory({ enterpriseId, factoryId });
    setDetailState({ enterpriseId, factoryId, detail: null, equipment: [], capacity: [], loading: true, error: "" });
    setCapabilityItems([]);
    setCapabilitySelected([]);
    setCapabilityNote("");
    try {
      const [detail, equipment, capacity, capabilities] = await Promise.all([
        apiFetch<FactoryDetail>(`workbench/factories/${factoryId}?enterprise_id=${encodeURIComponent(enterpriseId)}`),
        apiFetch<{ items: EquipmentRow[] }>(`workbench/factories/${factoryId}/equipment?enterprise_id=${encodeURIComponent(enterpriseId)}`),
        apiFetch<{ items: CapacityRow[] }>(`workbench/factories/${factoryId}/capacity?enterprise_id=${encodeURIComponent(enterpriseId)}`),
        apiFetch<{ items: CapabilityItem[] }>(`workbench/factories/${factoryId}/capabilities?enterprise_id=${encodeURIComponent(enterpriseId)}`),
      ]);
      const owned = (capabilities.items || []).filter((item) => item.declaring_enterprise_id === enterpriseId);
      setCapabilityItems(capabilities.items || []);
      setCapabilitySelected(owned.map((item) => item.capability_code));
      setCapabilityNote(owned[0]?.note || "");
      setDetailState((current) => current.enterpriseId === enterpriseId && current.factoryId === factoryId
        ? { ...current, detail, equipment: equipment.items || [], capacity: capacity.items || [], loading: false }
        : current);
    } catch (reason) {
      setDetailState((current) => current.enterpriseId === enterpriseId && current.factoryId === factoryId
        ? { ...current, error: apiErrorMessage(reason), loading: false }
        : current);
    }
  }

  useEffect(() => {
    if (!selectedEnterpriseId) return;
    const factoryId = new URLSearchParams(window.location.search).get("factory_id");
    if (factoryId) void openFactory(factoryId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedEnterpriseId]);

  function openFactoryEdit() {
    if (!detail) return;
    setFactoryProfileDraft({
      profile_name: detail.profile_name,
      profile_description: detail.profile_description || "",
      profile_status: detail.profile_status,
    });
    setFactoryExpectedUpdatedAt(detail.updated_at || null);
    setFactoryEditOpen(true);
  }

  async function saveFactoryEdit() {
    if (!selectedEnterpriseId || !selectedFactory || selectedFactory.enterpriseId !== selectedEnterpriseId) return;
    if (!factoryProfileDraft.profile_name.trim()) {
      message.warning("请填写工厂名称");
      return;
    }
    setFactoryEditBusy(true);
    try {
      await apiFetch(`workbench/factories/${selectedFactory.factoryId}`, {
        method: "PUT",
        body: JSON.stringify({
          enterprise_id: selectedEnterpriseId,
          profile_name: factoryProfileDraft.profile_name.trim(),
          profile_description: factoryProfileDraft.profile_description.trim() || null,
          profile_status: factoryProfileDraft.profile_status,
          expected_updated_at: factoryExpectedUpdatedAt,
        }),
      });
      setFactoryEditOpen(false);
      setFactoryExpectedUpdatedAt(null);
      await openFactory(selectedFactory.factoryId);
      await loadFactories(selectedEnterpriseId);
      message.success("工厂资料已更新");
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setFactoryEditBusy(false);
    }
  }

  async function archiveFactory() {
    if (!selectedEnterpriseId || !selectedFactory || selectedFactory.enterpriseId !== selectedEnterpriseId) return;
    setFactoryEditBusy(true);
    try {
      await apiFetch(`workbench/factories/${selectedFactory.factoryId}/archive`, {
        method: "POST",
        body: JSON.stringify({
          enterprise_id: selectedEnterpriseId,
          expected_updated_at: detail?.updated_at || null,
        }),
      });
      setSelectedFactory(null);
      await loadFactories(selectedEnterpriseId);
      message.success("工厂已归档");
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setFactoryEditBusy(false);
    }
  }

  function openFacilityCreate() {
    setEditingFacilityId(null);
    setFacilityExpectedUpdatedAt(null);
    setFacilityDraft(emptyFacilityDraft());
    setFacilityOpen(true);
  }

  function openFacilityEdit(row: Facility) {
    setEditingFacilityId(row.facility_id);
    setFacilityExpectedUpdatedAt(row.updated_at || null);
    setFacilityDraft({
      facility_name: row.facility_name || "",
      facility_kind: row.facility_kind,
      country_code: row.country_code,
      admin_area_1: row.admin_area_1 || "",
      city: row.city || "",
      admin_area_2: row.admin_area_2 || "",
      address_line: row.address_line || "",
      postal_code: row.postal_code || "",
      production_status: row.production_status,
      facility_relation_type: row.relation_type || "production_site",
    });
    setFacilityOpen(true);
  }

  async function saveFacility() {
    if (!selectedEnterpriseId || !selectedFactory || selectedFactory.enterpriseId !== selectedEnterpriseId) return;
    if (!facilityDraft.city.trim() || !facilityDraft.address_line.trim()) {
      message.warning("请填写城市和详细地址");
      return;
    }
    setFacilityBusy(true);
    try {
      const path = editingFacilityId
        ? `workbench/factories/${selectedFactory.factoryId}/facilities/${editingFacilityId}`
        : `workbench/factories/${selectedFactory.factoryId}/facilities`;
      await apiFetch(path, {
        method: editingFacilityId ? "PUT" : "POST",
        body: JSON.stringify({
          enterprise_id: selectedEnterpriseId,
          facility_name: facilityDraft.facility_name.trim() || null,
          facility_kind: facilityDraft.facility_kind,
          country_code: facilityDraft.country_code.trim().toUpperCase(),
          admin_area_1: facilityDraft.admin_area_1.trim() || null,
          city: facilityDraft.city.trim(),
          admin_area_2: facilityDraft.admin_area_2.trim() || null,
          address_line: facilityDraft.address_line.trim(),
          postal_code: facilityDraft.postal_code.trim() || null,
          production_status: facilityDraft.production_status,
          facility_relation_type: facilityDraft.facility_relation_type,
          ...(editingFacilityId ? { expected_updated_at: facilityExpectedUpdatedAt } : {}),
        }),
      });
      setFacilityOpen(false);
      setEditingFacilityId(null);
      setFacilityExpectedUpdatedAt(null);
      await openFactory(selectedFactory.factoryId);
      message.success(editingFacilityId ? "生产地点已更新" : "生产地点已登记");
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setFacilityBusy(false);
    }
  }

  async function archiveFacility(row: Facility) {
    if (!selectedEnterpriseId || !selectedFactory || selectedFactory.enterpriseId !== selectedEnterpriseId) return;
    setFacilityBusy(true);
    try {
      await apiFetch(`workbench/factories/${selectedFactory.factoryId}/facilities/${row.facility_id}/archive`, {
        method: "POST",
        body: JSON.stringify({ enterprise_id: selectedEnterpriseId }),
      });
      await openFactory(selectedFactory.factoryId);
      message.success("生产地点已归档");
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setFacilityBusy(false);
    }
  }

  async function saveCapabilities() {
    if (!selectedEnterpriseId || !selectedFactory || selectedFactory.enterpriseId !== selectedEnterpriseId) return;
    setCapabilityBusy(true);
    try {
      const result = await apiFetch<{ items: CapabilityItem[] }>(`workbench/factories/${selectedFactory.factoryId}/capabilities`, {
        method: "PUT",
        body: JSON.stringify({
          enterprise_id: selectedEnterpriseId,
          capabilities: capabilitySelected.map((code) => ({ code, note: capabilityNote.trim() || null })),
        }),
      });
      setCapabilityItems(result.items || []);
      message.success("OEM/ODM 声明已保存");
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setCapabilityBusy(false);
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
    { title: "操作", key: "action", render: (_, row) => canWrite ? (
      <Space>
        <Button type="link" onClick={() => openEquipmentEdit(row)}>编辑</Button>
        <Popconfirm title="归档后该设备资料不再进入日常列表，确认归档？" onConfirm={() => void archiveEquipment(row)}>
          <Button type="link" danger>归档</Button>
        </Popconfirm>
      </Space>
    ) : "—" },
  ];

  const capacityColumns: ColumnsType<CapacityRow> = [
    { title: "产品", dataIndex: "product_name", key: "product_name", render: (value?: string) => value || "未关联产品" },
    { title: "类型", dataIndex: "capacity_type", key: "capacity_type" },
    { title: "数量", key: "quantity", render: (_, row) => `${row.quantity} ${row.quantity_unit}` },
    { title: "周期", dataIndex: "period_type", key: "period_type" },
    { title: "统计日期", dataIndex: "statistic_date", key: "statistic_date" },
    { title: "操作", key: "action", render: (_, row) => canWrite ? (
      <Space>
        <Button type="link" onClick={() => void openCapacityEdit(row)}>编辑</Button>
        <Popconfirm title="归档后该产能记录不再进入日常列表，确认归档？" onConfirm={() => void archiveCapacity(row)}>
          <Button type="link" danger>归档</Button>
        </Popconfirm>
      </Space>
    ) : "—" },
  ];

  return (
    <>
      <div className="page-heading">
        <div>
          <Typography.Title level={2}>工厂档案</Typography.Title>
          <Typography.Paragraph>查看当前企业关联的工厂、生产地点、设备登记与企业申报的产能记录。</Typography.Paragraph>
        </div>
        {canWrite && <Button type="primary" onClick={() => { setFactoryContextEnterpriseId(selectedEnterpriseId); setCreateFactoryOpen(true); }}>新增工厂</Button>}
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
        {detail ? (
          <div className="panel-toolbar">
            <strong>{detail.relation_type === "owner" ? "自有工厂" : detail.relation_type === "operator" ? "运营管理" : detail.relation_type === "authorized_manager" ? "授权管理" : detail.relation_type === "partner" ? "合作工厂" : "其他"}</strong>
            {canEditFactory && (
              <Space>
                <Button size="small" onClick={openFactoryEdit}>编辑工厂</Button>
                <Popconfirm title="归档后该工厂不再进入日常列表；若仍有关联产品需先解除关联。确认归档？" onConfirm={() => void archiveFactory()}>
                  <Button size="small" danger>归档工厂</Button>
                </Popconfirm>
              </Space>
            )}
          </div>
        ) : null}
        {detailLoading ? <Spin /> : detailError ? <Alert type="error" showIcon message={detailError} /> : detail ? (
          <>
            <Descriptions size="small" bordered column={1} items={[
              { key: "name", label: "工厂名称", children: detail.profile_name },
              { key: "relation", label: "企业关系", children: detail.relation_type },
              { key: "status", label: "状态", children: detail.profile_status },
              { key: "description", label: "简介", children: detail.profile_description || "未填写" },
            ]} />
            <section className="detail-section">
              <div className="panel-toolbar">
                <Typography.Title level={5}>生产地点（多厂区）</Typography.Title>
                {canEditFactory && <Button size="small" onClick={openFacilityCreate}>新增场所</Button>}
              </div>
              <List size="small" dataSource={detail.facilities} renderItem={(item) => (
                <List.Item>
                  <div><strong>{item.facility_name || "未命名场所"}</strong><div className="table-subtext">{[item.address_line, item.city, item.country_code].filter(Boolean).join(" · ")}</div></div>
                  <Space>
                    <Tag>{item.production_status}</Tag>
                    {canEditFactory && (
                      <>
                        <Button type="link" size="small" onClick={() => openFacilityEdit(item)}>编辑</Button>
                        <Popconfirm title="归档后该场所与本工厂的关联结束，确认归档？" onConfirm={() => void archiveFacility(item)}>
                          <Button type="link" size="small" danger>归档</Button>
                        </Popconfirm>
                      </>
                    )}
                  </Space>
                </List.Item>
              )} locale={{ emptyText: "未登记生产地点" }} />
            </section>
            <section className="detail-section">
              <div className="panel-toolbar"><Typography.Title level={5}>OEM / ODM 声明</Typography.Title></div>
              <Alert type="info" showIcon style={{ marginBottom: 12 }} message="以下为本企业对工厂能力的自我声明，非 NOMI 认证，也不代表第三方核验或产能保证。" />
              <List size="small" dataSource={capabilityItems} renderItem={(item) => (
                <List.Item>
                  <div>
                    <Tag>{CAPABILITY_CODE_OPTIONS.find((option) => option.value === item.capability_code)?.label || item.capability_code}</Tag>
                    <span className="table-subtext">声明主体：{item.declaring_enterprise_name || "—"}</span>
                    {item.note ? <div className="table-subtext">备注：{item.note}</div> : null}
                  </div>
                </List.Item>
              )} locale={{ emptyText: "暂无 OEM/ODM 声明" }} />
              {canWriteCapability && (
                <div className="invite-field">
                  <Select mode="multiple" allowClear style={{ width: "100%" }} value={capabilitySelected} onChange={(value) => setCapabilitySelected(value)} options={CAPABILITY_CODE_OPTIONS} placeholder="选择要声明的能力" />
                  <Input.TextArea rows={2} value={capabilityNote} onChange={(event) => setCapabilityNote(event.target.value)} placeholder="声明备注（可选）" maxLength={500} />
                  <Button size="small" loading={capabilityBusy} onClick={() => void saveCapabilities()}>保存声明</Button>
                </div>
              )}
            </section>
            <section className="detail-section">
              <div className="panel-toolbar"><Typography.Title level={5}>设备登记</Typography.Title>{canWrite && <Button size="small" onClick={openEquipmentCreate}>新增设备</Button>}</div>
              <Table rowKey="equipment_id" size="small" columns={equipmentColumns} dataSource={detailState.equipment} pagination={false} scroll={{ x: 620 }} />
              <Typography.Paragraph className="page-note">设备资料由企业自行登记；系统不根据设备清单自动推算产能。</Typography.Paragraph>
            </section>
            <section className="detail-section">
              <div className="panel-toolbar"><Typography.Title level={5}>产能记录</Typography.Title>{canWrite && <Button size="small" onClick={() => void openCapacityCreate()}>新增产能记录</Button>}</div>
              <Table rowKey="capacity_record_id" size="small" columns={capacityColumns} dataSource={detailState.capacity} pagination={false} scroll={{ x: 620 }} />
              <Typography.Paragraph className="page-note">产能数据为企业申报记录，不代表平台认证或第三方检验结论。</Typography.Paragraph>
            </section>
          </>
        ) : null}
      </Drawer>
      <Modal title="新增工厂档案" open={createFactoryOpen && factoryContextEnterpriseId === selectedEnterpriseId} onCancel={() => { setCreateFactoryOpen(false); setFactoryContextEnterpriseId(null); }} onOk={() => void createFactory()} confirmLoading={factoryBusy} okText="创建工厂" width={760}>
        <div className="invite-field"><Typography.Text strong>工厂名称</Typography.Text><Input value={factoryDraft.profile_name} onChange={(event) => updateFactoryDraft({ profile_name: event.target.value })} maxLength={240} /></div>
        <div className="invite-field"><Typography.Text strong>工厂简介</Typography.Text><Input.TextArea rows={2} value={factoryDraft.profile_description} onChange={(event) => updateFactoryDraft({ profile_description: event.target.value })} /></div>
        <div className="form-grid-two">
          <div className="invite-field"><Typography.Text strong>企业关系</Typography.Text><Select style={{ width: "100%" }} value={factoryDraft.relation_type} onChange={(value) => updateFactoryDraft({ relation_type: value })} options={[{ value: "owner", label: "自有" }, { value: "operator", label: "运营管理" }, { value: "authorized_manager", label: "授权管理" }, { value: "partner", label: "合作工厂" }, { value: "other", label: "其他" }]} /></div>
          <div className="invite-field"><Typography.Text strong>生产地点类型</Typography.Text><Select style={{ width: "100%" }} value={factoryDraft.facility_kind} onChange={(value) => updateFactoryDraft({ facility_kind: value })} options={[{ value: "factory", label: "工厂" }, { value: "office", label: "办公室" }, { value: "r_and_d", label: "研发中心" }, { value: "warehouse", label: "仓库" }, { value: "mixed", label: "综合场所" }, { value: "other", label: "其他" }]} /></div>
          <div className="invite-field"><Typography.Text strong>国家代码（ISO 两位）</Typography.Text><Input value={factoryDraft.country_code} onChange={(event) => updateFactoryDraft({ country_code: event.target.value.toUpperCase() })} maxLength={2} /></div>
          <div className="invite-field"><Typography.Text strong>省/州</Typography.Text><Input value={factoryDraft.admin_area_1} onChange={(event) => updateFactoryDraft({ admin_area_1: event.target.value })} maxLength={160} /></div>
          <div className="invite-field"><Typography.Text strong>城市</Typography.Text><Input value={factoryDraft.city} onChange={(event) => updateFactoryDraft({ city: event.target.value })} maxLength={160} /></div>
          <div className="invite-field"><Typography.Text strong>区/县</Typography.Text><Input value={factoryDraft.admin_area_2} onChange={(event) => updateFactoryDraft({ admin_area_2: event.target.value })} maxLength={160} /></div>
          <div className="invite-field"><Typography.Text strong>地点名称</Typography.Text><Input value={factoryDraft.facility_name} onChange={(event) => updateFactoryDraft({ facility_name: event.target.value })} maxLength={240} /></div>
          <div className="invite-field"><Typography.Text strong>邮政编码</Typography.Text><Input value={factoryDraft.postal_code} onChange={(event) => updateFactoryDraft({ postal_code: event.target.value })} maxLength={40} /></div>
        </div>
        <div className="invite-field"><Typography.Text strong>详细地址</Typography.Text><Input value={factoryDraft.address_line} onChange={(event) => updateFactoryDraft({ address_line: event.target.value })} /></div>
        <div className="form-grid-two">
          <div className="invite-field"><Typography.Text strong>生产状态</Typography.Text><Select style={{ width: "100%" }} value={factoryDraft.production_status} onChange={(value) => updateFactoryDraft({ production_status: value })} options={[{ value: "operating", label: "正常生产" }, { value: "temporarily_stopped", label: "暂时停产" }, { value: "under_construction", label: "建设中" }, { value: "closed", label: "已关闭" }, { value: "unknown", label: "未知" }]} /></div>
          <div className="invite-field"><Typography.Text strong>地点关系</Typography.Text><Select style={{ width: "100%" }} value={factoryDraft.facility_relation_type} onChange={(value) => updateFactoryDraft({ facility_relation_type: value })} options={[{ value: "production_site", label: "生产场所" }, { value: "branch", label: "分支机构" }, { value: "workshop", label: "车间" }, { value: "shared_site", label: "共享场地" }, { value: "other", label: "其他" }]} /></div>
        </div>
      </Modal>
      <Modal title="编辑工厂档案" open={factoryEditOpen} onCancel={() => { setFactoryEditOpen(false); setFactoryExpectedUpdatedAt(null); }} onOk={() => void saveFactoryEdit()} confirmLoading={factoryEditBusy} okText="保存工厂" width={640}>
        <div className="invite-field"><Typography.Text strong>工厂名称</Typography.Text><Input value={factoryProfileDraft.profile_name} onChange={(event) => setFactoryProfileDraft((v) => ({ ...v, profile_name: event.target.value }))} maxLength={240} /></div>
        <div className="invite-field"><Typography.Text strong>工厂简介</Typography.Text><Input.TextArea rows={2} value={factoryProfileDraft.profile_description} onChange={(event) => setFactoryProfileDraft((v) => ({ ...v, profile_description: event.target.value }))} /></div>
        <div className="invite-field"><Typography.Text strong>工厂状态</Typography.Text>
          <Select style={{ width: "100%" }} value={factoryProfileDraft.profile_status} onChange={(value) => setFactoryProfileDraft((v) => ({ ...v, profile_status: value }))} options={FACTORY_STATUS_OPTIONS} />
        </div>
        <Typography.Paragraph className="page-note">仅工厂主体关系为自有（owner）的企业可编辑共享工厂档案；并发冲突会在保存时明确提示。</Typography.Paragraph>
      </Modal>
      <Modal title={editingFacilityId ? "编辑生产地点" : "新增生产地点"} open={facilityOpen} onCancel={() => { setFacilityOpen(false); setEditingFacilityId(null); setFacilityExpectedUpdatedAt(null); }} onOk={() => void saveFacility()} confirmLoading={facilityBusy} okText="保存地点" width={760}>
        <div className="form-grid-two">
          <div className="invite-field"><Typography.Text strong>地点名称</Typography.Text><Input value={facilityDraft.facility_name} onChange={(event) => setFacilityDraft((v) => ({ ...v, facility_name: event.target.value }))} maxLength={240} /></div>
          <div className="invite-field"><Typography.Text strong>场所类型</Typography.Text><Select style={{ width: "100%" }} value={facilityDraft.facility_kind} onChange={(value) => setFacilityDraft((v) => ({ ...v, facility_kind: value }))} options={FACILITY_KIND_OPTIONS} /></div>
          <div className="invite-field"><Typography.Text strong>国家代码（ISO 两位）</Typography.Text><Input value={facilityDraft.country_code} onChange={(event) => setFacilityDraft((v) => ({ ...v, country_code: event.target.value.toUpperCase() }))} maxLength={2} /></div>
          <div className="invite-field"><Typography.Text strong>省/州</Typography.Text><Input value={facilityDraft.admin_area_1} onChange={(event) => setFacilityDraft((v) => ({ ...v, admin_area_1: event.target.value }))} maxLength={160} /></div>
          <div className="invite-field"><Typography.Text strong>城市</Typography.Text><Input value={facilityDraft.city} onChange={(event) => setFacilityDraft((v) => ({ ...v, city: event.target.value }))} maxLength={160} /></div>
          <div className="invite-field"><Typography.Text strong>区/县</Typography.Text><Input value={facilityDraft.admin_area_2} onChange={(event) => setFacilityDraft((v) => ({ ...v, admin_area_2: event.target.value }))} maxLength={160} /></div>
          <div className="invite-field"><Typography.Text strong>邮政编码</Typography.Text><Input value={facilityDraft.postal_code} onChange={(event) => setFacilityDraft((v) => ({ ...v, postal_code: event.target.value }))} maxLength={40} /></div>
          <div className="invite-field"><Typography.Text strong>生产状态</Typography.Text><Select style={{ width: "100%" }} value={facilityDraft.production_status} onChange={(value) => setFacilityDraft((v) => ({ ...v, production_status: value }))} options={PRODUCTION_STATUS_OPTIONS} /></div>
        </div>
        <div className="invite-field"><Typography.Text strong>详细地址</Typography.Text><Input value={facilityDraft.address_line} onChange={(event) => setFacilityDraft((v) => ({ ...v, address_line: event.target.value }))} /></div>
        <div className="invite-field"><Typography.Text strong>地点关系</Typography.Text><Select style={{ width: "100%" }} value={facilityDraft.facility_relation_type} onChange={(value) => setFacilityDraft((v) => ({ ...v, facility_relation_type: value }))} options={FACILITY_RELATION_OPTIONS} /></div>
        <Typography.Paragraph className="page-note">场所归属当前工厂；跨企业、跨工厂的归属由后端校验，前端不直信浏览器传入的 enterprise_id。</Typography.Paragraph>
      </Modal>
      <Modal title={editingEquipmentId ? "编辑设备登记" : "新增设备登记"} open={equipmentOpen && equipmentContextEnterpriseId === selectedEnterpriseId} onCancel={() => { setEquipmentOpen(false); setEquipmentContextEnterpriseId(null); }} onOk={() => void saveEquipment()} confirmLoading={equipmentBusy} okText="保存设备">
        <div className="form-grid-two">
          <div className="invite-field"><Typography.Text strong>设备类别</Typography.Text><Input value={equipmentDraft.equipment_category} onChange={(event) => setEquipmentDraft((v) => ({ ...v, equipment_category: event.target.value }))} maxLength={120} /></div>
          <div className="invite-field"><Typography.Text strong>设备名称</Typography.Text><Input value={equipmentDraft.equipment_name} onChange={(event) => setEquipmentDraft((v) => ({ ...v, equipment_name: event.target.value }))} maxLength={200} /></div>
          <div className="invite-field"><Typography.Text strong>品牌</Typography.Text><Input value={equipmentDraft.brand} onChange={(event) => setEquipmentDraft((v) => ({ ...v, brand: event.target.value }))} maxLength={160} /></div>
          <div className="invite-field"><Typography.Text strong>型号</Typography.Text><Input value={equipmentDraft.model} onChange={(event) => setEquipmentDraft((v) => ({ ...v, model: event.target.value }))} maxLength={160} /></div>
          <div className="invite-field"><Typography.Text strong>数量</Typography.Text><Input type="number" min={0} value={equipmentDraft.quantity} onChange={(event) => setEquipmentDraft((v) => ({ ...v, quantity: event.target.value }))} /></div>
          <div className="invite-field"><Typography.Text strong>设备来源</Typography.Text><Select style={{ width: "100%" }} value={equipmentDraft.equipment_source} onChange={(value) => setEquipmentDraft((v) => ({ ...v, equipment_source: value }))} options={[{ value: "owned", label: "自有" }, { value: "leased", label: "租赁" }, { value: "partner_provided", label: "合作方提供" }, { value: "unknown", label: "未知" }]} /></div>
          <div className="invite-field"><Typography.Text strong>使用状态</Typography.Text><Select style={{ width: "100%" }} value={equipmentDraft.equipment_status} onChange={(value) => setEquipmentDraft((v) => ({ ...v, equipment_status: value }))} options={[{ value: "in_use", label: "使用中" }, { value: "idle", label: "闲置" }, { value: "stopped", label: "停用" }, { value: "unknown", label: "未知" }]} /></div>
          <div className="invite-field"><Typography.Text strong>生产地点</Typography.Text><Select allowClear style={{ width: "100%" }} value={equipmentDraft.facility_id} onChange={(value) => setEquipmentDraft((v) => ({ ...v, facility_id: value }))} options={(detail?.facilities || []).map((item) => ({ value: item.facility_id, label: item.facility_name || item.city }))} /></div>
        </div>
        <div className="invite-field"><Typography.Text strong>备注</Typography.Text><Input.TextArea rows={2} value={equipmentDraft.notes} onChange={(event) => setEquipmentDraft((v) => ({ ...v, notes: event.target.value }))} /></div>
        <Typography.Paragraph className="page-note">仅登记设备资料，不采集购买年份，也不会据此自动推算产能。</Typography.Paragraph>
      </Modal>
      <Modal title={editingCapacityId ? "编辑产能记录" : "新增产能记录"} open={capacityOpen && capacityContextEnterpriseId === selectedEnterpriseId && capacityContextFactoryId === selectedFactory?.factoryId} onCancel={() => { setCapacityOpen(false); setCapacityContextEnterpriseId(null); setCapacityContextFactoryId(null); }} onOk={() => void saveCapacity()} confirmLoading={capacityBusy} okText="保存记录">
        <div className="form-grid-two">
          <div className="invite-field"><Typography.Text strong>关联产品（可选）</Typography.Text><Select allowClear style={{ width: "100%" }} value={capacityDraft.product_id} onChange={(value) => setCapacityDraft((v) => ({ ...v, product_id: value }))} options={capacityProducts.map((item) => ({ value: item.product_id, label: item.product_name }))} /></div>
          <div className="invite-field"><Typography.Text strong>记录类型</Typography.Text><Select style={{ width: "100%" }} value={capacityDraft.capacity_type} onChange={(value) => setCapacityDraft((v) => ({ ...v, capacity_type: value }))} options={[{ value: "normal", label: "常规产能" }, { value: "actual_output", label: "实际产量" }]} /></div>
          <div className="invite-field"><Typography.Text strong>数量</Typography.Text><Input type="number" min={0} value={capacityDraft.quantity} onChange={(event) => setCapacityDraft((v) => ({ ...v, quantity: event.target.value }))} /></div>
          <div className="invite-field"><Typography.Text strong>单位</Typography.Text><Input value={capacityDraft.quantity_unit} onChange={(event) => setCapacityDraft((v) => ({ ...v, quantity_unit: event.target.value }))} maxLength={40} /></div>
          <div className="invite-field"><Typography.Text strong>周期类型</Typography.Text><Select style={{ width: "100%" }} value={capacityDraft.period_type} onChange={(value) => setCapacityDraft((v) => ({ ...v, period_type: value }))} options={[{ value: "day", label: "每日" }, { value: "month", label: "每月" }, { value: "year", label: "每年" }, { value: "period", label: "自定义周期" }]} /></div>
          <div className="invite-field"><Typography.Text strong>统计日期</Typography.Text><Input type="date" value={capacityDraft.statistic_date} onChange={(event) => setCapacityDraft((v) => ({ ...v, statistic_date: event.target.value }))} /></div>
          <div className="invite-field"><Typography.Text strong>周期开始</Typography.Text><Input type="date" value={capacityDraft.period_start} onChange={(event) => setCapacityDraft((v) => ({ ...v, period_start: event.target.value }))} /></div>
          <div className="invite-field"><Typography.Text strong>周期结束</Typography.Text><Input type="date" value={capacityDraft.period_end} onChange={(event) => setCapacityDraft((v) => ({ ...v, period_end: event.target.value }))} /></div>
        </div>
        <Typography.Paragraph className="page-note">产能由企业自行申报。系统只记录数量、单位、周期和统计日期，不根据设备或其他数据推算产能。</Typography.Paragraph>
      </Modal>
    </>
  );
}
