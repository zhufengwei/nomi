"use client";

import { App, ConfigProvider } from "antd";
import zhCN from "antd/locale/zh_CN";

export function PlatformTheme({ children }: { children: React.ReactNode }) {
  return (
    <ConfigProvider
      locale={zhCN}
      theme={{
        token: {
          colorPrimary: "#24496d",
          colorInfo: "#24496d",
          borderRadius: 0,
          colorLink: "#24496d",
          fontFamily:
            '"Segoe UI", "PingFang SC", "Microsoft YaHei", system-ui, sans-serif',
        },
        components: {
          Layout: {
            siderBg: "#24496d",
            headerBg: "#ffffff",
            bodyBg: "#f4f6f8",
          },
          Menu: {
            darkItemBg: "#24496d",
            darkItemSelectedBg: "#17334f",
            itemBorderRadius: 0,
          },
          Table: { headerBg: "#eef2f5" },
        },
      }}
    >
      <App>{children}</App>
    </ConfigProvider>
  );
}
