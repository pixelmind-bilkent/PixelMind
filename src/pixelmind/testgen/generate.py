"""Turn a CodeSummary into test cases (WP2, task 2.2).

Two generators:
- `generate_llm`: a cheap OpenRouter chat model reads the summary (names only, never the game's source text)
  and writes cases in the docs/testcase.schema.json format. Invalid cases are dropped; if too few survive, the
  errors are sent back once so the model can fix them.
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
- tap_label arg = a button label from the list above ("Play", "Settings"). swipe_board arg = "auto".
  wait arg = seconds (0.5-3). back has no arg.
- Use only state names from "counters" above. Prefer cases whose expectations would catch a real bug
  (a move not counted, a purchase that costs nothing, a screen that does not open, a crash).
- Never test real-money purchases, ads or anything that needs a network or an account.
- Start every case from the home screen; use back or a close button to return when needed.
Reply with the JSON list only."""


def build_prompt(summary: CodeSummary, n: int = 10) -> str:
    return PROMPT.format(summary=json.dumps(summary.to_prompt(), indent=1), n=n, actions=list(ACTIONS),
                         state_ops=list(STATE_OPS), text_ops=list(TEXT_OPS))


def parse_reply(text: str) -> object:
    """The JSON list from a chat reply, with or without ```json fences or chatter around it."""
    fenced = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fenced:
        text = fenced.group(1)
    start = min((i for i in (text.find("["), text.find("{")) if i >= 0), default=-1)
    if start < 0:
        raise ValueError("no JSON in the model's reply")
    end = max(text.rfind("]"), text.rfind("}"))
    return json.loads(text[start:end + 1])


def _chat(messages: list[dict], model: str, api_key: str) -> tuple[str, float]:
    body = {"model": model, "temperature": 0.2, "max_tokens": 4000, "usage": {"include": True},
            "messages": messages}
    resp = post_json(CHAT_URL, api_key, body, timeout=90)
    cost = float((resp.get("usage") or {}).get("cost") or 0.0)
    return resp["choices"][0]["message"]["content"], cost


def generate_llm(summary: CodeSummary, n: int = 10, model: str = DEFAULT_MODEL,
                 api_key: str | None = None) -> tuple[list[dict], dict]:
    """Returns (valid cases, info with cost and the dropped cases' errors)."""
    key = api_key or os.environ.get("OPENROUTER_API_KEY", "")
    if not key:
        raise RuntimeError("OPENROUTER_API_KEY is not set: use --offline or ask Deniz for the key")
    messages = [{"role": "user", "content": build_prompt(summary, n)}]
    total, errors, cases = 0.0, [], []
    for _attempt in range(2):
        text, cost = _chat(messages, model, key)
        total += cost
        try:
            cases, errors = validate_cases(parse_reply(text))
        except ValueError as e:  # json.JSONDecodeError is a ValueError
            cases, errors = [], [f"reply was not valid JSON: {e}"]
        if len(cases) >= n or not errors:
            break
        messages += [{"role": "assistant", "content": text},
                     {"role": "user", "content": "Some cases were invalid:\n- " + "\n- ".join(errors[:20])
                      + f"\nReply again with the full corrected JSON list of {n} cases only."}]
    return cases, {"model": model, "cost_usd": round(total, 5), "dropped": errors}


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:50] or "case"


# Real move counters only: "_moveCount", "MovesLeft", "remainingMoves"; not "_moveUpTime" or "_buttonMoveAmount".
MOVE_COUNTER = re.compile(r"^(remaining_?)?moves?_?(count|left|s)?$|^moves?_?remaining$", re.IGNORECASE)
# The class can say what the label does not: InGamePowerUpPanel.jesterHatShuffleButton spends a power-up.
UNSAFE_CLASS = re.compile(r"power_?up|booster|purchase|shop|store|bundle", re.IGNORECASE)
# Buttons of these classes are only on screen inside a level.
IN_LEVEL_CLASS = re.compile(r"^(InGame|Gameplay|Hud)", re.IGNORECASE)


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
    seen = set()
    for b in summary.buttons:
        if len(cases) >= n:
            break
        label = b["label"]
        # Same meaningful words = same button on screen: "Settings Closer" would press "Settings Button" again
        # and pass without testing the close button. "Button" alone says nothing.
        words = frozenset(_words(label))
        if UNSAFE_LABEL.search(label) or UNSAFE_CLASS.search(b["class"]) or not words or words in seen:
            continue
        seen.add(words)
        # The level needs a few seconds before its buttons take a tap (the board slides in first).
        before = [*to_level, {"action": "wait", "arg": 4}] if IN_LEVEL_CLASS.match(b["class"]) else []
        cases.append({"id": f"open-{_slug(label)}", "title": f"Pressing '{label}' does not crash the game",
                      "source": f"{b['class']}.{b['field']} -> {b['handler'] or '?'}",
                      "steps": [*before, {"action": "tap_label", "arg": label}, {"action": "wait", "arg": 1},
                                {"action": "back"}],
                      "expect": []})
    good, _ = validate_cases(cases[:n])
    return good
