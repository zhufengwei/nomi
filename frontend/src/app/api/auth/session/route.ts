import { cookies } from "next/headers";
import { NextResponse } from "next/server";

export const runtime = "nodejs";

export async function GET() {
  const token = (await cookies()).get("nomi_id_token")?.value;
  if (!token) return NextResponse.json({ authenticated: false, account: null });
  const base = process.env.NOMI_API_BASE_URL;
  if (!base) return NextResponse.json({ authenticated: false, account: null, error: "api_not_configured" }, { status: 503 });

  try {
    const response = await fetch(new URL("/api/v1/auth/me", base), {
      headers: { Authorization: `Bearer ${token}` },
      cache: "no-store",
    });
    if (!response.ok) {
      return NextResponse.json({ authenticated: false, account: null }, { status: 200 });
    }
    const account = await response.json();
    return NextResponse.json({ authenticated: true, account }, { headers: { "Cache-Control": "no-store" } });
  } catch {
    return NextResponse.json({ authenticated: false, account: null, error: "api_unavailable" }, { status: 503 });
  }
}
