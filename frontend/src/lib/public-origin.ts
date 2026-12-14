/**
 * Canonical public origin resolution for the Next.js BFF.
 *
 * The BFF must never derive redirects or write-origin decisions from raw
 * `request.url` or blindly trust `x-forwarded-host` / `x-forwarded-proto`.
 *
 * Configuration:
 * - `NOMI_PUBLIC_ORIGINS`: comma-separated canonical public origins
 *   (for example `https://nomi.example.com`). When omitted, the origin of
 *   `NOMI_OIDC_REDIRECT_URI` is used as the single canonical origin.
 * - `NOMI_TRUST_PROXY_HEADERS=true` is required before forwarded headers are
 *   even considered. Without it, any request carrying forwarded headers is
 *   rejected so a client cannot inject a host/protocol.
 *
 * Every candidate origin (from forwarded headers or the Host header) must be
 * syntactically valid and present in the allowlist. Unknown hosts, protocols
 * or ambiguous multi-value forwarded headers are rejected.
 */

export type PublicOriginResolution =
  | { ok: true; origin: string }
  | { ok: false; status: number; reason: string };

export type PublicOriginEnv = {
  publicOrigins?: string;
  redirectUri?: string;
  trustProxyHeaders?: string;
};

const HOST_PATTERN = /^[A-Za-z0-9](?:[A-Za-z0-9.-]*[A-Za-z0-9])?(?::\d{1,5})?$|^\[[0-9A-Fa-f:]+\](?::\d{1,5})?$/;

export function normalizeOrigin(value: string): string | null {
  try {
    const parsed = new URL(value);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return null;
    if (parsed.username || parsed.password) return null;
    if (parsed.pathname !== "/" || parsed.search || parsed.hash) return null;
    if (!parsed.host) return null;
    return parsed.origin;
  } catch {
    return null;
  }
}

export function parsePublicOrigins(raw: string | undefined): Set<string> {
  const origins = new Set<string>();
  if (!raw) return origins;
  for (const entry of raw.split(",")) {
    const trimmed = entry.trim();
    if (!trimmed) continue;
    const normalized = normalizeOrigin(trimmed);
    if (normalized) origins.add(normalized);
  }
  return origins;
}

function envConfig(): PublicOriginEnv {
  return {
    publicOrigins: process.env.NOMI_PUBLIC_ORIGINS,
    redirectUri: process.env.NOMI_OIDC_REDIRECT_URI,
    trustProxyHeaders: process.env.NOMI_TRUST_PROXY_HEADERS,
  };
}

export function configuredPublicOrigins(env: PublicOriginEnv = envConfig()): {
  origins: Set<string>;
  trustProxyHeaders: boolean;
} {
  let origins = parsePublicOrigins(env.publicOrigins);
  if (origins.size === 0 && env.redirectUri) {
    try {
      const redirect = new URL(env.redirectUri);
      const normalized = normalizeOrigin(redirect.origin);
      if (normalized) origins = new Set([normalized]);
    } catch {
      // leave empty: all requests will be rejected
    }
  }
  return {
    origins,
    trustProxyHeaders: env.trustProxyHeaders === "true",
  };
}

type HeaderInput = {
  url: string;
  host?: string | null;
  forwardedHost?: string | null;
  forwardedProto?: string | null;
};

function singleHeaderValue(value: string): string | null {
  const trimmed = value.trim();
  if (!trimmed || trimmed.includes(",")) return null;
  return trimmed;
}

function candidateFromHeaders(
  input: HeaderInput,
  trustProxyHeaders: boolean,
): { value: string } | { error: string } {
  const hasForwardedHost =
    input.forwardedHost !== null && input.forwardedHost !== undefined && input.forwardedHost !== "";
  const hasForwardedProto =
    input.forwardedProto !== null && input.forwardedProto !== undefined && input.forwardedProto !== "";

  let protocol: string;
  try {
    protocol = new URL(input.url).protocol;
  } catch {
    return { error: "invalid_request_url" };
  }
  if (protocol !== "http:" && protocol !== "https:") return { error: "invalid_protocol" };

  if (trustProxyHeaders && (hasForwardedHost || hasForwardedProto)) {
    if (!hasForwardedHost || !hasForwardedProto) return { error: "incomplete_forwarded_headers" };
    const host = singleHeaderValue(input.forwardedHost as string);
    const proto = singleHeaderValue(input.forwardedProto as string)?.toLowerCase();
    if (!host || !HOST_PATTERN.test(host)) return { error: "invalid_forwarded_host" };
    if (proto !== "http" && proto !== "https") return { error: "invalid_forwarded_proto" };
    return { value: `${proto}://${host.toLowerCase()}` };
  }

  if (!trustProxyHeaders && (hasForwardedHost || hasForwardedProto)) {
    // A trusted reverse proxy has not been declared. Next.js itself may fill
    // consistent forwarding headers for direct requests, but any header that
    // disagrees with the directly connected Host / protocol is a spoofing
    // attempt and is rejected instead of being trusted.
    if (hasForwardedHost) {
      const forwardedHost = singleHeaderValue(input.forwardedHost as string)?.toLowerCase();
      const directHost = input.host ? singleHeaderValue(input.host)?.toLowerCase() : undefined;
      if (!forwardedHost || !HOST_PATTERN.test(forwardedHost) || !directHost || forwardedHost !== directHost) {
        return { error: "untrusted_forwarded_headers" };
      }
    }
    if (hasForwardedProto) {
      const forwardedProto = singleHeaderValue(input.forwardedProto as string)?.toLowerCase();
      if (forwardedProto !== protocol.replace(":", "")) {
        return { error: "untrusted_forwarded_headers" };
      }
    }
  }

  if (input.host !== null && input.host !== undefined && input.host !== "") {
    const host = singleHeaderValue(input.host);
    if (!host || !HOST_PATTERN.test(host)) return { error: "invalid_host" };
    return { value: `${protocol}//${host.toLowerCase()}` };
  }
  return { value: new URL(input.url).origin };
}

export function resolvePublicOrigin(
  input: HeaderInput,
  env: PublicOriginEnv = envConfig(),
): PublicOriginResolution {
  const { origins, trustProxyHeaders } = configuredPublicOrigins(env);
  if (origins.size === 0) {
    return { ok: false, status: 503, reason: "public_origin_not_configured" };
  }

  const candidate = candidateFromHeaders(input, trustProxyHeaders);
  if ("error" in candidate) {
    return { ok: false, status: 400, reason: candidate.error };
  }
  const normalized = normalizeOrigin(candidate.value);
  if (!normalized || !origins.has(normalized)) {
    return { ok: false, status: 400, reason: "untrusted_public_origin" };
  }
  return { ok: true, origin: normalized };
}

export function resolveRequestPublicOrigin(request: Request): PublicOriginResolution {
  return resolvePublicOrigin({
    url: request.url,
    host: request.headers.get("host"),
    forwardedHost: request.headers.get("x-forwarded-host"),
    forwardedProto: request.headers.get("x-forwarded-proto"),
  });
}

export function isWriteMethod(method: string): boolean {
  return ["POST", "PUT", "PATCH", "DELETE"].includes(method.toUpperCase());
}

/**
 * Same-origin write guard for cookie-authenticated BFF endpoints.
 * Browsers send `Origin` on cross-origin writes; a write without an Origin
 * header is rejected as well. The Origin must exactly match the resolved
 * canonical public origin.
 */
export function checkWriteOrigin(
  request: Request,
  resolvedOrigin: string,
): { ok: true } | { ok: false; reason: string } {
  const rawOrigin = request.headers.get("origin");
  if (!rawOrigin) return { ok: false, reason: "missing_origin" };
  if (rawOrigin === "null") return { ok: false, reason: "opaque_origin" };
  const normalized = normalizeOrigin(rawOrigin);
  if (!normalized) return { ok: false, reason: "invalid_origin" };
  if (normalized !== resolvedOrigin) return { ok: false, reason: "cross_origin_write" };
  return { ok: true };
}

/**
 * Only allow same-site absolute paths as post-login destinations.
 */
export function sanitizeReturnTo(
  value: string | null | undefined,
  fallback = "/workbench",
): string {
  if (!value) return fallback;
  if (!value.startsWith("/") || value.startsWith("//")) return fallback;
  if (value.includes("\\") || value.includes("\r") || value.includes("\n")) return fallback;
  if (value === "/workbench" || value.startsWith("/workbench/") || value.startsWith("/workbench?")) {
    return value;
  }
  if (
    value === "/platform-admin" ||
    value.startsWith("/platform-admin/") ||
    value.startsWith("/platform-admin?")
  ) {
    return value;
  }
  return fallback;
}
