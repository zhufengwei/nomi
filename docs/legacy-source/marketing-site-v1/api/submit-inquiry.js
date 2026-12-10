const rateLimit = new Map();

function reply(res, status, body) {
  res.setHeader("Content-Type", "application/json; charset=utf-8");
  res.setHeader("Cache-Control", "no-store");
  return res.status(status).json(body);
}

function clean(value, max) {
  return String(value || "").trim().slice(0, max);
}

function escapeHtml(value) {
  return value.replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  })[char]);
}

module.exports = async function handler(req, res) {
  if (req.method !== "POST") {
    res.setHeader("Allow", "POST");
    return reply(res, 405, { error: "Method not allowed" });
  }

  const origin = req.headers.origin;
  if (origin) {
    try {
      const host = new URL(origin).hostname;
      const allowed = host === "nomi-global-site.vercel.app" ||
        host === "nomi-global-site-zhufengweis-projects.vercel.app" ||
        host.endsWith(".vercel.app") && host.startsWith("nomi-global-site-");
      if (!allowed) return reply(res, 403, { error: "Origin not allowed" });
    } catch {
      return reply(res, 403, { error: "Invalid origin" });
    }
  }

  const body = req.body && typeof req.body === "object" ? req.body : {};
  // Quietly accept bot submissions caught by the hidden honeypot.
  if (clean(body.website, 200)) return reply(res, 200, { ok: true });

  const ip = String(req.headers["x-forwarded-for"] || "unknown").split(",")[0].trim();
  const now = Date.now();
  const previous = rateLimit.get(ip) || [];
  const recent = previous.filter((time) => now - time < 10 * 60 * 1000);
  if (recent.length >= 5) return reply(res, 429, { error: "Too many submissions" });
  recent.push(now);
  rateLimit.set(ip, recent);

  const name = clean(body.name, 120);
  const company = clean(body.company, 160);
  const email = clean(body.email, 254).toLowerCase();
  const country = clean(body.country, 120);
  const service = clean(body.service, 180);
  const brief = clean(body.brief, 5000);

  if (!name || !email || !service || !brief) {
    return reply(res, 400, { error: "Please complete all required fields" });
  }
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email)) {
    return reply(res, 400, { error: "Please enter a valid email address" });
  }
  if (!process.env.RESEND_API_KEY) {
    return reply(res, 503, { error: "Email delivery is not configured" });
  }

  const submittedAt = new Date().toISOString();
  const fields = [
    ["Name", name],
    ["Company", company || "Not provided"],
    ["Business email", email],
    ["Country / region", country || "Not provided"],
    ["Requested service", service],
    ["Submitted at (UTC)", submittedAt],
    ["Project details", brief]
  ];
  const text = "New project inquiry from the NOMI website\n\n" +
    fields.map(([label, value]) => label + ":\n" + value).join("\n\n");
  const html = "<h2>New NOMI website project inquiry</h2>" +
    fields.map(([label, value]) =>
      "<p><strong>" + escapeHtml(label) + "</strong><br>" +
      escapeHtml(value).replace(/\n/g, "<br>") + "</p>"
    ).join("");

  try {
    const response = await fetch("https://api.resend.com/emails", {
      method: "POST",
      headers: {
        Authorization: "Bearer " + process.env.RESEND_API_KEY,
        "Content-Type": "application/json"
      },
      body: JSON.stringify({
        from: process.env.NOMI_MAIL_FROM || "NOMI Website <onboarding@resend.dev>",
        to: ["zhufengweiyx@gmail.com"],
        reply_to: email,
        subject: "[NOMI Project Inquiry] " + service,
        text,
        html
      })
    });
    const result = await response.json().catch(() => ({}));
    if (!response.ok) {
      console.error("NOMI inquiry email provider error", response.status, result.name || result.message || "unknown");
      return reply(res, 502, { error: "Email provider rejected the message" });
    }
    return reply(res, 200, { ok: true, id: result.id || null });
  } catch (error) {
    console.error("NOMI inquiry email delivery failed", error && error.message ? error.message : "unknown");
    return reply(res, 502, { error: "Email delivery failed" });
  }
};
