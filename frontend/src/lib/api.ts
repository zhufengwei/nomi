export class ApiError extends Error {
  status: number;
  detail: unknown;

  constructor(status: number, detail: unknown) {
    super(typeof detail === "string" ? detail : "请求失败，请稍后重试");
    this.status = status;
    this.detail = detail;
  }
}

export async function apiFetch<T>(path: string, init: RequestInit = {}): Promise<T> {
  const normalized = path.replace(/^\/+/, "");
  const headers = new Headers(init.headers);
  if (init.body && !(init.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }
  const response = await fetch("/api/backend/" + normalized, {
    ...init,
    headers,
    credentials: "same-origin",
    cache: "no-store",
  });
  if (response.status === 204) return undefined as T;
  const contentType = response.headers.get("content-type") || "";
  const body = contentType.includes("application/json") ? await response.json() : await response.text();
  if (!response.ok) {
    const detail = typeof body === "object" && body !== null && "detail" in body
      ? (body as { detail: unknown }).detail
      : body;
    throw new ApiError(response.status, detail);
  }
  return body as T;
}

export async function uploadToIntent(uploadPath: string, uploadToken: string, file: File): Promise<unknown> {
  const relative = uploadPath.replace(/^\/api\/v1\//, "");
  const form = new FormData();
  form.append("file", file);
  return apiFetch(relative, {
    method: "POST",
    headers: { "X-Upload-Token": uploadToken },
    body: form,
  });
}

/**
 * 服务端 detail 原文。
 *
 * 409 的通用文案（「资料已发生变化或当前状态不允许此操作」）会盖掉真正的原因，
 * 例如「型号被图片/MOQ/价格阶梯引用，不能删除」。这类原因必须如实展示，
 * 否则用户只能看到「操作不允许」而不知道要先去解除哪条引用。
 */
export function apiErrorServerDetail(error: unknown): string | null {
  if (!(error instanceof ApiError)) return null;
  const detail = error.detail;
  if (typeof detail === "string" && detail.trim()) return detail.trim();
  if (detail && typeof detail === "object" && "message" in detail) {
    const message = (detail as { message: unknown }).message;
    if (typeof message === "string" && message.trim()) return message.trim();
  }
  return null;
}

function apiErrorDetailCode(error: ApiError): string | null {
  const detail = error.detail;
  if (detail && typeof detail === "object" && "code" in detail) {
    const code = (detail as { code: unknown }).code;
    return typeof code === "string" ? code : null;
  }
  return null;
}

export function apiErrorMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.status === 401) return "登录状态已失效，请重新登录。";
    if (error.status === 403 && apiErrorDetailCode(error) === "verified_email_required") {
      return "当前账号未完成邮箱验证，暂时不能创建企业。请先在身份提供方完成邮箱验证并重新登录；本系统不支持短信或手机号验证。";
    }
    if (error.status === 403) return "当前账号没有执行此操作的权限。";
    if (error.status === 409) return "资料已发生变化或当前状态不允许此操作，请刷新后重试。";
    if (typeof error.detail === "string") return error.detail;
    if (error.detail && typeof error.detail === "object" && "message" in error.detail) {
      return String((error.detail as { message: unknown }).message);
    }
  }
  return error instanceof Error ? error.message : "发生未知错误";
}
