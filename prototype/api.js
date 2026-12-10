/* NOMI API boundary.
 * The OIDC client must provide short-lived access tokens in memory via setAccessToken().
 * Tokens are intentionally never written to localStorage, sessionStorage, cookies, or URLs.
 */
(function attachNomiApi(global) {
  'use strict';

  let accessToken = null;
  let apiBase = '';

  function configure(options) {
    const value = options && options.baseUrl;
    if (typeof value !== 'string' || !value.trim()) {
      throw new TypeError('NOMI API baseUrl is required');
    }
    const parsed = new URL(value);
    const localHost = ['localhost', '127.0.0.1', '[::1]'].includes(parsed.hostname);
    if (parsed.username || parsed.password || parsed.search || parsed.hash ||
        (parsed.protocol !== 'https:' && !(parsed.protocol === 'http:' && localHost))) {
      throw new TypeError('NOMI API must use HTTPS (HTTP is allowed only for localhost development)');
    }
    apiBase = parsed.origin + parsed.pathname.replace(/\/+$/, '');
  }

  function setAccessToken(token) {
    if (typeof token !== 'string' || !token.trim()) {
      throw new TypeError('A non-empty verified OIDC access token is required');
    }
    accessToken = token;
  }

  function clearAccessToken() {
    accessToken = null;
  }

  async function request(path, options) {
    if (!apiBase) throw new Error('NOMI API is not configured');
    if (!accessToken) throw new Error('Sign-in is required before accessing supplier data');
    let response;
    try {
      response = await fetch(apiBase + path, {
      ...options,
      signal: AbortSignal.timeout(15000),
      headers: {
        Accept: 'application/json',
        Authorization: 'Bearer ' + accessToken,
        ...(options && options.body ? { 'Content-Type': 'application/json' } : {}),
        ...(options && options.headers ? options.headers : {})
      },
      credentials: 'omit',
      redirect: 'error'
      });
    } catch (cause) {
      const timedOut = cause && cause.name === 'TimeoutError';
      const error = new Error(timedOut ? 'NOMI API request timed out after 15 seconds' : 'Unable to reach the NOMI API');
      error.cause = cause;
      error.code = timedOut ? 'API_TIMEOUT' : 'API_NETWORK_ERROR';
      throw error;
    }
    const payload = response.status === 204 ? null : await response.json().catch(() => null);
    if (!response.ok) {
      const error = new Error(payload && payload.detail ? payload.detail : 'NOMI API request failed (' + response.status + ')');
      error.status = response.status;
      error.requestId = response.headers.get('x-request-id');
      throw error;
    }
    return payload;
  }

  const json = (method, body) => ({ method, body: JSON.stringify(body) });
  const idPath = id => {
    if (typeof id !== 'string' || !/^[0-9a-f-]{36}$/i.test(id)) throw new TypeError('Invalid application ID');
    return encodeURIComponent(id);
  };

  const api = Object.freeze({
    configure,
    setAccessToken,
    clearAccessToken,
    currentAccount: () => request('/api/v1/auth/me'),
    applications: {
      list: () => request('/api/v1/supplier-applications'),
      create: data => request('/api/v1/supplier-applications', json('POST', data || { application_kind: 'new_supplier' })),
      get: id => request('/api/v1/supplier-applications/' + idPath(id)),
      saveStep: (id, step, payload, stepStatus) => {
        const allowed = ['enterprise', 'factory', 'products', 'equipment_capacity', 'quality_qualification', 'site_media'];
        if (!allowed.includes(step)) throw new TypeError('Invalid supplier application step');
        return request('/api/v1/supplier-applications/' + idPath(id) + '/steps/' + step, json('PUT', {
          payload,
          step_status: stepStatus || 'in_progress'
        }));
      },
      submit: id => request('/api/v1/supplier-applications/' + idPath(id) + '/submit', json('POST', {})),
      revisions: id => request('/api/v1/supplier-applications/' + idPath(id) + '/revisions')
    },
    review: {
      list: (limit = 25, offset = 0) => request('/api/v1/platform/supplier-applications?limit=' + encodeURIComponent(limit) + '&offset=' + encodeURIComponent(offset)),
      get: id => request('/api/v1/platform/supplier-applications/' + idPath(id)),
      start: id => request('/api/v1/platform/supplier-applications/' + idPath(id) + '/start-review', json('POST', {})),
      requestSupplement: (id, comment) => request('/api/v1/platform/supplier-applications/' + idPath(id) + '/request-supplement', json('POST', { comment })),
      approve: id => request('/api/v1/platform/supplier-applications/' + idPath(id) + '/approve', json('POST', {})),
      reject: (id, comment) => request('/api/v1/platform/supplier-applications/' + idPath(id) + '/reject', json('POST', { comment }))
    }
  });

  global.NomiApi = api;
})(window);
