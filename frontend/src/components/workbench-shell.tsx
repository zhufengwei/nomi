"use client";

import {
  App as AntApp,
  Alert,
  Avatar,
  Button,
  Drawer,
  Dropdown,
  Divider,
  Empty,
  Form,
  Input,
  Layout,
  List,
  Menu,
  Modal,
  Select,
  Space,
  Spin,
  Tag,
  Typography,
} from "antd";
import {
  AppstoreOutlined,
  FileOutlined,
  IdcardOutlined,
  LogoutOutlined,
  MenuOutlined,
  MessageOutlined,
  SearchOutlined,
  ContactsOutlined,
  ShopOutlined,
  TeamOutlined,
  UnorderedListOutlined,
  UserOutlined,
} from "@ant-design/icons";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useRef, useState, useSyncExternalStore } from "react";
import { useAuth } from "@/components/auth-provider";
import { apiErrorMessage, apiFetch } from "@/lib/api";

const navigation = [
  { key: "/workbench", icon: <AppstoreOutlined />, label: "工作台概览" },
  { key: "/workbench/enterprise", icon: <IdcardOutlined />, label: "企业档案" },
  { key: "/workbench/products", icon: <UnorderedListOutlined />, label: "产品中心" },
  { key: "/workbench/files", icon: <FileOutlined />, label: "文件中心" },
  { key: "/workbench/search", icon: <SearchOutlined />, label: "工作台搜索" },
  { key: "/workbench/factories", icon: <ShopOutlined />, label: "工厂档案" },
  { key: "/workbench/group-productions", icon: <TeamOutlined />, label: "生产拼单" },
  { key: "/workbench/messages", icon: <MessageOutlined />, label: "合作消息" },
  { key: "/workbench/partners", icon: <ContactsOutlined />, label: "客户与合作伙伴" },
  { key: "/workbench/members", icon: <UserOutlined />, label: "组织成员" },
];

/**
 * 移动端导航断点与 globals.css 的 @media (max-width: 900px) 保持一致。
 * 用 useSyncExternalStore 读 matchMedia，避免在 effect 里同步 setState
 * （react-hooks/set-state-in-effect）以及「首帧渲染桌面侧栏、之后再改」的闪烁。
 * 服务器快照固定 false（SSR 输出桌面形态，hydration 后由客户端快照校正）。
 */
const MOBILE_NAV_QUERY = "(max-width: 900px)";
function subscribeMobileNav(onStoreChange: () => void) {
  const media = window.matchMedia(MOBILE_NAV_QUERY);
  media.addEventListener("change", onStoreChange);
  return () => media.removeEventListener("change", onStoreChange);
}
function getMobileNavSnapshot() {
  return window.matchMedia(MOBILE_NAV_QUERY).matches;
}
function getMobileNavServerSnapshot() {
  return false;
}

interface PendingInvitation {
  membership_id: string;
  enterprise_id: string;
  enterprise_name: string;
  membership_role: string;
  invited_by_name?: string | null;
  created_at: string;
}

interface ClaimRow {
  claim_id: string;
  enterprise_id: string;
  requested_role: string;
  justification: string;
  status: string;
  created_at: string;
  decision_reason?: string | null;
}

interface EnterpriseCreateValues {
  legal_name: string;
  country_code?: string;
  registration_authority?: string;
  registration_number?: string;
  legal_form?: string;
  registered_city?: string;
  profile_description?: string;
}

interface ClaimCreateValues {
  enterprise_id: string;
  requested_role: "owner" | "admin" | "editor" | "viewer";
  justification: string;
}

const CLAIM_STATUS_LABELS: Record<string, string> = {
  submitted: "已提交，等待平台审核",
  under_review: "平台审核中",
  approved: "已通过",
  rejected: "未通过",
  withdrawn: "已撤回",
};

function reviewStatusLabel(status: string | null | undefined): string {
  if (status === "approved") return "平台资料审核通过（非认证）";
  if (status === "rejected") return "平台资料审核未通过";
  if (status === "pending_review") return "待平台审核（非认证）";
  return "审核状态未记录";
}

function NoOrganizationPanel() {
  const { account, refreshOrganizations, logout } = useAuth();
  const { message } = AntApp.useApp();
  const router = useRouter();
  const [state, setState] = useState<{ items: PendingInvitation[]; error: string; loaded: boolean }>({
    items: [], error: "", loaded: false,
  });
  const [busyId, setBusyId] = useState<string | null>(null);
  const [createOpen, setCreateOpen] = useState(false);
  const [creating, setCreating] = useState(false);
  const [createForm] = Form.useForm<EnterpriseCreateValues>();
  const idempotencyKeyRef = useRef<string>("");
  const [claimOpen, setClaimOpen] = useState(false);
  const [claiming, setClaiming] = useState(false);
  const [claimForm] = Form.useForm<ClaimCreateValues>();
  const [myClaims, setMyClaims] = useState<ClaimRow[]>([]);

  useEffect(() => {
    let active = true;
    apiFetch<{ items: PendingInvitation[] }>("workbench/member-invitations")
      .then((data) => {
        if (active) setState({ items: data.items || [], error: "", loaded: true });
      })
      .catch((reason: unknown) => {
        if (active) setState({ items: [], error: apiErrorMessage(reason), loaded: true });
      });
    return () => { active = false; };
  }, []);

  const loadClaims = async () => {
    try {
      const data = await apiFetch<{ items: ClaimRow[] }>("workbench/enterprise-claims/mine");
      setMyClaims(data.items || []);
    } catch {
      setMyClaims([]);
    }
  };

  async function respond(invitation: PendingInvitation, action: "accept" | "decline") {
    setBusyId(invitation.membership_id);
    try {
      await apiFetch(`workbench/member-invitations/${invitation.membership_id}/${action}`, { method: "POST" });
      if (action === "accept") {
        await refreshOrganizations();
        message.success("已加入企业");
      } else {
        setState((current) => ({
          ...current,
          items: current.items.filter((item) => item.membership_id !== invitation.membership_id),
        }));
        message.success("已拒绝邀请");
      }
    } catch (reason) {
      message.error(apiErrorMessage(reason));
    } finally {
      setBusyId(null);
    }
  }

  function openCreate() {
    createForm.resetFields();
    createForm.setFieldsValue({ country_code: "CN" });
    // Reuse the same key for retries of the same submission attempt.
    idempotencyKeyRef.current = crypto.randomUUID();
    setCreateOpen(true);
  }

  async function submitCreate() {
    try {
      const values = await createForm.validateFields();
      setCreating(true);
      const payload = {
        legal_name: values.legal_name,
        country_code: (values.country_code || "CN").toUpperCase(),
        registration_authority: values.registration_authority?.trim() || null,
        registration_number: values.registration_number?.trim() || null,
        legal_form: values.legal_form?.trim() || null,
        registered_city: values.registered_city?.trim() || null,
        profile_description: values.profile_description?.trim() || null,
      };
      const created = await apiFetch<{
        enterprise_id: string;
        legal_name: string;
        membership_role: string;
        review_status: string;
        idempotent_replay: boolean;
      }>("workbench/enterprises", {
        method: "POST",
        headers: { "Idempotency-Key": idempotencyKeyRef.current },
        body: JSON.stringify(payload),
      });
      setCreateOpen(false);
      await refreshOrganizations();
      message.success(
        created.idempotent_replay
          ? "已恢复上次创建的企业（未重复创建）"
          : "企业已创建，你是企业所有者；当前处于待平台审核状态（非认证）",
      );
    } catch (reason) {
      if (reason && typeof reason === "object" && "errorFields" in reason) return;
      message.error(apiErrorMessage(reason));
    } finally {
      setCreating(false);
    }
  }

  async function submitClaim() {
    try {
      const values = await claimForm.validateFields();
      setClaiming(true);
      await apiFetch("workbench/enterprise-claims", {
        method: "POST",
        body: JSON.stringify(values),
      });
      setClaimOpen(false);
      claimForm.resetFields();
      message.success("企业权限申请已提交，需经平台审核通过后才会加入企业");
      await loadClaims();
    } catch (reason) {
      if (reason && typeof reason === "object" && "errorFields" in reason) return;
      message.error(apiErrorMessage(reason));
    } finally {
      setClaiming(false);
    }
  }

  async function handleLogout() {
    await logout();
    router.replace("/login");
  }

  return (
    <div className="auth-screen">
      <section className="auth-panel" style={{ width: "min(620px, 100%)" }}>
        <div className="auth-logo">NOMI</div>
        <Typography.Title level={3}>创建企业或加入企业</Typography.Title>
        <Typography.Paragraph type="secondary">
          新注册账号可以自助创建自己的企业并成为企业所有者，也可以接受企业管理员发出的邀请。
          创建后企业资料需经平台审核（仅资料审核，非认证），审核状态不影响你登录和有限使用工作台。
        </Typography.Paragraph>

        {account?.email_verified === false ? (
          <div data-testid="unverified-email-notice" style={{ marginBottom: 16 }}>
            <Alert
              type="warning"
              showIcon
              message="当前账号未完成邮箱验证"
              description="你可以登录并查看工作台，但暂时不能创建企业。请先在身份提供方完成邮箱验证后重新登录；本系统不支持短信或手机号验证。"
            />
          </div>
        ) : null}

        <Space wrap style={{ marginBottom: 16 }}>
          <Button type="primary" onClick={openCreate} data-testid="create-enterprise-button">
            创建企业
          </Button>
          <Button onClick={() => { void loadClaims(); setClaimOpen(true); }}>
            申请加入 / 认领已有企业
          </Button>
        </Space>

        <Typography.Title level={5}>待处理的企业邀请</Typography.Title>
        {state.error && <Alert type="error" showIcon message={state.error} style={{ marginBottom: 12 }} />}
        {!state.loaded ? <Spin /> : state.items.length === 0 ? (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无待处理的企业邀请" />
        ) : (
          <List
            dataSource={state.items}
            renderItem={(item) => (
              <List.Item>
                <List.Item.Meta
                  title={<strong>{item.enterprise_name}</strong>}
                  description={<span>邀请角色：{item.membership_role} · 邀请人：{item.invited_by_name || "企业管理员"}</span>}
                />
                <Space>
                  <Button type="primary" loading={busyId === item.membership_id} onClick={() => void respond(item, "accept")}>接受</Button>
                  <Button disabled={busyId === item.membership_id} onClick={() => void respond(item, "decline")}>拒绝</Button>
                </Space>
              </List.Item>
            )}
          />
        )}
        {myClaims.length ? (
          <>
            <Divider />
            <Typography.Title level={5}>我的企业权限申请</Typography.Title>
            <List
              size="small"
              dataSource={myClaims}
              renderItem={(item) => (
                <List.Item>
                  <List.Item.Meta
                    title={<span>企业 {item.enterprise_id}</span>}
                    description={
                      <span>
                        申请角色：{item.requested_role} ·{" "}
                        {CLAIM_STATUS_LABELS[item.status] || item.status}
                        {item.decision_reason ? ` · 审核意见：${item.decision_reason}` : ""}
                      </span>
                    }
                  />
                </List.Item>
              )}
            />
          </>
        ) : null}
        <Divider />
        <Typography.Title level={5}>已有企业资料？</Typography.Title>
        <Typography.Paragraph type="secondary">
          加入或变更已有企业必须通过受控审核流程：填写已有企业 ID 与申请理由，平台审核通过后才会创建成员关系。
          仅输入已存在企业的名称不能获得该企业访问权限。
        </Typography.Paragraph>
        <Button block onClick={() => router.push("/enroll")}>申请企业入驻</Button>
        <Button type="text" onClick={() => void handleLogout()}>退出登录</Button>
      </section>

      <Modal
        title="创建企业"
        open={createOpen}
        destroyOnHidden
        onCancel={() => setCreateOpen(false)}
        onOk={() => void submitCreate()}
        okText="创建企业"
        cancelText="取消"
        confirmLoading={creating}
        width={640}
      >
        <Alert
          type="info"
          showIcon
          style={{ marginBottom: 12 }}
          message="创建后你将成为企业所有者"
          description="企业资料提交后进入「待平台审核（非认证）」状态，可有限使用内部工作台能力；平台资料审核通过也不代表 NOMI 认证、担保或质量保证。"
        />
        <Form form={createForm} layout="vertical" requiredMark>
          <Form.Item
            name="legal_name"
            label="企业名称（与营业执照一致）"
            rules={[{ required: true, min: 2, max: 300, message: "请输入 2-300 个字符的企业名称" }]}
          >
            <Input placeholder="例如：杭州某某科技有限公司" />
          </Form.Item>
          <Form.Item name="country_code" label="国家/地区代码" rules={[{ required: true, max: 2 }]}>
            <Input placeholder="CN" maxLength={2} />
          </Form.Item>
          <Form.Item name="registration_authority" label="登记机关（选填）">
            <Input placeholder="例如：CN-SAMR" />
          </Form.Item>
          <Form.Item name="registration_number" label="统一社会信用代码 / 注册号（选填）">
            <Input placeholder="填写登记机关时需同时填写注册号" />
          </Form.Item>
          <Form.Item name="legal_form" label="企业类型（选填）">
            <Input placeholder="例如：有限责任公司" />
          </Form.Item>
          <Form.Item name="registered_city" label="注册城市（选填）">
            <Input placeholder="例如：杭州" />
          </Form.Item>
          <Form.Item name="profile_description" label="企业简介（选填）">
            <Input.TextArea rows={2} maxLength={2000} showCount />
          </Form.Item>
        </Form>
      </Modal>

      <Modal
        title="申请加入 / 认领已有企业"
        open={claimOpen}
        destroyOnHidden
        onCancel={() => setClaimOpen(false)}
        onOk={() => void submitClaim()}
        okText="提交申请"
        cancelText="取消"
        confirmLoading={claiming}
        width={600}
      >
        <Alert
          type="warning"
          showIcon
          style={{ marginBottom: 12 }}
          message="企业权限申请需平台审核"
          description="提交申请不会立即获得企业访问权限；管理员审核通过后才会建立成员关系。若申请所有者角色，会额外记录企业所有权变更审计。"
        />
        <Form form={claimForm} layout="vertical" requiredMark>
          <Form.Item
            name="enterprise_id"
            label="已有企业 ID（UUID）"
            rules={[
              { required: true, message: "请输入企业 ID" },
              {
                pattern: /^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$/,
                message: "请输入合法 UUID",
              },
            ]}
          >
            <Input placeholder="xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx" />
          </Form.Item>
          <Form.Item name="requested_role" label="申请角色" initialValue="editor" rules={[{ required: true }]}>
            <Select
              options={[
                { value: "editor", label: "编辑" },
                { value: "viewer", label: "只读" },
                { value: "admin", label: "管理员" },
                { value: "owner", label: "所有者" },
              ]}
            />
          </Form.Item>
          <Form.Item
            name="justification"
            label="申请理由与授权说明"
            rules={[{ required: true, min: 10, max: 2000, message: "请填写至少 10 个字符的申请理由" }]}
          >
            <Input.TextArea rows={4} maxLength={2000} showCount />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  );
}

export function WorkbenchShell({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { message } = AntApp.useApp();
  const {
    account,
    organizations,
    selectedEnterpriseId,
    setSelectedEnterpriseId,
    loading,
    logout,
  } = useAuth();
  const [platformReviewAccess, setPlatformReviewAccess] = useState(false);
  const [platformOperatorAccess, setPlatformOperatorAccess] = useState(false);
  const [platformAccessChecked, setPlatformAccessChecked] = useState(false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const isMobile = useSyncExternalStore(subscribeMobileNav, getMobileNavSnapshot, getMobileNavServerSnapshot);

  useEffect(() => {
    if (loading || !account) return;
    let active = true;
    Promise.allSettled([
      apiFetch("platform/supplier-applications?limit=1").then(() => true).catch(() => false),
      apiFetch<{ is_platform_operator?: boolean }>("platform/admin/me")
        .then((result) => Boolean(result.is_platform_operator))
        .catch(() => false),
    ]).then(([supplier, operator]) => {
      if (!active) return;
      setPlatformReviewAccess(supplier.status === "fulfilled" && supplier.value);
      setPlatformOperatorAccess(operator.status === "fulfilled" && operator.value);
      setPlatformAccessChecked(true);
    });
    return () => { active = false; };
  }, [account, loading]);

  useEffect(() => {
    if (!loading && !account) router.replace("/login");
  }, [account, loading, router]);

  async function handleLogout() {
    try {
      await logout();
      router.replace("/login");
    } catch {
      message.error("退出登录失败，请重试。");
    }
  }

  if (loading || !account) {
    return <div className="auth-screen"><Spin size="large" /></div>;
  }

  if (!organizations.length) {
    if (!platformAccessChecked) return <div className="auth-screen"><Spin size="large" /></div>;
    if (platformOperatorAccess || platformReviewAccess) return (
      <div className="auth-screen">
        <section className="auth-panel">
          <div className="auth-logo">NOMI</div>
          <Typography.Title level={3}>平台运营工作台</Typography.Title>
          <Typography.Paragraph type="secondary">
            当前账号拥有平台运营 / 审核访问权限，无需加入企业即可处理平台管理或入库审核。
          </Typography.Paragraph>
          {platformOperatorAccess ? (
            <Button type="primary" block onClick={() => router.push("/platform-admin/overview")}>
              进入平台管理后台
            </Button>
          ) : null}
          {platformReviewAccess ? (
            <Button type={platformOperatorAccess ? "default" : "primary"} block onClick={() => router.push("/platform/review")}>
              进入供应商入库审核
            </Button>
          ) : null}
          <Button type="text" onClick={() => void handleLogout()}>退出登录</Button>
        </section>
      </div>
    );
    return <NoOrganizationPanel />;
  }

  const accountLabel = account.display_name || account.email || "企业用户";
  const organization = organizations.find((item) => item.enterprise_id === selectedEnterpriseId);
  const navOpen = isMobile && mobileNavOpen;
  const menuItems = [
    ...navigation,
    ...(platformReviewAccess ? [{ key: "/platform/review", icon: <UnorderedListOutlined />, label: "平台入库审核" }] : []),
    ...(platformOperatorAccess ? [{ key: "/platform-admin/overview", icon: <UnorderedListOutlined />, label: "平台管理后台" }] : []),
  ];

  function handleNavigate(key: string) {
    router.push(key);
    setMobileNavOpen(false);
  }

  return (
    <>
      <Layout className="app-shell">
        {!isMobile && (
          <Layout.Sider width={228} breakpoint="lg" collapsedWidth={0} className="app-sider">
            <div className="brand">
              <div className="brand-mark">N</div>
              <div>
                <div className="brand-name">NOMI</div>
                <div className="brand-sub">SUPPLIER NETWORK</div>
              </div>
            </div>
            <div className="sider-caption">企业工作台</div>
            <Menu
              theme="dark"
              mode="inline"
              selectedKeys={[pathname]}
              items={menuItems}
              onClick={({ key }) => handleNavigate(key)}
              className="workbench-menu"
            />
            <div className="sider-footer">企业资料由企业自主维护</div>
          </Layout.Sider>
        )}
        <Layout>
          <header className="app-topbar">
            <div className="topbar-left">
              {isMobile && (
                <button
                  type="button"
                  className="mobile-nav-trigger"
                  aria-label={navOpen ? "关闭企业工作台导航" : "打开企业工作台导航"}
                  aria-expanded={navOpen}
                  aria-controls="workbench-nav-mobile"
                  onClick={() => setMobileNavOpen((open) => !open)}
                >
                  <MenuOutlined aria-hidden="true" />
                  <span className="mobile-nav-trigger-text">导航</span>
                </button>
              )}
              <Button type="link" onClick={() => router.push("/enroll")}>入库申请</Button>
              <span className="topbar-label">当前企业</span>
              <Select
                className="enterprise-select"
                value={selectedEnterpriseId || undefined}
                options={organizations.map((item) => ({
                  value: item.enterprise_id,
                  label:
                    item.review_status && item.review_status !== "approved"
                      ? `${item.legal_name}（${reviewStatusLabel(item.review_status)}）`
                      : item.legal_name,
                }))}
                onChange={setSelectedEnterpriseId}
                aria-label="切换当前企业"
              />
            </div>
            <Dropdown
              menu={{ items: [{ key: "logout", icon: <LogoutOutlined />, label: "退出登录" }], onClick: handleLogout }}
              trigger={["click"]}
            >
              <Button type="text" className="account-button">
                <Space>
                  <Avatar size="small" icon={<UserOutlined />} />
                  <span>{accountLabel}</span>
                  {organization && <Tag>{organization.membership_role}</Tag>}
                </Space>
              </Button>
            </Dropdown>
          </header>
          <Layout.Content className="app-content">
            {organization && organization.review_status && organization.review_status !== "approved" ? (
              <Alert
                type={organization.review_status === "rejected" ? "error" : "warning"}
                showIcon
                style={{ marginBottom: 16 }}
                message={
                  organization.review_status === "rejected"
                    ? "企业入驻资料审核未通过（非认证）"
                    : "企业入驻资料待平台审核（非认证）"
                }
                description={
                  organization.review_status === "rejected"
                    ? "你可以继续在有限范围内维护企业内部资料；平台目录展示与对外披露受限。该状态不代表通过审核、认证或 NOMI 担保。"
                    : "资料审核期间可使用有限的企业内部工作台能力；对外展示与部分功能受限。待平台审核不代表已通过审核或获得 NOMI 认证、担保。"
                }
              />
            ) : null}
            {organization ? children : <Empty description="请选择一个企业" />}
          </Layout.Content>
        </Layout>
      </Layout>
      {isMobile && (
        <Drawer
          placement="left"
          width={228}
          open={navOpen}
          onClose={() => setMobileNavOpen(false)}
          title="企业工作台"
          rootClassName="mobile-nav-drawer"
          styles={{ body: { padding: 0 } }}
        >
          <nav id="workbench-nav-mobile" className="mobile-nav" aria-label="企业工作台一级导航">
            <Menu
              theme="dark"
              mode="inline"
              selectedKeys={[pathname]}
              items={menuItems}
              onClick={({ key }) => handleNavigate(key)}
              className="workbench-menu"
            />
          </nav>
        </Drawer>
      )}
    </>
  );
}
