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
  FormData,
  Blob,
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
    ['GET', '/api/v1/platform/supplier-applications/' + id + '/attachments'],
    ['POST', '/api/v1/platform/supplier-applications/' + id + '/start-review'],
    ['POST', '/api/v1/platform/supplier-applications/' + id + '/request-supplement'],
    ['POST', '/api/v1/platform/supplier-applications/' + id + '/approve'],
    ['POST', '/api/v1/platform/supplier-applications/' + id + '/reject'],
    ['GET', '/api/v1/workbench/organizations'],
    ['GET', '/api/v1/workbench/summary?enterprise_id=' + id],
    ['GET', '/api/v1/workbench/search?enterprise_id=' + id + '&q=connector&entity_type=product&limit=10&offset=0'],
    ['GET', '/api/v1/workbench/directory-profile?enterprise_id=' + id],
    ['PUT', '/api/v1/workbench/directory-profile'],
    ['GET', '/api/v1/workbench/partners?enterprise_id=' + id],
    ['POST', '/api/v1/workbench/partners'],
    ['DELETE', '/api/v1/workbench/partners/' + id + '?enterprise_id=' + id],
    ['GET', '/api/v1/workbench/messages?enterprise_id=' + id + '&box=inbox&unread_only=false&limit=20&offset=0'],
    ['POST', '/api/v1/workbench/messages'],
    ['GET', '/api/v1/workbench/messages/' + id + '?enterprise_id=' + id],
    ['POST', '/api/v1/workbench/messages/' + id + '/read?enterprise_id=' + id],
    ['POST', '/api/v1/workbench/messages/' + id + '/decision'],
    ['POST', '/api/v1/workbench/messages/' + id + '/replies'],
    ['GET', '/api/v1/workbench/factories?enterprise_id=' + id],
    ['POST', '/api/v1/workbench/factories'],
    ['GET', '/api/v1/workbench/factories/' + id + '?enterprise_id=' + id],
    ['GET', '/api/v1/workbench/factories/' + id + '/equipment?enterprise_id=' + id],
    ['POST', '/api/v1/workbench/factories/' + id + '/equipment'],
    ['GET', '/api/v1/workbench/factories/' + id + '/capacity?enterprise_id=' + id],
    ['POST', '/api/v1/workbench/factories/' + id + '/capacity'],
    ['GET', '/api/v1/workbench/products?enterprise_id=' + id],
    ['POST', '/api/v1/workbench/products'],
    ['GET', '/api/v1/workbench/products/' + id + '?enterprise_id=' + id],
    ['PUT', '/api/v1/workbench/products/' + id]
  ];
  await api.applications.list();
  await api.applications.create();
  await api.applications.get(id);
  await api.applications.saveStep(id, 'products', { product_name: 'sample' }, 'complete');
  await api.applications.submit(id);
  await api.applications.revisions(id);
  await api.review.list();
  await api.review.get(id);
  await api.review.attachments(id);
  await api.review.start(id);
  await api.review.requestSupplement(id, 'Please add evidence');
  await api.review.approve(id);
  await api.review.reject(id, 'Insufficient evidence');
  await api.workbench.organizations();
  await api.workbench.summary(id);
  await api.workbench.search({ enterpriseId: id, q: 'connector', entityType: 'product', limit: 10 });
  await api.workbench.directoryProfile(id);
  await api.workbench.updateDirectoryProfile({
    enterprise_id: id,
    visibility_scope: 'platform',
    searchable_fields: ['name', 'products']
  });
  await api.workbench.partners.list(id);
  await api.workbench.partners.create({
    enterprise_id: id,
    target_enterprise_id: id
  });
  await api.workbench.partners.remove(id, id);
  await api.workbench.messages.list({ enterpriseId: id });
  await api.workbench.messages.create({
    enterprise_id: id,
    recipient_enterprise_id: id,
    conversation_type: 'cooperation_request',
    subject: 'Test cooperation',
    body: 'Hello'
  });
  await api.workbench.messages.get(id, id);
  await api.workbench.messages.markRead(id, id);
  await api.workbench.messages.decide(id, { enterprise_id: id, decision: 'accept' });
  await api.workbench.messages.reply(id, { enterprise_id: id, body: 'Reply' });
  await api.workbench.factories.list(id);
  await api.workbench.factories.create({ enterprise_id: id, profile_name: 'Factory' });
  await api.workbench.factories.get(id, id);
  await api.workbench.factories.equipment.list(id, id);
  await api.workbench.factories.equipment.create(id, { enterprise_id: id, equipment_name: 'Lathe' });
  await api.workbench.factories.capacity.list(id, id);
  await api.workbench.factories.capacity.create(id, { enterprise_id: id, quantity: 100 });
  await api.workbench.products.list(id);
  await api.workbench.products.create({ enterprise_id: id, product_name: 'Product' });
  await api.workbench.products.get(id, id);
  await api.workbench.products.update(id, {
    enterprise_id: id,
    product_name: 'Product Updated'
  });

  const observed = calls.slice(1).map(call => [
    call.options.method || 'GET',
    new URL(call.url).pathname + new URL(call.url).search
  ]);
  assert.deepEqual(observed, expected);
  assert.equal(JSON.parse(calls[4].options.body).step_status, 'complete');
  assert.equal(JSON.parse(calls[11].options.body).comment, 'Please add evidence');
  assert.equal(JSON.parse(calls[18].options.body).visibility_scope, 'platform');
  assert.equal(JSON.parse(calls[20].options.body).target_enterprise_id, id);
  assert.throws(
    () => api.workbench.search({ enterpriseId: id, q: 'x' }),
    /at least two characters/
  );
  assert.throws(
    () => api.workbench.messages.list({ enterpriseId: id, box: 'archive' }),
    /Invalid message inbox/
  );

  await api.applications.createUploadIntent(id, {
    step_code: 'site_media',
    filename: 'evidence.pdf',
    mime_type: 'application/pdf',
    size_bytes: 3
  });
  assert.equal(calls.at(-1).options.method, 'POST');
  assert.equal(JSON.parse(calls.at(-1).options.body).step_code, 'site_media');

  await api.applications.attachments(id);
  assert.match(calls.at(-1).url, new RegExp('/' + id + '/attachments$'));

  const evidenceFile = new Blob(['pdf'], { type: 'application/pdf' });
  Object.defineProperty(evidenceFile, 'name', { value: 'evidence.pdf' });
  await api.applications.uploadAttachment(id, 'one-time-upload-credential-123456', evidenceFile);
  assert.equal(calls.at(-1).options.method, 'POST');
  assert.equal(calls.at(-1).options.headers['X-Upload-Token'], 'one-time-upload-credential-123456');
  assert.ok(calls.at(-1).options.body instanceof FormData);
  assert.equal(calls.at(-1).options.headers['Content-Type'], undefined);

  nextResponse = {
    status: 200,
    ok: true,
    headers: new Headers(),
    blob: async () => new Blob(['verified-file'])
  };
  const downloaded = await api.applications.downloadAttachment(id, id);
  assert.equal(downloaded.size, 13);
  assert.match(calls.at(-1).url, new RegExp('/attachments/' + id + '/download$'));
  const reviewerDownloaded = await api.review.downloadAttachment(id, id);
  assert.equal(reviewerDownloaded.size, 13);
  assert.match(
    calls.at(-1).url,
    new RegExp('/platform/supplier-applications/' + id + '/attachments/' + id + '/download$')
  );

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
