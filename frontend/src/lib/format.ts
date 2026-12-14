export const STATUS_TEXT: Record<string, string> = {
  active: "启用",
  archived: "归档",
  inactive: "停用",
  disabled: "已停用",
  locked: "已锁定",
  closed: "已关闭",
  pending: "待处理",
  invited: "已邀请",
  suspended: "已暂停",
  revoked: "已撤销",
  ended: "已结束",
  disputed: "有争议",
  unknown: "未知",
  draft: "草稿",
  submitted: "已提交",
  under_review: "审核中",
  supplement_required: "待补材料",
  approved: "已通过",
  rejected: "已拒绝",
  withdrawn: "已撤回",
  clean: "干净",
  infected: "已感染",
  error: "扫描错误",
  queued: "排队中",
  failure: "失败",
  success: "成功",
  denied: "已拒绝",
};

export const STATUS_COLOR: Record<string, string> = {
  active: "green",
  archived: "default",
  inactive: "default",
  disabled: "red",
  locked: "orange",
  closed: "default",
  pending: "gold",
  invited: "blue",
  suspended: "orange",
  revoked: "red",
  ended: "default",
  disputed: "red",
  unknown: "default",
  draft: "default",
  submitted: "blue",
  under_review: "processing",
  supplement_required: "gold",
  approved: "green",
  rejected: "red",
  withdrawn: "default",
  clean: "green",
  infected: "red",
  error: "red",
  queued: "blue",
  failure: "red",
  success: "green",
  denied: "orange",
};

export function statusText(value: string | null | undefined): string {
  if (!value) return "—";
  return STATUS_TEXT[value] || value;
}

export function statusColor(value: string | null | undefined): string {
  if (!value) return "default";
  return STATUS_COLOR[value] || "default";
}

export function formatDateTime(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
  }).format(date);
}

export function formatDate(value: string | null | undefined): string {
  if (!value) return "—";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("zh-CN", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(date);
}

export function formatBytes(value: number | null | undefined): string {
  if (value === null || value === undefined) return "—";
  if (value < 1024) return `${value} B`;
  if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
  return `${(value / (1024 * 1024)).toFixed(1)} MB`;
}
