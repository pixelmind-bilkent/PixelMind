# PixelMind

Low-cost autonomous QA agent for 2D mobile games — Bilkent CS491/492 Senior Design Project (T2622).
Project page: https://pixelmind-bilkent.github.io/PixelMind/

PixelMind plays a game build like a human tester: it reads the screen with local vision models,
picks routine actions with a cheap decision model (Jev), and calls a vision-language model (Qwen-VL)
only when it is unsure or stuck. Deterministic oracles decide what counts as a bug.

```
device ──frame──> perception (OCR + regions) ──ScreenState JSON──> oracles ──> findings ──> report
                                    │
                                    └──> fast layer (Jev) ──low confidence / stuck──> slow layer (Qwen-VL)
                                                 │                                          │
                                                 └───────────────── action ─────────────────┘──> device
```

## Two ways in

- **Unity games with the PixelMind Bridge** (main path since Dec 2026): a small package inside the game reports
  its buttons, texts, counters and board as JSON and takes taps/moves over a local socket — no OCR. Verified on
  the open-source match-3 Gem-Match3 (`./scripts/setup_gemmatch3.sh`, `profiles/gemmatch3.yaml`).
- **Any game from the outside** (fallback): screenshots + OCR + taps on a phone (iPhone via WebDriverAgent,
  Android via adb), used for Royal Kingdom.

See [docs/roadmap.md](docs/roadmap.md) for the plan and the current verified results.

## Quick start (no emulator, no API key)

```bash
uv venv -p 3.11 && source .venv/bin/activate
uv pip install -e ".[dev]"
pytest                                    # unit + end-to-end tests (~30 s)
pixelmind ui                     # web console: start a test, watch it play live, past tests
                                 # real games: profiles/royalmatch.yaml (Android), royalmatch-ios.yaml (iPhone, docs/ios-setup.md)
pixelmind demo                            # presentation demo: 5 injected bugs, opens report.html
pixelmind run profiles/fakegame.yaml      # agent vs. the built-in fake game
pixelmind bench-fake                      # bug recall: heuristic agent vs. random (Monkey-like)
```

Each run writes `runs/<profile>-<time>/` with `report.html` (visual), `report.md`, `junit.xml`, `actions.jsonl`,
`summary.json` and a GIF clip + screenshot per finding.

Current fake-game result (100 steps per bug): heuristic agent catches **5/5** bugs, random
(Monkey-like) **1/5**, both with 0 false alarms on the clean build.

With models (`pixelmind demo` + OpenRouter key, 13 Dec 2026): 5/5 bugs in 160 steps, ~2 min,
**$0.013–0.017 per run**, 16–27% of steps escalated to Qwen-VL (mostly inside the soft-locked screen).

## With models (Jev + Qwen-VL)

One [OpenRouter](https://openrouter.ai) key serves both layers. Copy `.env.example` to `.env`, fill
`OPENROUTER_API_KEY`, then set `decision.strategy: hierarchical` in the profile.

## With a real game

Start an emulator or plug in a device (`adb devices` must list it), then copy
`profiles/android-example.yaml`, set `device.package` (and `device.apk`), and run it.

## Layout

| Path | What | Spec |
|---|---|---|
| `src/pixelmind/device/` | `Device` interface, adb controller, fake game | 1.2, FR-2 |
| `src/pixelmind/perception/` | OCR (RapidOCR / PP-OCR), region detector, screen signature | FR-7 |
| `src/pixelmind/decision/` | Jev fast layer, Qwen-VL slow layer, escalation, baselines | FR-8, FR-9 |
| `src/pixelmind/explore.py` | screen graph (coverage), test modes | FR-4, FR-11 |
| `src/pixelmind/oracles/` | crash/ANR, freeze, soft lock, rendering, invariants | FR-12..16 |
| `src/pixelmind/report.py` | run folder, markdown, JUnit XML, video clips | FR-19..21 |
| `profiles/` | YAML test profiles | FR-3 |
| `docs/` | architecture decisions, research notes, roadmap | |

See [docs/architecture.md](docs/architecture.md) for the decisions behind this layout and
[docs/roadmap.md](docs/roadmap.md) for the plan and who does what.
