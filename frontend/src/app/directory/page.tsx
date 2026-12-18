import Link from "next/link";

export const dynamic = "force-dynamic";

type SearchParams = Promise<{ q?: string | string[]; category?: string | string[]; page?: string | string[] }>;

type Site = {
  slug: string;
  name_zh: string | null;
  name_en: string | null;
  summary_zh: string | null;
  summary_en: string | null;
  location_zh: string | null;
  location_en: string | null;
  categories: Array<{ code?: string; name?: { zh?: string; en?: string } }>;
  product_count: number | null;
  logo_url: string | null;
};

async function getSites(params: { q?: string; category?: string; offset: number }) {
  const base = process.env.NOMI_API_BASE_URL;
  if (!base) return { items: [] as Site[], total: 0, unavailable: true };
  const query = new URLSearchParams({ limit: "20", offset: String(params.offset) });
  if (params.q) query.set("q", params.q);
  if (params.category) query.set("category", params.category);
  try {
    const response = await fetch(`${base.replace(/\/$/, "")}/api/v1/public/nomi-sites?${query}`, {
      cache: "no-store",
    });
    if (!response.ok) return { items: [] as Site[], total: 0, unavailable: true };
    const data = await response.json() as { items: Site[]; total: number };
    return { ...data, unavailable: false };
  } catch {
    return { items: [] as Site[], total: 0, unavailable: true };
  }
}

export default async function PublicDirectoryPage({ searchParams }: { searchParams: SearchParams }) {
  const params = await searchParams;
  const q = (Array.isArray(params.q) ? params.q[0] : params.q || "").slice(0, 120);
  const category = (Array.isArray(params.category) ? params.category[0] : params.category || "").slice(0, 100);
  const rawPage = Array.isArray(params.page) ? params.page[0] : params.page;
  const page = Math.max(1, Math.min(500, Number(rawPage) || 1));
  const result = await getSites({ q, category, offset: (page - 1) * 20 });
  const pages = Math.max(1, Math.ceil(result.total / 20));

  return (
    <main style={{ maxWidth: 1180, margin: "0 auto", padding: "48px 20px 80px" }}>
      <header style={{ marginBottom: 32 }}>
        <p style={{ color: "#64748b", fontSize: 13, letterSpacing: 2 }}>NOMI · COMPANY DIRECTORY</p>
        <h1 style={{ fontSize: 34, margin: "8px 0 12px" }}>独立站企业名录</h1>
        <p style={{ color: "#64748b", maxWidth: 720 }}>
          浏览已授权并经人工审核公开的企业网站。名录信息来自企业网站公开资料，不代表 NOMI 对企业资质、产能或产品作出认证。
        </p>
      </header>

      <form action="/directory" method="get" style={{ display: "flex", gap: 10, marginBottom: 28, flexWrap: "wrap" }}>
        <input name="q" defaultValue={q} placeholder="搜索企业名称、简介、地区或产品"
          style={{ flex: "1 1 280px", minHeight: 44, padding: "0 14px", border: "1px solid #cbd5e1", borderRadius: 8 }} />
        <input name="category" defaultValue={category} placeholder="产品分类"
          style={{ flex: "0 1 200px", minHeight: 44, padding: "0 14px", border: "1px solid #cbd5e1", borderRadius: 8 }} />
        <button type="submit" style={{ minHeight: 44, padding: "0 24px", border: 0, borderRadius: 8, background: "#172554", color: "white" }}>搜索</button>
      </form>

      {result.unavailable ? (
        <p role="status">名录暂时无法加载，请稍后重试。</p>
      ) : result.items.length === 0 ? (
        <p role="status" style={{ padding: 40, textAlign: "center", color: "#64748b" }}>暂时没有符合条件的企业。</p>
      ) : (
        <section style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(280px, 1fr))", gap: 18 }}>
          {result.items.map((site) => (
            <article key={site.slug} style={{ border: "1px solid #e2e8f0", borderRadius: 12, padding: 22, minWidth: 0 }}>
              <div style={{ display: "flex", gap: 14, alignItems: "center", marginBottom: 14 }}>
                {site.logo_url ? (
                  // eslint-disable-next-line @next/next/no-img-element
                  <img src={site.logo_url} alt="" width={52} height={52} style={{ objectFit: "contain", borderRadius: 8 }} />
                ) : <div aria-hidden style={{ width: 52, height: 52, borderRadius: 8, background: "#f1f5f9" }} />}
                <div style={{ minWidth: 0 }}>
                  <h2 style={{ fontSize: 18, margin: 0 }}>{site.name_zh || site.name_en || "未命名企业"}</h2>
                  {site.name_zh && site.name_en ? <p style={{ margin: "4px 0 0", color: "#64748b", fontSize: 13 }}>{site.name_en}</p> : null}
                </div>
              </div>
              <p style={{ color: "#475569", lineHeight: 1.7, minHeight: 52 }}>
                {site.summary_zh || site.summary_en || "暂无企业简介"}
              </p>
              {site.summary_zh && site.summary_en ? <p style={{ color: "#64748b", lineHeight: 1.6, fontSize: 13 }}>{site.summary_en}</p> : null}
              {site.location_zh || site.location_en ? <p style={{ color: "#64748b", fontSize: 13 }}>所在地：{site.location_zh || site.location_en}</p> : null}
              <div style={{ display: "flex", flexWrap: "wrap", gap: 6, margin: "12px 0" }}>
                {site.categories.map((item, index) => (
                  <span key={item.code || index} style={{ padding: "3px 8px", borderRadius: 999, background: "#f1f5f9", color: "#475569", fontSize: 12 }}>
                    {item.name?.zh || item.name?.en || item.code}
                  </span>
                ))}
              </div>
              <p style={{ color: "#64748b", fontSize: 12 }}>{site.product_count ?? "—"} 项公开产品</p>
              <Link href={`/go/${encodeURIComponent(site.slug)}`} style={{ display: "inline-block", marginTop: 8, color: "#1d4ed8", fontWeight: 600 }}>
                访问官网 / Visit website →
              </Link>
            </article>
          ))}
        </section>
      )}

      {pages > 1 ? (
        <nav aria-label="分页" style={{ display: "flex", gap: 16, justifyContent: "center", marginTop: 32 }}>
          {page > 1 ? <Link href={`/directory?${new URLSearchParams({ q, category, page: String(page - 1) })}`}>上一页</Link> : null}
          <span>第 {page} / {pages} 页</span>
          {page < pages ? <Link href={`/directory?${new URLSearchParams({ q, category, page: String(page + 1) })}`}>下一页</Link> : null}
        </nav>
      ) : null}
    </main>
  );
}
