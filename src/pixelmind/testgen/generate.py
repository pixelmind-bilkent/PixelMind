"""Turn a CodeSummary into test cases (WP2, task 2.2).

Two generators:
- `generate_llm`: a cheap OpenRouter chat model reads the summary (names only, never the game's source text)
  and writes cases in the docs/testcase.schema.json format. Every case is checked twice: against the schema, and
  against what the code and the game allow (`case_problems`: known state names only, nothing that spends, the
  board only inside a level). Failing cases are dropped and the reasons sent back so the model can fix them.
- `generate_offline`: rule-based, no key needed. One "opens without crashing" case per button, one "a swap
  uses a move" case per move counter. A baseline and a fallback for the demo when Wi-Fi fails.
"""

from __future__ import annotations

import json
import os
import re

from ..decision.base import post_json
from .execute import UNSAFE_LABEL, _words
from .extract import CodeSummary
from .schema import ACTIONS, STATE_OPS, TEXT_OPS, validate_cases

CHAT_URL = "https://openrouter.ai/api/v1/chat/completions"
DEFAULT_MODEL = "qwen/qwen3-vl-30b-a3b-instruct"  # already used by the slow layer; cheap and fine with text

PROMPT = """You write automated test cases for a 2D mobile game made in Unity.
A test tool plays the game for you: it can tap a button by its label, make a legal swap on the match-3 board,
wait, or press back. After the steps it compares the game's internal values (read by reflection, named
"Type.field") with their values before the first step, and checks the texts on screen.

This is what was found in the game's C# code:
{summary}

Write {n} test cases as a JSON list. Each case:
{{"id": "lowercase-id", "title": "what is tested", "source": "which class/field/handler it comes from",
  "steps": [{{"action": one of {actions}, "arg": ...}}],
  "expect": [{{"state": "Type.field", "op": one of {state_ops}, "value": optional}}
             or {{"text": "on-screen text", "op": one of {text_ops}}}]}}
Rules:
- tap_label arg = a button from the list above: its "on_screen" value when it has one (the object's place on
  screen, read from the scene files, e.g. "Play Button/Button"), else its "label". swipe_board arg = "auto".
  A button whose "scenes" are only the level's scene is on screen only inside a level.
  A button with "after" is hidden until those buttons ("Class.field") are tapped, in that order: tap them first.
  "on_screen" values are for tap_label only: a "text" check names words the player reads, never an object.
  wait arg = seconds (0.5-3). back has no arg.
- Every case starts on the home screen. The board exists only inside a level. To open a level, the first steps
  must be: {level_path}, then wait 3. Never swipe_board before that.
- "state" must be copied exactly from "counters" above. Events (GameEvents.X) are not values and cannot be
  checked; do not invent names. Never expect one value to both increase and decrease.
- Never press anything that spends: boosters, power-ups, coins, hearts, lives, Play On, Continue, Spin, the
  shop, purchases, ads. Never test anything that needs a network or an account.
- Prefer cases whose expectations would catch a real bug (a move not counted, a screen that does not open,
  a crash); a case with no expectation still fails on a crash or a freeze.
Reply with the JSON list only."""


def build_prompt(summary: CodeSummary, n: int = 10, level_path: list[str] | None = None) -> str:
    path = " then ".join(f"tap_label '{p}'" for p in (level_path or ["Play"]))
    return PROMPT.format(summary=json.dumps(summary.to_prompt(), indent=1), n=n, actions=list(ACTIONS),
                         state_ops=list(STATE_OPS), text_ops=list(TEXT_OPS), level_path=path)


# Ops that cannot hold together for one value after the same steps.
_CONTRADICTIONS = [{"increases", "decreases"}, {"changes", "unchanged"}, {"increases", "unchanged"},
                   {"decreases", "unchanged"}]


def _unsafe_button(label: str, summary: CodeSummary) -> str | None:
    """Why pressing `label` could spend something: the label itself, or the class of the code button it names
    (InGamePowerUpPanel.jesterHatShuffleButton says "power-up" where its label does not)."""
    if UNSAFE_LABEL.search(label):
        return f"'{label}' spends something or is a purchase"
    words = _words(label)
    for b in summary.buttons:
        if words and _words(b["label"]) == words and UNSAFE_CLASS.search(b["class"]):
            return f"'{label}' is {b['class']}.{b['field']}, which spends a power-up or a purchase"
    return None


def case_problems(case: dict, summary: CodeSummary, level_path: list[str] | None = None) -> list[str]:
    """What the schema cannot see: a case that checks values the game does not have, spends something, or plays
    the board from the home screen. Each message names the case so the model can fix it."""
    cid, out = case["id"], []
    known = set(summary.counters)
    path = [p.lower() for p in (level_path or ["Play"])]
    taps: list[str] = []
    for s in case["steps"]:
        if s["action"] == "tap_label":
            why = _unsafe_button(str(s["arg"]), summary)
            if why:
                out.append(f"case {cid!r}: never press {why}")
            taps.append(str(s["arg"]).lower())
        elif s["action"] == "swipe_board":
            it = iter(taps)
            if not all(any(p == t for t in it) for p in path):  # the level path, in order, before the swipe
                out.append(f"case {cid!r}: swipe_board before the level is open; start with "
                           + ", ".join(f"tap_label '{p}'" for p in (level_path or ["Play"])))
                break
    ops: dict[str, set[str]] = {}
    for e in case["expect"]:
        if "text" in e and "/" in str(e["text"]):
            out.append(f"case {cid!r}: {e['text']!r} is an object's place on screen, not a text the player reads")
        if "state" not in e:
            continue
        if e["state"] not in known:
            hint = " (events are not values)" if "event" in e["state"].lower() else ""
            out.append(f"case {cid!r}: state {e['state']!r} is not in the counters list{hint}")
        ops.setdefault(e["state"], set()).add(e["op"])
    for key, got in ops.items():
        if any(pair <= got for pair in _CONTRADICTIONS):
            out.append(f"case {cid!r}: {key} cannot be {' and '.join(sorted(got))} at once")
    return out


def repair_case(case: dict, summary: CodeSummary, level_path: list[str] | None = None) -> dict:
    """Two fixes that need no model, from what the scene files say:
    - a tap on a code label ("Start Level") whose object is known ("Play Button/Button") taps the object: the
      label is a guess from the field name, the object is what the game shows (only labels naming one object);
    - a tap on a button that is only inside a level, with no level opened before it, gets the level path and a
      wait in front of it;
    - a tap on a button that another button's click shows ("after" in the summary) gets the taps on those
      buttons in front of it, when the case does not make them already."""
    by_label: dict[str, set[str]] = {}
    by_object: dict[str, dict] = {}
    for b in summary.buttons:
        if b.get("on_screen"):
            by_label.setdefault(b["label"].lower(), set()).add(b["on_screen"])
            by_object.setdefault(b["on_screen"].lower(), b)
    by_key = {f"{b['class']}.{b['field']}": b.get("on_screen") or b["label"] for b in summary.buttons}
    levels = level_scenes(summary)
    path = level_path or ["Play"]
    steps, taps = [], []
    for s in case["steps"]:
        if s["action"] == "tap_label":
            asked = str(s["arg"]).lower()  # kept for the level-path check: "Play" may become "Play Button/Button"
            if len(objs := by_label.get(asked, set())) == 1:
                s = {**s, "arg": next(iter(objs))}
            b = by_object.get(str(s["arg"]).lower())
            opened = all(p.lower() in taps for p in path)
            if b and in_level(b, levels) and not opened:
                for p in path:
                    objs = by_label.get(p.lower(), set())
                    steps.append({"action": "tap_label", "arg": next(iter(objs)) if len(objs) == 1 else p})
                    taps.append(p.lower())
                steps.append({"action": "wait", "arg": 3})
            way = [by_key[k] for k in (b or {}).get("after", []) if k in by_key]
            for w in way if len(way) == len((b or {}).get("after", [])) else []:
                if w.lower() not in taps:
                    steps += [{"action": "tap_label", "arg": w}, {"action": "wait", "arg": 1}]
                    taps.append(w.lower())
            taps += [asked, str(s["arg"]).lower()]
        steps.append(s)
    case["steps"] = steps
    return case


def check_cases(cases: object, summary: CodeSummary,
                level_path: list[str] | None = None) -> tuple[list[dict], list[str]]:
    """Schema first, then case_problems. Returns (cases that pass both, every reason a case was dropped)."""
    good, errors = validate_cases(cases)
    good = [repair_case(c, summary, level_path) for c in good]
    kept = []
    for c in good:
        problems = case_problems(c, summary, level_path)
        errors += problems
        if not problems:
            kept.append(c)
    return kept, errors


def parse_reply(text: str) -> object:
    """The JSON list from a chat reply, with or without ```json fences or chatter around it."""
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    start = min((i for i in (text.find("["), text.find("{")) if i >= 0), default=-1)
    if start < 0:
        raise ValueError("no JSON in the model's reply")
    end = max(text.rfind("]"), text.rfind("}"))
    try:
        return json.loads(text[start:end + 1])
    except json.JSONDecodeError:
        if text[start] != "[":
            raise
        cases = _complete_items(text[start + 1:])
        if not cases:
            raise
        return cases  # a reply cut off by the token limit: the cases written in full are still good


def _complete_items(text: str) -> list:
    """The JSON objects of a list that are written out in full, up to where the text breaks off."""
    dec, items, i = json.JSONDecoder(), [], 0
    while True:
        while i < len(text) and text[i] in " \t\r\n,":
            i += 1
        if i >= len(text) or text[i] != "{":
            return items
        try:
            item, i = dec.raw_decode(text, i)
        except json.JSONDecodeError:
            return items
        items.append(item)


def _chat(messages: list[dict], model: str, api_key: str) -> tuple[str, float]:
    body = {"model": model, "temperature": 0.2, "max_tokens": 8000, "usage": {"include": True},
            "messages": messages}
    resp = post_json(CHAT_URL, api_key, body, timeout=90)
    cost = float((resp.get("usage") or {}).get("cost") or 0.0)
    return resp["choices"][0]["message"]["content"], cost


def generate_llm(summary: CodeSummary, n: int = 10, model: str = DEFAULT_MODEL,
                 api_key: str | None = None, level_path: list[str] | None = None,
                 attempts: int = 3) -> tuple[list[dict], dict]:
    """Returns (valid cases, info with cost and the dropped cases' errors)."""
    key = api_key or os.environ.get("OPENROUTER_API_KEY", "")
    if not key:
        raise RuntimeError("OPENROUTER_API_KEY is not set: use --offline or ask Deniz for the key")
    messages = [{"role": "user", "content": build_prompt(summary, n, level_path)}]
    total = 0.0
    best: tuple[list[dict], list[str]] = ([], [])
    for _attempt in range(attempts):
        text, cost = _chat(messages, model, key)
        total += cost
        try:
            cases, errors = check_cases(parse_reply(text), summary, level_path)
        except ValueError as e:  # json.JSONDecodeError is a ValueError
            cases, errors = [], [f"reply was not valid JSON: {e}"]
        # Keep the best round, not the last: a repair round can come back worse (or as broken JSON).
        if len(cases) > len(best[0]) or not best[0]:
            best = (cases, errors)
        if len(cases) >= n or not errors:
            break
        messages += [{"role": "assistant", "content": text},
                     {"role": "user", "content": "Some cases were invalid:\n- " + "\n- ".join(errors[:20])
                      + f"\nReply again with the full corrected JSON list of {n} cases only."}]
    return best[0][:n], {"model": model, "cost_usd": round(total, 5), "dropped": best[1]}


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:50] or "case"


# Real move counters only: "_moveCount", "MovesLeft", "remainingMoves"; not "_moveUpTime" or "_buttonMoveAmount".
MOVE_COUNTER = re.compile(r"^(remaining_?)?moves?_?(count|left|s)?$|^moves?_?remaining$", re.IGNORECASE)
# The class can say what the label does not: InGamePowerUpPanel.jesterHatShuffleButton spends a power-up.
UNSAFE_CLASS = re.compile(r"power_?up|booster|purchase|shop|store|bundle", re.IGNORECASE)
# Buttons of these classes are only on screen inside a level (when the scene files do not say).
IN_LEVEL_CLASS = re.compile(r"^(InGame|Gameplay|Hud)", re.IGNORECASE)


def level_scenes(summary: CodeSummary) -> set[str]:
    """The scenes the level is played in: where the classes with a move counter live (Gem-Match3: GameplayScene)."""
    movers = [c for c in summary.counters if MOVE_COUNTER.match(re.sub(r"^(m_|_+)", "", c.rsplit(".", 1)[-1]))]
    return {s for c in movers for s in summary.scenes.get(c.split(".")[0], [])}


def in_level(button: dict, levels: set[str]) -> bool:
    if levels and button.get("scenes"):
        return set(button["scenes"]) <= levels
    return bool(IN_LEVEL_CLASS.match(button["class"]))  # no scene files: guess from the class name


def generate_offline(summary: CodeSummary, n: int = 10, level_path: list[str] | None = None,
                     max_swaps: int = 2) -> list[dict]:
    """level_path = the buttons that open a level from the first screen, e.g. ["Level 1", "Play"]."""
    to_level = [{"action": "tap_label", "arg": label} for label in (level_path or ["Play"])]
    cases: list[dict] = []
    movers = [c for c in summary.counters if MOVE_COUNTER.match(re.sub(r"^(m_|_+)", "", c.rsplit(".", 1)[-1]))]
    movers.sort(key=lambda c: ("Manager" not in c.split(".")[0], c))  # the game's own logic before UI mirrors
    for c in movers[:max_swaps]:
        # a swap must use a move: catches "move not counted" (decreases does not check by how much)
        cases.append({"id": f"swap-uses-move-{_slug(c)}", "title": f"A board swap uses a move ({c})",
                      "source": c,
                      "steps": [*to_level, {"action": "wait", "arg": 2}, {"action": "swipe_board", "arg": "auto"},
                                {"action": "wait", "arg": 2}],
                      "expect": [{"state": c, "op": "decreases"}]})
    levels = level_scenes(summary)
    by_key = {f"{b['class']}.{b['field']}": b.get("on_screen") or b["label"] for b in summary.buttons}
    seen = set()
    for b in summary.buttons:
        if len(cases) >= n:
            break
        label, where = b["label"], b.get("on_screen")
        # Same object, or same meaningful words = same button on screen: "Settings Closer" would press "Settings
        # Button" again and pass without testing the close button. "Button" alone says nothing.
        key = where or frozenset(_words(label))
        if (UNSAFE_LABEL.search(label) or UNSAFE_LABEL.search(where or "") or UNSAFE_CLASS.search(b["class"])
                or not _words(label) or key in seen):
            continue
        seen.add(key)
        # The level needs a few seconds before its buttons take a tap (the board slides in first).
        before = [*to_level, {"action": "wait", "arg": 4}] if in_level(b, levels) else []
        # Buttons whose click shows this one (the code's SetActive(true)), read from the handlers.
        way = [by_key[k] for k in b.get("after", []) if k in by_key]
        if len(way) < len(b.get("after", [])) or any(UNSAFE_LABEL.search(w) for w in way):
            way = []  # a step we cannot tap, or one that spends: leave it to the runner's own search
        for w in way:
            before += [{"action": "tap_label", "arg": w}, {"action": "wait", "arg": 1}]
        cases.append({"id": f"open-{_slug(label)}", "title": f"Pressing '{label}' does not crash the game",
                      "source": f"{b['class']}.{b['field']} -> {b['handler'] or '?'}",
                      "steps": [*before, {"action": "tap_label", "arg": where or label}, {"action": "wait", "arg": 1},
                                {"action": "back"}],
                      "expect": []})
    good, _ = validate_cases(cases[:n])
    return good
