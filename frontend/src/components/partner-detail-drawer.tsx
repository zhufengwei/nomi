"use client";

import { Alert, Descriptions, Drawer, List, Spin, Tag, Typography } from "antd";
import { useEffect, useState } from "react";
import { apiErrorMessage, apiFetch } from "@/lib/api";
import { MOQ_DISCLOSURE_NOTICE, directoryMoqOf, moqDisplayText } from "@/lib/product-directory-moq";
import { useAuth } from "@/components/auth-provider";

/** 后端目前只返回 product_id / product_name；多余字段留给后续 MOQ 契约补齐。 */
interface PartnerProduct {
  product_id: string;
  product_name: string;
  [key: string]: unknown;
}

interface PartnerDetail {
  enterprise_id: string;
  legal_name?: string | null;
  country_code?: string | null;
  registered_city?: string | null;
  registered_admin_area_1?: string | null;
  business_types: string[];
  products: PartnerProduct[];
  factories: { factory_id: string; factory_name?: string | null; location?: string | null }[];
  is_bookmarked: boolean;
  note?: string | null;
  relationship?: { relationship_id: string; relationship_type: string; accepted_at?: string | null; direction: string } | null;
  public_profile_available: boolean;
}
interface DetailState {
  enterpriseId: string | null;
  targetEnterpriseId: string | null;
  detail: PartnerDetail | null;
  error: string;
}

export function PartnerDetailDrawer({
  open,
  enterpriseId,
  onClose,
}: {
  open: boolean;
  enterpriseId: string | null;
  onClose: () => void;
}) {
  const { selectedEnterpriseId } = useAuth();
  const [state, setState] = useState<DetailState>({
    enterpriseId: null, targetEnterpriseId: null, detail: null, error: "",
  });

  useEffect(() => {
    if (!open || !enterpriseId || !selectedEnterpriseId) return;
    let active = true;
    apiFetch<PartnerDetail>(
      `workbench/partners/${enterpriseId}?enterprise_id=${encodeURIComponent(selectedEnterpriseId)}`,
    )
      .then((detail) => {
        if (active) setState({
          enterpriseId: selectedEnterpriseId,
          targetEnterpriseId: enterpriseId,
          detail,
          error: "",
        });
      })
      .catch((reason: unknown) => {
        if (active) setState({
          enterpriseId: selectedEnterpriseId,
          targetEnterpriseId: enterpriseId,
          detail: null,
          error: apiErrorMessage(reason),
        });
      });
    return () => { active = false; };
  }, [open, enterpriseId, selectedEnterpriseId]);

  const matches = state.enterpriseId === selectedEnterpriseId
    && state.targetEnterpriseId === enterpriseId;
  const detail = matches ? state.detail : null;
  const error = matches ? state.error : "";
  const loading = open && Boolean(enterpriseId && selectedEnterpriseId) && !matches;

  return (
    <Drawer
      title={detail?.legal_name || "企业资料"}
      open={open}
      onClose={onClose}
      width={680}
    >
      {loading ? <Spin /> : error ? <Alert type="error" showIcon message={error} /> : detail ? (
        <div className="partner-detail-content">
          {!detail.public_profile_available && (
            <Alert type="info" showIcon message="企业已调整公开范围" description="该企业仍保留在当前企业的收藏或合作记录中，但已撤回对外展示的企业资料。" />
          )}
          <Descriptions bordered size="small" column={1} items={[
            { key: "name", label: "企业名称", children: detail.legal_name || "企业已调整公开范围" },
            { key: "location", label: "地区", children: [detail.registered_city, detail.registered_admin_area_1, detail.country_code].filter(Boolean).join(" · ") || "未向当前访问范围披露" },
            { key: "bookmark", label: "收藏状态", children: detail.is_bookmarked ? <Tag color="blue">已收藏</Tag> : "未收藏" },
            { key: "note", label: "当前企业内部备注", children: detail.note || "暂无内部备注" },
            { key: "relationship", label: "合作关系", children: detail.relationship ? <Tag color="green">{detail.relationship.relationship_type}</Tag> : "尚未建立合作关系" },
          ]} />
          {detail.business_types.length > 0 && (
            <section>
              <Typography.Title level={5}>主营业务类型</Typography.Title>
              <div className="tag-line">{detail.business_types.map((item) => <Tag key={item}>{item}</Tag>)}</div>
            </section>
          )}
          <section>
            <Typography.Title level={5}>公开产品</Typography.Title>
            <List size="small" dataSource={detail.products} locale={{ emptyText: "企业未向当前访问范围披露产品，或尚未登记产品" }}
              renderItem={(item) => (
                <List.Item>
                  <div>
                    <div>{item.product_name}</div>
                    <div className="table-subtext">{moqDisplayText(directoryMoqOf(item)) || "未披露 MOQ"}</div>
                  </div>
                </List.Item>
              )} />
          </section>
          <section>
            <Typography.Title level={5}>公开工厂</Typography.Title>
            <List size="small" dataSource={detail.factories} locale={{ emptyText: "企业未向当前访问范围披露工厂信息" }}
              renderItem={(item) => <List.Item>
                <div><strong>{item.factory_name || "工厂名称未披露"}</strong><div className="table-subtext">{item.location || "位置未披露"}</div></div>
              </List.Item>} />
          </section>
          <Typography.Paragraph className="page-note">
            {MOQ_DISCLOSURE_NOTICE} 页面只展示目标企业授权给平台目录的字段；企业撤回披露后，相关公开字段会隐藏，当前企业自己的收藏备注仍由当前企业管理。
          </Typography.Paragraph>
        </div>
      ) : null}
    </Drawer>
  );
}
