"use client";

import { Alert, Descriptions, Drawer, List, Spin, Tag, Typography } from "antd";
import { useEffect, useState } from "react";
import { apiErrorMessage, apiFetch } from "@/lib/api";
import { MOQ_DISCLOSURE_NOTICE, directoryMoqsOf, moqDisplayText } from "@/lib/product-directory-moq";
import { productionRelationLabel } from "@/lib/product-production-relation";

/**
 * F-06：采购端目录产品详情。
 *
 * 唯一数据源是 `GET /directory/products/{product_id}`（PR #35 `supplier_directory.py:654-678`），
 * 该响应带 `moqs` 且不带价格字段；列表接口与 partner detail 响应都没有 MOQ。
 * 本组件只渲染产品标识字段与 MOQ，不渲染任何价格/商业条款字段。
 */
export interface DirectoryProductDetail {
  product_id: string;
  product_name: string;
  brand_name?: string | null;
  description?: string | null;
  primary_platform_category?: string | null;
  enterprise?: { enterprise_id: string; legal_name?: string | null } | null;
  factories?: { factory_id: string; factory_name?: string | null; production_relation_type?: string | null }[];
  models?: { model_code?: string | null; model_name?: string | null }[];
  moqs?: unknown[];
}

interface DetailState {
  productId: string | null;
  detail: DirectoryProductDetail | null;
  error: string;
}

export function DirectoryProductDetailDrawer({
  open,
  productId,
  onClose,
}: {
  open: boolean;
  productId: string | null;
  onClose: () => void;
}) {
  const [state, setState] = useState<DetailState>({ productId: null, detail: null, error: "" });

  useEffect(() => {
    if (!open || !productId) return;
    let active = true;
    apiFetch<DirectoryProductDetail>(`directory/products/${encodeURIComponent(productId)}`)
      .then((detail) => { if (active) setState({ productId, detail, error: "" }); })
      .catch((reason: unknown) => {
        if (active) setState({ productId, detail: null, error: apiErrorMessage(reason) });
      });
    return () => { active = false; };
  }, [open, productId]);

  const matches = state.productId === productId;
  const detail = matches ? state.detail : null;
  const error = matches ? state.error : "";
  const loading = open && Boolean(productId) && !matches;
  const moqs = directoryMoqsOf(detail);

  return (
    <Drawer title={detail?.product_name || "目录产品详情"} open={open} onClose={onClose} width={680}>
      {loading ? <Spin /> : error ? <Alert type="error" showIcon message={error} /> : detail ? (
        <div className="partner-detail-content">
          <Descriptions bordered size="small" column={1} items={[
            { key: "name", label: "产品名称", children: detail.product_name },
            { key: "brand", label: "品牌", children: detail.brand_name || "未披露" },
            { key: "enterprise", label: "所属企业", children: detail.enterprise?.legal_name || "未披露" },
            { key: "category", label: "平台主分类", children: detail.primary_platform_category || "未关联" },
          ]} />
          <section>
            <Typography.Title level={5}>最小起订量（MOQ）</Typography.Title>
            {moqs.length ? (
              <List size="small" dataSource={moqs}
                renderItem={(item) => <List.Item>{moqDisplayText(item)}</List.Item>} />
            ) : <Typography.Text type="secondary">未披露 MOQ</Typography.Text>}
          </section>
          {detail.factories && detail.factories.length > 0 && (
            <section>
              <Typography.Title level={5}>披露的生产工厂</Typography.Title>
              <List size="small" dataSource={detail.factories}
                renderItem={(item) => (
                  <List.Item>
                    {item.factory_name || "工厂名称未披露"}
                    {item.production_relation_type ? <Tag>{productionRelationLabel(item.production_relation_type)}</Tag> : null}
                  </List.Item>
                )} />
            </section>
          )}
          <Typography.Paragraph className="page-note">
            {MOQ_DISCLOSURE_NOTICE} 本页数据来自采购目录产品详情接口，只展示平台目录已披露字段。
          </Typography.Paragraph>
        </div>
      ) : null}
    </Drawer>
  );
}
