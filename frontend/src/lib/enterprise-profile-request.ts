export type EnterpriseProfileLoadStatus = "idle" | "loading" | "loaded" | "error";

export interface EnterpriseProfileLoadState<T> {
  enterpriseId: string | null;
  status: EnterpriseProfileLoadStatus;
  profile: T | null;
  error: string;
  attempt: number;
}

export interface EnterpriseProfileRequestToken {
  enterpriseId: string;
  attempt: number;
}

export interface EnterpriseProfileView<T> {
  loading: boolean;
  profile: T | null;
  error: string;
  canRetry: boolean;
}

export function initialEnterpriseProfileLoadState<T>(): EnterpriseProfileLoadState<T> {
  return { enterpriseId: null, status: "idle", profile: null, error: "", attempt: 0 };
}

/**
 * Derives what the enterprise profile page may show for the currently selected
 * enterprise. Data and errors from a previously selected enterprise are never
 * exposed while the new enterprise is loading.
 */
export function enterpriseProfileView<T>(
  state: EnterpriseProfileLoadState<T>,
  selectedEnterpriseId: string | null,
): EnterpriseProfileView<T> {
  if (!selectedEnterpriseId) {
    return { loading: false, profile: null, error: "", canRetry: false };
  }
  if (state.enterpriseId !== selectedEnterpriseId || state.status === "loading") {
    return { loading: true, profile: null, error: "", canRetry: false };
  }
  if (state.status === "loaded") {
    return { loading: false, profile: state.profile, error: "", canRetry: false };
  }
  if (state.status === "error") {
    return { loading: false, profile: null, error: state.error, canRetry: true };
  }
  return { loading: false, profile: null, error: "", canRetry: false };
}

/**
 * Tracks the in-flight enterprise profile GET request.
 *
 * Each start() issues a new attempt token. Responses or failures for an older
 * enterprise or an older attempt (retry or enterprise A→B switch) are ignored,
 * and dispose() suppresses updates after unmount.
 */
export class EnterpriseProfileRequestController<T> {
  private state: EnterpriseProfileLoadState<T> = initialEnterpriseProfileLoadState<T>();
  private sequence = 0;
  private disposed = false;
  private listeners = new Set<() => void>();

  activate(): void {
    this.disposed = false;
  }

  subscribe = (listener: () => void): (() => void) => {
    this.listeners.add(listener);
    return () => { this.listeners.delete(listener); };
  };

  private publish(): void {
    for (const listener of this.listeners) listener();
  }

  getState = (): EnterpriseProfileLoadState<T> => this.state;

  start(enterpriseId: string): EnterpriseProfileRequestToken | null {
    if (this.disposed) return null;
    // Attempts stay monotonic across resets so an old in-flight response can
    // never match a request started after clearing and re-selecting an enterprise.
    const attempt = ++this.sequence;
    this.state = {
      enterpriseId,
      status: "loading",
      profile: null,
      error: "",
      attempt,
    };
    this.publish();
    return { enterpriseId, attempt };
  }

  private isCurrent(token: EnterpriseProfileRequestToken): boolean {
    return !this.disposed
      && this.state.enterpriseId === token.enterpriseId
      && this.state.attempt === token.attempt;
  }

  succeed(token: EnterpriseProfileRequestToken, profile: T): boolean {
    if (!this.isCurrent(token)) return false;
    this.state = {
      enterpriseId: token.enterpriseId,
      status: "loaded",
      profile,
      error: "",
      attempt: token.attempt,
    };
    this.publish();
    return true;
  }

  fail(token: EnterpriseProfileRequestToken, error: string): boolean {
    if (!this.isCurrent(token)) return false;
    this.state = {
      enterpriseId: token.enterpriseId,
      status: "error",
      profile: null,
      error,
      attempt: token.attempt,
    };
    this.publish();
    return true;
  }

  updateProfile(enterpriseId: string, profile: T): boolean {
    if (this.disposed) return false;
    if (this.state.enterpriseId !== enterpriseId || this.state.status !== "loaded") return false;
    this.state = { ...this.state, profile };
    this.publish();
    return true;
  }

  reset(): EnterpriseProfileLoadState<T> {
    if (
      this.state.enterpriseId === null
      && this.state.status === "idle"
      && this.state.profile === null
      && this.state.error === ""
      && this.state.attempt === this.sequence
    ) {
      return this.state;
    }
    this.state = {
      enterpriseId: null,
      status: "idle",
      profile: null,
      error: "",
      attempt: this.sequence,
    };
    this.publish();
    return this.state;
  }

  dispose(): void {
    this.disposed = true;
  }
}
