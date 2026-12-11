"use client";

import {
  Alert,
  App as AntApp,
  Button,
  Card,
  Checkbox,
  Descriptions,
  Flex,
  Modal,
  Radio,
  Space,
  Spin,
  Tag,
  Typography,
} from "antd";
import { useEffect, useRef, useState } from "react";
import { apiErrorMessage, apiFetch } from "@/lib/api";
import {
  DIRECTORY_FIELDS,
  DIRECTORY_FIELDS_LABEL,
  DIRECTORY_FIELD_LABELS,
  DIRECTORY_FIRST_USE_NOTE,
  DIRECTORY_LOAD_FORBIDDEN_COPY,
  DIRECTORY_NOTE_COLOR,
  DIRECTORY_PREVIEW_TITLE,
  DIRECTORY_SAVE_FORBIDDEN_COPY,
  DIRECTORY_UNSAVED_COPY,
  DIRECTORY_VISIBILITY_LABEL,
  type DirectoryApi,
  type DirectoryContextToken,
  type DirectoryField,
  type DirectoryPayload,
  type DirectoryProfile,
  type DirectoryState,
  type DirectoryVisibility,
  applyDirectorySaveResult,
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
  validateDirectoryDraft,
} from "@/lib/directory-disclosure";

const directoryApi: DirectoryApi = {
  load: (enterpriseId) =>
    apiFetch<DirectoryProfile>(
      `workbench/directory-profile?enterprise_id=${encodeURIComponent(enterpriseId)}`,
    ),
  save: (payload: DirectoryPayload) =>
    apiFetch<DirectoryProfile>("workbench/directory-profile", {
      method: "PUT",
      body: JSON.stringify(payload),
    }),
};

interface DirectoryDisclosureCardProps {
  enterpriseId: string | null;
  legalName?: string | null;
  businessTypes?: string | null;
  role: string | null | undefined;
}

const NOTE_STYLE = { color: DIRECTORY_NOTE_COLOR } as const;
const DESCRIPTION_STYLES = { label: { color: DIRECTORY_NOTE_COLOR } };

function fieldTags(fields: readonly DirectoryField[]) {
  if (!fields.length) return <Typography.Text style={NOTE_STYLE}>未选择</Typography.Text>;
  return (
    <Space size={[4, 4]} wrap>
      {fields.map((field) => (
        <Tag key={field}>{DIRECTORY_FIELD_LABELS[field]}</Tag>
      ))}
    </Space>
  );
}

export function DirectoryDisclosureCard({
  enterpriseId,
  legalName,
  businessTypes,
  role,
}: DirectoryDisclosureCardProps) {
  const { message } = AntApp.useApp();
  const [state, setState] = useState<DirectoryState>(() => initialDirectoryState(role));
  const [loadedKey, setLoadedKey] = useState<string | null>(null);
  const [confirmOpen, setConfirmOpen] = useState(false);
  const requestRef = useRef(0);
  const contextKey = `${enterpriseId ?? ""}:${role ?? ""}`;
  const contextTokenRef = useRef<DirectoryContextToken>(
    nextDirectoryContextToken(null, contextKey),
  );

  useEffect(() => {
    contextTokenRef.current = nextDirectoryContextToken(contextTokenRef.current, contextKey);
  }, [contextKey]);

  function startLoad() {
    if (!enterpriseId) return;
    const requestId = ++requestRef.current;
    void loadDirectoryState(directoryApi, enterpriseId, role, apiErrorMessage).then((next) => {
      if (requestRef.current !== requestId) return;
      setState(next);
      setLoadedKey(contextKey);
    });
  }

  useEffect(() => {
    if (!enterpriseId) return;
    const requestId = ++requestRef.current;
    let active = true;
    void loadDirectoryState(directoryApi, enterpriseId, role, apiErrorMessage).then((next) => {
      if (!active || requestRef.current !== requestId) return;
      setState(next);
      setLoadedKey(contextKey);
    });
    return () => {
      active = false;
      requestRef.current += 1;
    };
  }, [enterpriseId, role, contextKey]);

  if (!enterpriseId) return null;

  const reload = () => {
    setState((current) => ({
      ...current,
      phase: "loading",
      canEdit: canEditDirectoryProfile(role),
      error: "",
    }));
    startLoad();
  };

  const stale = loadedKey !== contextKey;
  const phase = stale ? "loading" : state.phase;
  const validation = validateDirectoryDraft(state.draft);
  const previewRows = previewDirectoryRows(state.draft, { legalName, businessTypes });
  const confirmedDraft = confirmedDirectoryDraft(state.profile);
  const firstUse = isFirstUseDirectoryProfile(state.profile);
  const hasUnsavedDraft =
    state.profile !== null && directoryDraftDiffersFromProfile(state.profile, state.draft);

  function readOnlySummary() {
    if (!confirmedDraft) {
      return <Typography.Text style={NOTE_STYLE}>尚无已保存的披露设置。</Typography.Text>;
    }
    return (
      <Flex vertical gap="small" style={{ width: "100%" }}>
        {firstUse && (
          <Typography.Text style={NOTE_STYLE}>{DIRECTORY_FIRST_USE_NOTE}</Typography.Text>
        )}
        <Descriptions column={1} size="small" styles={DESCRIPTION_STYLES}>
          <Descriptions.Item label={DIRECTORY_VISIBILITY_LABEL}>
            {confirmedDraft.visibility_scope === "platform" ? "平台企业搜索可见" : "仅本企业可见"}
          </Descriptions.Item>
          <Descriptions.Item label={DIRECTORY_FIELDS_LABEL}>
            {fieldTags(confirmedDraft.searchable_fields)}
          </Descriptions.Item>
        </Descriptions>
      </Flex>
    );
  }

  async function persist() {
    if (!enterpriseId) return;
    setConfirmOpen(false);
    setState((current) => ({ ...current, saving: true, error: "" }));
    const capturedToken = contextTokenRef.current;
    const saved = await saveDirectoryState(directoryApi, enterpriseId, state, apiErrorMessage);
    const currentToken = contextTokenRef.current;
    const applies = directorySaveApplies(capturedToken, currentToken);
    setState((current) => applyDirectorySaveResult(current, saved, capturedToken, currentToken));
    if (!applies) return;
    if (saved.error) message.error(saved.error);
    else message.success("披露设置已保存");
  }

  function handleSave() {
    if (!state.canEdit || validation) return;
    if (needsDirectoryConfirmation(state.profile, state.draft)) {
      setConfirmOpen(true);
      return;
    }
    void persist();
  }

  let body;
  if (phase === "loading") {
    body = (
      <div style={{ padding: 24, textAlign: "center" }}>
        <Spin />
      </div>
    );
  } else if (phase === "load_forbidden") {
    // The profile was never read, so there is nothing truthful to summarize:
    // do not render a saved/default summary or the first-use note here.
    body = (
      <Flex vertical gap="middle" style={{ width: "100%" }}>
        <Alert
          type="warning"
          showIcon
          message={DIRECTORY_LOAD_FORBIDDEN_COPY}
          description={state.error || undefined}
        />
        <Button onClick={reload}>重试</Button>
      </Flex>
    );
  } else if (phase === "save_forbidden") {
    body = (
      <Flex vertical gap="middle" style={{ width: "100%" }}>
        <Alert
          type="warning"
          showIcon
          message={DIRECTORY_SAVE_FORBIDDEN_COPY}
          description={state.error || undefined}
        />
        {hasUnsavedDraft && (
          <Alert
            type="info"
            showIcon
            message={DIRECTORY_UNSAVED_COPY}
          />
        )}
        {readOnlySummary()}
      </Flex>
    );
  } else if (phase === "error") {
    body = (
      <Flex vertical gap="middle" style={{ width: "100%" }}>
        <Alert type="error" showIcon message="企业披露设置加载失败" description={state.error} />
        <Button onClick={reload}>重试</Button>
      </Flex>
    );
  } else if (!state.canEdit) {
    body = (
      <Flex vertical gap="middle" style={{ width: "100%" }}>
        <Alert type="info" showIcon message="当前角色为查看者，只能查看披露设置。" />
        {hasUnsavedDraft && (
          <Alert
            type="warning"
            showIcon
            message={DIRECTORY_UNSAVED_COPY}
          />
        )}
        {readOnlySummary()}
      </Flex>
    );
  } else {
    body = (
      <Flex vertical gap="middle" style={{ width: "100%" }}>
        <div className="invite-field">
          <Typography.Text strong id="directory-visibility-label">
            {DIRECTORY_VISIBILITY_LABEL}
          </Typography.Text>
          <Radio.Group
            aria-label={DIRECTORY_VISIBILITY_LABEL}
            aria-describedby="directory-visibility-help"
            value={state.draft.visibility_scope}
            disabled={state.saving}
            onChange={(event) =>
              setState((current) =>
                setDirectoryVisibility(current, event.target.value as DirectoryVisibility),
              )
            }
            options={[
              { value: "private", label: "仅本企业可见（私有）" },
              { value: "platform", label: "平台企业搜索可见" },
            ]}
          />
          <Typography.Text style={NOTE_STYLE} id="directory-visibility-help">
            {state.draft.visibility_scope === "platform"
              ? "平台内其他企业可在企业搜索中找到本企业，并且只能看到下方勾选的字段。"
              : "私有状态下，平台搜索不会展示本企业；下方勾选的字段也不会对外披露。"}
          </Typography.Text>
        </div>

        <div className="invite-field">
          <Typography.Text strong id="directory-fields-label">
            {DIRECTORY_FIELDS_LABEL}
          </Typography.Text>
          <Checkbox.Group
            aria-label={DIRECTORY_FIELDS_LABEL}
            aria-describedby="directory-fields-help"
            value={state.draft.searchable_fields}
            disabled={state.saving}
            onChange={(values) =>
              setState((current) =>
                setDirectoryFields(current, values.map((value) => String(value))),
              )
            }
            options={DIRECTORY_FIELDS.map((field) => ({
              value: field,
              label: DIRECTORY_FIELD_LABELS[field],
            }))}
          />
          <Typography.Text style={NOTE_STYLE} id="directory-fields-help">
            平台可见时必须包含企业名称；所在地区、业务类型、产品目录由用户逐项选择，默认不新增勾选。
          </Typography.Text>
        </div>

        {validation && <Alert type="warning" showIcon message={validation} />}
        {state.error && <Alert type="error" showIcon message="保存失败" description={state.error} />}

        <Space wrap>
          <Button
            type="primary"
            loading={state.saving}
            disabled={Boolean(validation)}
            onClick={handleSave}
          >
            保存披露设置
          </Button>
          {state.profile?.updated_at && (
            <Typography.Text style={NOTE_STYLE}>
              最近更新：{new Date(state.profile.updated_at).toLocaleString()}
            </Typography.Text>
          )}
        </Space>

        <div className="content-panel" style={{ padding: 16 }}>
          <Flex vertical gap="small" style={{ width: "100%" }}>
            <Typography.Text strong>{DIRECTORY_PREVIEW_TITLE}</Typography.Text>
            {state.draft.visibility_scope === "private" ? (
              <Typography.Text style={NOTE_STYLE}>
                当前为私有，平台企业搜索不会展示本企业。
              </Typography.Text>
            ) : previewRows.length ? (
              <Descriptions column={1} size="small" styles={DESCRIPTION_STYLES}>
                {previewRows.map((row) => (
                  <Descriptions.Item key={row.field} label={row.label}>
                    <Typography.Text style={row.available ? undefined : NOTE_STYLE}>
                      {row.value}
                    </Typography.Text>
                  </Descriptions.Item>
                ))}
              </Descriptions>
            ) : (
              <Typography.Text style={NOTE_STYLE}>尚未选择任何可披露字段。</Typography.Text>
            )}
            <Typography.Text className="page-note" style={NOTE_STYLE}>
              具体内容以平台企业记录为准；不会披露成员、文件、联系方式、内部备注，以及未勾选的字段。
            </Typography.Text>
          </Flex>
        </div>
      </Flex>
    );
  }

  return (
    <>
      <Card title="企业披露" style={{ marginTop: 24 }}>
        {body}
      </Card>
      <Modal
        title="确认扩大企业披露范围"
        open={confirmOpen}
        onCancel={() => setConfirmOpen(false)}
        onOk={() => void persist()}
        confirmLoading={state.saving}
        okText="确认保存"
        cancelText="取消"
      >
        <Typography.Paragraph>
          保存后，平台内其他企业在搜索本企业时可看到以下字段：
        </Typography.Paragraph>
        {fieldTags(state.draft.searchable_fields)}
        <Typography.Paragraph className="page-note" style={NOTE_STYLE}>
          成员、文件、联系方式、内部备注不会披露；撤回为私有时可直接保存。
        </Typography.Paragraph>
      </Modal>
    </>
  );
}
