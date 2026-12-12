"use client";

import { Alert, App as AntApp, Button, Input, List, Select, Space, Spin, Tag, Typography } from "antd";
import { useEffect, useState } from "react";

import { ProductCategorySelect } from "@/components/product-category-select";
import { apiErrorServerDetail, apiErrorMessage, apiFetch } from "@/lib/api";
import {
  CAPABILITY_DISCLAIMER,
  CAPABILITY_SCOPE_LABELS,
  canPersistCategory,
  categoryIdOf,
  categoryPersistBlockReason,
  type CapabilityScope,
  type CategorySourceKind,
  type NomiCategory,
} from "@/lib/product-taxonomy";

/** 后端 `GET /workbench/enterprise-product-capabilities` 的条目（PR #21 `efa0bb7`）。 */
interface CapabilityRow {
  capability_id: string;
  category_id: string;
  category_code?: string | null;
  category_name?: string | null;
  capability_scope: CapabilityScope;
  declaration_note?: string | null;
  source_kind?: string;
  status: "active" | "withdrawn";
  declared_at?: string | null;
  factory_ids?: string[];
}

/**
 * 草稿全部带归属企业。
 *
 * 不靠 effect 去「发现企业变了再清空」：那样既会触发级联渲染，也依赖 setState 时机。
 * 这里在渲染时按归属判断，企业一变草稿自然是空的 —— 结构上就不可能串台（UI-RV-01）。
 */
interface CapabilityDraft {
  enterpriseId: string | null;
  categoryCode: string | null;
  scope: CapabilityScope;
  note: string;
  factoryIds: string[];
  editingId: string | null;
}

const EMPTY_DRAFT: CapabilityDraft = {
  enterpriseId: null,
  categoryCode: null,
  scope: "self_performed",
  note: "",
  factoryIds: [],
  editingId: null,
};

interface EnterpriseProductCapabilityProps {
  /** 当前企业；变化时草稿与列表都必须按企业隔离。 */
  enterpriseId?: string | null;
  categories: NomiCategory[];
  sourceLabel?: string;
  source?: CategorySourceKind;
  canWrite: boolean;
  factories?: { factory_id: string; profile_name: string }[];
}

/**
 * 企业可生产产品类型：真实接口接线（PR #21 `efa0bb7`，未经独立验收）。
 *
 * 声明不自动创建产品，不写入工厂工艺能力/产能，也不代表平台核验。
 * 分类必须是**平台已发布**分类（`source === "api"` 且有 `category_id`）：
 * 契约样例没有 UUID，拿去 POST 只会被服务端拒成 422，因此前端先拦。
 */
export function EnterpriseProductCapability({
  enterpriseId,
  categories,
  sourceLabel,
  source,
  canWrite,
  factories = [],
}: EnterpriseProductCapabilityProps) {
  const { message } = AntApp.useApp();
  const [listState, setListState] = useState<{
    enterpriseId: string | null;
    rows: CapabilityRow[];
    error: string;
  }>({ enterpriseId: null, rows: [], error: "" });
  const [draft, setDraft] = useState<CapabilityDraft>(EMPTY_DRAFT);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState("");

  useEffect(() => {
    if (!enterpriseId) return;
    let active = true;
    apiFetch<{ items: CapabilityRow[] }>(
      `workbench/enterprise-product-capabilities?enterprise_id=${encodeURIComponent(enterpriseId)}`,
    )
      .then((data) => {
        if (active) setListState({ enterpriseId, rows: data.items || [], error: "" });
      })
      .catch((reason: unknown) => {
        if (active) setListState({ enterpriseId, rows: [], error: apiErrorMessage(reason) });
      });
    return () => { active = false; };
  }, [enterpriseId]);

  const rows = listState.enterpriseId === enterpriseId ? listState.rows : [];
  const error = listState.enterpriseId === enterpriseId ? listState.error : "";
  const loading = Boolean(enterpriseId) && listState.enterpriseId !== enterpriseId;
  const current = draft.enterpriseId === enterpriseId ? draft : EMPTY_DRAFT;
  const persistBlocked = source ? !canPersistCategory(source) : false;

  const patchDraft = (patch: Partial<CapabilityDraft>) =>
    setDraft({ ...(draft.enterpriseId === enterpriseId ? draft : EMPTY_DRAFT), enterpriseId: enterpriseId ?? null, ...patch });

  function startEdit(row: CapabilityRow) {
    patchDraft({
      editingId: row.capability_id,
      categoryCode: categories.find((item) => item.category_id === row.category_id)?.code || null,
      scope: row.capability_scope,
      note: row.declaration_note || "",
      factoryIds: row.factory_ids || [],
    });
    setFeedback("");
  }

  async function reloadRows() {
    if (!enterpriseId) return;
    const data = await apiFetch<{ items: CapabilityRow[] }>(
      `workbench/enterprise-product-capabilities?enterprise_id=${encodeURIComponent(enterpriseId)}`,
    );
    setListState({ enterpriseId, rows: data.items || [], error: "" });
  }

  async function submitDeclaration() {
    if (!enterpriseId) return;
    if (!current.editingId && !current.categoryCode) {
      setFeedback("请先选择 NOMI 分类");
      return;
    }
    if (!current.editingId) {
      const categoryId = categoryIdOf(current.categoryCode, categories);
      if (!categoryId) {
        setFeedback("所选分类没有平台分类 ID，无法申报；请改用平台已发布的分类");
        return;
      }
      setBusy(true);
      try {
        await apiFetch("workbench/enterprise-product-capabilities", {
          method: "POST",
          body: JSON.stringify({
            enterprise_id: enterpriseId,
            category_id: categoryId,
            capability_scope: current.scope,
            declaration_note: current.note.trim() || null,
            factory_ids: current.factoryIds,
          }),
        });
        await reloadRows();
        setDraft(EMPTY_DRAFT);
        setFeedback("");
        message.success("能力声明已提交（企业自主申报，非平台核验）");
      } catch (reason) {
        setFeedback(describeFailure(reason));
      } finally {
        setBusy(false);
      }
      return;
    }
    setBusy(true);
    try {
      await apiFetch(`workbench/enterprise-product-capabilities/${current.editingId}`, {
        method: "PUT",
        body: JSON.stringify({
          enterprise_id: enterpriseId,
          capability_scope: current.scope,
          declaration_note: current.note.trim() || null,
          factory_ids: current.factoryIds,
        }),
      });
      await reloadRows();
      setDraft(EMPTY_DRAFT);
      setFeedback("");
      message.success("能力声明已更新");
    } catch (reason) {
      setFeedback(describeFailure(reason));
    } finally {
      setBusy(false);
    }
  }

  async function withdraw(row: CapabilityRow) {
    if (!enterpriseId) return;
    setBusy(true);
    try {
      await apiFetch(
        `workbench/enterprise-product-capabilities/${row.capability_id}?enterprise_id=${encodeURIComponent(enterpriseId)}`,
        { method: "DELETE" },
      );
      await reloadRows();
      if (current.editingId === row.capability_id) setDraft(EMPTY_DRAFT);
      message.success("能力声明已撤回（历史与审计痕迹保留在服务端）");
    } catch (reason) {
      message.error(describeFailure(reason));
    } finally {
      setBusy(false);
    }
  }

  const editingRow = rows.find((row) => row.capability_id === current.editingId) || null;

  return (
    <div className="enterprise-capability-panel">
      <Alert type="info" showIcon message={CAPABILITY_DISCLAIMER}
        description="此处仅记录企业自主申报的可生产产品类型；不会创建产品档案，不会写入工厂工艺能力或产能，也不代表 NOMI 已完成核验或认证。" />
      <div className="panel-toolbar">
        <Typography.Title level={5}>企业可生产产品类型</Typography.Title>
        <Tag color="default">独立申报区块</Tag>
      </div>
      {error && <Alert className="capability-error" type="error" showIcon message={error} />}
      {canWrite ? (
        persistBlocked ? (
          <Alert
            className="capability-persist-blocked"
            type="error"
            showIcon
            message="NOMI 分类暂不可用于企业能力申报"
            description={source ? categoryPersistBlockReason(source) : ""}
          />
        ) : (
          <div className="capability-form">
            {editingRow ? (
              <Alert type="info" showIcon
                message={`正在编辑已提交的声明：${editingRow.category_name || editingRow.category_code || "该分类"}`}
                description={<Button type="link" size="small" onClick={() => setDraft(EMPTY_DRAFT)}>取消编辑，改为新增</Button>} />
            ) : (
              <ProductCategorySelect
                categories={categories}
                value={current.categoryCode}
                onChange={(code) => patchDraft({ categoryCode: code })}
                sourceLabel={sourceLabel}
                source={source}
                idPrefix="capability-category"
              />
            )}
            <div className="capability-grid">
              <div className="invite-field">
                <label htmlFor="capability-scope"><Typography.Text strong>生产组织方式</Typography.Text></label>
                <Select id="capability-scope" style={{ width: "100%" }} value={current.scope}
                  options={(Object.keys(CAPABILITY_SCOPE_LABELS) as CapabilityScope[]).map((value) => ({ value, label: CAPABILITY_SCOPE_LABELS[value] }))}
                  onChange={(value: CapabilityScope) => patchDraft({ scope: value })} />
              </div>
              <div className="invite-field">
                <label htmlFor="capability-factory"><Typography.Text strong>关联工厂（可多选）</Typography.Text></label>
                <Select id="capability-factory" style={{ width: "100%" }} mode="multiple" allowClear value={current.factoryIds}
                  placeholder="不指定具体工厂" onChange={(value: string[]) => patchDraft({ factoryIds: value })}
                  options={factories.map((item) => ({ value: item.factory_id, label: item.profile_name }))} />
              </div>
            </div>
            <div className="invite-field">
              <label htmlFor="capability-note"><Typography.Text strong>申报说明（可选）</Typography.Text></label>
              <Input.TextArea id="capability-note" rows={2} maxLength={2000} value={current.note}
                placeholder="例如主要规格、外协工序范围；企业原始说明将原样保留"
                onChange={(event) => patchDraft({ note: event.target.value })} />
            </div>
            <Space>
              <Button type="primary" loading={busy} onClick={() => void submitDeclaration()}>
                {current.editingId ? "保存修改" : "提交能力声明"}
              </Button>
              <Typography.Text className="page-note">
                关联工厂必须已与当前企业存在有效关系，否则服务端会拒绝（422）。
              </Typography.Text>
            </Space>
          </div>
        )
      ) : <Typography.Text type="secondary">当前账号为查看者，不能申报企业可生产产品类型。</Typography.Text>}
      {feedback && <Alert className="capability-feedback" type="warning" showIcon message={feedback} />}
      {loading ? <Spin /> : (
        <List
          size="small"
          dataSource={rows}
          locale={{ emptyText: "尚未申报可生产产品类型" }}
          renderItem={(item) => (
            <List.Item actions={canWrite && !persistBlocked ? [
              <Button key="edit" type="link" size="small" onClick={() => startEdit(item)}>编辑</Button>,
              <Button key="withdraw" type="link" danger size="small" loading={busy} onClick={() => void withdraw(item)}>撤回</Button>,
            ] : undefined}>
              <List.Item.Meta
                title={<Space wrap>
                  <strong>{item.category_name || item.category_code || "未命名分类"}</strong>
                  <Tag>{CAPABILITY_SCOPE_LABELS[item.capability_scope]}</Tag>
                  <Tag color={item.status === "active" ? "green" : "default"}>{item.status === "active" ? "已提交" : "已撤回"}</Tag>
                  <Tag color="default">企业自主申报</Tag>
                </Space>}
                description={
                  <Space direction="vertical" size={2} style={{ width: "100%" }}>
                    <span>{item.declaration_note || "无补充说明"}</span>
                    {item.factory_ids?.length ? (
                      <span className="table-subtext">
                        关联工厂：{item.factory_ids
                          .map((id) => factories.find((factory) => factory.factory_id === id)?.profile_name || id)
                          .join("、")}
                      </span>
                    ) : null}
                  </Space>
                }
              />
            </List.Item>
          )}
        />
      )}
      <Typography.Paragraph className="page-note">
        申报类别不产生产品档案；工厂工艺能力、产能记录与企业可生产产品类型是三类不同事实，系统不会互相推导。
        供应商资料池展示以企业主动提交的展示资料为准，不要求采购客户逐个工厂授权。
      </Typography.Paragraph>
    </div>
  );
}

/** 422 的「工厂无有效关系」等具体原因要露出来，不能用通用文案糊过去。 */
function describeFailure(reason: unknown): string {
  const detail = apiErrorServerDetail(reason);
  if (detail) return `服务端原因：${detail}`;
  return apiErrorMessage(reason);
}
