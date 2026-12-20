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

## Quick start (no phone, no API key)

```bash
uv venv -p 3.11 && source .venv/bin/activate
uv pip install -e ".[dev]"
pytest -q                                 # unit and end-to-end tests, no device and no key needed
./scripts/setup_gemmatch3.sh              # clones, patches and builds the Unity test game outside this repo (needs Unity 6)
pixelmind ui                     # web console: start a test, watch it play live, past tests
                                 # real games: profiles/royalmatch.yaml (Android), royalmatch-ios.yaml (iPhone, docs/ios-setup.md)
pixelmind demo                            # Gem-Match3 with six injected bugs, opens report.html
pixelmind bench-unity profiles/gemmatch3-bugs.yaml   # bug recall: our agent against random taps
```

Each run writes `runs/<profile>-<time>/` with `report.html` (visual), `report.md`, `junit.xml`, `actions.jsonl`,
`summary.json` and a GIF clip + screenshot per finding.

Result on Gem-Match3 with one injected bug per run (evening of 20 December 2026, 150 steps per run, two runs
per bug, no model). Our agent caught the bug in **12 of 12** runs and random taps caught it in **8 of 12**. On
the clean build neither gave a false alarm (2 runs each). Our agent reached level 2 or 3 in 12 of 14 runs;
random taps never left level 1. Details and the earlier run: [docs/gemmatch3-bugs.md](docs/gemmatch3-bugs.md).

With both models (one run of 80 steps on 20 December 2026) the agent found 6 of 6 injected bugs in 125 s for
about **US$0.002**, and 4% of the steps went to Qwen-VL.

We wrote the bugs ourselves and tuned the agent on the same game, so these are first numbers.

## With models (Jev + Qwen-VL)

One [OpenRouter](https://openrouter.ai) key serves both layers. Copy `.env.example` to `.env`, fill
`OPENROUTER_API_KEY`, then set `decision.strategy: hierarchical` in the profile.

## Test cases from the game's code

```bash
pixelmind testgen generate ~/Developer/GemMatch3 --offline --level-path "Level 1,Play" --out cases.json
pixelmind testgen run cases.json --profile profiles/gemmatch3.yaml    # pass/fail report and junit.xml
pixelmind testgen record cases.json --profile profiles/gemmatch3.yaml --out ref.json   # checks from the clean build
pixelmind testgen run ref.json --profile profiles/gemmatch3-bugs.yaml
```

`testgen` reads the game's C# for buttons, handlers and counters, and its scenes and prefabs for the object each
button field points at (`LevelPanel._startLevelButton` is `Play Button/Button` on screen) and the scene each class
is in. Each case starts from the clean save. `--offline` uses rules and needs no key. Without `--offline` an
OpenRouter model writes the cases. Every case it writes is checked, and repaired where the scene files say how.
On Gem-Match3 (20 December 2026) 12 of 13 offline cases pass on the clean build. Model-written cases
expect values the model made up, so `record` runs each case twice on the clean build and rewrites its checks
from what the game did there: the direction a counter moved, or its exact value, when both runs agree. Checks
on values the game does not report, and cases whose steps do not run on the clean build, are dropped. A
rewritten check that fails on another build is a difference from the clean build; bugs that the clean build
has too are not found this way. `record` has not been tried on the real game yet.

## With a real game

Start an emulator or plug in a device (`adb devices` must list it), then copy
`profiles/android-example.yaml`, set `device.package` (and `device.apk`), and run it.

## Layout

| Path | What | Spec |
|---|---|---|
| `src/pixelmind/device/` | `Device` interface, adb, WebDriverAgent, Unity Bridge | 1.2, FR-2 |
| `src/pixelmind/perception/` | OCR (RapidOCR / PP-OCR), region detector, screen signature | FR-7 |
| `src/pixelmind/decision/` | Jev fast layer, Qwen-VL slow layer, escalation, baselines | FR-8, FR-9 |
| `src/pixelmind/explore.py` | screen graph (coverage), test modes | FR-4, FR-11 |
| `src/pixelmind/oracles/` | crash/ANR, freeze, soft lock, rendering, invariants | FR-12..16 |
| `src/pixelmind/testgen/` | test cases from C# and scene files, run through the Bridge | WP2 |
| `src/pixelmind/report.py` | run folder, markdown, JUnit XML, video clips | FR-19..21 |
| `profiles/` | YAML test profiles | FR-3 |
| `docs/` | architecture decisions, the injected bugs, iPhone setup | |

See [docs/architecture.md](docs/architecture.md) for the decisions behind this layout.
