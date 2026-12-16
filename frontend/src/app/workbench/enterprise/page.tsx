"use client";

import { Alert, App as AntApp, Button, Descriptions, Input, Modal, Select, Spin, Tag, Typography } from "antd";
import { useEffect, useLayoutEffect, useRef, useState, useSyncExternalStore } from "react";
import { apiErrorMessage, apiFetch } from "@/lib/api";
import { useAuth } from "@/components/auth-provider";
import { isEnterpriseEditCurrent } from "@/lib/enterprise-profile-edit-context";
import {
  EnterpriseProfileRequestController,
  enterpriseProfileView,
} from "@/lib/enterprise-profile-request";

interface EnterpriseProfile {
  enterprise_id: string;
  legal_name: string;
  country_code?: string | null;
  registration_authority?: string | null;
  registration_number?: string | null;
  legal_form?: string | null;
  established_on?: string | null;
  registration_status?: string | null;
  registered_country_code?: string | null;
  registered_admin_area_1?: string | null;
  registered_city?: string | null;
  registered_address_line?: string | null;
  registered_postal_code?: string | null;
  profile_description?: string | null;
  business_types: string[];
  record_status?: string;
  updated_at?: string | null;
}

interface ProfileDraft {
  legal_name: string;
  country_code: string;
  registration_authority: string;
  registration_number: string;
  legal_form: string;
  established_on: string;
  registration_status: string;
  registered_country_code: string;
  registered_admin_area_1: string;
  registered_city: string;
  registered_address_line: string;
  registered_postal_code: string;
  profile_description: string;
  business_types: string[];
}

const BUSINESS_TYPE_OPTIONS = [
  { value: "manufacturer", label: "制造商" },
  { value: "trader", label: "贸易商" },
  { value: "brand_owner", label: "品牌方" },
  { value: "distributor", label: "分销商" },
  { value: "service_provider", label: "服务商" },
  { value: "other", label: "其他" },
];

const REGISTRATION_STATUS_OPTIONS = [
  { value: "active", label: "存续" },
  { value: "inactive", label: "停业" },
  { value: "deregistered", label: "注销" },
  { value: "suspended", label: "中止" },
  { value: "unknown", label: "未知" },
];

function optionLabel(options: { value: string; label: string }[], value?: string | null) {
  return options.find((option) => option.value === value)?.label || value || "—";
}

function emptyDraft(profile: EnterpriseProfile | null): ProfileDraft {
  return {
    legal_name: profile?.legal_name || "",
    country_code: profile?.country_code || "",
    registration_authority: profile?.registration_authority || "",
    registration_number: profile?.registration_number || "",
    legal_form: profile?.legal_form || "",
    established_on: profile?.established_on?.slice(0, 10) || "",
    registration_status: profile?.registration_status || "unknown",
    registered_country_code: profile?.registered_country_code || "",
    registered_admin_area_1: profile?.registered_admin_area_1 || "",
    registered_city: profile?.registered_city || "",
    registered_address_line: profile?.registered_address_line || "",
    registered_postal_code: profile?.registered_postal_code || "",
    profile_description: profile?.profile_description || "",
    business_types: profile?.business_types || [],
  };
}

export default function EnterpriseProfilePage() {
  const { selectedEnterpriseId, organizations } = useAuth();
  const { message } = AntApp.useApp();
  const selectedEnterpriseIdRef = useRef(selectedEnterpriseId);
  const [previousSelectedEnterpriseId, setPreviousSelectedEnterpriseId] = useState(selectedEnterpriseId);
  const [reloadToken, setReloadToken] = useState(0);
  const [editOpen, setEditOpen] = useState(false);
  const [editEnterpriseId, setEditEnterpriseId] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [draft, setDraft] = useState<ProfileDraft>(emptyDraft(null));
  const [controller] = useState(() => new EnterpriseProfileRequestController<EnterpriseProfile>());
  const loadState = useSyncExternalStore(
    controller.subscribe,
    controller.getState,
    controller.getState,
  );

  const organization = organizations.find((item) => item.enterprise_id === selectedEnterpriseId);
  const canWrite = ["owner", "admin", "editor"].includes(organization?.membership_role || "viewer");
  const { loading, profile, error, canRetry } = enterpriseProfileView(loadState, selectedEnterpriseId);
  const editContextIsCurrent = isEnterpriseEditCurrent(editEnterpriseId, selectedEnterpriseId);

  if (previousSelectedEnterpriseId !== selectedEnterpriseId) {
    setPreviousSelectedEnterpriseId(selectedEnterpriseId);
    setEditOpen(false);
    setEditEnterpriseId(null);
    setDraft(emptyDraft(null));
  }

  useLayoutEffect(() => {
    selectedEnterpriseIdRef.current = selectedEnterpriseId;
  }, [selectedEnterpriseId]);

  useEffect(() => {
    controller.activate();
    return () => controller.dispose();
  }, [controller]);


  useEffect(() => {
    if (!selectedEnterpriseId) {
      controller.reset();
      return;
    }
    const token = controller.start(selectedEnterpriseId);
    if (!token) return;
    const abort = new AbortController();
    apiFetch<EnterpriseProfile>(
      `workbench/enterprise-profile?enterprise_id=${encodeURIComponent(selectedEnterpriseId)}`,
      { signal: abort.signal },
    )
      .then((data) => {
        controller.succeed(token, data);
      })
      .catch((reason: unknown) => {
        if (abort.signal.aborted) return;
        controller.fail(token, apiErrorMessage(reason));
      });
    return () => { abort.abort(); };
  }, [selectedEnterpriseId, reloadToken, controller]);

  function retryLoad() {
    if (!selectedEnterpriseId) return;
    setReloadToken((value) => value + 1);
  }

  function openEdit() {
    if (!profile) return;
    setDraft(emptyDraft(profile));
    setEditEnterpriseId(profile.enterprise_id);
    setEditOpen(true);
  }

  function patchDraft(patch: Partial<ProfileDraft>) {
    setDraft((current) => ({ ...current, ...patch }));
  }

  async function saveProfile() {
    if (!selectedEnterpriseId || !profile || !editContextIsCurrent) return;
    const enterpriseId = editEnterpriseId;
    if (!enterpriseId || profile.enterprise_id !== enterpriseId || enterpriseId !== selectedEnterpriseId) return;
    if (!draft.legal_name.trim()) {
      message.warning("请填写企业法定名称");
      return;
    }
    if (!draft.country_code.trim() || draft.country_code.trim().length !== 2) {
      message.warning("国家代码须为两位 ISO 代码");
      return;
    }
    const hasAuthority = draft.registration_authority.trim() !== "";
    const hasNumber = draft.registration_number.trim() !== "";
    if (hasAuthority !== hasNumber) {
      message.warning("登记机关与登记编号必须同时填写或同时留空");
      return;
    }
    setBusy(true);
    try {
      const saved = await apiFetch<EnterpriseProfile>("workbench/enterprise-profile", {
        method: "PUT",
        body: JSON.stringify({
          enterprise_id: enterpriseId,
          legal_name: draft.legal_name.trim(),
          country_code: draft.country_code.trim().toUpperCase(),
          registration_authority: draft.registration_authority.trim() || null,
          registration_number: draft.registration_number.trim() || null,
          legal_form: draft.legal_form.trim() || null,
          established_on: draft.established_on || null,
          registration_status: draft.registration_status,
          registered_country_code: draft.registered_country_code.trim().toUpperCase() || null,
          registered_admin_area_1: draft.registered_admin_area_1.trim() || null,
          registered_city: draft.registered_city.trim() || null,
          registered_address_line: draft.registered_address_line.trim() || null,
          registered_postal_code: draft.registered_postal_code.trim() || null,
          profile_description: draft.profile_description.trim() || null,
          business_types: draft.business_types,
          expected_updated_at: profile.updated_at || null,
        }),
      });
      if (selectedEnterpriseIdRef.current === enterpriseId && controller.updateProfile(enterpriseId, saved)) {
        setEditOpen(false);
        setEditEnterpriseId(null);
        message.success("企业档案已保存");
      }
    } catch (reason) {
      if (editEnterpriseId === selectedEnterpriseIdRef.current) message.error(apiErrorMessage(reason));
    } finally {
      setBusy(false);
    }
  }

  const registeredAddress = [
    profile?.registered_address_line,
    profile?.registered_city,
    profile?.registered_admin_area_1,
    profile?.registered_postal_code,
  ].filter(Boolean).join(" · ");

  return (
    <>
      <div className="page-heading">
        <div>
          <Typography.Title level={2}>企业档案</Typography.Title>
          <Typography.Paragraph>查看并维护当前企业的法定主体、登记信息与业务类型。</Typography.Paragraph>
        </div>
        {canWrite && profile && (
          <Button type="primary" onClick={openEdit}>编辑企业档案</Button>
        )}
      </div>
      {!loading && error && (
        <Alert
          className="page-error"
          type="error"
          showIcon
          message="企业档案加载失败"
          description={error}
          action={canRetry ? <Button size="small" onClick={retryLoad}>重试</Button> : undefined}
        />
      )}
      {loading ? <Spin /> : profile ? (
        <div className="content-panel">
          <Descriptions size="small" bordered column={{ xs: 1, sm: 2 }} items={[
            { key: "legal_name", label: "法定名称", children: profile.legal_name },
            { key: "country_code", label: "国家代码", children: profile.country_code || "—" },
            { key: "legal_form", label: "企业形式", children: profile.legal_form || "—" },
            { key: "established_on", label: "成立日期", children: profile.established_on?.slice(0, 10) || "—" },
            { key: "registration_authority", label: "登记机关", children: profile.registration_authority || "—" },
            { key: "registration_number", label: "登记编号", children: profile.registration_number || "—" },
            { key: "registration_status", label: "登记状态", children: <Tag>{optionLabel(REGISTRATION_STATUS_OPTIONS, profile.registration_status)}</Tag> },
            { key: "registered_country_code", label: "注册国家/地区", children: profile.registered_country_code || "—" },
            { key: "registered_city", label: "注册城市", children: profile.registered_city || "—" },
            { key: "registered_admin_area_1", label: "注册省/州", children: profile.registered_admin_area_1 || "—" },
            { key: "registered_address_line", label: "注册地址", children: profile.registered_address_line || "—" },
            { key: "registered_postal_code", label: "邮政编码", children: profile.registered_postal_code || "—" },
            {
              key: "business_types",
              label: "业务类型",
              children: profile.business_types.length
                ? profile.business_types.map((type) => <Tag key={type}>{optionLabel(BUSINESS_TYPE_OPTIONS, type)}</Tag>)
                : "—",
            },
            { key: "profile_description", label: "企业简介", children: profile.profile_description || "—", span: 2 },
          ]} />
          <Typography.Paragraph className="page-note">
            注册地址：{registeredAddress || "—"}
          </Typography.Paragraph>
        </div>
      ) : !error ? (
        <Alert type="info" showIcon message="暂无可读取的企业档案" />
      ) : null}

      <Modal
        title="编辑企业档案"
        open={editOpen && editContextIsCurrent}
        onCancel={() => { setEditOpen(false); setEditEnterpriseId(null); }}
        onOk={() => void saveProfile()}
        confirmLoading={busy}
        okText="保存"
        width={760}
      >
        <div className="invite-field"><Typography.Text strong>法定名称</Typography.Text>
          <Input value={draft.legal_name} onChange={(event) => patchDraft({ legal_name: event.target.value })} maxLength={300} />
        </div>
        <div className="form-grid-two">
          <div className="invite-field"><Typography.Text strong>国家代码（ISO 两位）</Typography.Text>
            <Input value={draft.country_code} onChange={(event) => patchDraft({ country_code: event.target.value.toUpperCase() })} maxLength={2} />
          </div>
          <div className="invite-field"><Typography.Text strong>企业形式</Typography.Text>
            <Input value={draft.legal_form} onChange={(event) => patchDraft({ legal_form: event.target.value })} maxLength={120} />
          </div>
          <div className="invite-field"><Typography.Text strong>成立日期</Typography.Text>
            <Input type="date" value={draft.established_on} onChange={(event) => patchDraft({ established_on: event.target.value })} />
          </div>
          <div className="invite-field"><Typography.Text strong>登记状态</Typography.Text>
            <Select style={{ width: "100%" }} value={draft.registration_status} onChange={(value) => patchDraft({ registration_status: value })} options={REGISTRATION_STATUS_OPTIONS} />
          </div>
          <div className="invite-field"><Typography.Text strong>登记机关</Typography.Text>
            <Input value={draft.registration_authority} onChange={(event) => patchDraft({ registration_authority: event.target.value })} maxLength={200} />
          </div>
          <div className="invite-field"><Typography.Text strong>登记编号</Typography.Text>
            <Input value={draft.registration_number} onChange={(event) => patchDraft({ registration_number: event.target.value })} maxLength={160} />
          </div>
          <div className="invite-field"><Typography.Text strong>注册国家/地区</Typography.Text>
            <Input value={draft.registered_country_code} onChange={(event) => patchDraft({ registered_country_code: event.target.value.toUpperCase() })} maxLength={2} />
          </div>
          <div className="invite-field"><Typography.Text strong>注册省/州</Typography.Text>
            <Input value={draft.registered_admin_area_1} onChange={(event) => patchDraft({ registered_admin_area_1: event.target.value })} maxLength={160} />
          </div>
          <div className="invite-field"><Typography.Text strong>注册城市</Typography.Text>
            <Input value={draft.registered_city} onChange={(event) => patchDraft({ registered_city: event.target.value })} maxLength={160} />
          </div>
          <div className="invite-field"><Typography.Text strong>邮政编码</Typography.Text>
            <Input value={draft.registered_postal_code} onChange={(event) => patchDraft({ registered_postal_code: event.target.value })} maxLength={40} />
          </div>
        </div>
        <div className="invite-field"><Typography.Text strong>注册详细地址</Typography.Text>
          <Input value={draft.registered_address_line} onChange={(event) => patchDraft({ registered_address_line: event.target.value })} />
        </div>
        <div className="invite-field"><Typography.Text strong>业务类型</Typography.Text>
          <Select mode="multiple" allowClear style={{ width: "100%" }} value={draft.business_types} onChange={(value) => patchDraft({ business_types: value })} options={BUSINESS_TYPE_OPTIONS} />
        </div>
        <div className="invite-field"><Typography.Text strong>企业简介</Typography.Text>
          <Input.TextArea rows={3} value={draft.profile_description} onChange={(event) => patchDraft({ profile_description: event.target.value })} />
        </div>
        <Typography.Paragraph className="page-note">
          登记机关与登记编号需同时填写或同时留空；业务类型以后端枚举为准。保存结果、字段校验与并发冲突会在提交后明确提示。
        </Typography.Paragraph>
      </Modal>
    </>
  );
}
