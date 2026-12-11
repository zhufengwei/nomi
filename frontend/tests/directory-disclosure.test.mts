import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import { ApiError } from "../src/lib/api.ts";
import {
  DIRECTORY_FIELDS_LABEL,
  DIRECTORY_FIRST_USE_NOTE,
  DIRECTORY_LOAD_FORBIDDEN_COPY,
  DIRECTORY_NOTE_COLOR,
  DIRECTORY_PREVIEW_TITLE,
  DIRECTORY_SAVE_FORBIDDEN_COPY,
  DIRECTORY_PROFILE_ERROR,
  DIRECTORY_UNSAVED_COPY,
  DIRECTORY_VISIBILITY_LABEL,
  applyDirectoryProfile,
  applyDirectorySaveResult,
  buildDirectoryPayload,
  canEditDirectoryProfile,
  confirmedDirectoryDraft,
  directoryDraftDiffersFromProfile,
  directorySaveApplies,
  initialDirectoryState,
  isFirstUseDirectoryProfile,
  loadDirectoryState,
  needsDirectoryConfirmation,
  nextDirectoryContextToken,
  previewDirectoryRows,
  saveDirectoryState,
  setDirectoryFields,
  setDirectoryVisibility,
  toggleDirectoryField,
  validateDirectoryDraft,
  type DirectoryApi,
  type DirectoryDraft,
  type DirectoryField,
  type DirectoryProfile,
} from "../src/lib/directory-disclosure.ts";

const baseProfile: DirectoryProfile = {
  enterprise_id: "ent-1",
  visibility_scope: "private",
  searchable_fields: ["name"],
  updated_at: null,
};

function makeApi(overrides: Partial<DirectoryApi> = {}): DirectoryApi {
  return {
    load: async () => ({ ...baseProfile }),
    save: async (payload) => ({
      enterprise_id: payload.enterprise_id,
      visibility_scope: payload.visibility_scope,
      searchable_fields: payload.searchable_fields,
      updated_at: "2026-12-11T00:00:00Z",
    }),
    ...overrides,
  };
}

function readyState(role: string, draft: DirectoryDraft = applyDirectoryProfile(baseProfile)) {
  return {
    ...initialDirectoryState(role),
    phase: "ready" as const,
    profile: baseProfile,
    draft,
  };
}

test("defaults to private with only the enterprise name", () => {
  const state = initialDirectoryState("owner");
  assert.equal(state.phase, "loading");
  assert.equal(state.draft.visibility_scope, "private");
  assert.deepEqual(state.draft.searchable_fields, ["name"]);
  assert.equal(state.canEdit, true);
});

test("only owner, admin and editor roles can edit", () => {
  assert.equal(canEditDirectoryProfile("owner"), true);
  assert.equal(canEditDirectoryProfile("admin"), true);
  assert.equal(canEditDirectoryProfile("editor"), true);
  assert.equal(canEditDirectoryProfile("viewer"), false);
  assert.equal(canEditDirectoryProfile(null), false);
  assert.equal(initialDirectoryState("viewer").canEdit, false);
});

test("platform visibility requires the enterprise name", () => {
  assert.equal(
    validateDirectoryDraft({ visibility_scope: "platform", searchable_fields: ["location"] }),
    "平台可见时必须勾选企业名称。",
  );
  assert.equal(
    validateDirectoryDraft({ visibility_scope: "private", searchable_fields: [] }),
    null,
  );
  assert.equal(
    validateDirectoryDraft({ visibility_scope: "platform", searchable_fields: ["name"] }),
    null,
  );
  assert.throws(
    () => buildDirectoryPayload("ent-1", { visibility_scope: "platform", searchable_fields: [] }),
    /企业名称/,
  );
});

test("payload normalizes duplicate and unordered fields", () => {
  const payload = buildDirectoryPayload("ent-1", {
    visibility_scope: "platform",
    searchable_fields: ["products", "name", "products"] as DirectoryField[],
  });
  assert.deepEqual(payload, {
    enterprise_id: "ent-1",
    visibility_scope: "platform",
    searchable_fields: ["name", "products"],
  });
});

test("viewer state never calls the save API", async () => {
  let saveCalls = 0;
  const api = makeApi({
    save: async (payload) => {
      saveCalls += 1;
      return {
        enterprise_id: payload.enterprise_id,
        visibility_scope: payload.visibility_scope,
        searchable_fields: payload.searchable_fields,
      };
    },
  });
  const state = readyState("viewer");
  const next = await saveDirectoryState(api, "ent-1", state);
  assert.equal(saveCalls, 0);
  assert.deepEqual(next, state);
});

test("a 403 on load becomes a load-forbidden state with no profile", async () => {
  const api = makeApi({
    load: async () => {
      throw new ApiError(403, "forbidden");
    },
  });
  const state = await loadDirectoryState(api, "ent-1", "owner", () => "无权限");
  assert.equal(state.phase, "load_forbidden");
  assert.equal(state.canEdit, false);
  assert.equal(state.profile, null);
  assert.deepEqual(state.draft, { visibility_scope: "private", searchable_fields: ["name"] });
  assert.equal(state.error, "无权限");
});

test("a load 403 cannot be followed by a save attempt", async () => {
  let saveCalls = 0;
  const api = makeApi({
    load: async () => {
      throw new ApiError(403, "forbidden");
    },
    save: async () => {
      saveCalls += 1;
      throw new ApiError(403, "forbidden");
    },
  });
  const state = await loadDirectoryState(api, "ent-1", "owner");
  const next = await saveDirectoryState(api, "ent-1", state);
  assert.equal(saveCalls, 0);
  assert.equal(next, state);
});

test("first use is detected from a null updated_at, not from the field values", () => {
  assert.equal(isFirstUseDirectoryProfile(null), false);
  assert.equal(isFirstUseDirectoryProfile(baseProfile), true);
  assert.equal(
    isFirstUseDirectoryProfile({ ...baseProfile, updated_at: "2026-12-11T00:00:00Z" }),
    false,
  );
});

test("viewer first use shows the server default and marks it as never saved", async () => {
  const api = makeApi();
  const state = await loadDirectoryState(api, "ent-1", "viewer");
  assert.equal(state.phase, "ready");
  assert.equal(state.canEdit, false);
  assert.equal(state.profile?.updated_at, null);
  assert.equal(isFirstUseDirectoryProfile(state.profile), true);
  assert.deepEqual(state.draft, { visibility_scope: "private", searchable_fields: ["name"] });

  const source = readFileSync(
    new URL("../src/components/directory-disclosure-card.tsx", import.meta.url),
    "utf8",
  );
  assert.equal(DIRECTORY_FIRST_USE_NOTE, "尚未保存过披露设置，以下为服务端当前生效默认值。");
  assert.match(source, /isFirstUseDirectoryProfile\(state\.profile\)/);
  assert.match(source, /DIRECTORY_FIRST_USE_NOTE/);
});

test("missing or non-array searchable_fields fall back to the safe default", () => {
  const missing = applyDirectoryProfile({
    enterprise_id: "ent-1",
    visibility_scope: "private",
  } as DirectoryProfile);
  assert.deepEqual(missing.searchable_fields, ["name"]);

  const nonArray = applyDirectoryProfile({
    enterprise_id: "ent-1",
    visibility_scope: "platform",
    searchable_fields: "name",
  } as unknown as DirectoryProfile);
  assert.deepEqual(nonArray.searchable_fields, ["name"]);
  assert.equal(nonArray.visibility_scope, "platform");

  const legalEmpty = applyDirectoryProfile({ ...baseProfile, searchable_fields: [] });
  assert.deepEqual(legalEmpty.searchable_fields, []);
  assert.equal(legalEmpty.visibility_scope, "private");
});

test("a non-contract 200 null profile becomes a localized error, not a raw TypeError", async () => {
  const api = makeApi({ load: async () => null as unknown as DirectoryProfile });
  const state = await loadDirectoryState(api, "ent-1", "viewer", (error) =>
    error instanceof Error ? error.message : "failed",
  );
  assert.equal(state.phase, "error");
  assert.equal(state.error, DIRECTORY_PROFILE_ERROR);
  assert.doesNotMatch(state.error, /Cannot read|TypeError|properties of null/);
});

test("a 200 null save response is localized and keeps the edited draft", async () => {
  const draft: DirectoryDraft = {
    visibility_scope: "private",
    searchable_fields: ["name"],
  };
  const api = makeApi({ save: async () => null as unknown as DirectoryProfile });
  const next = await saveDirectoryState(
    api,
    "ent-1",
    readyState("owner", draft),
    (error) => (error instanceof Error ? error.message : "failed"),
  );
  assert.equal(next.saving, false);
  assert.equal(next.phase, "ready");
  assert.equal(next.error, DIRECTORY_PROFILE_ERROR);
  assert.deepEqual(next.draft, draft);
  assert.equal(next.profile?.visibility_scope, "private");
});

test("GET failure can be retried successfully", async () => {
  let attempts = 0;
  const api = makeApi({
    load: async () => {
      attempts += 1;
      if (attempts === 1) throw new Error("network down");
      return { ...baseProfile };
    },
  });
  const failed = await loadDirectoryState(api, "ent-1", "owner", (error) =>
    error instanceof Error ? error.message : "failed",
  );
  assert.equal(failed.phase, "error");
  assert.equal(failed.error, "network down");

  const retried = await loadDirectoryState(api, "ent-1", "owner");
  assert.equal(retried.phase, "ready");
  assert.equal(retried.profile?.enterprise_id, "ent-1");
  assert.deepEqual(retried.draft, applyDirectoryProfile(baseProfile));
});

test("save success updates the profile and draft", async () => {
  const api = makeApi();
  const state = readyState("owner", {
    visibility_scope: "platform",
    searchable_fields: ["name", "location"],
  });
  const next = await saveDirectoryState(api, "ent-1", state);
  assert.equal(next.phase, "ready");
  assert.equal(next.saving, false);
  assert.equal(next.error, "");
  assert.equal(next.profile?.visibility_scope, "platform");
  assert.deepEqual(next.draft.searchable_fields, ["name", "location"]);
});

test("save failure keeps the edited draft", async () => {
  const draft: DirectoryDraft = {
    visibility_scope: "platform",
    searchable_fields: ["name", "products"],
  };
  const api = makeApi({
    save: async () => {
      throw new Error("保存失败");
    },
  });
  const next = await saveDirectoryState(
    api,
    "ent-1",
    readyState("owner", draft),
    (error) => (error instanceof Error ? error.message : "failed"),
  );
  assert.equal(next.phase, "ready");
  assert.equal(next.saving, false);
  assert.equal(next.error, "保存失败");
  assert.deepEqual(next.draft, draft);
  assert.equal(next.profile?.visibility_scope, "private");
});

test("a 403 on save becomes save-forbidden and keeps the loaded profile", async () => {
  const draft: DirectoryDraft = {
    visibility_scope: "platform",
    searchable_fields: ["name"],
  };
  const api = makeApi({
    save: async () => {
      throw new ApiError(403, "forbidden");
    },
  });
  const next = await saveDirectoryState(
    api,
    "ent-1",
    readyState("owner", draft),
    () => "无权限",
  );
  assert.equal(next.phase, "save_forbidden");
  assert.equal(next.canEdit, false);
  assert.deepEqual(next.draft, draft);
  assert.deepEqual(next.profile, baseProfile);
  assert.equal(next.error, "无权限");
});

test("a 403 on save with no loaded profile still keeps the draft", async () => {
  const draft: DirectoryDraft = {
    visibility_scope: "platform",
    searchable_fields: ["name"],
  };
  const api = makeApi({
    save: async () => {
      throw new ApiError(403, "forbidden");
    },
  });
  const state = {
    ...initialDirectoryState("owner"),
    phase: "ready" as const,
    profile: null,
    draft,
  };
  const next = await saveDirectoryState(api, "ent-1", state);
  assert.equal(next.phase, "save_forbidden");
  assert.equal(next.profile, null);
  assert.deepEqual(next.draft, draft);
});

test("confirmation is required only for platform opt-in or field expansion", () => {
  assert.equal(
    needsDirectoryConfirmation(baseProfile, {
      visibility_scope: "platform",
      searchable_fields: ["name"],
    }),
    true,
  );
  assert.equal(
    needsDirectoryConfirmation(null, { visibility_scope: "platform", searchable_fields: ["name"] }),
    true,
  );

  const platformProfile: DirectoryProfile = {
    ...baseProfile,
    visibility_scope: "platform",
    searchable_fields: ["name"],
  };
  assert.equal(
    needsDirectoryConfirmation(platformProfile, {
      visibility_scope: "platform",
      searchable_fields: ["name"],
    }),
    false,
  );
  assert.equal(
    needsDirectoryConfirmation(platformProfile, {
      visibility_scope: "platform",
      searchable_fields: ["name", "location"],
    }),
    true,
  );
  assert.equal(
    needsDirectoryConfirmation(platformProfile, {
      visibility_scope: "platform",
      searchable_fields: [],
    }),
    false,
  );
  assert.equal(
    needsDirectoryConfirmation(platformProfile, {
      visibility_scope: "private",
      searchable_fields: ["name"],
    }),
    false,
  );
});

test("preview never fabricates values missing from the current context", () => {
  const rows = previewDirectoryRows(
    {
      visibility_scope: "platform",
      searchable_fields: ["name", "location", "business_types", "products"],
    },
    { legalName: "Acme Manufacturing", businessTypes: "OEM" },
  );
  assert.equal(rows[0].value, "Acme Manufacturing");
  assert.equal(rows[0].available, true);
  assert.equal(rows[1].available, false);
  assert.match(rows[1].value, /未提供/);
  assert.equal(rows[2].value, "OEM");
  assert.equal(rows[2].available, true);
  assert.equal(rows[3].available, false);
  assert.match(rows[3].value, /产品目录/);
});

test("viewer field edits are ignored", () => {
  const viewer = readyState("viewer");
  assert.deepEqual(setDirectoryFields(viewer, ["name", "location"]), viewer);
  assert.deepEqual(setDirectoryVisibility(viewer, "platform"), viewer);
  assert.deepEqual(toggleDirectoryField(viewer, "location"), viewer);
});

test("editor field changes are normalized and toggle correctly", () => {
  let state = readyState("owner");
  state = setDirectoryFields(state, ["products", "name", "products"]);
  assert.deepEqual(state.draft.searchable_fields, ["name", "products"]);

  state = toggleDirectoryField(state, "location");
  assert.deepEqual(state.draft.searchable_fields, ["name", "location", "products"]);

  state = toggleDirectoryField(state, "name");
  assert.deepEqual(state.draft.searchable_fields, ["location", "products"]);
});

test("context tokens advance only when the enterprise/context changes", () => {
  const first = nextDirectoryContextToken(null, "ent-a:owner");
  const same = nextDirectoryContextToken(first, "ent-a:owner");
  assert.equal(same, first);

  const second = nextDirectoryContextToken(same, "ent-b:owner");
  assert.equal(second.generation, first.generation + 1);
  assert.equal(directorySaveApplies(first, same), true);
  assert.equal(directorySaveApplies(first, second), false);

  const backToFirst = nextDirectoryContextToken(second, "ent-a:owner");
  assert.equal(directorySaveApplies(first, backToFirst), false);
});

test("a late save response from enterprise A cannot overwrite enterprise B", async () => {
  let resolveSave!: (profile: DirectoryProfile) => void;
  const pendingSave = new Promise<DirectoryProfile>((resolve) => {
    resolveSave = resolve;
  });
  const api = makeApi({ save: () => pendingSave });
  const stateA = readyState("owner", {
    visibility_scope: "platform",
    searchable_fields: ["name"],
  });
  const savePromise = saveDirectoryState(api, "ent-a", stateA);

  const tokenA = nextDirectoryContextToken(null, "ent-a:owner");
  const tokenB = nextDirectoryContextToken(tokenA, "ent-b:owner");
  const profileB: DirectoryProfile = { ...baseProfile, enterprise_id: "ent-b" };
  const stateB = {
    ...readyState("owner"),
    profile: profileB,
    draft: applyDirectoryProfile(profileB),
  };

  resolveSave({
    enterprise_id: "ent-a",
    visibility_scope: "platform",
    searchable_fields: ["name"],
    updated_at: "2026-12-11T00:00:00Z",
  });
  const savedA = await savePromise;
  const applied = applyDirectorySaveResult(stateB, savedA, tokenA, tokenB);

  assert.equal(applied, stateB);
  assert.equal(applied.profile?.enterprise_id, "ent-b");
  assert.equal(applied.draft.visibility_scope, "private");
});

test("a save response applies when the context token is unchanged", () => {
  const token = nextDirectoryContextToken(null, "ent-a:owner");
  const current = readyState("owner");
  const saved = {
    ...current,
    profile: { ...baseProfile, visibility_scope: "platform" as const },
  };
  assert.equal(applyDirectorySaveResult(current, saved, token, token), saved);
});

test("edits are ignored while a save is in flight", () => {
  const saving = { ...readyState("owner"), saving: true };
  assert.deepEqual(setDirectoryVisibility(saving, "platform"), saving);
  assert.deepEqual(setDirectoryFields(saving, ["name", "location"]), saving);
  assert.deepEqual(toggleDirectoryField(saving, "location"), saving);
});

test("confirmedDirectoryDraft exposes only the server-confirmed profile", () => {
  assert.equal(confirmedDirectoryDraft(null), null);
  assert.deepEqual(confirmedDirectoryDraft(baseProfile), {
    visibility_scope: "private",
    searchable_fields: ["name"],
  });
  const platformProfile: DirectoryProfile = {
    ...baseProfile,
    visibility_scope: "platform",
    searchable_fields: ["name", "location"],
  };
  assert.deepEqual(confirmedDirectoryDraft(platformProfile), {
    visibility_scope: "platform",
    searchable_fields: ["name", "location"],
  });
});

test("a draft can be detected as unsaved against the confirmed profile", () => {
  assert.equal(directoryDraftDiffersFromProfile(null, applyDirectoryProfile(baseProfile)), true);
  assert.equal(
    directoryDraftDiffersFromProfile(baseProfile, applyDirectoryProfile(baseProfile)),
    false,
  );
  assert.equal(
    directoryDraftDiffersFromProfile(baseProfile, {
      visibility_scope: "platform",
      searchable_fields: ["name"],
    }),
    true,
  );
  assert.equal(
    directoryDraftDiffersFromProfile(baseProfile, {
      visibility_scope: "private",
      searchable_fields: ["name", "products"],
    }),
    true,
  );
  assert.equal(
    directoryDraftDiffersFromProfile(baseProfile, {
      visibility_scope: "private",
      searchable_fields: ["name", "name"] as DirectoryField[],
    }),
    false,
  );
});

test("disclosure copy states the authorised field scope, not guaranteed values", () => {
  assert.equal(DIRECTORY_VISIBILITY_LABEL, "可见范围");
  assert.equal(DIRECTORY_FIELDS_LABEL, "可披露字段");
  assert.equal(DIRECTORY_PREVIEW_TITLE, "将披露以下字段");
});

test("card marks unsaved drafts and labels both field groups accessibly", () => {
  const source = readFileSync(
    new URL("../src/components/directory-disclosure-card.tsx", import.meta.url),
    "utf8",
  );
  assert.match(source, /confirmedDirectoryDraft\(state\.profile\)/);
  assert.equal(
    DIRECTORY_UNSAVED_COPY,
    "刚才的修改尚未保存，也未生效；以下为服务端当前生效的披露设置。",
  );
  assert.match(source, /DIRECTORY_UNSAVED_COPY/);
  assert.match(source, /aria-label=\{DIRECTORY_VISIBILITY_LABEL\}/);
  assert.match(source, /aria-describedby="directory-visibility-help"/);
  assert.match(source, /aria-label=\{DIRECTORY_FIELDS_LABEL\}/);
  assert.match(source, /aria-describedby="directory-fields-help"/);
  assert.match(source, /DIRECTORY_PREVIEW_TITLE/);
  assert.match(source, /具体内容以平台企业记录为准/);
  assert.doesNotMatch(source, /平台内其他企业会看到/);
  assert.doesNotMatch(source, /state\.draft\.visibility_scope === "platform" \? "平台企业搜索可见"/);
});

function relativeLuminance(hex: string): number {
  const match = /^#([0-9a-f]{6})$/i.exec(hex);
  assert.ok(match, `expected a 6-digit hex colour, got ${hex}`);
  const channels = [1, 3, 5].map((index) => {
    const value = Number.parseInt(match[1].slice(index - 1, index + 1), 16) / 255;
    return value <= 0.03928 ? value / 12.92 : ((value + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2];
}

function contrastRatio(foreground: string, background: string): number {
  const lighter = Math.max(relativeLuminance(foreground), relativeLuminance(background));
  const darker = Math.min(relativeLuminance(foreground), relativeLuminance(background));
  return (lighter + 0.05) / (darker + 0.05);
}

test("directory note colour meets WCAG AA normal-text contrast on white", () => {
  assert.equal(DIRECTORY_NOTE_COLOR, "#595959");
  assert.ok(contrastRatio(DIRECTORY_NOTE_COLOR, "#ffffff") >= 4.5);
});

test("card splits load-403 and save-403 copy and only summarizes on save 403", () => {
  const source = readFileSync(
    new URL("../src/components/directory-disclosure-card.tsx", import.meta.url),
    "utf8",
  );
  assert.doesNotMatch(source, /type="secondary"/);
  assert.match(source, /style=\{NOTE_STYLE\} id="directory-visibility-help"/);
  assert.match(source, /style=\{NOTE_STYLE\} id="directory-fields-help"/);
  assert.match(source, /className="page-note" style=\{NOTE_STYLE\}/);
  assert.equal(source.match(/styles=\{DESCRIPTION_STYLES\}/g)?.length, 2);
  assert.equal(DIRECTORY_LOAD_FORBIDDEN_COPY, "当前账号无权读取企业披露设置。");
  assert.equal(
    DIRECTORY_SAVE_FORBIDDEN_COPY,
    "当前账号不能修改企业披露设置，但仍可查看服务端当前生效的披露设置。",
  );
  assert.match(source, /phase === "load_forbidden"/);
  assert.match(source, /message=\{DIRECTORY_LOAD_FORBIDDEN_COPY\}/);
  assert.match(source, /phase === "save_forbidden"/);
  assert.match(source, /message=\{DIRECTORY_SAVE_FORBIDDEN_COPY\}/);
  assert.doesNotMatch(source, /phase === "forbidden"/);
  assert.doesNotMatch(source, /最近一次服务端确认的披露设置/);
  assert.doesNotMatch(source, /没有查看或修改企业披露的权限/);

  const loadBranch = source.slice(
    source.indexOf('phase === "load_forbidden"'),
    source.indexOf('phase === "save_forbidden"'),
  );
  assert.ok(loadBranch.length > 0);
  assert.doesNotMatch(loadBranch, /readOnlySummary\(\)/);
  assert.doesNotMatch(loadBranch, /DIRECTORY_FIRST_USE_NOTE/);
  assert.doesNotMatch(loadBranch, /尚无已保存/);

  const saveBranch = source.slice(
    source.indexOf('phase === "save_forbidden"'),
    source.indexOf('phase === "error"'),
  );
  assert.ok(saveBranch.length > 0);
  assert.match(saveBranch, /readOnlySummary\(\)/);
});
