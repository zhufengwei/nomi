'use strict';

const test = require('node:test');
const assert = require('node:assert/strict');

const {
  alreadyReplied,
  evaluateEvent,
  replyMarker,
} = require('./ai-team-guard.cjs');

const REPO = 'owner/repo';

function makeEvent(overrides = {}) {
  return {
    action: 'created',
    issue: { number: 42, pull_request: { url: 'https://api.github.com/repos/owner/repo/pulls/42' } },
    comment: {
      id: 9001,
      body: '@gpt please review this PR',
      author_association: 'MEMBER',
      user: { login: 'member', type: 'User' },
    },
    ...overrides,
  };
}

function makePull(overrides = {}) {
  return {
    state: 'open',
    base: { ref: 'main', repo: { full_name: REPO } },
    head: { ref: 'feat/example', repo: { full_name: REPO } },
    ...overrides,
  };
}

function evaluate(eventOverrides = {}, pullOverrides = {}) {
  return evaluateEvent({
    event: makeEvent(eventOverrides),
    pull: makePull(pullOverrides),
    repoFullName: REPO,
  });
}

test('allows a trusted same-repository PR targeting main', () => {
  const result = evaluate();
  assert.equal(result.allow, true);
  assert.equal(result.reason, 'allowed');
});

test('denies a forked pull request', () => {
  const result = evaluate({}, { head: { ref: 'feat/example', repo: { full_name: 'attacker/repo' } } });
  assert.equal(result.allow, false);
  assert.equal(result.reason, 'fork-or-cross-repository');
});

test('denies a pull request whose base is not main', () => {
  const result = evaluate({}, { base: { ref: 'develop', repo: { full_name: REPO } } });
  assert.equal(result.allow, false);
  assert.equal(result.reason, 'base-branch-not-allowed');
});

test('denies a head branch outside the allowlist', () => {
  const result = evaluate({}, { head: { ref: 'release/1.0', repo: { full_name: REPO } } });
  assert.equal(result.allow, false);
  assert.equal(result.reason, 'head-branch-not-allowed');
});

test('denies a head branch equal to the base branch', () => {
  const result = evaluate({}, { head: { ref: 'main', repo: { full_name: REPO } } });
  assert.equal(result.allow, false);
  assert.equal(result.reason, 'head-branch-not-allowed');
});

test('denies an untrusted commenter association', () => {
  const result = evaluate({
    comment: {
      id: 9002,
      body: '@gpt help',
      author_association: 'CONTRIBUTOR',
      user: { login: 'outside', type: 'User' },
    },
  });
  assert.equal(result.allow, false);
  assert.equal(result.reason, 'commenter-not-trusted');
});

test('denies a bot comment', () => {
  const result = evaluate({
    comment: {
      id: 9003,
      body: '@gpt loop',
      author_association: 'MEMBER',
      user: { login: 'some-bot[bot]', type: 'Bot' },
    },
  });
  assert.equal(result.allow, false);
  assert.equal(result.reason, 'bot-comment');
});

test('denies a comment without the @gpt marker', () => {
  const result = evaluate({
    comment: {
      id: 9004,
      body: '@claude only',
      author_association: 'MEMBER',
      user: { login: 'member', type: 'User' },
    },
  });
  assert.equal(result.allow, false);
  assert.equal(result.reason, 'missing-trigger');
});

test('denies an edited or replayed comment event', () => {
  const result = evaluate({ action: 'edited' });
  assert.equal(result.allow, false);
  assert.equal(result.reason, 'event-not-created');
});

test('denies a comment on a plain issue', () => {
  const result = evaluate({ issue: { number: 7 } });
  assert.equal(result.allow, false);
  assert.equal(result.reason, 'not-a-pull-request');
});

test('denies a closed pull request', () => {
  const result = evaluate({}, { state: 'closed' });
  assert.equal(result.allow, false);
  assert.equal(result.reason, 'pull-request-not-open');
});

test('denies when the repository identity is missing', () => {
  const result = evaluateEvent({
    event: makeEvent(),
    pull: makePull(),
    repoFullName: '',
  });
  assert.equal(result.allow, false);
  assert.equal(result.reason, 'missing-repository-identity');
});

test('dedup marker is stable for the trigger comment', () => {
  assert.equal(replyMarker(9001), '<!-- ai-team:gpt-reply:9001 -->');
});

test('alreadyReplied detects a previous reply to the same trigger', () => {
  const marker = replyMarker(9001);
  assert.equal(alreadyReplied([{ body: `answer\n${marker}` }], 9001), true);
});

test('alreadyReplied ignores replies to other triggers and malformed data', () => {
  const marker = replyMarker(9001);
  assert.equal(alreadyReplied([{ body: `answer\n${replyMarker(7)}` }], 9001), false);
  assert.equal(alreadyReplied([{ body: null }], 9001), false);
  assert.equal(alreadyReplied(null, 9001), false);
  assert.equal(alreadyReplied([], undefined), false);
});
