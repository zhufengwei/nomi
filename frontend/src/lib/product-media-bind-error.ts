/**
 * 产品图片上传 / 绑定失败的安全提示（F-02 / F-07）。
 *
 * 后端只读事实（PR #21 HEAD `216b739ed0c7417c6235f7b87ba308fdbc548ca7`）：
 * `backend/app/api/workbench_product_media.py::_get_clean_image_asset` 对
 * **所有非 clean 资产**返回同一个 409：
 *   "Only an image asset from this enterprise with a clean scan can be attached"
 * 响应里没有 pending / rejected / quarantine 的状态字段。
 *
 * 因此前端一律按「状态无法确认」处理：不假报「等待安全扫描」、
 * 不把已拒绝/隔离误显示成待扫描、不提供「扫描完成后重试绑定」式无意义重试；
 * 同时优先展示安全的服务端原因（F-07），而不是内部堆栈。
 * 待 `CLAUDE-NOMI-PRODUCT-CONTRACT-BACKEND-SUPPORT-001` 给出可区分的状态契约后，
 * 再在本模块按真实状态细分，UI 无需改动。
 */

export type MediaBindFailure = "clean_scan_unknown" | "other";

/** 只依据可观测的服务端响应分类，不猜测资产状态。 */
export function classifyMediaBindFailure(error: unknown): MediaBindFailure {
  if (!error || typeof error !== "object") return "other";
  const candidate = error as { status?: unknown; detail?: unknown };
  if (candidate.status !== 409) return "other";
  const detail = candidate.detail;
  if (typeof detail === "string" && /clean scan/i.test(detail)) return "clean_scan_unknown";
  if (detail && typeof detail === "object" && "message" in detail) {
    const message = (detail as { message?: unknown }).message;
    if (typeof message === "string" && /clean scan/i.test(message)) return "clean_scan_unknown";
  }
  return "other";
}

/** 明确不提供无意义重试：后端状态不可区分时重试绑定不会改变结果。 */
export const MEDIA_BIND_RETRY_ENABLED = false;

export function mediaBindErrorMessage(kind: MediaBindFailure, serverDetail: string | null): string {
  if (kind === "clean_scan_unknown") {
    return serverDetail
      ? `无法确认图片的安全扫描状态（后端暂不区分待扫描 / 已拒绝 / 隔离）。服务端原因：${serverDetail}`
      : "无法确认图片的安全扫描状态：后端未返回可区分的状态，请到企业文件中心核实后再操作。";
  }
  return serverDetail ? `图片绑定失败：${serverDetail}` : "图片绑定失败，请稍后重试。";
}

/** 上传阶段（获取 intent / 上传到 intent）失败的安全提示。 */
export function mediaUploadErrorMessage(serverDetail: string | null): string {
  return serverDetail ? `图片上传失败：${serverDetail}` : "图片上传失败，请稍后重试。";
}
