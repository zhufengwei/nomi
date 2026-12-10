'use strict';

const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');

const source = fs.readFileSync(path.join(__dirname, 'app.js'), 'utf8');

assert.match(source, /window\.NomiApi\.review\.attachments\(id\)/);
assert.match(source, /data-review-attachments-refresh=/);
assert.match(source, /data-review-attachment-download=/);
assert.match(source, /file\.attachment_status==='available'&&file\.scan_status==='clean'/);
assert.match(source, /window\.NomiApi\.review\.downloadAttachment\(applicationId,attachmentId\)/);
assert.match(source, /platformReviewAttachmentError/);
assert.match(source, /暂不可下载/);

console.log('NOMI reviewer attachment UI contract tests passed');
