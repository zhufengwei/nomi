export const PRODUCT_VERSION_CONFLICT_CODE = "product_version_conflict";

export interface ProductVersionConflict {
  message: string;
  currentConfigurationVersion: number | null;
}

interface ApiErrorLike {
  status: number;
  detail: unknown;
}

// Structural check instead of importing ApiError: this module is also loaded by
// Node's type-stripping test runner, which requires explicit ".ts" import
// extensions that the Next.js compiler does not accept.
function isApiErrorLike(error: unknown): error is ApiErrorLike {
  if (!(error instanceof Error)) return false;
  const candidate = error as { status?: unknown; detail?: unknown };
  return typeof candidate.status === "number" && "detail" in candidate;
}

/**
 * Recognises only the backend's optimistic-lock conflict payload. Every other
 * 409 (for example a referenced model that cannot be deleted) stays a generic
 * conflict and must not be presented as a product version conflict.
 */
export function productVersionConflict(error: unknown): ProductVersionConflict | null {
  if (!isApiErrorLike(error) || error.status !== 409) return null;
  const detail = error.detail;
  if (!detail || typeof detail !== "object" || Array.isArray(detail)) return null;
  if ((detail as { code?: unknown }).code !== PRODUCT_VERSION_CONFLICT_CODE) return null;
  const message = (detail as { message?: unknown }).message;
  const currentVersion = (detail as { current_configuration_version?: unknown }).current_configuration_version;
  return {
    message: typeof message === "string" && message.trim().length > 0
      ? message
      : "Product configuration changed; reload before saving",
    currentConfigurationVersion:
      typeof currentVersion === "number" && Number.isInteger(currentVersion) ? currentVersion : null,
  };
}
