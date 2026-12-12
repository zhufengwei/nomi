"use client";

import { Alert, Button, Input, Space, TreeSelect, Typography } from "antd";

import {
  buildCategoryTree,
  canPersistCategory,
  categoryPathLabel,
  categoryPersistBlockReason,
  legacyCategoryCompat,
  TAXONOMY_PENDING_REVIEW,
  type CategorySourceKind,
  type NomiCategory,
} from "@/lib/product-taxonomy";
import { CATEGORY_WRITEBACK_BADGE, CATEGORY_WRITEBACK_NOTICE } from "@/lib/product-save-payload";

interface ProductCategorySelectProps {
  categories: NomiCategory[];
  value?: string | null;
  onChange: (code: string | null) => void;
  /** 企业自定义/历史自由文本分类，保留兼容入口，不作为唯一分类方式。 */
  legacyValue?: string;
  onLegacyChange?: (value: string) => void;
  disabled?: boolean;
  sourceLabel?: string;
  /**
   * 分类数据源。非 `api` 时（契约样例 / 尚未发布）选择器直接禁用 ——
   * 样例分类不可写入正式档案，允许选中只会把用户带进「选了也存不了」的死角。
   */
  source?: CategorySourceKind;
  idPrefix?: string;
  /**
   * 当调用方仍只能提交兼容分类名称（NOMI code/version 写入端点未就绪）时置为
   * `true`，在选择器旁常驻警示，避免用户误以为已保存正式 NOMI 主分类。
   */
  writebackPending?: boolean;
}

/**
 * NOMI 主分类选择器 + 企业自定义分类兼容入口。
 * 只负责选择与展示；写库由调用方通过现有 API 完成，未就绪的字段不提交。
 */
export function ProductCategorySelect({
  categories,
  value,
  onChange,
  legacyValue,
  onLegacyChange,
  disabled,
  sourceLabel,
  source,
  idPrefix = "product-category",
  writebackPending = false,
}: ProductCategorySelectProps) {
  const treeData = buildCategoryTree(categories);
  const selectedPath = categoryPathLabel(value, categories);
  const legacy = legacyCategoryCompat(legacyValue, categories);
  const persistBlocked = source ? !canPersistCategory(source) : false;
  const blockedReason = source ? categoryPersistBlockReason(source) : "";
  /**
   * 把下拉挂到当前容器（抽屉/弹窗）而不是 body：
   * 窄抽屉里 select 靠近底部时，body 定位的下拉会被视口边缘逼成向上翻转、
   * 直接压在 trigger 上，列表首屏被自身输入框遮住（P3，真实用户也难点）。
   * 挂到容器内后下拉跟随容器滚动，也不会被视口边界裁切。
   */
  const popupContainer = (node: HTMLElement | null) => {
    const host = node?.closest(".ant-drawer-body, .ant-modal-body, .ant-modal-content, .ant-modal-wrap");
    return (host as HTMLElement | null) || document.body;
  };

  return (
    <div className="product-category-select">
      <div className="invite-field">
        <label htmlFor={`${idPrefix}-tree`}>
          <Typography.Text strong>NOMI 主分类（一个产品一个主分类）</Typography.Text>
        </label>
        <TreeSelect
          id={`${idPrefix}-tree`}
          treeData={treeData}
          value={value || undefined}
          onChange={(next: string | undefined) => onChange(next || null)}
          showSearch
          treeDefaultExpandAll
          virtual={false}
          treeNodeFilterProp="title"
          allowClear
          listHeight={240}
          getPopupContainer={popupContainer}
          disabled={disabled || persistBlocked}
          placeholder={persistBlocked ? "平台分类未发布，暂不可选择" : "按 NOMI 分类树选择"}
          style={{ width: "100%" }}
        />
        {persistBlocked && (
          <Alert
            className="category-persist-blocked"
            type="error"
            showIcon
            message="NOMI 分类暂不可写入正式档案"
            description={blockedReason}
          />
        )}
        {selectedPath && (
          <Typography.Text type="secondary">
            已选路径：{selectedPath}
            {writebackPending ? `（${CATEGORY_WRITEBACK_BADGE}）` : ""}
          </Typography.Text>
        )}
        {sourceLabel && <Typography.Text className="page-note">分类数据源：{sourceLabel}</Typography.Text>}
        {TAXONOMY_PENDING_REVIEW.map((item) => (
          <Typography.Text className="page-note taxonomy-pending-note" key={item.label}>
            「{item.label}」属 {item.parent_label}（{item.parent_code}）的待运营评审占位子类：不分配正式编码、不可选择、不进入入库选择范围。
          </Typography.Text>
        ))}
        {writebackPending && (
          <Alert
            className="category-writeback-notice"
            type="warning"
            showIcon
            message={CATEGORY_WRITEBACK_BADGE}
            description={CATEGORY_WRITEBACK_NOTICE}
          />
        )}
      </div>
      {onLegacyChange && (
        <div className="invite-field">
          <label htmlFor={`${idPrefix}-legacy`}>
            <Typography.Text strong>企业自定义分类（历史兼容，可选）</Typography.Text>
          </label>
          <Input
            id={`${idPrefix}-legacy`}
            value={legacyValue || ""}
            onChange={(event) => onLegacyChange(event.target.value)}
            maxLength={160}
            disabled={disabled}
            placeholder="旧数据或企业自有分类名称，将原样保留"
          />
          {legacy.label && (
            <Alert
              type="info"
              showIcon
              message={`保留企业原始分类：${legacy.label}`}
              description={legacy.suggested_code
                ? <Space wrap>该名称与平台分类「{categoryPathLabel(legacy.suggested_code, categories)}」同名，可显式采用平台分类，系统不会自动改写。
                    {/*
                      与主选择器保持同一门禁：fixture / not_published / 接口失败时，
                      「采用建议分类」等于绕过禁用状态把样例编码写进表单，必须一并封堵。
                    */}
                    <Button size="small" onClick={() => onChange(legacy.suggested_code)} disabled={disabled || persistBlocked}>采用建议分类</Button>
                  </Space>
                : "该名称不在 NOMI 分类树中，按企业自定义分类保留，不会被静默丢弃或自动映射。"}
            />
          )}
        </div>
      )}
    </div>
  );
}
