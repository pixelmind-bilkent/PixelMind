"""The test-case format (docs/testcase.schema.json) and a small validator for it.

A hand-written check instead of the `jsonschema` package: no new dependency, and the error messages say what
an LLM got wrong in words we can feed back to it. tests/test_testgen.py keeps this file and the JSON Schema in
step (same actions and ops).
"""

from __future__ import annotations

import re

ACTIONS = ("tap_label", "swipe_board", "wait", "back")
STATE_OPS = ("increases", "decreases", "unchanged", "changes", "equals", "at_least", "at_most")
TEXT_OPS = ("visible", "absent")
ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
MAX_STEPS = 30


def case_errors(case: object) -> list[str]:
    """Everything wrong with one case; empty list = valid."""
    if not isinstance(case, dict):
        return ["a test case must be a JSON object"]
    errs = []
    cid = case.get("id")
    where = f"case {cid!r}" if cid else "case"
    extra = set(case) - {"id", "title", "source", "reference", "steps", "expect"}
    if extra:
        errs.append(f"{where}: unknown fields {sorted(extra)}")
    if not isinstance(cid, str) or not ID_RE.match(cid):
        errs.append(f"{where}: id must be lowercase letters, digits, '_' or '-' (max 64)")
    if not isinstance(case.get("title"), str) or not case["title"].strip():
        errs.append(f"{where}: title is missing")
    steps = case.get("steps")
    if not isinstance(steps, list) or not 1 <= len(steps) <= MAX_STEPS:
        errs.append(f"{where}: steps must be a list of 1..{MAX_STEPS} steps")
        steps = []
    for i, s in enumerate(steps, 1):
        if not isinstance(s, dict) or s.get("action") not in ACTIONS:
            errs.append(f"{where} step {i}: action must be one of {', '.join(ACTIONS)}")
            continue
        if set(s) - {"action", "arg"}:
            errs.append(f"{where} step {i}: only 'action' and 'arg' are allowed")
        arg = s.get("arg")
        if s["action"] == "tap_label" and (not isinstance(arg, str) or not arg.strip()):
            errs.append(f"{where} step {i}: tap_label needs the button label as arg")
        if s["action"] == "wait" and arg is not None:
            try:
                float(arg)
            except (TypeError, ValueError):
                errs.append(f"{where} step {i}: wait arg must be seconds")
        if s["action"] == "swipe_board" and arg not in (None, "auto") and not _swipe_arg(arg):
            errs.append(f"{where} step {i}: swipe_board arg must be 'auto' or 'row col dRow dCol'")
    expect = case.get("expect")
    if not isinstance(expect, list):
        errs.append(f"{where}: expect must be a list")
        expect = []
    for i, e in enumerate(expect, 1):
        if not isinstance(e, dict):
            errs.append(f"{where} expect {i}: must be an object")
        elif "state" in e:
            if set(e) - {"state", "op", "value"} or not isinstance(e["state"], str):
                errs.append(f"{where} expect {i}: state checks have 'state', 'op' and optional 'value'")
            if e.get("op") not in STATE_OPS:
                errs.append(f"{where} expect {i}: op must be one of {', '.join(STATE_OPS)}")
            elif e["op"] in ("equals", "at_least", "at_most") and "value" not in e:
                errs.append(f"{where} expect {i}: op {e['op']} needs a value")
        elif "text" in e:
            if set(e) - {"text", "op"} or not isinstance(e["text"], str):
                errs.append(f"{where} expect {i}: text checks have 'text' and 'op'")
            if e.get("op") not in TEXT_OPS:
                errs.append(f"{where} expect {i}: op must be one of {', '.join(TEXT_OPS)}")
        else:
            errs.append(f"{where} expect {i}: needs 'state' or 'text'")
    return errs


def _swipe_arg(arg: object) -> tuple[int, int, int, int] | None:
    try:
        r, c, dr, dc = (int(v) for v in str(arg).split())
    except ValueError:
        return None
    return (r, c, dr, dc) if abs(dr) + abs(dc) == 1 else None


def validate_cases(cases: object) -> tuple[list[dict], list[str]]:
    """Split a list into valid cases and error messages (invalid cases are dropped, duplicates too)."""
    if isinstance(cases, dict) and isinstance(cases.get("cases"), list):
        cases = cases["cases"]  # LLMs like to wrap the list
    if not isinstance(cases, list):
        return [], ["expected a JSON list of test cases"]
    good, errs, seen = [], [], set()
    for c in cases:
        e = case_errors(c)
        if not e and c["id"] in seen:
            e = [f"case {c['id']!r}: duplicate id"]
        if e:
            errs += e
        else:
            seen.add(c["id"])
            good.append(c)
    return good, errs
