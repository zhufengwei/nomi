'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');

const {
  LIMITS,
  buildPrompts,
  buildTranscript,
  collectComments,
  replyMarker,
  selectRecentComments,
} = require('./ai-team-reply.cjs');

// Newest-first comments, ids 130..1, one hour apart. Comment 130 is newest.
function makeComments(count = 130) {
  const comments = [];
  for (let id = count; id >= 1; id -= 1) {
    comments.push({
      id,
      body: `comment-${id}`,
      created_at: new Date(Date.UTC(2026, 0, 1, 0, id, 0)).toISOString(),
      user: { login: `user-${id}` },
    });
  }
  return comments;
}

function pagedFetch(comments, { onPage } = {}) {
  const calls = [];
  const fetchPage = async (page) => {
    calls.push(page);
    if (onPage) {
      onPage(page);
    }
    return comments.slice((page - 1) * LIMITS.pageSize, page * LIMITS.pageSize);
  };
  fetchPage.calls = calls;
  return fetchPage;
}

test('reads the newest page first and selects the truly newest 20 comments', async () => {
  const comments = makeComments(130);
  const fetchPage = pagedFetch(comments);
  const trigger = comments.find((comment) => comment.id === 1);

  const collected = await collectComments({
    fetchPage,
    triggerCommentId: 999999,
    triggerCreatedAt: trigger.created_at,
  });

  assert.equal(collected.replied, false);
  const recent = selectRecentComments(collected.comments);
  assert.equal(recent.length, 20);
  assert.equal(recent[recent.length - 1].id, 130);
  assert.equal(recent[0].id, 111);
  const transcript = buildTranscript(collected.comments);
  assert.match(transcript, /comment-130/);
  assert.doesNotMatch(transcript, /comment-110/);
});

test('finds a dedup marker on a later page', async () => {
  const comments = makeComments(130);
  // Marker belongs to a reply posted after the trigger, on page 2.
  comments[125].body = `reply\n${replyMarker(4242)}`;
  const triggerTime = comments[129].created_at;

  const collected = await collectComments({
    fetchPage: pagedFetch(comments),
    triggerCommentId: 4242,
    triggerCreatedAt: triggerTime,
  });

  assert.equal(collected.replied, true);
  assert.equal(collected.pagesFetched, 2);
});

test('stops paging once the oldest comment predates the trigger', async () => {
  const comments = makeComments(130);
  const triggerTime = comments[40].created_at; // newer than page-1 oldest (id 31)

  const fetchPage = pagedFetch(comments);
  const collected = await collectComments({
    fetchPage,
    triggerCommentId: 4242,
    triggerCreatedAt: triggerTime,
  });

  assert.equal(collected.replied, false);
  assert.equal(collected.pagesFetched, 1);
  assert.deepEqual(fetchPage.calls, [1]);
});

test('handles more than one page without a marker', async () => {
  const comments = makeComments(130);
  const trigger = comments.find((comment) => comment.id === 1);

  const collected = await collectComments({
    fetchPage: pagedFetch(comments),
    triggerCommentId: 4242,
    triggerCreatedAt: trigger.created_at,
  });

  assert.equal(collected.replied, false);
  assert.equal(collected.pagesFetched, 2);
  assert.equal(collected.comments.length, 130);
});

test('caps the transcript and each comment', async () => {
  const comments = makeComments(20).map((comment) => ({
    ...comment,
    body: 'x'.repeat(5000),
  }));
  const transcript = buildTranscript(comments);
  assert.ok(transcript.length <= LIMITS.transcriptChars);
});

test('prompts wrap PR content in the untrusted boundary', () => {
  const comments = makeComments(3);
  const { systemPrompt, userPrompt } = buildPrompts({
    issue: { title: 'Title', body: 'Body' },
    triggerCommentBody: '@gpt review',
    comments,
  });

  assert.match(systemPrompt, /不可信数据/);
  assert.match(userPrompt, /<untrusted_pr_content>/);
  assert.match(userPrompt, /<\/untrusted_pr_content>/);
  assert.match(userPrompt, /@gpt review/);
});

test('the reply marker is stable per trigger comment', () => {
  assert.equal(replyMarker(77), '<!-- ai-team:gpt-reply:77 -->');
});
