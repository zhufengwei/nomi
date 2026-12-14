import type { NextRequest } from "next/server";

/**
 * Next.js normalizes `request.url` to the internal host (usually `localhost`)
 * when the server binds to 0.0.0.0. Redirects must preserve the host the
 * browser actually used, otherwise cookies scoped to 127.0.0.1 are lost.
 */
export function requestOrigin(request: NextRequest): string {
  const forwardedHost = request.headers.get("x-forwarded-host");
  const host = forwardedHost || request.headers.get("host");
  if (!host) return request.nextUrl.origin;
  const forwardedProto = request.headers.get("x-forwarded-proto");
  const protocol = forwardedProto || (host.endsWith(":443") ? "https" : "http");
  return `${protocol}://${host}`;
}
