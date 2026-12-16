"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import { apiFetch } from "@/lib/api";

export interface Account {
  id: string;
  email?: string | null;
  display_name?: string | null;
  email_verified?: boolean;
}

export interface Organization {
  enterprise_id: string;
  legal_name: string;
  membership_role: "owner" | "admin" | "editor" | "viewer";
  business_types?: string;
  factory_count?: number;
  review_status?: "pending_review" | "approved" | "rejected" | null;
}

interface AuthContextValue {
  account: Account | null;
  organizations: Organization[];
  selectedEnterpriseId: string | null;
  setSelectedEnterpriseId: (id: string) => void;
  loading: boolean;
  refreshOrganizations: () => Promise<void>;
  logout: () => Promise<void>;
}

const AuthContext = createContext<AuthContextValue | null>(null);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [account, setAccount] = useState<Account | null>(null);
  const [organizations, setOrganizations] = useState<Organization[]>([]);
  const [selectedEnterpriseId, setSelectedEnterpriseIdState] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const refreshOrganizations = useCallback(async () => {
    const result = await apiFetch<{ items: Organization[] }>("workbench/organizations");
    setOrganizations(result.items || []);
    setSelectedEnterpriseIdState((current) => {
      if (current && result.items.some((item) => item.enterprise_id === current)) return current;
      return result.items[0]?.enterprise_id || null;
    });
  }, []);

  useEffect(() => {
    let active = true;
    async function loadSession() {
      try {
        const response = await fetch("/api/auth/session", { cache: "no-store" });
        const session = await response.json();
        if (!active) return;
        if (!session.authenticated || !session.account) {
          setAccount(null);
          setOrganizations([]);
          return;
        }
        setAccount(session.account as Account);
        const orgResponse = await apiFetch<{ items: Organization[] }>("workbench/organizations");
        if (!active) return;
        setOrganizations(orgResponse.items || []);
        const saved = window.sessionStorage.getItem("nomi:selected-enterprise");
        const next = saved && orgResponse.items.some((item) => item.enterprise_id === saved)
          ? saved
          : orgResponse.items[0]?.enterprise_id || null;
        setSelectedEnterpriseIdState(next);
      } catch {
        if (active) {
          setAccount(null);
          setOrganizations([]);
        }
      } finally {
        if (active) setLoading(false);
      }
    }
    void loadSession();
    return () => { active = false; };
  }, []);

  const setSelectedEnterpriseId = useCallback((id: string) => {
    setSelectedEnterpriseIdState(id);
    window.sessionStorage.setItem("nomi:selected-enterprise", id);
  }, []);

  const logout = useCallback(async () => {
    setAccount(null);
    setOrganizations([]);
    setSelectedEnterpriseIdState(null);
    // Navigate through the BFF so the Logto provider session is ended too
    // (RP-initiated logout), instead of only dropping the local cookies. A
    // router push cannot follow the BFF's redirect to the identity provider.
    // eslint-disable-next-line @next/next/no-location-assign-relative-destination
    window.location.assign("/api/auth/logout");
  }, []);

  const value = useMemo(() => ({
    account,
    organizations,
    selectedEnterpriseId,
    setSelectedEnterpriseId,
    loading,
    refreshOrganizations,
    logout,
  }), [account, organizations, selectedEnterpriseId, setSelectedEnterpriseId, loading, refreshOrganizations, logout]);

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const context = useContext(AuthContext);
  if (!context) throw new Error("useAuth must be used inside AuthProvider");
  return context;
}
