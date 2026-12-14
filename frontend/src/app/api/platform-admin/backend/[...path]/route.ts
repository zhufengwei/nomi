import { randomUUID } from "node:crypto";
import { NextRequest, NextResponse } from "next/server";

import {
  ACCESS_TOKEN_COOKIE,
  apiBaseUrl,
} from "@/lib/platform-admin-config";
import { requestOrigin } from "@/lib/platform-admin-http";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

const ALLOWED_PREFIXES = [
  /^platform\/admin(?:\/.*)?$/,
  /^platform\/supplier-applications(?:\/.*)?$/,
];

const ALLOWED_METHODS = new Set(["GET", "POST", "PATCH", "DELETE"]);

function isAllowedPath(path: string): boolean {
  const segments = path.split("/");
  if (segments.some((segment) => segment === "" || segment === "." || segment === "..")) {
    return false;
  }
  if (segments.some((segment) => !/^[A-Za-z0-9._~-]+$/.test(segment))) {
    return false;
  }
  return ALLOWED_PREFIXES.some((pattern) => pattern.test(path));
}

function denied(status: number, detail: string) {
  return NextResponse.json({ detail }, { status, headers: { "Cache-Control": "no-store" } });
}

async function proxy(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> },
): Promise<Response> {
  if (!ALLOWED_METHODS.has(request.method)) {
    return denied(405, "Method not allowed");
  }

  const { path: segments } = await context.params;
  const path = segments.join("/");
  if (!isAllowedPath(path)) {
    return denied(404, "Unknown platform console route");
  }

  if (request.method !== "GET") {
    const origin = request.headers.get("origin");
    if (origin && origin !== requestOrigin(request)) {
      return denied(403, "Cross-origin console writes are not allowed");
    }
  }

  const token = request.cookies.get(ACCESS_TOKEN_COOKIE)?.value;
  if (!token) return denied(401, "Platform console session required");

  const target = new URL(`/api/v1/${path}`, apiBaseUrl());
  target.search = request.nextUrl.search;

  const headers = new Headers({ Authorization: `Bearer ${token}` });
  const contentType = request.headers.get("content-type");
  if (contentType) headers.set("Content-Type", contentType);
  const accept = request.headers.get("accept");
  if (accept) headers.set("Accept", accept);
  headers.set("X-Request-ID", request.headers.get("x-request-id") || randomUUID());

  let body: ArrayBuffer | undefined;
  if (request.method !== "GET" && request.method !== "HEAD") {
    body = await request.arrayBuffer();
  }

  let upstream: Response;
  try {
    upstream = await fetch(target, {
      method: request.method,
      headers,
      body,
      cache: "no-store",
      redirect: "manual",
    });
  } catch {
    return denied(502, "Platform API is unavailable");
  }

  const responseHeaders = new Headers({ "Cache-Control": "no-store" });
  for (const name of ["content-type", "content-disposition", "content-length"]) {
    const value = upstream.headers.get(name);
    if (value) responseHeaders.set(name, value);
  }
  return new Response(upstream.body, {
    status: upstream.status,
    headers: responseHeaders,
  });
}

export async function GET(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> },
) {
  return proxy(request, context);
}

export async function POST(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> },
) {
  return proxy(request, context);
}

export async function PATCH(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> },
) {
  return proxy(request, context);
}

export async function DELETE(
  request: NextRequest,
  context: { params: Promise<{ path: string[] }> },
) {
  return proxy(request, context);
}
