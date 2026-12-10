"use client";

import { App as AntApp, ConfigProvider } from "antd";
import { AuthProvider } from "@/components/auth-provider";

export function Providers({ children }: { children: React.ReactNode }) {
  return (
    <ConfigProvider
      theme={{
        token: {
          colorPrimary: "#24496d",
          colorInfo: "#24496d",
          colorBgLayout: "#f4f6f8",
          colorBorder: "#e4e9ef",
          borderRadius: 4,
          controlHeight: 38,
          fontSize: 14,
          fontFamily: '-apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif',
        },
      }}
    >
      <AntApp>
        <AuthProvider>{children}</AuthProvider>
      </AntApp>
    </ConfigProvider>
  );
}
