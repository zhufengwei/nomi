"use client";

import { Alert, Button, Input, List, Select, Space, Tag, Typography } from "antd";
import { useEffect, useRef, useState } from "react";

import { ProductCategorySelect } from "@/components/product-category-select";
import {
  CAPABILITY_DISCLAIMER,
  CAPABILITY_SCOPE_LABELS,
  canPersistCategory,
  categoryPathLabel,
  categoryPersistBlockReason,
  createCapabilityDeclaration,
  type CapabilityScope,
  type CategorySourceKind,
  type NomiCategory,
  type ProductCapabilityDeclaration,
} from "@/lib/product-taxonomy";

interface EnterpriseProductCapabilityProps {
  /** 当前企业；变化时必须清空草稿，否则会把 A 企业的申报显示到 B 企业（UI-RV-01）。 */
  enterpriseId?: string | null;
  categories: NomiCategory[];
  sourceLabel?: string;
  source?: CategorySourceKind;
  canWrite: boolean;
  factories?: { factory_id: string; profile_name: string }[];
}

/**
 * 企业可生产产品类型：独立能力声明区块，与产品档案分开。
 * 声明不自动创建产品，不写入工厂工艺能力/产能，也不代表平台核验。
 *
 * 草稿归属必须绑定企业：父级已用 `key={enterpriseId}` 强制重挂，这里再用 effect 兜底，
 * 两道都保留是因为父级一旦去掉 key（例如改成条件渲染），草稿会静默串台且很难发现。
 */
export function EnterpriseProductCapability({
  enterpriseId,
  categories,
  sourceLabel,
  source,
  canWrite,
  factories = [],
}: EnterpriseProductCapabilityProps) {
  const [declarations, setDeclarations] = useState<ProductCapabilityDeclaration[]>([]);
  const [categoryCode, setCategoryCode] = useState<string | null>(null);
  const [scope, setScope] = useState<CapabilityScope>("self_performed");
  const [note, setNote] = useState("");
  const [factoryId, setFactoryId] = useState<string | undefined>(undefined);
  const [feedback, setFeedback] = useState("");
  const boundEnterprise = useRef<string | null | undefined>(enterpriseId);

  useEffect(() => {
    if (boundEnterprise.current === enterpriseId) return;
    boundEnterprise.current = enterpriseId;
    setDeclarations([]);
    setCategoryCode(null);
    setScope("self_performed");
    setNote("");
    setFactoryId(undefined);
    setFeedback("");
  }, [enterpriseId]);

  const persistBlocked = source ? !canPersistCategory(source) : false;

  function addDeclaration() {
    if (!categoryCode) {
      setFeedback("请先选择 NOMI 分类");
      return;
    }
    if (declarations.some((item) => item.category_code === categoryCode && item.factory_profile_id === (factoryId || null))) {
      setFeedback("该分类与工厂的组合已声明，请勿重复添加");
      return;
    }
    setDeclarations((current) => [...current, createCapabilityDeclaration({
      category_code: categoryCode,
      category_label: categoryPathLabel(categoryCode, categories),
      capability_scope: scope,
      declaration_note: note,
      factory_profile_id: factoryId || null,
    })]);
    setNote("");
    setFeedback("");
  }

  return (
    <div className="enterprise-capability-panel">
      <Alert type="info" showIcon message={CAPABILITY_DISCLAIMER}
        description="此处仅记录企业自主申报的可生产产品类型；不会创建产品档案，不会写入工厂工艺能力或产能，也不代表 NOMI 已完成核验或认证。" />
      <div className="panel-toolbar">
        <Typography.Title level={5}>企业可生产产品类型</Typography.Title>
        <Tag color="default">独立申报区块</Tag>
      </div>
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
          <ProductCategorySelect
            categories={categories}
            value={categoryCode}
            onChange={setCategoryCode}
            sourceLabel={sourceLabel}
            source={source}
            idPrefix="capability-category"
          />
          <div className="capability-grid">
            <div className="invite-field">
              <label htmlFor="capability-scope"><Typography.Text strong>生产组织方式</Typography.Text></label>
              <Select id="capability-scope" style={{ width: "100%" }} value={scope}
                options={(Object.keys(CAPABILITY_SCOPE_LABELS) as CapabilityScope[]).map((value) => ({ value, label: CAPABILITY_SCOPE_LABELS[value] }))}
                onChange={setScope} />
            </div>
            <div className="invite-field">
              <label htmlFor="capability-factory"><Typography.Text strong>关联工厂（可选）</Typography.Text></label>
              <Select id="capability-factory" style={{ width: "100%" }} allowClear value={factoryId}
                placeholder="不指定具体工厂" onChange={setFactoryId}
                options={factories.map((item) => ({ value: item.factory_id, label: item.profile_name }))} />
            </div>
          </div>
          <div className="invite-field">
            <label htmlFor="capability-note"><Typography.Text strong>申报说明（可选）</Typography.Text></label>
            <Input.TextArea id="capability-note" rows={2} maxLength={500} value={note}
              placeholder="例如主要规格、外协工序范围；企业原始说明将原样保留"
              onChange={(event) => setNote(event.target.value)} />
          </div>
          <Space>
            <Button onClick={addDeclaration}>添加到本地清单</Button>
            <Typography.Text className="page-note">能力声明接口尚未就绪，添加仅在本页草稿中生效。</Typography.Text>
          </Space>
        </div>
        )
      ) : <Typography.Text type="secondary">当前账号为查看者，不能申报企业可生产产品类型。</Typography.Text>}
      {feedback && <Alert type="warning" showIcon message={feedback} />}
      <List
        size="small"
        dataSource={declarations}
        locale={{ emptyText: "尚未申报可生产产品类型" }}
        renderItem={(item) => (
          <List.Item actions={[
            <Button key="remove" type="link" danger size="small" onClick={() => setDeclarations((current) => current.filter((row) => row !== item))}>移除</Button>,
          ]}>
            <List.Item.Meta
              title={<Space wrap><strong>{item.category_label}</strong><Tag>{CAPABILITY_SCOPE_LABELS[item.capability_scope]}</Tag><Tag color="default">未提交</Tag></Space>}
              description={item.declaration_note || "无补充说明"}
            />
          </List.Item>
        )}
      />
      <Typography.Paragraph className="page-note">
        申报类别不产生产品档案；工厂工艺能力、产能记录与企业可生产产品类型是三类不同事实，系统不会互相推导。
      </Typography.Paragraph>
    </div>
  );
}
