import { NextRequest, NextResponse } from "next/server";

import { requestOrigin } from "@/lib/platform-admin-http";
import {
  ID_TOKEN_COOKIE,
  oidcSettings,
} from "@/lib/platform-admin-config";
import { clearSessionCookies } from "@/lib/platform-admin-session";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function GET(request: NextRequest) {
  const settings = oidcSettings();
  const response = NextResponse.redirect(
    new URL("/platform-admin/login?signedOut=1", requestOrigin(request)),
  );
  clearSessionCookies(response);

  if (settings.endSessionEndpoint) {
    const target = new URL(settings.endSessionEndpoint);
    const idToken = request.cookies.get(ID_TOKEN_COOKIE)?.value;
    if (idToken) target.searchParams.set("id_token_hint", idToken);
    const redirect = NextResponse.redirect(target);
    clearSessionCookies(redirect);
    return redirect;
  }
  return response;
}

export async function POST() {
  const response = NextResponse.json({ ok: true });
  clearSessionCookies(response);
  return response;
}
