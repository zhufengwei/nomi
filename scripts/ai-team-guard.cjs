#!/usr/bin/env node
'use strict';

// Fail-closed trigger gate for the AI Team comment bridge.
//
// The issue_comment payload does not contain the pull request's head repository
// or branch, so the workflow must fetch the pull request first. This script
// combines the event and the pull request metadata and decides whether the
// trusted, same-repository, main-targeted bridge may run.
//
// It never prints comment text, tokens or API error bodies.

const fs = require('fs');

const ALLOWED_ASSOCIATIONS = new Set(['OWNER', 'MEMBER', 'COLLABORATOR']);
const ALLOWED_BASE_REF = 'main';
const ALLOWED_HEAD_PREFIXES = [
  'feat/',
  'fix/',
  'design/',
  'docs/',
  'chore/',
  'rebase/',
  'security/',
];

function deny(reason) {
  return { allow: false, reason };
}

function evaluateEvent({ event, pull, repoFullName }) {
  if (!event || event.action !== 'created') {
    return deny('event-not-created');
  }
  const comment = event.comment;
  if (!comment || typeof comment.body !== 'string') {
    return deny('missing-comment');
  }
  if (comment.user && comment.user.type === 'Bot') {
    return deny('bot-comment');
  }
  if (!ALLOWED_ASSOCIATIONS.has(comment.author_association)) {
    return deny('commenter-not-trusted');
  }
  if (!comment.body.includes('@gpt')) {
    return deny('missing-trigger');
  }
  if (!event.issue || !event.issue.pull_request) {
    return deny('not-a-pull-request');
  }
  if (!pull) {
    return deny('pull-request-unavailable');
  }
  if (pull.state !== 'open') {
    return deny('pull-request-not-open');
  }

  const headRepo = pull.head && pull.head.repo && pull.head.repo.full_name;
  const baseRepo = pull.base && pull.base.repo && pull.base.repo.full_name;
  if (!headRepo || !baseRepo || !repoFullName) {
    return deny('missing-repository-identity');
  }
  // A forked pull request must never receive the bridge, even when a trusted
  // member comments on it: its head content is untrusted.
  if (headRepo !== repoFullName || baseRepo !== repoFullName) {
    return deny('fork-or-cross-repository');
  }

  const baseRef = pull.base && pull.base.ref;
  if (baseRef !== ALLOWED_BASE_REF) {
    return deny('base-branch-not-allowed');
  }

  const headRef = pull.head && pull.head.ref;
  if (!headRef || headRef === baseRef) {
    return deny('head-branch-not-allowed');
  }
  if (!ALLOWED_HEAD_PREFIXES.some((prefix) => headRef.startsWith(prefix))) {
    return deny('head-branch-not-allowed');
  }

  return { allow: true, reason: 'allowed' };
}

function replyMarker(triggerCommentId) {
  return `<!-- ai-team:gpt-reply:${triggerCommentId} -->`;
}

function alreadyReplied(comments, triggerCommentId) {
  if (!Array.isArray(comments) || triggerCommentId === undefined || triggerCommentId === null) {
    return false;
  }
  const marker = replyMarker(triggerCommentId);
  return comments.some(
    (comment) => typeof comment.body === 'string' && comment.body.includes(marker),
  );
}

async function fetchPullRequest({ repoFullName, number, token }) {
  const response = await fetch(
    `https://api.github.com/repos/${repoFullName}/pulls/${number}`,
    {
      headers: {
        Accept: 'application/vnd.github+json',
        Authorization: `Bearer ${token}`,
        'User-Agent': 'nomi-ai-team-guard',
      },
    },
  );
  if (!response.ok) {
    return { pull: null, reason: `pull-request-fetch-${response.status}` };
  }
  return { pull: await response.json(), reason: null };
}

async function main() {
  let result = deny('guard-exception');
  try {
    const eventPath = process.env.GITHUB_EVENT_PATH;
    const token = process.env.GITHUB_TOKEN;
    const repoFullName = process.env.GITHUB_REPOSITORY;
    const event = JSON.parse(fs.readFileSync(eventPath, 'utf8'));
    const number = event.issue && event.issue.number;

    if (!token || !repoFullName || !number) {
      result = deny('missing-context');
    } else {
      const fetched = await fetchPullRequest({ repoFullName, number, token });
      result = fetched.reason
        ? deny(fetched.reason)
        : evaluateEvent({ event, pull: fetched.pull, repoFullName });
    }
  } catch (error) {
    // Log only the error class; never the message, which may echo input.
    console.log(`ai-team guard error: ${error && error.name ? error.name : 'unknown'}`);
  }

  console.log(`ai-team guard: allow=${result.allow} reason=${result.reason}`);
  if (process.env.GITHUB_OUTPUT) {
    fs.appendFileSync(
      process.env.GITHUB_OUTPUT,
      `allow=${result.allow}\nreason=${result.reason}\n`,
    );
  }
  process.exit(0);
}

module.exports = {
  ALLOWED_ASSOCIATIONS,
  ALLOWED_BASE_REF,
  ALLOWED_HEAD_PREFIXES,
  alreadyReplied,
  evaluateEvent,
  replyMarker,
};

if (require.main === module) {
  main();
}
