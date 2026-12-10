'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

const source = fs.readFileSync(path.join(__dirname, 'company-application.js'), 'utf8');
const context = { window: {} };
vm.runInNewContext(source, context, { filename: 'company-application.js' });
const factory = context.window.NomiCompanyApplication;

(async () => {
  const calls = [];
  const api = {
    applications: {
      list: async () => { calls.push(['list']); return { items: [] }; },
      create: async body => { calls.push(['create', body]); return { id: 'app-1', status: 'draft' }; },
      get: async id => {
        calls.push(['get', id]);
        return {
          id, status: 'draft',
          steps: [
            { step_code: 'enterprise', draft_payload: { legal_name: 'Nomi Ltd', country_code: 'CN' } },
            { step_code: 'products', draft_payload: { products: [{ product_name: 'Cable gland' }] } }
          ]
        };
      },
      saveStep: async (...args) => { calls.push(['saveStep', ...args]); return { application_id: args[0] }; },
      attachments: async id => { calls.push(['attachments', id]); return { items: [{ id: 'attachment-1', file_name: 'factory.pdf' }] }; },
      createUploadIntent: async (id, data) => { calls.push(['createUploadIntent', id, data]); return { upload_token: 'one-time-token-1234567890' }; },
      uploadAttachment: async (id, token, file) => { calls.push(['uploadAttachment', id, token, file.name]); return { attachment_id: 'attachment-2' }; },
      downloadAttachment: async id => { calls.push(['downloadAttachment', id]); return { size: 12 }; },
      submit: async id => { calls.push(['submit', id]); return { status: 'submitted' }; }
    }
  };
  const controller = factory.create(api);
  const loaded = await controller.load();
  assert.equal(loaded.application.id, 'app-1');
  assert.deepEqual(JSON.parse(JSON.stringify(loaded.data.enterprise)), { legal_name: 'Nomi Ltd', country_code: 'CN' });
  assert.equal(loaded.data.products.product_name, 'Cable gland');
  assert.equal(loaded.attachments[0].id, 'attachment-1');
  const uploaded = await controller.uploadAttachment('site_media', { name: 'new-evidence.pdf', type: 'application/pdf', size: 12 });
  assert.equal(uploaded.uploaded.attachment_id, 'attachment-2');
  assert.equal(uploaded.attachments[0].file_name, 'factory.pdf');
  const uploadIntent = calls.find(call => call[0] === 'createUploadIntent');
  assert.equal(uploadIntent[1], 'app-1');
  assert.equal(uploadIntent[2].step_code, 'site_media');
  assert.equal(calls.find(call => call[0] === 'uploadAttachment')[2], 'one-time-token-1234567890');
  const downloaded = await controller.downloadAttachment('attachment-1');
  assert.equal(downloaded.size, 12);
  await controller.saveStep('products', { product_name: 'CNC component' }, true);
  const saved = calls.find(call => call[0] === 'saveStep');
  assert.equal(saved[1], 'app-1');
  assert.equal(saved[2], 'products');
  assert.deepEqual(JSON.parse(JSON.stringify(saved[3])), { products: [{ product_name: 'CNC component' }] });
  assert.equal(saved[4], 'complete');
  const result = await controller.submit();
  assert.equal(result.status, 'submitted');
  assert.throws(() => factory.toPayload('unknown', {}), /Unsupported/);
  console.log('NOMI company application workflow tests passed');
})().catch(error => {
  console.error(error);
  process.exitCode = 1;
});
