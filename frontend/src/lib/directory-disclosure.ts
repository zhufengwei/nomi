export const DIRECTORY_FIELDS = ["name", "location", "business_types", "products"] as const;

export type DirectoryField = (typeof DIRECTORY_FIELDS)[number];
export type DirectoryVisibility = "private" | "platform";

export const DIRECTORY_FIELD_LABELS: Record<DirectoryField, string> = {
  name: "企业名称",
  location: "所在地区",
  business_types: "业务类型",
  products: "产品目录",
};

const WRITER_ROLES = new Set(["owner", "admin", "editor"]);

export interface DirectoryProfile {
  enterprise_id: string;
  visibility_scope: DirectoryVisibility;
  searchable_fields: DirectoryField[];
  updated_at?: string | null;
}

export interface DirectoryDraft {
  visibility_scope: DirectoryVisibility;
  searchable_fields: DirectoryField[];
}

export interface DirectoryPayload {
  enterprise_id: string;
  visibility_scope: DirectoryVisibility;
  searchable_fields: DirectoryField[];
}

export interface DirectoryApi {
  load(enterpriseId: string): Promise<DirectoryProfile>;
  save(payload: DirectoryPayload): Promise<DirectoryProfile>;
}

export type DirectoryPhase =
  | "loading"
  | "ready"
  | "error"
  | "load_forbidden"
  | "save_forbidden";

export interface DirectoryState {
  phase: DirectoryPhase;
  canEdit: boolean;
  profile: DirectoryProfile | null;
  draft: DirectoryDraft;
  error: string;
  saving: boolean;
}

export interface DirectoryPreviewContext {
  legalName?: string | null;
  businessTypes?: string | null;
}

export interface DirectoryPreviewRow {
  field: DirectoryField;
  label: string;
  value: string;
  available: boolean;
}

export const DEFAULT_DIRECTORY_DRAFT: DirectoryDraft = {
  visibility_scope: "private",
  searchable_fields: ["name"],
};

export const DIRECTORY_VISIBILITY_LABEL = "可见范围";
export const DIRECTORY_FIELDS_LABEL = "可披露字段";
export const DIRECTORY_PREVIEW_TITLE = "将披露以下字段";
export const DIRECTORY_NOTE_COLOR = "#595959";
export const DIRECTORY_FIRST_USE_NOTE =
  "尚未保存过披露设置，以下为服务端当前生效默认值。";
export const DIRECTORY_SAVE_FORBIDDEN_COPY =
  "当前账号不能修改企业披露设置，但仍可查看服务端当前生效的披露设置。";
export const DIRECTORY_LOAD_FORBIDDEN_COPY = "当前账号无权读取企业披露设置。";
export const DIRECTORY_UNSAVED_COPY =
  "刚才的修改尚未保存，也未生效；以下为服务端当前生效的披露设置。";
export const DIRECTORY_PROFILE_ERROR = "披露设置响应格式异常，请稍后重试。";

export function canEditDirectoryProfile(role: string | null | undefined): boolean {
  return Boolean(role && WRITER_ROLES.has(role));
}

export function normalizeDirectoryFields(fields: readonly string[]): DirectoryField[] {
  const selected = new Set(fields);
  return DIRECTORY_FIELDS.filter((field) => selected.has(field));
}

export function defaultDirectoryDraft(): DirectoryDraft {
  return {
    visibility_scope: DEFAULT_DIRECTORY_DRAFT.visibility_scope,
    searchable_fields: [...DEFAULT_DIRECTORY_DRAFT.searchable_fields],
  };
}

export function initialDirectoryState(role: string | null | undefined): DirectoryState {
  return {
    phase: "loading",
    canEdit: canEditDirectoryProfile(role),
    profile: null,
    draft: defaultDirectoryDraft(),
    error: "",
    saving: false,
  };
}

export function applyDirectoryProfile(profile: DirectoryProfile): DirectoryDraft {
  return {
    visibility_scope: profile.visibility_scope === "platform" ? "platform" : "private",
    searchable_fields: Array.isArray(profile.searchable_fields)
      ? normalizeDirectoryFields(profile.searchable_fields)
      : [...DEFAULT_DIRECTORY_DRAFT.searchable_fields],
  };
}

/**
 * The backend returns a default object with `updated_at: null` when the
 * enterprise has never saved a disclosure profile. A saved profile always
 * carries a timestamp, so `updated_at` distinguishes first use from a saved
 * private+name profile without inventing client state.
 */
export function isFirstUseDirectoryProfile(profile: DirectoryProfile | null): boolean {
  return Boolean(profile && !profile.updated_at);
}

/**
 * Defensive boundary for the non-contract `200 + null` (or non-object) case.
 * `apiFetch` passes the body through unchanged, so a null would otherwise
 * surface the engine's raw TypeError text in the UI.
 */
export function parseDirectoryProfile(value: unknown): DirectoryProfile {
  if (!value || typeof value !== "object" || Array.isArray(value)) {
    throw new Error(DIRECTORY_PROFILE_ERROR);
  }
  return value as DirectoryProfile;
}

export function confirmedDirectoryDraft(profile: DirectoryProfile | null): DirectoryDraft | null {
  return profile ? applyDirectoryProfile(profile) : null;
}

export function directoryDraftDiffersFromProfile(
  profile: DirectoryProfile | null,
  draft: DirectoryDraft,
): boolean {
  if (!profile) return true;
  const confirmed = applyDirectoryProfile(profile);
  return (
    confirmed.visibility_scope !== draft.visibility_scope ||
    confirmed.searchable_fields.join(",") !==
      normalizeDirectoryFields(draft.searchable_fields).join(",")
  );
}

export function validateDirectoryDraft(draft: DirectoryDraft): string | null {
  if (draft.visibility_scope === "platform" && !draft.searchable_fields.includes("name")) {
    return "平台可见时必须勾选企业名称。";
  }
  return null;
}

export function buildDirectoryPayload(
  enterpriseId: string,
  draft: DirectoryDraft,
): DirectoryPayload {
  const validation = validateDirectoryDraft(draft);
  if (validation) throw new Error(validation);
  return {
    enterprise_id: enterpriseId,
    visibility_scope: draft.visibility_scope,
    searchable_fields: normalizeDirectoryFields(draft.searchable_fields),
  };
}

export function needsDirectoryConfirmation(
  current: DirectoryProfile | null,
  next: DirectoryDraft,
): boolean {
  if (next.visibility_scope !== "platform") return false;
  if (!current || current.visibility_scope !== "platform") return true;
  const currentFields = new Set(normalizeDirectoryFields(current.searchable_fields));
  return next.searchable_fields.some((field) => !currentFields.has(field));
}

export interface DirectoryContextToken {
  contextKey: string;
  generation: number;
}

export function nextDirectoryContextToken(
  previous: DirectoryContextToken | null,
  contextKey: string,
): DirectoryContextToken {
  if (previous && previous.contextKey === contextKey) return previous;
  return { contextKey, generation: (previous?.generation ?? 0) + 1 };
}

export function directorySaveApplies(
  captured: DirectoryContextToken,
  current: DirectoryContextToken,
): boolean {
  return captured.contextKey === current.contextKey && captured.generation === current.generation;
}

export function applyDirectorySaveResult(
  current: DirectoryState,
  saved: DirectoryState,
  captured: DirectoryContextToken,
  currentToken: DirectoryContextToken,
): DirectoryState {
  return directorySaveApplies(captured, currentToken) ? saved : current;
}

export function setDirectoryVisibility(
  state: DirectoryState,
  visibility: DirectoryVisibility,
): DirectoryState {
  if (!state.canEdit || state.saving) return state;
  return {
    ...state,
    draft: { ...state.draft, visibility_scope: visibility },
    error: "",
  };
}

export function toggleDirectoryField(state: DirectoryState, field: DirectoryField): DirectoryState {
  if (!state.canEdit || state.saving) return state;
  const selected = new Set(state.draft.searchable_fields);
  if (selected.has(field)) selected.delete(field);
  else selected.add(field);
  return {
    ...state,
    draft: {
      ...state.draft,
      searchable_fields: normalizeDirectoryFields([...selected]),
    },
    error: "",
  };
}

export function setDirectoryFields(
  state: DirectoryState,
  fields: readonly string[],
): DirectoryState {
  if (!state.canEdit || state.saving) return state;
  return {
    ...state,
    draft: {
      ...state.draft,
      searchable_fields: normalizeDirectoryFields(fields),
    },
    error: "",
  };
}

function isForbidden(error: unknown): boolean {
  return Boolean(
    error &&
      typeof error === "object" &&
      "status" in error &&
      (error as { status?: unknown }).status === 403,
  );
}

function defaultMessage(error: unknown): string {
  if (error instanceof Error && error.message.trim()) return error.message;
  return "请求失败，请稍后重试。";
}

export async function loadDirectoryState(
  api: DirectoryApi,
  enterpriseId: string,
  role: string | null | undefined,
  messageOf: (error: unknown) => string = defaultMessage,
): Promise<DirectoryState> {
  const base = { ...initialDirectoryState(role), phase: "loading" as const };
  try {
    const profile = parseDirectoryProfile(await api.load(enterpriseId));
    return {
      ...base,
      phase: "ready",
      profile,
      draft: applyDirectoryProfile(profile),
    };
  } catch (error) {
    const forbidden = isForbidden(error);
    return {
      ...base,
      // A 403 from the read endpoint means the server never disclosed the
      // profile: this is not "read-only but visible", so it must not reuse the
      // save-forbidden state or render a summary/first-use note.
      phase: forbidden ? "load_forbidden" : "error",
      canEdit: forbidden ? false : base.canEdit,
      error: messageOf(error),
    };
  }
}

export async function saveDirectoryState(
  api: DirectoryApi,
  enterpriseId: string,
  state: DirectoryState,
  messageOf: (error: unknown) => string = defaultMessage,
): Promise<DirectoryState> {
  if (!state.canEdit) return state;
  const validation = validateDirectoryDraft(state.draft);
  if (validation) {
    return { ...state, error: validation, saving: false };
  }
  const payload = buildDirectoryPayload(enterpriseId, state.draft);
  const savingState: DirectoryState = { ...state, saving: true, error: "" };
  try {
    const profile = parseDirectoryProfile(await api.save(payload));
    return {
      ...savingState,
      phase: "ready",
      profile,
      draft: applyDirectoryProfile(profile),
      saving: false,
      error: "",
    };
  } catch (error) {
    const forbidden = isForbidden(error);
    return {
      ...savingState,
      // The profile was already loaded on this path, so a 403 here still
      // allows showing the last server-confirmed settings.
      phase: forbidden ? "save_forbidden" : savingState.phase,
      canEdit: forbidden ? false : savingState.canEdit,
      saving: false,
      error: messageOf(error),
    };
  }
}

export function previewDirectoryRows(
  draft: DirectoryDraft,
  context: DirectoryPreviewContext,
): DirectoryPreviewRow[] {
  return normalizeDirectoryFields(draft.searchable_fields).map((field) => {
    if (field === "name") {
      const value = context.legalName?.trim();
      return {
        field,
        label: DIRECTORY_FIELD_LABELS[field],
        value: value || "企业名称由平台当前记录展示",
        available: Boolean(value),
      };
    }
    if (field === "business_types") {
      const value = context.businessTypes?.trim();
      return {
        field,
        label: DIRECTORY_FIELD_LABELS[field],
        value: value || "当前上下文未提供业务类型",
        available: Boolean(value),
      };
    }
    if (field === "location") {
      return {
        field,
        label: DIRECTORY_FIELD_LABELS[field],
        value: "当前上下文未提供所在地；保存后由平台按现有企业记录展示",
        available: false,
      };
    }
    return {
      field,
      label: DIRECTORY_FIELD_LABELS[field],
      value: "产品目录；具体条目由平台按现有披露规则展示",
      available: false,
    };
  });
}
