import type { AuthProvider } from "@refinedev/core";

import { getPlatformSession, signIn, signOut } from "@/lib/platform-admin-client";

export const platformAuthProvider: AuthProvider = {
  login: async () => {
    if (typeof window !== "undefined") {
      signIn(window.location.pathname + window.location.search);
    }
    return { success: true, redirectTo: "/platform-admin/overview" };
  },

  logout: async () => {
    signOut();
    return { success: true, redirectTo: "/platform-admin/login" };
  },

  check: async () => {
    const session = await getPlatformSession();
    if (!session.authenticated) {
      return {
        authenticated: false,
        error: { name: "Unauthenticated", message: "请先登录 NOMI 账号" },
        redirectTo: "/platform-admin/login",
      };
    }
    return { authenticated: true };
  },

  getIdentity: async () => {
    const session = await getPlatformSession();
    if (!session.account) return null;
    return {
      id: session.account.id,
      name: session.account.display_name || session.account.email || session.account.id,
      email: session.account.email,
    };
  },

  getPermissions: async () => {
    const session = await getPlatformSession();
    return session.permissions;
  },

  onError: async (error) => {
    const status = (error as { status?: number; statusCode?: number })?.status
      ?? (error as { statusCode?: number })?.statusCode;
    if (status === 401) {
      return { logout: true, redirectTo: "/platform-admin/login" };
    }
    return { error };
  },
};
