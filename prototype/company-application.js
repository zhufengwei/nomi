/* Server-backed company application workflow.
 * This module never stores access tokens or application data in browser storage.
 * The OIDC callback must inject a verified short-lived token into NomiApi.
 */
(function attachNomiCompanyApplication(global) {
  'use strict';

  const STEP_IDS = [
    'enterprise', 'factory', 'products', 'equipment_capacity',
    'quality_qualification', 'site_media'
  ];

  function toPayload(step, values) {
    switch (step) {
      case 'enterprise':
        return { legal_name: values.legal_name || '', country_code: values.country_code || '' };
      case 'factory':
        return { profile_name: values.profile_name || '' };
      case 'products':
        return { products: values.product_name ? [{ product_name: values.product_name }] : [] };
      case 'equipment_capacity':
        return { equipment: values.equipment_name ? [{ name: values.equipment_name }] : [] };
      case 'quality_qualification':
        return { quality_description: values.quality_description || '' };
      case 'site_media':
        return { site_description: values.site_description || '' };
      default:
        throw new TypeError('Unsupported supplier application step');
    }
  }

  function fromPayload(step, payload) {
    const value = payload || {};
    switch (step) {
      case 'enterprise':
        return { legal_name: value.legal_name || '', country_code: value.country_code || '' };
      case 'factory':
        return { profile_name: value.profile_name || value.factory_name || value.name || '' };
      case 'products': {
        const items = value.products || value.product_items || [];
        return { product_name: items[0] && (items[0].product_name || items[0].name || items[0].title) || '' };
      }
      case 'equipment_capacity': {
        const items = value.equipment || value.equipment_items || value.processes || value.capacity_records || [];
        return { equipment_name: items[0] && (items[0].name || items[0].equipment_name || items[0].process_name) || '' };
      }
      case 'quality_qualification':
        return { quality_description: value.quality_description || value.quality_management || '' };
      case 'site_media':
        return { site_description: value.site_description || '' };
      default:
        throw new TypeError('Unsupported supplier application step');
    }
  }

  function create(api) {
    if (!api || !api.applications || typeof api.applications.list !== 'function') {
      throw new TypeError('NomiApi supplier application methods are required');
    }
    let application = null;

    async function ensureDraft() {
      if (application && application.id) return application;
      const result = await api.applications.list();
      const items = Array.isArray(result && result.items) ? result.items : [];
      application = items.find(item => ['draft', 'supplement_required'].includes(item.status)) || null;
      if (!application) application = await api.applications.create({ application_kind: 'new_supplier' });
      return application;
    }

    async function load() {
      const draft = await ensureDraft();
      const detail = await api.applications.get(draft.id);
      application = detail;
      const attachmentResult = await api.applications.attachments(draft.id);
      const attachments = Array.isArray(attachmentResult && attachmentResult.items) ? attachmentResult.items : [];
      const data = {};
      STEP_IDS.forEach(step => { data[step] = {}; });
      (detail.steps || []).forEach(item => {
        if (STEP_IDS.includes(item.step_code)) {
          data[item.step_code] = fromPayload(item.step_code, item.draft_payload);
        }
      });
      return { application: detail, data, attachments };
    }

    async function saveStep(step, values, complete) {
      if (!STEP_IDS.includes(step)) throw new TypeError('Unsupported supplier application step');
      const draft = await ensureDraft();
      const payload = toPayload(step, values || {});
      const result = await api.applications.saveStep(
        draft.id, step, payload, complete ? 'complete' : 'in_progress'
      );
      return result;
    }

    async function uploadAttachment(step, file) {
      if (!STEP_IDS.includes(step)) throw new TypeError('Unsupported supplier application step');
      if (!file || typeof file.name !== 'string') throw new TypeError('A browser File is required');
      const draft = await ensureDraft();
      const intent = await api.applications.createUploadIntent(draft.id, {
        step_code: step,
        filename: file.name,
        mime_type: file.type,
        size_bytes: file.size
      });
      const uploaded = await api.applications.uploadAttachment(draft.id, intent.upload_token, file);
      const refreshed = await api.applications.attachments(draft.id);
      return { uploaded, attachments: refreshed.items || [] };
    }

    async function downloadAttachment(attachmentId) {
      const draft = await ensureDraft();
      return api.applications.downloadAttachment(draft.id, attachmentId);
    }

    async function submit() {
      const draft = await ensureDraft();
      return api.applications.submit(draft.id);
    }

    function current() { return application; }

    return Object.freeze({ ensureDraft, load, saveStep, uploadAttachment, downloadAttachment, submit, current });
  }

  global.NomiCompanyApplication = Object.freeze({ create, toPayload, fromPayload, stepIds: STEP_IDS.slice() });
})(window);
