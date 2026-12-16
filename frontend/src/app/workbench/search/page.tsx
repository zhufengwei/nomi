"use client";

import { Alert, App as AntApp, Button, Input, Select, Table, Tabs, Tag, Typography } from "antd";
import type { ColumnsType } from "antd/es/table";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { apiErrorMessage, apiFetch } from "@/lib/api";
import { useAuth } from "@/components/auth-provider";

interface DirectoryResult {
  entity_type: "enterprise" | "factory" | "product";
  entity_id: string;
  name: string;
  enterprise_id: string;
  enterprise_name: string;
  location?: string | null;
  summary?: string | null;
}
interface DirectoryResponse { items: DirectoryResult[]; total: number; limit: number; offset: number; }

type InternalEntityType = "all" | "product" | "factory" | "facility" | "file" | "partner";
interface InternalResult {
  entity_type: Exclude<InternalEntityType, "all">;
  entity_id: string;
  name: string;
  enterprise_id: string;
  enterprise_name: string;
  location?: string | null;
  summary?: string | null;
  status?: string | null;
  created_at?: string | null;
  parent_id?: string | null;
  parent_name?: string | null;
}
interface InternalResponse {
  items: InternalResult[];
  total: number;
  limit: number;
  offset: number;
  entity_type: InternalEntityType;
  scope: "current_enterprise";
}

// Mirrors the backend MAX_SEARCH_OFFSET cap (offset 0-1000) so the UI never
// requests a page the authorized global-search endpoint rejects with 422.
const INTERNAL_SEARCH_PAGE_SIZE = 20;
const INTERNAL_SEARCH_MAX_OFFSET = 1000;
const INTERNAL_SEARCH_PAGINATION_TOTAL = INTERNAL_SEARCH_MAX_OFFSET + INTERNAL_SEARCH_PAGE_SIZE;

type Lang = "zh" | "en";

const copy = {
  zh: {
    title: "工作台搜索",
    subtitle: "只搜索当前企业有权查看的产品、工厂、厂区、文件与客户/伙伴。",
    internalTab: "本企业",
    directoryTab: "平台企业",
    search: "搜索",
    internalPlaceholder: "搜索产品、工厂、厂区、文件或伙伴名称",
    directoryPlaceholder: "输入企业名称、工厂名称或产品关键词",
    allTypes: "全部类型",
    name: "名称",
    type: "类型",
    status: "状态",
    location: "位置",
    summary: "摘要",
    actions: "操作",
    open: "打开",
    collect: "收藏企业",
    noResults: "暂无匹配结果",
    promptHint: "输入关键词后开始搜索",
    internalNote: "搜索结果已按当前身份、有效 membership、企业范围和对象权限在服务端过滤；不会返回其他企业的数据。",
    directoryNote: "平台企业搜索遵循企业自主披露范围。未公开的企业、工厂和产品资料不会出现在搜索结果中。",
    total: (total: number) => `共 ${total} 条`,
    collected: "已加入合作伙伴收藏",
    queryTooShort: "请输入至少两个字符的搜索词",
    notDisclosed: "企业未披露",
    fileUnsafe: "未通过安全扫描，不能作为安全文件使用",
  },
  en: {
    title: "Workbench search",
    subtitle: "Search only products, factories, facilities, files and partners this enterprise may view.",
    internalTab: "This enterprise",
    directoryTab: "Platform directory",
    search: "Search",
    internalPlaceholder: "Search products, factories, facilities, files or partners",
    directoryPlaceholder: "Search enterprise, factory or product names",
    allTypes: "All types",
    name: "Name",
    type: "Type",
    status: "Status",
    location: "Location",
    summary: "Summary",
    actions: "Actions",
    open: "Open",
    collect: "Bookmark",
    noResults: "No matching results",
    promptHint: "Enter a keyword to start searching",
    internalNote: "Results are filtered server-side by identity, active membership, enterprise scope and object permissions. Other enterprises' data is never returned.",
    directoryNote: "Directory results follow each enterprise's disclosure settings. Private enterprises, factories and products are not listed.",
    total: (total: number) => `${total} result${total === 1 ? "" : "s"}`,
    collected: "Added to partner bookmarks",
    queryTooShort: "Enter at least two characters",
    notDisclosed: "Not disclosed",
    fileUnsafe: "Not safety-scanned; cannot be used as a safe file",
  },
} as const;

const entityLabels: Record<InternalResult["entity_type"], { zh: string; en: string }> = {
  product: { zh: "产品", en: "Product" },
  factory: { zh: "工厂", en: "Factory" },
  facility: { zh: "厂区", en: "Facility" },
  file: { zh: "文件", en: "File" },
  partner: { zh: "客户/伙伴", en: "Partner" },
};

const statusLabels: Record<string, { zh: string; en: string }> = {
  clean: { zh: "扫描通过", en: "Clean" },
  pending: { zh: "扫描中", en: "Scanning" },
  not_scanned: { zh: "未扫描", en: "Not scanned" },
  infected: { zh: "发现威胁", en: "Infected" },
  error: { zh: "扫描失败", en: "Scan error" },
  unknown: { zh: "状态未知", en: "Unknown" },
  quarantined: { zh: "已隔离", en: "Quarantined" },
  rejected: { zh: "已拒绝", en: "Rejected" },
  pending_validation: { zh: "待验证", en: "Pending validation" },
  available: { zh: "可用", en: "Available" },
  active: { zh: "有效", en: "Active" },
  operating: { zh: "生产中", en: "Operating" },
};

export default function SearchPage() {
  const { selectedEnterpriseId, organizations } = useAuth();
  const { message } = AntApp.useApp();
  const router = useRouter();
  const [lang, setLang] = useState<Lang>("zh");
  const [scope, setScope] = useState<"internal" | "directory">("internal");

  const [internalQuery, setInternalQuery] = useState("");
  const [internalType, setInternalType] = useState<InternalEntityType>("all");
  const [internalItems, setInternalItems] = useState<InternalResult[]>([]);
  const [internalTotal, setInternalTotal] = useState(0);
  const [internalPage, setInternalPage] = useState(1);
  const [internalLoading, setInternalLoading] = useState(false);
  const [internalError, setInternalError] = useState("");
  const [internalSearched, setInternalSearched] = useState(false);

  const [directoryQuery, setDirectoryQuery] = useState("");
  const [directoryType, setDirectoryType] = useState("all");
  const [directoryItems, setDirectoryItems] = useState<DirectoryResult[]>([]);
  const [directoryTotal, setDirectoryTotal] = useState(0);
  const [directoryPage, setDirectoryPage] = useState(1);
  const [directoryLoading, setDirectoryLoading] = useState(false);
  const [directoryError, setDirectoryError] = useState("");
  const [directorySearched, setDirectorySearched] = useState(false);

  const t = copy[lang];
  const organization = organizations.find((item) => item.enterprise_id === selectedEnterpriseId);
  const canWrite = ["owner", "admin", "editor"].includes(organization?.membership_role || "viewer");

  useEffect(() => {
    if (window.localStorage.getItem("nomi-language") === "en") {
      const timer = window.setTimeout(() => setLang("en"), 0);
      return () => window.clearTimeout(timer);
    }
  }, []);

  function changeLanguage(next: Lang) {
    setLang(next);
    window.localStorage.setItem("nomi-language", next);
  }

  async function searchInternal(offset = 0) {
    if (!selectedEnterpriseId || internalQuery.trim().length < 2) {
      message.warning(t.queryTooShort);
      return;
    }
    setInternalPage(Math.floor(offset / INTERNAL_SEARCH_PAGE_SIZE) + 1);
    setInternalLoading(true);
    setInternalError("");
    setInternalSearched(true);
    try {
      const params = new URLSearchParams({
        enterprise_id: selectedEnterpriseId,
        q: internalQuery.trim(),
        entity_type: internalType,
        limit: String(INTERNAL_SEARCH_PAGE_SIZE),
        offset: String(offset),
      });
      const result = await apiFetch<InternalResponse>(`workbench/global-search?${params.toString()}`);
      setInternalItems(result.items || []);
      setInternalTotal(result.total || 0);
    } catch (reason) {
      setInternalError(apiErrorMessage(reason));
      setInternalItems([]);
      setInternalTotal(0);
    } finally {
      setInternalLoading(false);
    }
  }

  async function searchDirectory(offset = 0) {
    if (!selectedEnterpriseId || directoryQuery.trim().length < 2) {
      message.warning(t.queryTooShort);
      return;
    }
    setDirectoryPage(Math.floor(offset / 20) + 1);
    setDirectoryLoading(true);
    setDirectoryError("");
    setDirectorySearched(true);
    try {
      const params = new URLSearchParams({
        enterprise_id: selectedEnterpriseId,
        q: directoryQuery.trim(),
        entity_type: directoryType,
        limit: "20",
        offset: String(offset),
      });
      const result = await apiFetch<DirectoryResponse>(`workbench/search?${params.toString()}`);
      setDirectoryItems(result.items || []);
      setDirectoryTotal(result.total || 0);
    } catch (reason) {
      setDirectoryError(apiErrorMessage(reason));
      setDirectoryItems([]);
      setDirectoryTotal(0);
    } finally {
      setDirectoryLoading(false);
    }
  }

  function openInternal(row: InternalResult) {
    if (row.entity_type === "product") {
      router.push(`/workbench/products?product_id=${encodeURIComponent(row.entity_id)}`);
    } else if (row.entity_type === "factory") {
      router.push(`/workbench/factories?factory_id=${encodeURIComponent(row.entity_id)}`);
    } else if (row.entity_type === "facility" && row.parent_id) {
      router.push(`/workbench/factories?factory_id=${encodeURIComponent(row.parent_id)}&facility_id=${encodeURIComponent(row.entity_id)}`);
    } else if (row.entity_type === "file") {
      router.push(`/workbench/files?asset_id=${encodeURIComponent(row.entity_id)}`);
    } else if (row.entity_type === "partner") {
      router.push(`/workbench/partners?partner_id=${encodeURIComponent(row.entity_id)}`);
    }
  }

  async function addPartner(targetEnterpriseId: string) {
    if (!selectedEnterpriseId) return;
    try {
      await apiFetch("workbench/partners", {
        method: "POST",
        body: JSON.stringify({ enterprise_id: selectedEnterpriseId, target_enterprise_id: targetEnterpriseId }),
      });
      message.success(t.collected);
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    }
  }

  function internalStatus(row: InternalResult) {
    if (!row.status) return "—";
    return statusLabels[row.status]?.[lang] || row.status;
  }

  const internalColumns: ColumnsType<InternalResult> = [
    {
      title: t.name,
      dataIndex: "name",
      key: "name",
      render: (value: string, row) => (
        <>
          <strong>{value}</strong>
          {row.entity_type === "facility" && row.parent_name && <div className="table-subtext">{row.parent_name}</div>}
          {row.entity_type === "file" && row.status && row.status !== "clean" && row.status !== "available" && (
            <div className="table-subtext">{t.fileUnsafe}</div>
          )}
        </>
      ),
    },
    {
      title: t.type,
      dataIndex: "entity_type",
      key: "entity_type",
      render: (value: InternalResult["entity_type"]) => <Tag>{entityLabels[value][lang]}</Tag>,
    },
    {
      title: t.status,
      dataIndex: "status",
      key: "status",
      render: (_value, row) => row.status
        ? <Tag color={row.status === "clean" || row.status === "available" || row.status === "active" ? "success" : "default"}>{internalStatus(row)}</Tag>
        : "—",
    },
    { title: t.location, dataIndex: "location", key: "location", render: (value?: string | null) => value || "—" },
    { title: t.summary, dataIndex: "summary", key: "summary", render: (value?: string | null) => value || "—" },
    {
      title: t.actions,
      key: "actions",
      render: (_, row) => <Button type="link" onClick={() => openInternal(row)}>{t.open}</Button>,
    },
  ];

  const directoryColumns: ColumnsType<DirectoryResult> = [
    {
      title: t.name,
      dataIndex: "name",
      key: "name",
      render: (value: string, row) => <><strong>{value}</strong><div className="table-subtext">{row.enterprise_name}</div></>,
    },
    {
      title: t.type,
      dataIndex: "entity_type",
      key: "entity_type",
      render: (value: DirectoryResult["entity_type"]) => (
        <Tag>{({ enterprise: { zh: "企业", en: "Enterprise" }, factory: { zh: "工厂", en: "Factory" }, product: { zh: "产品", en: "Product" } })[value][lang]}</Tag>
      ),
    },
    { title: t.location, dataIndex: "location", key: "location", render: (value?: string) => value || t.notDisclosed },
    { title: t.summary, dataIndex: "summary", key: "summary", render: (value?: string) => value || "—" },
    {
      title: t.actions,
      key: "actions",
      render: (_, row) => canWrite && row.entity_type === "enterprise" && row.enterprise_id !== selectedEnterpriseId
        ? <Button type="link" onClick={() => void addPartner(row.enterprise_id)}>{t.collect}</Button> : "—",
    },
  ];

  return (
    <>
      <div className="page-heading">
        <div>
          <Typography.Title level={2}>{t.title}</Typography.Title>
          <Typography.Paragraph>{t.subtitle}</Typography.Paragraph>
        </div>
        <Select
          aria-label={lang === "zh" ? "切换语言" : "Switch language"}
          value={lang}
          onChange={(value) => changeLanguage(value as Lang)}
          options={[{ value: "zh", label: "中文" }, { value: "en", label: "EN" }]}
          style={{ width: 96 }}
        />
      </div>
      <Tabs
        activeKey={scope}
        onChange={(key) => setScope(key as "internal" | "directory")}
        items={[
          { key: "internal", label: t.internalTab },
          { key: "directory", label: t.directoryTab },
        ]}
      />
      {scope === "internal" ? (
        <>
          <Alert className="page-error" type="info" showIcon message={t.internalNote} />
          <div className="content-panel">
            <div className="search-toolbar">
              <Input.Search
                value={internalQuery}
                onChange={(event) => setInternalQuery(event.target.value)}
                onSearch={() => void searchInternal(0)}
                placeholder={t.internalPlaceholder}
                enterButton={t.search}
                maxLength={160}
              />
              <Select
                value={internalType}
                onChange={(value) => setInternalType(value as InternalEntityType)}
                options={[
                  { value: "all", label: t.allTypes },
                  ...Object.entries(entityLabels).map(([value, label]) => ({ value, label: label[lang] })),
                ]}
              />
            </div>
            {internalError && <Alert className="page-error" type="error" showIcon message={internalError} />}
            <div className="panel-toolbar"><strong>{t.internalTab}</strong><span className="page-note">{t.total(internalTotal)}</span></div>
            <Table
              rowKey={(row) => `${row.entity_type}:${row.entity_id}`}
              columns={internalColumns}
              dataSource={internalItems}
              loading={internalLoading}
              locale={{ emptyText: internalSearched ? t.noResults : t.promptHint }}
              pagination={{
                current: internalPage,
                pageSize: INTERNAL_SEARCH_PAGE_SIZE,
                total: Math.min(internalTotal, INTERNAL_SEARCH_PAGINATION_TOTAL),
                onChange: (page) => void searchInternal((page - 1) * INTERNAL_SEARCH_PAGE_SIZE),
                showSizeChanger: false,
              }}
              scroll={{ x: 900 }}
            />
          </div>
        </>
      ) : (
        <>
          <Alert className="page-error" type="info" showIcon message={t.directoryNote} />
          <div className="content-panel">
            <div className="search-toolbar">
              <Input.Search
                value={directoryQuery}
                onChange={(event) => setDirectoryQuery(event.target.value)}
                onSearch={() => void searchDirectory(0)}
                placeholder={t.directoryPlaceholder}
                enterButton={t.search}
                maxLength={160}
              />
              <Select
                value={directoryType}
                onChange={setDirectoryType}
                options={[
                  { value: "all", label: t.allTypes },
                  { value: "enterprise", label: lang === "zh" ? "企业" : "Enterprise" },
                  { value: "factory", label: lang === "zh" ? "工厂" : "Factory" },
                  { value: "product", label: lang === "zh" ? "产品" : "Product" },
                ]}
              />
            </div>
            {directoryError && <Alert className="page-error" type="error" showIcon message={directoryError} />}
            <div className="panel-toolbar"><strong>{t.directoryTab}</strong><span className="page-note">{t.total(directoryTotal)}</span></div>
            <Table
              rowKey={(row) => `${row.entity_type}:${row.entity_id}`}
              columns={directoryColumns}
              dataSource={directoryItems}
              loading={directoryLoading}
              locale={{ emptyText: directorySearched ? t.noResults : t.promptHint }}
              pagination={{
                current: directoryPage,
                pageSize: 20,
                total: directoryTotal,
                onChange: (page) => void searchDirectory((page - 1) * 20),
                showSizeChanger: false,
              }}
              scroll={{ x: 850 }}
            />
          </div>
        </>
      )}
    </>
  );
}
