#!/usr/bin/env python3
"""Fail-closed policy checks for the AI Team GitHub Actions bridge.

These checks run in CI on changes to the bridge workflows/scripts and assert the
properties the security review requires:

* no automatic Claude execution entry with repository write access;
* every third-party action pinned to a full commit SHA;
* issue_comment workflows declare only the permissions their jobs need;
* the GPT reply job is gated by scripts/ai-team-guard.cjs;
* PR/comment content is treated as untrusted data and API error bodies are not
  logged.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
WORKFLOWS = ROOT / ".github" / "workflows"
PINNED_ACTION = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+@[0-9a-f]{40}$")


def fail(message: str) -> None:
    print(f"FAIL: {message}")
    raise SystemExit(1)


def load(path: Path) -> dict:
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except yaml.YAMLError as exc:
        fail(f"{path.name} is not valid YAML: {exc}")
    if not isinstance(data, dict):
        fail(f"{path.name} must be a mapping")
    return data


def triggers(document: dict) -> set[str]:
    value = document.get("on", document.get(True))
    if isinstance(value, str):
        return {value}
    if isinstance(value, list):
        return {str(item) for item in value}
    if isinstance(value, dict):
        return {str(key) for key in value}
    return set()


def permissions(document: dict) -> dict:
    value = document.get("permissions")
    if value is None:
        return {}
    if isinstance(value, str):
        return {"__all__": value}
    if not isinstance(value, dict):
        fail("permissions must be a mapping or a string")
    return {str(key): str(level) for key, level in value.items()}


def assert_read_only_permissions(name: str, perms: dict) -> None:
    if perms.get("__all__") in {"write-all"}:
        fail(f"{name}: top-level permissions must not be write-all")
    for scope, level in perms.items():
        if level == "write":
            fail(f"{name}: top-level permission {scope}: write is not allowed")


def assert_pinned_actions(name: str, document: dict) -> None:
    for job_name, job in (document.get("jobs") or {}).items():
        for step in job.get("steps") or []:
            uses = step.get("uses")
            if not uses:
                continue
            if str(uses).startswith("./"):
                continue
            if not PINNED_ACTION.match(str(uses)):
                fail(f"{name}: job {job_name} uses an unpinned action: {uses}")


def assert_no_claude_agent_workflow() -> None:
    removed = WORKFLOWS / "ai-team-claude.yml"
    if removed.exists():
        fail("ai-team-claude.yml must stay removed until a sandboxed read-only runner exists")
    for path in WORKFLOWS.glob("*.yml"):
        if "anthropics/claude-code-action" in path.read_text(encoding="utf-8"):
            fail(f"{path.name} still references anthropics/claude-code-action")


def assert_gpt_workflow(path: Path) -> None:
    document = load(path)
    if "issue_comment" not in triggers(document):
        fail("ai-team-gpt.yml must trigger on issue_comment")
    assert_read_only_permissions(path.name, permissions(document))
    assert_pinned_actions(path.name, document)

    jobs = document.get("jobs") or {}
    if set(jobs) != {"guard", "reply"}:
        fail(f"ai-team-gpt.yml must define exactly guard and reply jobs, found {sorted(jobs)}")

    guard = jobs["guard"]
    reply = jobs["reply"]

    if permissions(guard) != {"contents": "read", "pull-requests": "read"}:
        fail("guard job must request only contents: read and pull-requests: read")
    if permissions(reply) != {"contents": "read", "issues": "write"}:
        fail("reply job must request only contents: read and issues: write")

    guard_runs = "\n".join(
        str(step.get("run", "")) for step in guard.get("steps") or []
    )
    if "scripts/ai-team-guard.cjs" not in guard_runs:
        fail("guard job must run scripts/ai-team-guard.cjs")

    reply_runs = "\n".join(
        str(step.get("run", "")) for step in reply.get("steps") or []
    )
    if "scripts/ai-team-reply.cjs" not in reply_runs:
        fail("reply job must run scripts/ai-team-reply.cjs")

    if reply.get("needs") != "guard":
        fail("reply job must depend on the guard job")
    condition = str(reply.get("if", ""))
    if "needs.guard.outputs.allow == 'true'" not in condition:
        fail("reply job must run only when the guard output is allow=true")

    concurrency = str(document.get("concurrency") or "")
    if "github.event.comment.id" not in concurrency:
        fail("concurrency must be keyed by the trigger comment id")

    reply_script = ROOT / "scripts" / "ai-team-reply.cjs"
    if not reply_script.exists():
        fail("scripts/ai-team-reply.cjs is missing")
    reply_text = reply_script.read_text(encoding="utf-8")
    for required in (
        "direction: 'desc'",
        "per_page",
        "untrusted_pr_content",
        "AbortSignal.timeout(",
        "x-request-id",
        "ai-team:gpt-reply:",
    ):
        if required not in reply_text:
            fail(f"ai-team-reply.cjs is missing the required guard: {required}")
    for forbidden in ("response.text()", "detail.slice"):
        if forbidden in reply_text:
            fail(f"ai-team-reply.cjs must not log API response bodies ({forbidden})")


def assert_docs() -> None:
    docs = ROOT / "docs" / "ai-team-actions.md"
    if not docs.exists():
        fail("docs/ai-team-actions.md is missing")
    text = docs.read_text(encoding="utf-8")
    for required in ("只读", "fork", "不可信"):
        if required not in text:
            fail(f"docs/ai-team-actions.md must document {required}")


def main() -> None:
    assert_no_claude_agent_workflow()
    gpt = WORKFLOWS / "ai-team-gpt.yml"
    if not gpt.exists():
        fail("ai-team-gpt.yml is missing")
    assert_gpt_workflow(gpt)
    assert_docs()
    print("PASS: AI Team workflows are read-only, pinned, guard-gated and documented")


if __name__ == "__main__":
    main()
