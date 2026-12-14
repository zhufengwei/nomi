import { cookies } from "next/headers";
import { NextResponse } from "next/server";

import { ACCESS_TOKEN_COOKIE } from "@/lib/platform-admin-config";
import { clearSessionCookies, resolveSession } from "@/lib/platform-admin-session";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

export async function GET() {
  const cookieStore = await cookies();
  const token = cookieStore.get(ACCESS_TOKEN_COOKIE)?.value;
  const { session, rejected } = await resolveSession(token);

  const response = NextResponse.json(session, {
    headers: { "Cache-Control": "no-store" },
  });
  if (rejected) clearSessionCookies(response);
  return response;
}
