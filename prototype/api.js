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

  async function uploadFile(path, token, file) {
    if (!apiBase) throw new Error('NOMI API is not configured');
    if (!accessToken) throw new Error('Sign-in is required before accessing supplier data');
    const form = new FormData();
    form.append('file', file, file.name);
    let response;
    try {
      response = await fetch(apiBase + path, {
        method: 'POST',
        body: form,
        signal: AbortSignal.timeout(60000),
        headers: {
          Accept: 'application/json',
          Authorization: 'Bearer ' + accessToken,
          'X-Upload-Token': token
        },
        credentials: 'omit',
        redirect: 'error'
      });
    } catch (cause) {
      const error = new Error('Unable to upload attachment to the NOMI API');
      error.cause = cause;
      error.code = 'API_UPLOAD_ERROR';
      throw error;
    }
    const payload = await response.json().catch(() => null);
    if (!response.ok) {
      const error = new Error(payload && payload.detail ? payload.detail : 'NOMI attachment upload failed (' + response.status + ')');
      error.status = response.status;
      error.requestId = response.headers.get('x-request-id');
      throw error;
    }
    return payload;
  }

  async function downloadFile(path) {
    if (!apiBase) throw new Error('NOMI API is not configured');
    if (!accessToken) throw new Error('Sign-in is required before accessing supplier data');
    let response;
    try {
      response = await fetch(apiBase + path, {
        method: 'GET',
        signal: AbortSignal.timeout(60000),
        headers: { Authorization: 'Bearer ' + accessToken },
        credentials: 'omit',
        redirect: 'error'
      });
    } catch (cause) {
      const error = new Error('Unable to download attachment from the NOMI API');
      error.cause = cause;
      error.code = 'API_DOWNLOAD_ERROR';
      throw error;
    }
    if (!response.ok) {
      const payload = await response.json().catch(() => null);
      const error = new Error(payload && payload.detail ? payload.detail : 'NOMI attachment download failed (' + response.status + ')');
      error.status = response.status;
      error.requestId = response.headers.get('x-request-id');
      throw error;
    }
    return response.blob();
  }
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
      revisions: id => request('/api/v1/supplier-applications/' + idPath(id) + '/revisions'),
      createUploadIntent: (id, data) => request('/api/v1/supplier-applications/' + idPath(id) + '/upload-intents', json('POST', data)),
      attachments: id => request('/api/v1/supplier-applications/' + idPath(id) + '/attachments'),
      uploadAttachment: (id, token, file) => {
        if (!file || typeof file.name !== 'string' || typeof file.size !== 'number') throw new TypeError('A browser File is required');
        if (typeof token !== 'string' || token.length < 20) throw new TypeError('Invalid upload credential');
        return uploadFile('/api/v1/supplier-applications/' + idPath(id) + '/attachments', token, file);
      },
      downloadAttachment: (id, attachmentId) => downloadFile('/api/v1/supplier-applications/' + idPath(id) + '/attachments/' + idPath(attachmentId) + '/download')
    },
    workbench: {
      organizations: () => request('/api/v1/workbench/organizations'),
      summary: enterpriseId => request('/api/v1/workbench/summary?enterprise_id=' + idPath(enterpriseId)),
      search: ({ enterpriseId, q, entityType = 'all', limit = 20, offset = 0 }) => {
        const allowed = ['all', 'enterprise', 'factory', 'product'];
        if (!allowed.includes(entityType)) throw new TypeError('Invalid workbench search entity type');
        if (typeof q !== 'string' || q.trim().length < 2) throw new TypeError('Search query must contain at least two characters');
        return request('/api/v1/workbench/search?enterprise_id=' + idPath(enterpriseId) +
          '&q=' + encodeURIComponent(q.trim()) +
          '&entity_type=' + encodeURIComponent(entityType) +
          '&limit=' + encodeURIComponent(limit) +
          '&offset=' + encodeURIComponent(offset));
      },
      directoryProfile: enterpriseId => request('/api/v1/workbench/directory-profile?enterprise_id=' + idPath(enterpriseId)),
      updateDirectoryProfile: data => request('/api/v1/workbench/directory-profile', json('PUT', data)),
      partners: {
        list: enterpriseId => request('/api/v1/workbench/partners?enterprise_id=' + idPath(enterpriseId)),
        create: data => request('/api/v1/workbench/partners', json('POST', data)),
        remove: (enterpriseId, targetEnterpriseId) => request(
          '/api/v1/workbench/partners/' + idPath(targetEnterpriseId) + '?enterprise_id=' + idPath(enterpriseId),
          { method: 'DELETE' }
        )
      },
      products: {
        list: enterpriseId => request('/api/v1/workbench/products?enterprise_id=' + idPath(enterpriseId)),
        create: data => request('/api/v1/workbench/products', json('POST', data)),
        get: (productId, enterpriseId) => request(
          '/api/v1/workbench/products/' + idPath(productId) + '?enterprise_id=' + idPath(enterpriseId)
        ),
        update: (productId, data) => request(
          '/api/v1/workbench/products/' + idPath(productId), json('PUT', data)
        )
      },
      factories: {
        list: enterpriseId => request('/api/v1/workbench/factories?enterprise_id=' + idPath(enterpriseId)),
        create: data => request('/api/v1/workbench/factories', json('POST', data)),
        get: (factoryId, enterpriseId) => request(
          '/api/v1/workbench/factories/' + idPath(factoryId) + '?enterprise_id=' + idPath(enterpriseId)
        ),
        equipment: {
          list: (factoryId, enterpriseId) => request(
            '/api/v1/workbench/factories/' + idPath(factoryId) + '/equipment?enterprise_id=' + idPath(enterpriseId)
          ),
          create: (factoryId, data) => request(
            '/api/v1/workbench/factories/' + idPath(factoryId) + '/equipment',
            json('POST', data)
          )
        },
        capacity: {
          list: (factoryId, enterpriseId) => request(
            '/api/v1/workbench/factories/' + idPath(factoryId) + '/capacity?enterprise_id=' + idPath(enterpriseId)
          ),
          create: (factoryId, data) => request(
            '/api/v1/workbench/factories/' + idPath(factoryId) + '/capacity',
            json('POST', data)
          )
        }
      },
      messages: {
        list: ({ enterpriseId, box = 'inbox', unreadOnly = false, limit = 20, offset = 0 }) => {
          if (!['inbox', 'sent', 'all'].includes(box)) throw new TypeError('Invalid message inbox');
          return request('/api/v1/workbench/messages?enterprise_id=' + idPath(enterpriseId) +
            '&box=' + encodeURIComponent(box) +
            '&unread_only=' + encodeURIComponent(Boolean(unreadOnly)) +
            '&limit=' + encodeURIComponent(limit) +
            '&offset=' + encodeURIComponent(offset));
        },
        create: data => request('/api/v1/workbench/messages', json('POST', data)),
        get: (conversationId, enterpriseId) => request(
          '/api/v1/workbench/messages/' + idPath(conversationId) + '?enterprise_id=' + idPath(enterpriseId)
        ),
        markRead: (conversationId, enterpriseId) => request(
          '/api/v1/workbench/messages/' + idPath(conversationId) + '/read?enterprise_id=' + idPath(enterpriseId),
          json('POST', {})
        ),
        decide: (conversationId, data) => request(
          '/api/v1/workbench/messages/' + idPath(conversationId) + '/decision',
          json('POST', data)
        ),
        reply: (conversationId, data) => request(
          '/api/v1/workbench/messages/' + idPath(conversationId) + '/replies',
          json('POST', data)
        )
      }
    },
    review: {
      list: (limit = 25, offset = 0) => request('/api/v1/platform/supplier-applications?limit=' + encodeURIComponent(limit) + '&offset=' + encodeURIComponent(offset)),
      get: id => request('/api/v1/platform/supplier-applications/' + idPath(id)),
      attachments: id => request('/api/v1/platform/supplier-applications/' + idPath(id) + '/attachments'),
      downloadAttachment: (id, attachmentId) => downloadFile('/api/v1/platform/supplier-applications/' + idPath(id) + '/attachments/' + idPath(attachmentId) + '/download'),
      start: id => request('/api/v1/platform/supplier-applications/' + idPath(id) + '/start-review', json('POST', {})),
      requestSupplement: (id, comment) => request('/api/v1/platform/supplier-applications/' + idPath(id) + '/request-supplement', json('POST', { comment })),
      approve: id => request('/api/v1/platform/supplier-applications/' + idPath(id) + '/approve', json('POST', {})),
      reject: (id, comment) => request('/api/v1/platform/supplier-applications/' + idPath(id) + '/reject', json('POST', { comment }))
    }
  });

  global.NomiApi = api;
})(window);
