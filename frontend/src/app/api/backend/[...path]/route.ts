import { cookies } from "next/headers";
import { NextRequest, NextResponse } from "next/server";

import {
  ACCESS_TOKEN_COOKIE,
  REFRESH_TOKEN_COOKIE,
  clearTokenCookies,
  setTokenCookies,
} from "@/lib/oidc-cookies";
import {
  checkWriteOrigin,
  isWriteMethod,
  resolveRequestPublicOrigin,
} from "@/lib/public-origin";
import {
  exchangeRefreshToken,
  isAccessTokenExpired,
  type TokenSet,
} from "@/lib/oidc-refresh";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

type RouteContext = { params: Promise<{ path: string[] }> };

type SessionToken = { token: string; refreshed: TokenSet | null };

async function resolveToken(
  cookieStore: Awaited<ReturnType<typeof cookies>>,
): Promise<SessionToken | null> {
  const accessToken = cookieStore.get(ACCESS_TOKEN_COOKIE)?.value;
  const refreshToken = cookieStore.get(REFRESH_TOKEN_COOKIE)?.value;

  if (accessToken && !isAccessTokenExpired(accessToken)) {
    return { token: accessToken, refreshed: null };
  }
  if (!refreshToken) return null;

  const result = await exchangeRefreshToken(refreshToken);
  if (!result.ok || !result.tokens.access_token) return null;
  return { token: result.tokens.access_token, refreshed: result.tokens };
}

async function upstreamFetch(
  target: URL,
  method: string,
  headers: Headers,
  body: ArrayBuffer | undefined,
) {
  return fetch(target, { method, headers, body, cache: "no-store", redirect: "manual" });
}

async function proxy(request: NextRequest, context: RouteContext) {
  const originResult = resolveRequestPublicOrigin(request);
  if (!originResult.ok) {
    return NextResponse.json(
      { detail: "Untrusted public origin", reason: originResult.reason },
      { status: originResult.status },
    );
  }
  if (isWriteMethod(request.method)) {
    const originCheck = checkWriteOrigin(request, originResult.origin);
    if (!originCheck.ok) {
      return NextResponse.json(
        { detail: "Cross-origin request rejected", reason: originCheck.reason },
        { status: 403 },
      );
    }
  }

  const cookieStore = await cookies();
  let session = await resolveToken(cookieStore);
  if (!session) {
    const response = NextResponse.json(
      { detail: "Authentication required" },
      { status: 401 },
    );
    clearTokenCookies(response);
    return response;
  }

  const base = process.env.NOMI_API_BASE_URL;
  if (!base) return NextResponse.json({ detail: "Backend API is not configured" }, { status: 503 });

  const { path } = await context.params;
  if (!path.length || path.some((part) => part === "." || part === ".." || part.includes("\\\\"))) {
    return NextResponse.json({ detail: "Invalid API path" }, { status: 400 });
  }
  const target = new URL(`/api/v1/${path.map(encodeURIComponent).join("/")}${request.nextUrl.search}`, base);
  const method = request.method.toUpperCase();
  const body = method === "GET" || method === "HEAD" ? undefined : await request.arrayBuffer();

  const buildHeaders = () => {
    const headers = new Headers({ Authorization: `Bearer ${session!.token}` });
    for (const name of ["content-type", "x-request-id", "x-upload-token"]) {
      const value = request.headers.get(name);
      if (value) headers.set(name, value);
    }
    return headers;
  };

  try {
    let upstream = await upstreamFetch(target, method, buildHeaders(), body);

    // A token that looked unexpired can still be rejected (clock skew or the
    // provider rotating it). Retry once with a refresh before forcing a login.
    if (upstream.status === 401) {
      const refreshToken = cookieStore.get(REFRESH_TOKEN_COOKIE)?.value;
      if (refreshToken) {
        const result = await exchangeRefreshToken(refreshToken);
        if (result.ok && result.tokens.access_token) {
          session = { token: result.tokens.access_token, refreshed: result.tokens };
          upstream = await upstreamFetch(target, method, buildHeaders(), body);
        }
      }
    }

    const responseHeaders = new Headers();
    for (const name of ["content-type", "content-disposition", "cache-control", "x-content-type-options", "www-authenticate"]) {
      const value = upstream.headers.get(name);
      if (value) responseHeaders.set(name, value);
    }
    responseHeaders.set("Cache-Control", "private, no-store");
    const response = new NextResponse(upstream.body, {
      status: upstream.status,
      headers: responseHeaders,
    });
    if (session.refreshed) setTokenCookies(response, session.refreshed);
    if (upstream.status === 401) clearTokenCookies(response);
    return response;
  } catch {
    return NextResponse.json({ detail: "Backend API is unavailable" }, { status: 502 });
  }
}

export const GET = proxy;
export const POST = proxy;
export const PUT = proxy;
export const PATCH = proxy;
export const DELETE = proxy;
