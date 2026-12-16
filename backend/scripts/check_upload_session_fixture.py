#!/usr/bin/env python3
"""Fail-closed drift gate for the upload_session ACL fixture.

PR #6 does not contain the upload-lifecycle migration yet, so the runtime ACL
CI step exercises ``backend/scripts/upload_session_acl_fixture.sql``. That
fixture claims to be a verbatim copy of C.1 in PR #8's design DDL. This script
proves the claim instead of trusting a comment:

1. the C.1 ``CREATE TABLE upload_session`` block in the fixture is identical
   (comment- and whitespace-normalized) to C.1 at the commit named by the
   fixture's ``-- SOURCE_SHA:`` header; and
2. that same block is identical to C.1 at the PR #8 branch tip the CI job just
   fetched.

Any difference means the ACL gate is exercising a table shape the design no
longer ships (or never shipped), so the job fails closed. To recover, re-sync
the fixture from PR #8 and bump its ``SOURCE_SHA`` header.

Exit codes: 0 match, 1 drift, 2 malformed input.
"""

from __future__ import annotations

import argparse
import difflib
import re
import sys
from pathlib import Path

CREATE_HEADER = "CREATE TABLE upload_session ("
SOURCE_SHA_RE = re.compile(r"^--\s*SOURCE_SHA:\s*([0-9a-f]{40})\s*$", re.MULTILINE)


def strip_line_comments(sql: str) -> str:
    """Blank out ``--`` comments while preserving offsets and string literals."""
    out = list(sql)
    i = 0
    in_string = False
    length = len(sql)
    while i < length:
        char = sql[i]
        if in_string:
            if char == "'":
                if i + 1 < length and sql[i + 1] == "'":
                    i += 2
                    continue
                in_string = False
            i += 1
            continue
        if char == "'":
            in_string = True
            i += 1
            continue
        if char == "-" and i + 1 < length and sql[i + 1] == "-":
            while i < length and sql[i] != "\n":
                out[i] = " "
                i += 1
            continue
        i += 1
    return "".join(out)


def extract_c1(text: str, path: Path) -> str:
    """Return the raw ``CREATE TABLE upload_session`` block, or fail closed."""
    uncommented = strip_line_comments(text)
    starts = [m.start() for m in re.finditer(re.escape(CREATE_HEADER), uncommented)]
    if len(starts) != 1:
        raise ValueError(
            f"{path}: expected exactly one {CREATE_HEADER!r} block, found {len(starts)}"
        )

    start = starts[0]
    depth = 0
    in_string = False
    i = start
    while i < len(uncommented):
        char = uncommented[i]
        if in_string:
            if char == "'":
                if i + 1 < len(uncommented) and uncommented[i + 1] == "'":
                    i += 2
                    continue
                in_string = False
            i += 1
            continue
        if char == "'":
            in_string = True
        elif char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
            if depth == 0:
                end = uncommented.find(";", i)
                if end == -1:
                    raise ValueError(f"{path}: C.1 block has no terminating semicolon")
                # Keep the original text span so diffs remain readable; the
                # comment-stripped copy has the same offsets.
                return text[start : end + 1]
        i += 1
    raise ValueError(f"{path}: C.1 block parentheses are unbalanced")


def normalize(block: str) -> str:
    collapsed = re.sub(r"\s+", " ", strip_line_comments(block)).strip()
    return collapsed.rstrip(";").strip()


def fail(message: str, exit_code: int = 1) -> None:
    print(f"FAIL: {message}", file=sys.stderr)
    raise SystemExit(exit_code)


def show_diff(expected: str, actual: str, expected_label: str, actual_label: str) -> None:
    diff = difflib.unified_diff(
        expected.splitlines(),
        actual.splitlines(),
        fromfile=expected_label,
        tofile=actual_label,
        lineterm="",
    )
    for line in diff:
        print(line, file=sys.stderr)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--fixture", required=True, type=Path)
    parser.add_argument("--ddl-at-source", required=True, type=Path)
    parser.add_argument("--ddl-at-tip", required=True, type=Path)
    args = parser.parse_args()

    fixture_text = args.fixture.read_text(encoding="utf-8")
    source_text = args.ddl_at_source.read_text(encoding="utf-8")
    tip_text = args.ddl_at_tip.read_text(encoding="utf-8")

    match = SOURCE_SHA_RE.search(fixture_text)
    if not match:
        fail(f"{args.fixture}: missing '-- SOURCE_SHA: <40 hex>' header", 2)
    source_sha = match.group(1)

    try:
        fixture_c1 = extract_c1(fixture_text, args.fixture)
        source_c1 = extract_c1(source_text, args.ddl_at_source)
        tip_c1 = extract_c1(tip_text, args.ddl_at_tip)
    except ValueError as error:
        fail(str(error), 2)

    fixture_norm = normalize(fixture_c1)
    source_norm = normalize(source_c1)
    tip_norm = normalize(tip_c1)

    if fixture_norm != source_norm:
        show_diff(
            source_c1,
            fixture_c1,
            f"C.1 at SOURCE_SHA {source_sha}",
            str(args.fixture),
        )
        fail(
            f"{args.fixture} is not a verbatim copy of PR #8 C.1 at "
            f"SOURCE_SHA {source_sha}; re-sync the fixture from that commit"
        )

    if source_norm != tip_norm:
        show_diff(
            source_c1,
            tip_c1,
            f"C.1 at SOURCE_SHA {source_sha}",
            "C.1 at PR #8 branch tip",
        )
        fail(
            "PR #8 C.1 changed after the fixture's SOURCE_SHA; re-sync the "
            "fixture from the PR #8 tip and bump its SOURCE_SHA header"
        )

    print(f"PASS: fixture C.1 is identical to PR #8 C.1 at {source_sha} and at the branch tip")
    return 0


if __name__ == "__main__":
    sys.exit(main())
