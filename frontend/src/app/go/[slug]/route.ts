import { NextResponse } from "next/server";

export const runtime = "nodejs";
export const dynamic = "force-dynamic";

type Context = { params: Promise<{ slug: string }> };

export async function GET(_request: Request, context: Context) {
  const { slug } = await context.params;
  if (!/^[a-z0-9-]{1,96}$/.test(slug)) {
    return NextResponse.json({ detail: "Not found" }, { status: 404 });
  }
  const base = process.env.NOMI_API_BASE_URL;
  if (!base) return NextResponse.json({ detail: "Directory unavailable" }, { status: 503 });

  try {
    const upstream = await fetch(
      `${base.replace(/\/$/, "")}/api/v1/go/${encodeURIComponent(slug)}`,
      { cache: "no-store", redirect: "manual" },
    );
    if (upstream.status >= 300 && upstream.status < 400) {
      const location = upstream.headers.get("location");
      if (!location) return NextResponse.json({ detail: "Invalid redirect" }, { status: 502 });
      const response = NextResponse.redirect(location, 302);
      response.headers.set("Cache-Control", "no-store");
      return response;
    }
    if (upstream.status === 404) return NextResponse.json({ detail: "Not found" }, { status: 404 });
    return NextResponse.json({ detail: "Directory unavailable" }, { status: 502 });
  } catch {
    return NextResponse.json({ detail: "Directory unavailable" }, { status: 502 });
  }
}
