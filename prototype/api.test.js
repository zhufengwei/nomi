'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

const source = fs.readFileSync(path.join(__dirname, 'api.js'), 'utf8');
const calls = [];
let nextResponse = { status: 200, ok: true, headers: new Headers(), json: async () => ({ ok: true }) };
const context = {
  URL,
  Headers,
  AbortSignal,
  fetch: async (url, options) => {
    calls.push({ url: String(url), options });
    return nextResponse;
  }
};
context.window = context;
vm.runInNewContext(source, context, { filename: 'api.js' });
const api = context.NomiApi;
const id = '123e4567-e89b-12d3-a456-426614174000';

async function rejects(promise, pattern) {
  await assert.rejects(promise, pattern);
}

(async () => {
  await rejects(api.currentAccount(), /not configured/);
  assert.throws(() => api.configure({ baseUrl: 'http://example.com' }), /HTTPS/);
  assert.throws(() => api.configure({ baseUrl: 'https://user:pass@example.com' }), /HTTPS/);
  api.configure({ baseUrl: 'http://localhost:8000/' });
  await rejects(api.currentAccount(), /Sign-in is required/);

  api.setAccessToken('short-lived-test-token');
  await api.currentAccount();
  assert.equal(calls[0].url, 'http://localhost:8000/api/v1/auth/me');
  assert.equal(calls[0].options.headers.Authorization, 'Bearer short-lived-test-token');
  assert.equal(calls[0].options.credentials, 'omit');
  assert.equal(calls[0].options.redirect, 'error');

  const expected = [
    ['GET', '/api/v1/supplier-applications'],
    ['POST', '/api/v1/supplier-applications'],
    ['GET', '/api/v1/supplier-applications/' + id],
    ['PUT', '/api/v1/supplier-applications/' + id + '/steps/products'],
    ['POST', '/api/v1/supplier-applications/' + id + '/submit'],
    ['GET', '/api/v1/supplier-applications/' + id + '/revisions'],
    ['GET', '/api/v1/platform/supplier-applications?limit=25&offset=0'],
    ['GET', '/api/v1/platform/supplier-applications/' + id],
    ['POST', '/api/v1/platform/supplier-applications/' + id + '/start-review'],
    ['POST', '/api/v1/platform/supplier-applications/' + id + '/request-supplement'],
    ['POST', '/api/v1/platform/supplier-applications/' + id + '/approve'],
    ['POST', '/api/v1/platform/supplier-applications/' + id + '/reject']
  ];
  await api.applications.list();
  await api.applications.create();
  await api.applications.get(id);
  await api.applications.saveStep(id, 'products', { product_name: 'sample' }, 'complete');
  await api.applications.submit(id);
  await api.applications.revisions(id);
  await api.review.list();
  await api.review.get(id);
  await api.review.start(id);
  await api.review.requestSupplement(id, 'Please add evidence');
  await api.review.approve(id);
  await api.review.reject(id, 'Insufficient evidence');

  const observed = calls.slice(1).map(call => [
    call.options.method || 'GET',
    new URL(call.url).pathname + new URL(call.url).search
  ]);
  assert.deepEqual(observed, expected);
  assert.equal(JSON.parse(calls[4].options.body).step_status, 'complete');
  assert.equal(JSON.parse(calls[10].options.body).comment, 'Please add evidence');

  assert.throws(
    () => api.applications.saveStep(id, 'not-a-step', {}),
    /Invalid supplier application step/
  );
  assert.throws(() => api.applications.get('not-a-uuid'), /Invalid application ID/);

  nextResponse = {
    status: 401,
    ok: false,
    headers: new Headers({ 'x-request-id': 'test-request-id' }),
    json: async () => ({ detail: 'Authentication required' })
  };
  await assert.rejects(api.currentAccount(), error => {
    assert.equal(error.status, 401);
    assert.equal(error.requestId, 'test-request-id');
    assert.match(error.message, /Authentication required/);
    return true;
  });

  api.clearAccessToken();
  await rejects(api.currentAccount(), /Sign-in is required/);

  api.setAccessToken('short-lived-test-token');
  context.fetch = async () => { throw new TypeError('offline'); };
  await assert.rejects(api.currentAccount(), error => {
    assert.equal(error.code, 'API_NETWORK_ERROR');
    assert.match(error.message, /Unable to reach the NOMI API/);
    return true;
  });
  api.clearAccessToken();
  console.log('NOMI API contract tests passed');
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
