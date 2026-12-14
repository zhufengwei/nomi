import type {
  PlatformListResponse,
  PlatformSession,
} from "@/lib/platform-admin-types";

export const BACKEND_PROXY = "/api/platform-admin/backend";

export class PlatformApiError extends Error {
  status: number;

  constructor(status: number, message: string) {
    super(message);
    this.name = "PlatformApiError";
    this.status = status;
  }
}

export function queryString(params: Record<string, unknown>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value === undefined || value === null || value === "") continue;
    if (Array.isArray(value)) {
      for (const item of value) search.append(key, String(item));
    } else {
      search.set(key, String(value));
    }
  }
  const query = search.toString();
  return query ? `?${query}` : "";
}

export async function platformFetch<T>(
  path: string,
  init: RequestInit = {},
): Promise<T> {
  const response = await fetch(`${BACKEND_PROXY}/${path}`, {
    ...init,
    cache: "no-store",
    headers: {
      Accept: "application/json",
      ...(init.body ? { "Content-Type": "application/json" } : {}),
      ...(init.headers || {}),
    },
  });

  if (response.status === 204) {
    return undefined as T;
  }

  const text = await response.text();
  let payload: unknown = null;
  if (text) {
    try {
      payload = JSON.parse(text);
    } catch {
      payload = text;
    }
  }
  if (!response.ok) {
    const detail =
      payload && typeof payload === "object" && "detail" in payload
        ? String((payload as { detail: unknown }).detail)
        : `请求失败（HTTP ${response.status}）`;
    throw new PlatformApiError(response.status, detail);
  }
  return payload as T;
}

export async function getPlatformSession(): Promise<PlatformSession> {
  const response = await fetch("/api/platform-admin/session", { cache: "no-store" });
  if (!response.ok) {
    return {
      authenticated: false,
      is_platform_operator: false,
      account: null,
      roles: [],
      permissions: [],
      error: "session_unavailable",
    };
  }
  return (await response.json()) as PlatformSession;
}

export function signOut() {
  // Full navigation is required: the logout endpoint clears the HttpOnly
  // session cookie and may redirect to the OIDC end-session endpoint.
  // eslint-disable-next-line @next/next/no-location-assign-relative-destination
  window.location.assign("/api/platform-admin/auth/logout");
}

export function signIn(returnTo: string) {
  // Full navigation is required to start the server-side OIDC code flow.
  // eslint-disable-next-line @next/next/no-location-assign-relative-destination
  window.location.assign(
    `/api/platform-admin/auth/login?returnTo=${encodeURIComponent(returnTo)}`,
  );
}

export type ListQuery = {
  q?: string;
  status?: string;
  record_status?: string;
  account_status?: string;
  scan_status?: string;
  profile_status?: string;
  pending?: boolean;
  enterprise_id?: string;
  action?: string;
  resource_type?: string;
  outcome?: string;
  occurred_from?: string;
  occurred_to?: string;
  limit?: number;
  offset?: number;
};

export async function listResource<T>(
  resource: string,
  query: ListQuery,
): Promise<PlatformListResponse<T>> {
  return platformFetch<PlatformListResponse<T>>(
    `platform/admin/${resource}${queryString(query)}`,
  );
}

export async function downloadAttachment(applicationId: string, attachmentId: string) {
  const response = await fetch(
    `${BACKEND_PROXY}/platform/supplier-applications/${applicationId}` +
      `/attachments/${attachmentId}/download`,
  );
  if (!response.ok) {
    let detail = `下载失败（HTTP ${response.status}）`;
    try {
      const payload = (await response.json()) as { detail?: string };
      if (payload.detail) detail = payload.detail;
    } catch {
      // keep generic detail
    }
    throw new PlatformApiError(response.status, detail);
  }
  const blob = await response.blob();
  const disposition = response.headers.get("content-disposition") || "";
  const match = /filename\*?=(?:UTF-8''|")?([^";]+)/i.exec(disposition);
  const filename = match ? decodeURIComponent(match[1]) : "attachment";
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = filename;
  anchor.click();
  URL.revokeObjectURL(url);
}
