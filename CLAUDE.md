# CLAUDE.md — PixelMind (Bilkent CS491/492, team T2622)

You are working on PixelMind, an autonomous QA agent for 2D mobile games. Five students share this repo; each
works with their own Claude. Read this file, then **[docs/roadmap.md](docs/roadmap.md)** (the plan, the decisions
and your owner's tasks) before changing anything. Ask your human which work package (WP1–WP5) they own.

## Hard rules (non-negotiable)

1. **Never spend anything in a real game.** No in-app purchases, no coins, no boosters, no lives bought, no ads
   accepted for rewards. The guard chain (`guards.py`) enforces this on phones; never weaken it. Guards may only
   ever remove actions. `Profile.on_phone` decides where the real-money guards apply (android/ios).
2. **Never drive a phone the owner might be using.** Device automation (WebDriverAgent, adb loops, supervisors,
   retry loops) runs only when the phone's owner says so in the chat, and stops when the run ends. Every tap on a
   phone must first check that the game is the foreground app. Never open or touch other apps.
3. **No reinforcement learning.** The team dropped RL on 2026-12-14. Do not propose or add it.
4. **No secrets in git.** `.env` holds `OPENROUTER_API_KEY`; never print it, log it, or commit it. Never enter
   passwords or account credentials anywhere.
5. **No third-party game code or assets in this public repo.** Test games (Gem-Match3, Gem Hunter Match) are
   licensed CC BY-NC-ND / Asset Store EULA: they live **outside** the repo (e.g. `~/Developer/GemMatch3`), and our
   modified versions (with injected bugs or the board adapter) are never pushed anywhere public. Only our own
   package (`unity/PixelMindBridge`) and our own code go in this repo.
6. **No reverse engineering of commercial games.** Royal Kingdom / Royal Match are tested only from the outside
   (screenshots + taps). Never decrypt, hook (Frida etc.), repackage or jailbreak to get inside them.
7. **Git:** never commit to `main` directly. Branch per task (`wpN/<short-name>`), open a PR, one reviewer from
   another WP. Run `ruff check src tests` and `pytest -q` before every push; CI runs both.
8. **Honesty in reports and slides.** Say what was measured, on what, and when. On Royal Kingdom no oracle has
   fired yet; oracles were validated on Gem-Match3 and on our first fake game, both with injected bugs. Do not overclaim.

## Setup

```bash
uv venv -p 3.11 && source .venv/bin/activate
uv pip install -e ".[dev]"
cp .env.example .env            # ask Deniz for the OpenRouter key (never commit it); without it: strategy heuristic
pytest -q                       # ~70 tests, ~80 s, no device and no key needed
ruff check src tests
pixelmind ui                    # web console on http://127.0.0.1:8765
pixelmind demo                  # Gem-Match3 with six injected bugs, opens report.html (needs the built game)
pixelmind run profiles/<name>.yaml
pixelmind bench-unity profiles/gemmatch3-bugs.yaml   # recall / false alarms: heuristic agent vs random
```

Unity side: Unity 6 (6000.0.x). `./scripts/setup_gemmatch3.sh` clones, patches and builds the test game outside
the repo, then `pixelmind run profiles/gemmatch3.yaml --strategy heuristic --steps 80`. Details: roadmap §3 and
`unity/PixelMindBridge/README.md`.

## Architecture in one screen

```
                         ┌──────────── device (one of) ────────────┐
                         │ ios (WDA)     │ android (adb)     │ unity │  ← unity = PixelMind Bridge inside the game
                         └───────────────┬─────────────────────────┘
          screenshot + (unity: ui/state/board JSON)
                                         ▼
 perception ── OCR + contours (phones)  |  BridgePerception (unity: no OCR, exact elements and counters)
                                         ▼  ScreenState (types.py): elements, texts, counters, signature, change
 oracles (crash, freeze, soft lock, rendering, invariants) ──► findings ──► report (md, html, JUnit, GIF)
                                         ▼
 game plugin (game/): look → legal moves; play → board solver (match-3 lookahead), or None
 guards (guards.py): remove unsafe candidates / stop the run
 decider (decision/): Jev (fast, text only) → escalate to Qwen-VL (slow, sees the image) when confidence < 0.3
                       or stuck; heuristic and random baselines
                                         ▼
                                    device action (tap / swipe / back / restart)
```

The loop is `agent.py`. Everything else is a plugin chosen by the YAML profile (`profiles/`).

## Repo map

| Path | What |
|---|---|
| `src/pixelmind/agent.py` | the loop: observe → oracles → game.look → guards → game.play / decider → act; budgets; writes the run even if the device drops |
| `src/pixelmind/types.py` | `Element`, `ScreenState`, `Action`, `Decision`, `Finding` — the contracts between components |
| `src/pixelmind/config.py` | `Profile` (pydantic) and sub-configs; `REAL_MONEY` patterns; `Profile.on_phone` |
| `src/pixelmind/device/` | `base.py` interface; `ios.py` (WebDriverAgent); `android.py` (adb); `unity.py` (PixelMind Bridge over TCP) |
| `src/pixelmind/perception/` | `state.py` (OCR pipeline, signature, frame change); `ocr.py` (RapidOCR/PP-OCR); `match3.py` + `match3_sim.py` (board reading from pixels, solver with lookahead); `arrow.py` (tutorial arrows); `bridge.py` (Bridge perception) |
| `src/pixelmind/game/` | plugins: `generic` (menus), `match3` (pixel board), `unity_match3` (board from the Bridge) |
| `src/pixelmind/decision/` | `jev.py` (TypeSafe Jev via OpenRouter), `vlm.py` (Qwen3-VL), `heuristic.py`, hierarchical escalation in `__init__.py` |
| `src/pixelmind/oracles/__init__.py` | CrashOracle, FreezeOracle, SoftLockOracle, RenderingOracle, InvariantOracle (+ VLM suspicion, needs review) |
| `src/pixelmind/guards.py` | OtherApps, TopStrip, PriceNextToIt, LevelOnlyMoves, NoEffect, Cycle, Stalled, StopOn |
| `src/pixelmind/explore.py` | screen graph (coverage, routes), modes (smoke, exploratory, boundary), candidate actions |
| `src/pixelmind/report.py`, `report_html.py` | run folder: `actions.jsonl`, `summary.json`, `findings.json`, `report.md/html`, `junit.xml`, clips |
| `src/pixelmind/server.py`, `web/` | FastAPI console: `/api/live`, `POST /api/runs`, `POST /api/stop`, `/api/runs` |
| `src/pixelmind/knowledge/` | help-center (Helpshift) and Markdown notes for the slow layer |
| `unity/PixelMindBridge/` | **our Unity package (C#)**: TCP server inside the game; `IPixelMindBoard` / `IPixelMindSwipe` adapter interfaces; macOS build menu |
| `unity/games/gemmatch3/` | our code for the test game: board adapter, `patch_game.py` (local patches; the game itself is never in the repo) |
| `tests/` | unit + e2e; `fake_bridge.py` speaks the Bridge protocol so the Unity path is tested without Unity |
| `profiles/` | `gemmatch3.yaml` (Unity test game via the Bridge), `gemmatch3-bugs.yaml` (the same with six injected bugs), `royalkingdom-ios.yaml` (iPhone), others |
| `scripts/` | `setup_gemmatch3.sh` (test game), `ios_wda.sh` (WebDriverAgent on the iPhone, `PIXELMIND_TEAM_ID=<apple team id>`) |
| `docs/` | `roadmap.md` (read it), `architecture.md`, `ios-setup.md` (reports with student ids and game screenshots stay local, git-ignored) |

## Conventions

- Python 3.10+ (we run 3.11), `ruff` line length 110, type hints, dataclasses/pydantic. No new heavy
  dependencies without asking (the owner's disk is nearly full; no multi-GB model downloads).
- Components talk only through `types.py`. Changing `ScreenState`, `Action`, `Device`, `Oracle` or the Bridge
  protocol needs a PR reviewed by every WP that depends on it (see roadmap §Contracts).
- New game → a plugin with `@register("name")`; never special-case a game inside `agent.py`.
- Every bug fix or feature comes with a test. Device-free tests use `tests/fake_bridge.py`. The fake game of the first prototype stays on `feat/agent-skeleton`.
- Comments explain *why*. User-facing text (console, reports) is plain English, sentence case.
- Run folders go to `runs/` (git-ignored). Never commit runs, `.cache/`, screenshots of other players' names.

## When you are unsure

Prefer the smallest change that moves the demo forward. If a task needs a decision that changes scope (new
game, new dependency, touching a contract, anything on a real phone), stop and ask your human.
