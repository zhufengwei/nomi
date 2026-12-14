import type { CrudFilters, DataProvider } from "@refinedev/core";

import { PlatformApiError, platformFetch } from "@/lib/platform-admin-client";

const SUPPORTED_OPERATORS = new Set(["eq", "contains", "in"]);

function queryFromParams(params: {
  pagination?: { currentPage?: number; pageSize?: number };
  filters?: CrudFilters;
}) {
  const query: Record<string, unknown> = {};
  const pageSize = params.pagination?.pageSize ?? 20;
  const currentPage = params.pagination?.currentPage ?? 1;
  query.limit = pageSize;
  query.offset = (currentPage - 1) * pageSize;

  for (const filter of params.filters ?? []) {
    if (!("field" in filter)) continue;
    if (!SUPPORTED_OPERATORS.has(filter.operator)) continue;
    if (filter.value === undefined || filter.value === null || filter.value === "") continue;
    query[String(filter.field)] = filter.value;
  }
  return query;
}

export const platformDataProvider: DataProvider = {
  getList: async ({ resource, pagination, filters }) => {
    const query = queryFromParams({ pagination, filters });
    const search = new URLSearchParams();
    for (const [key, value] of Object.entries(query)) {
      search.set(key, String(value));
    }
    const response = await platformFetch<{ items: never[]; total: number }>(
      `platform/admin/${resource}?${search.toString()}`,
    );
    return { data: response.items, total: response.total };
  },

  getOne: async ({ resource, id }) => {
    const data = await platformFetch<never>(`platform/admin/${resource}/${String(id)}`);
    return { data };
  },

  create: async () => {
    throw new PlatformApiError(405, "该资源不支持在此后台创建");
  },

  update: async () => {
    throw new PlatformApiError(405, "该资源不支持在此后台直接更新");
  },

  deleteOne: async () => {
    throw new PlatformApiError(405, "该后台不提供删除操作");
  },

  getApiUrl: () => "/api/platform-admin/backend",
};
