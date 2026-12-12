"use client";

import {
  App as AntApp,
  Alert,
  Avatar,
  Button,
  Drawer,
  Dropdown,
  Empty,
  Layout,
  List,
  Menu,
  Select,
  Space,
  Spin,
  Tag,
  Typography,
} from "antd";
import {
  AppstoreOutlined,
  FileOutlined,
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
import { useEffect, useState, useSyncExternalStore } from "react";
import { useAuth } from "@/components/auth-provider";
import { apiErrorMessage, apiFetch } from "@/lib/api";

const navigation = [
  { key: "/workbench", icon: <AppstoreOutlined />, label: "工作台概览" },
  { key: "/workbench/products", icon: <UnorderedListOutlined />, label: "产品中心" },
  { key: "/workbench/search", icon: <SearchOutlined />, label: "企业搜索" },
  { key: "/workbench/factories", icon: <ShopOutlined />, label: "工厂档案" },
  { key: "/workbench/group-productions", icon: <TeamOutlined />, label: "生产拼单" },
  { key: "/workbench/messages", icon: <MessageOutlined />, label: "合作消息" },
  { key: "/workbench/partners", icon: <ContactsOutlined />, label: "客户与合作伙伴" },
  { key: "/workbench/members", icon: <UserOutlined />, label: "组织成员" },
  { key: "/workbench/files", icon: <FileOutlined />, label: "企业文件" },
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

function NoOrganizationPanel() {
  const { refreshOrganizations, logout } = useAuth();
  const { message } = AntApp.useApp();
  const router = useRouter();
  const [state, setState] = useState<{ items: PendingInvitation[]; error: string; loaded: boolean }>({
    items: [], error: "", loaded: false,
  });
  const [busyId, setBusyId] = useState<string | null>(null);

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

  async function handleLogout() {
    await logout();
    router.replace("/login");
  }

  return (
    <div className="auth-screen">
      <section className="auth-panel">
        <div className="auth-logo">NOMI</div>
        <Typography.Title level={3}>企业邀请</Typography.Title>
        <Typography.Paragraph type="secondary">
          当前账号尚未加入企业。你可以接受企业管理员发出的邀请，或联系管理员重新发送邀请。
        </Typography.Paragraph>
        {state.error && <Alert type="error" showIcon message={state.error} />}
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
        <Button type="text" onClick={() => void handleLogout()}>退出登录</Button>
      </section>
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
  const [platformAccessChecked, setPlatformAccessChecked] = useState(false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const isMobile = useSyncExternalStore(subscribeMobileNav, getMobileNavSnapshot, getMobileNavServerSnapshot);

  useEffect(() => {
    if (loading || !account) return;
    let active = true;
    apiFetch("platform/supplier-applications?limit=1")
      .then(() => { if (active) setPlatformReviewAccess(true); })
      .catch(() => { if (active) setPlatformReviewAccess(false); })
      .finally(() => { if (active) setPlatformAccessChecked(true); });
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
    if (platformReviewAccess) return (
      <div className="auth-screen">
        <section className="auth-panel">
          <div className="auth-logo">NOMI</div>
          <Typography.Title level={3}>平台运营工作台</Typography.Title>
          <Typography.Paragraph type="secondary">当前账号拥有平台审核访问权限，无需加入企业即可处理入库申请。</Typography.Paragraph>
          <Button type="primary" block onClick={() => router.push("/platform/review")}>进入供应商入库审核</Button>
          <Button type="text" onClick={() => void handleLogout()}>退出登录</Button>
        </section>
      </div>
    );
    return <NoOrganizationPanel />;
  }

  const accountLabel = account.display_name || account.email || "企业用户";
  const organization = organizations.find((item) => item.enterprise_id === selectedEnterpriseId);
  const navOpen = isMobile && mobileNavOpen;
  const menuItems = platformReviewAccess
    ? [...navigation, { key: "/platform/review", icon: <UnorderedListOutlined />, label: "平台入库审核" }]
    : navigation;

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
              onClick={({ key }) => router.push(key)}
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
                  label: item.legal_name,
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
              onClick={({ key }) => {
                router.push(key);
                setMobileNavOpen(false);
              }}
              className="workbench-menu"
            />
          </nav>
        </Drawer>
      )}
    </>
  );
}
