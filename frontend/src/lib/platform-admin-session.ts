import { NextResponse } from "next/server";

import {
  ACCESS_TOKEN_COOKIE,
  ID_TOKEN_COOKIE,
  apiBaseUrl,
  sessionCookieOptions,
} from "@/lib/platform-admin-config";

export type PlatformSession = {
  authenticated: boolean;
  is_platform_operator: boolean;
  account: {
    id: string;
    email: string | null;
    display_name: string | null;
    account_status: string;
  } | null;
  roles: string[];
  permissions: string[];
  error?: string;
};

export function clearSessionCookies(response: NextResponse) {
  for (const name of [ACCESS_TOKEN_COOKIE, ID_TOKEN_COOKIE]) {
    response.cookies.set(name, "", { ...sessionCookieOptions(0), maxAge: 0 });
  }
}

export async function resolveSession(accessToken: string | undefined): Promise<{
  session: PlatformSession;
  rejected: boolean;
}> {
  const unauthenticated = (error?: string): PlatformSession => ({
    authenticated: false,
    is_platform_operator: false,
    account: null,
    roles: [],
    permissions: [],
    ...(error ? { error } : {}),
  });

  if (!accessToken) {
    return { session: unauthenticated(), rejected: false };
  }

  let response: Response;
  try {
    response = await fetch(new URL("/api/v1/platform/admin/me", apiBaseUrl()), {
      headers: { Authorization: `Bearer ${accessToken}` },
      cache: "no-store",
    });
  } catch {
    return { session: unauthenticated("api_unavailable"), rejected: false };
  }

  if (response.status === 401 || response.status === 403) {
    return { session: unauthenticated("identity_rejected"), rejected: true };
  }
  if (!response.ok) {
    return { session: unauthenticated("api_error"), rejected: false };
  }

  const body = (await response.json()) as {
    account: PlatformSession["account"];
    roles: string[];
    permissions: string[];
    is_platform_operator: boolean;
  };
  return {
    session: {
      authenticated: true,
      is_platform_operator: body.is_platform_operator,
      account: body.account,
      roles: body.roles,
      permissions: body.permissions,
    },
    rejected: false,
  };
}
