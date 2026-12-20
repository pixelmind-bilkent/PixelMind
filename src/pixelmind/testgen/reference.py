"""Expectations taken from a clean build instead of from the model.

An LLM writes good steps but guesses the numbers: it expects 20 moves where the level has 30, or a counter
that the game does not report. Here every case is run on the clean build first, `repeat` times, and its checks
are rewritten from what the game did there:

- a state check keeps its key and takes the direction seen on the clean build (increases, decreases or
  unchanged), or the exact value for an `equals` check, when every repeat agrees;
- a key the game does not report, or one whose change differs between repeats (timers, animations), is dropped;
- a text check is kept only if it held in every repeat;
- a case whose steps do not all run on the clean build, or that crashes it, is dropped: it would only fail
  for reasons that are not bugs.

The rewritten cases are then run on the build under test; a check that fails there differs from the clean
build. This is differential testing: the clean build is the oracle, so a bug that the clean build shares
(the game's own bugs) is not found this way.
"""

from __future__ import annotations

from .execute import CaseResult


def _number(v: object) -> bool:
    return isinstance(v, int | float) and not isinstance(v, bool)


def _direction(before: object, after: object) -> str | None:
    if not (_number(before) and _number(after)):
        return None
    return "increases" if after > before else "decreases" if after < before else "unchanged"


def _ran(case: dict, r: CaseResult) -> str | None:
    """Why this run of the case says nothing about its checks, or None if all its steps ran."""
    if r.status in ("blocked", "error"):
        return f"{r.status} on the clean build: {r.reason}"
    if len(r.steps) < len(case["steps"]):
        return f"a step failed on the clean build: {r.reason}"
    crash = next((line for line in r.logs if line.startswith("CRASH")), None)
    return f"the clean build crashed: {crash}" if crash else None


def expectations_from(cases: list[dict], runs: list[list[CaseResult]]) -> tuple[list[dict], list[str]]:
    """`runs`: one list of results per repeat, in the order of `cases`. Returns (rewritten cases, notes on what
    was dropped or changed)."""
    out, notes = [], []
    for i, case in enumerate(cases):
        results = [rep[i] for rep in runs]
        why = next((w for r in results if (w := _ran(case, r))), None)
        if why:
            notes.append(f"{case['id']}: dropped, {why}")
            continue
        expect = []
        for j, e in enumerate(case["expect"]):
            checks = [r.checks[j] for r in results]
            if "text" in e:
                if all(c["ok"] for c in checks):
                    expect.append(dict(e))
                else:
                    notes.append(f"{case['id']}: text '{e['text']}' {e['op']} does not hold on the clean build")
                continue
            keys = {c.get("key") for c in checks}
            key = keys.pop() if len(keys) == 1 else None
            if key is None:
                notes.append(f"{case['id']}: {e['state']} is not reported by the game, dropped")
                continue
            ways = {_direction(r.before.get(key), r.after.get(key)) for r in results}
            ends = {repr(r.after.get(key)) for r in results}
            if e["op"] == "equals" and len(ends) == 1 and _number(results[0].after.get(key)):
                new = {"state": e["state"], "op": "equals", "value": results[0].after[key]}
            elif len(ways) == 1 and None not in ways:
                new = {"state": e["state"], "op": ways.pop()}
            else:
                notes.append(f"{case['id']}: {e['state']} does not behave the same in every clean run, dropped")
                continue
            if new != {k: e[k] for k in ("state", "op", "value") if k in e}:
                was = e["op"] + (f" {e['value']}" if "value" in e else "")
                now = new["op"] + (f" {new['value']}" if "value" in new else "")
                notes.append(f"{case['id']}: {e['state']} {was} -> {now} (seen on the clean build)")
            expect.append(new)
        if not expect:
            notes.append(f"{case['id']}: dropped, no check is left that the clean build confirms")
            continue
        out.append({**case, "expect": expect, "reference": "clean build"})
    return out, notes
