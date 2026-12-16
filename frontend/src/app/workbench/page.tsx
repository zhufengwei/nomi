"use client";

import { Alert, Col, Row, Spin, Typography } from "antd";
import { useEffect, useState } from "react";
import { apiErrorMessage, apiFetch } from "@/lib/api";
import { useAuth } from "@/components/auth-provider";

interface Summary {
  product_count: number;
  factory_count: number;
  partner_count: number;
  incoming_request_count: number;
  sent_request_count: number;
  unread_conversation_count: number;
}

interface SummaryState {
  enterpriseId: string | null;
  data: Summary;
  error: string;
}

const emptySummary: Summary = {
  product_count: 0,
  factory_count: 0,
  partner_count: 0,
  incoming_request_count: 0,
  sent_request_count: 0,
  unread_conversation_count: 0,
};

export default function WorkbenchHomePage() {
  const { selectedEnterpriseId, organizations } = useAuth();
  const [state, setState] = useState<SummaryState>({ enterpriseId: null, data: emptySummary, error: "" });

  useEffect(() => {
    if (!selectedEnterpriseId) return;
    let active = true;
    apiFetch<Summary>(`workbench/summary?enterprise_id=${encodeURIComponent(selectedEnterpriseId)}`)
      .then((data) => { if (active) setState({ enterpriseId: selectedEnterpriseId, data, error: "" }); })
      .catch((reason: unknown) => {
        if (active) setState({ enterpriseId: selectedEnterpriseId, data: emptySummary, error: apiErrorMessage(reason) });
      });
    return () => { active = false; };
  }, [selectedEnterpriseId]);

  const current = organizations.find((item) => item.enterprise_id === selectedEnterpriseId);
  const summary = state.enterpriseId === selectedEnterpriseId ? state.data : emptySummary;
  const loading = Boolean(selectedEnterpriseId && state.enterpriseId !== selectedEnterpriseId);
  const error = state.enterpriseId === selectedEnterpriseId ? state.error : "";
  const stats = [
    ["产品档案", summary.product_count],
    ["关联工厂", summary.factory_count],
    ["合作伙伴", summary.partner_count],
    ["未读合作消息", summary.unread_conversation_count],
  ];

  return (
    <>
      <div className="page-heading">
        <div>
          <Typography.Title level={2}>工作台概览</Typography.Title>
          <Typography.Paragraph>查看当前企业的供应商资料与合作业务概况。</Typography.Paragraph>
        </div>
      </div>
      {error && <Alert className="page-error" type="error" showIcon message={error} />}
      {loading ? <Spin /> : (
        <Row gutter={[16, 16]}>
          {stats.map(([label, value]) => (
            <Col xs={12} xl={6} key={label}>
              <div className="stat-card">
                <div className="stat-label">{label}</div>
                <div className="stat-value">{value}</div>
              </div>
            </Col>
          ))}
        </Row>
      )}
      <div className="content-panel dashboard-intro">
        <div className="panel-toolbar"><strong>企业信息</strong></div>
        <div className="panel-body">
          <div className="company-name">{current?.legal_name || "—"}</div>
          <div className="page-note">
            当前成员角色：{current?.membership_role || "—"}。企业资料由企业成员自主提交和维护，平台根据权限管理资料披露范围。
          </div>
          <div className="summary-secondary">
            <span>收到的合作请求：{summary.incoming_request_count}</span>
            <span>发出的合作请求：{summary.sent_request_count}</span>
            <span>合作伙伴收藏：{summary.partner_count}</span>
          </div>
        </div>
      </div>
    </>
  );
}
