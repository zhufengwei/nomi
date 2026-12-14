"use client";

import type { CrudFilters } from "@refinedev/core";
import { useList } from "@refinedev/core";
import { useCallback, useEffect, useState } from "react";

import { platformFetch } from "@/lib/platform-admin-client";

export function usePlatformTable<T>(
  resource: string,
  filters: CrudFilters,
  pageSize = 20,
) {
  const filterKey = JSON.stringify(filters);
  const [pager, setPager] = useState({ key: filterKey, page: 1 });
  // A filter change resets pagination without an effect: the stale pager is
  // simply ignored for the new filter key.
  const current = pager.key === filterKey ? pager.page : 1;
  const setCurrent = useCallback(
    (page: number) => setPager({ key: filterKey, page }),
    [filterKey],
  );

  const { query, result } = useList({
    resource,
    pagination: { currentPage: current, pageSize },
    filters,
  });

  return {
    rows: result.data as unknown as T[],
    total: result.total ?? 0,
    loading: query.isLoading,
    error: query.error,
    refetch: query.refetch,
    current,
    pageSize,
    setCurrent,
  };
}

type QueryState<T> = {
  path: string;
  version: number;
  data: T | null;
  error: Error | null;
};

export function usePlatformGet<T>(path: string | null) {
  const [version, setVersion] = useState(0);
  const [state, setState] = useState<QueryState<T> | null>(null);

  const reload = useCallback(() => setVersion((value) => value + 1), []);

  useEffect(() => {
    if (!path) return;
    let active = true;
    platformFetch<T>(path)
      .then((payload) => {
        if (active) setState({ path, version, data: payload, error: null });
      })
      .catch((caught: unknown) => {
        if (active) {
          setState({
            path,
            version,
            data: null,
            error: caught instanceof Error ? caught : new Error(String(caught)),
          });
        }
      });
    return () => {
      active = false;
    };
  }, [path, version]);

  const fresh = state !== null && state.path === path && state.version === version;
  return {
    data: fresh ? state.data : null,
    error: fresh ? state.error : null,
    loading: Boolean(path) && !fresh,
    reload,
  };
}
