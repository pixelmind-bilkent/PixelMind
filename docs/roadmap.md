# PixelMind roadmap

Written 2026-12-19 for the team **and for each member's Claude**. Read [../CLAUDE.md](../CLAUDE.md) first
(hard rules, setup, repo map). This file holds the decisions, the current state (what is verified and what is
not), the demo plan, the contracts between work packages, and each person's tasks with acceptance criteria.
When you finish a task, update its row here in the same PR.

---

## 1. Where we are (2026-12-19)

### Decisions (do not reopen them without the team)

| Date | Decision | Why |
|---|---|---|
| 2026-12-14 | **No reinforcement learning.** | Too slow to train for our timeline; the solver + LLM layers already play. |
| 2026-12-19 | **Main path = code access through the PixelMind Bridge** (a Unity package inside the game). OCR/vision stays only as the fallback for games we cannot open (Royal Kingdom on the phone). | OCR on Royal Kingdom was the weak link (wrong taps, popups missed, slow). Our innovation expert (E. K. Çakmak) pointed us at reflection, input listeners and calling methods instead of reading pixels. Studios that buy a QA tool own their source, so a B2B tool can rely on a package in the build. |
| 2026-12-19 | **Test game = [Rimaethon/Gem-Match3](https://github.com/Rimaethon/Gem-Match3)** (Unity, uGUI, Royal-Match-like: TNT, light ball, rockets, missile, UI boosters, obstacles, events, coin shop, move limit). | Closest open game to Dream/Peak titles that we found; uGUI + Input System; builds on Unity 6 after small patches. License CC BY-NC-ND 4.0: academic, non-commercial use only, **never publish the game or a modified copy**. Fallback: [daltonbr/Match3](https://github.com/daltonbr/Match3) (MIT, Unity 6, simpler). Gem Hunter Match (Unity Asset Store) was the earlier candidate; dropped because it needs Asset Store sign-in and is less Royal-Match-like. |
| 2026-12-19 | **Board moves through the game's own code** (`IPixelMindSwipe`), buttons through uGUI pointer events. | Faking a finger through the Input System failed in Gem-Match3 (see §6). Calling the move method is exactly the expert's "press the method, not the button" idea, and the game's own checks still run. |
| 2026-12-13 | Hierarchical decisions: game solver → Jev (fast, text) → Qwen3-VL (slow, image) when confidence < 0.3 or stuck. | Cheap: ~$0.01 per demo run. |

### Verified (measured, with the date)

| What | Result | Where / how |
|---|---|---|
| Fake game, 5 injected bugs, heuristic | 5/5 bugs, 0 false alarms, ~25 s | `pixelmind demo` / `bench-fake`, 2026-12-19 |
| Fake game, hierarchical (Jev + Qwen) | 5/5 bugs, 128 steps, 156 s, $0.011, 19.5% escalated, Jev 0.40 s, Qwen 2.53 s | 2026-12-19, `runs/demo-20261219-135337` (local) |
| Bridge protocol end-to-end without Unity | agent plays and finds invariant + crash bugs | `tests/test_unity_bridge.py` with `tests/fake_bridge.py` |
| **Bridge inside a real Unity game** (Gem-Match3, Unity 6000.0.32f1, macOS build) | `ui`, `state`, `board`, `shot`, `logs`, `tap`, `swipe` work; board read matches the screenshot exactly | 2026-12-19 |
| **PixelMind agent on Gem-Match3**, heuristic, 80 steps | 7 screens, entered Level 1, ~10 solver moves incl. specials (rocket, missile); 1 finding = **false alarm** (pink gems trip the magenta check) | 2026-12-19, `runs/gemmatch3-20261219-151224` (local) |
| **Six injected bugs in Gem-Match3**, benchmark, 150 steps, 2 seeds, one bug per run | rule-based agent 12/12 bug runs, 0 false alarms in 2 clean runs; random taps 6/12, 1 false alarm. The rendering false alarm is gone | 2026-12-20, `docs/gemmatch3-bugs.md` |
| **Console on Gem-Match3**, all six bugs on, rule-based, 200 steps | all six found, plus one exception of the game itself, 242 s | 2026-12-19, started from `pixelmind ui` |
| Royal Kingdom on iPhone (OCR path) | agent plays levels; **no oracle has fired on Royal Kingdom** | Dec 2026, WDA |

### Not done / not verified

- The Gem-Match3 benchmark has two seeds per case and the profile was tuned on the same game. A test on a second
  game is open (T3.2).
- The Windows and Linux builds of the test game are written and not run yet (T0.5).
- Input System injection (`PIXELMIND_INPUT=input_system`) is broken (§6).
- No Android/iOS build of Gem-Match3 with the Bridge (later; CS492).
- Test-case generation from source code (WP2): extractor, generator and executor exist and pass on the fake
  Bridge (2026-12-19). On Gem-Match3 the 10 rule-based cases pass on the clean build (2026-12-19).

---

## 2. CS491 demo — **Wednesday 2026-12-23, 12:20–12:40, Zoom, Selim Aksoy**

Format (course page): 20 min total. Slides 5 min (2–4 slides: overview, plan, status dashboard on slide 2,
Gantt, architecture) = 35 pts. Demo 5–10 min (technologies, libraries, APIs, UI, code, difficulties and how we
overcame them, lessons) = 35 pts. Q&A 1–3 min = 10. Organization 10, team contribution 10: **every member
presents their own part**. Professional dress.

### Run of show (draft — WP5 owns the final version)

| Min | Who | What | Fallback if it breaks |
|---|---|---|---|
| 0–5 | Deniz (+ Engin's slides) | Problem, plan, status dashboard, Gantt, architecture (vision path → Bridge path) | — |
| 5–7 | Kerem | Gem-Match3 + adapter + injected bugs: what the game is, what we changed, ground truth list | screenshots in slides |
| 7–10 | Deniz | Live: `pixelmind ui` → start `gemmatch3` → agent opens a level and plays with the solver; Jev/Qwen trace | pre-recorded video of the same run (record on 22 Dec) |
| 10–12 | Erenalp | Bridge internals (ui/state/board JSON, `ping` freeze detection, CRASH logs) and the oracles firing on injected bugs | `report.html` from a recorded run |
| 12–13 | Eda | Test cases generated from the game's C# code, executed through the Bridge | JSON + run log in slides |
| 13–15 | Engin | Report (HTML, JUnit, GIF), CI, benchmark table (PixelMind vs random/monkey), cost | static report |
| 15–16 | Deniz | Royal Kingdom on the iPhone (vision fallback, **video only**, no live phone), lessons, next steps | — |
| 16–20 | all | Q&A | — |

Demo rules: nothing live depends on Wi-Fi except Jev/Qwen (OpenRouter); keep `strategy: heuristic` ready as a
switch. Close other apps; game window 540x960; sound muted (default).

### Deadlines before the demo

| When | Done |
|---|---|
| Sun 20 Dec | everyone: setup works (`pytest -q`, `pixelmind demo`, `./scripts/setup_gemmatch3.sh`, `pixelmind run profiles/gemmatch3.yaml --strategy heuristic --steps 40`) |
| Mon 21 Dec | injected bugs in (WP4), rendering false alarm fixed (WP3), first test cases (WP2), console run of gemmatch3 (WP5) |
| Tue 22 Dec | full dry run with timing; record fallback videos; slides final |
| Wed 23 Dec | demo |

---

## 3. Unity test game: setup

Everything stays **outside** this repo (license). One command, macOS, Unity 6000.0.x installed through Unity
Hub (Mac build support is included by default):

```bash
./scripts/setup_gemmatch3.sh        # clone → patch → build → ~/Developer/GemMatch3/Builds/GemMatch.app
pixelmind run profiles/gemmatch3.yaml --strategy heuristic --steps 80
```

What the script does (`unity/games/gemmatch3/patch_game.py`, idempotent):
1. `Packages/manifest.json`: removes `com.unity.feature.2d` (its pixel-perfect package does not compile on
   Unity 6), keeps its other 2D packages, adds the Bridge as `file:<repo>/unity/PixelMindBridge`.
2. Guards two editor-only API uses with `#if UNITY_EDITOR` (`LevelCreator.cs`, `BoardSpriteSaveData.cs`).
3. Levels: the game downloads level files from a private S3 bucket (Access Denied). Patched `SaveManager` /
   `LevelManager` to use the game's own `RandomLevelGenerator` when no level file exists. Every level is a
   fresh random board (10x8, goals: grass under tiles + mailboxes).
4. Copies our adapter `unity/games/gemmatch3/GemMatch3Board.cs` (our code) into `Assets/PixelMindAdapter/`.
5. Builds with `PixelMind.Bridge.Editor.PixelMindBuild.MacOS` (Mono, 540x960, dev build) and copies
   `Assets/Data` next to the `.app` (the game reads data relative to the folder that holds the `.app`).

Notes for Claude:
- Unity batch mode: `Unity -batchmode -nographics -quit -projectPath <p> -logFile <f> [-executeMethod ...]`.
  Check `error CS` in the log. A full first import takes 10–20 min; later builds ~1–2 min.
- Keep the game window unfocused: the Bridge sets `runInBackground`; never steal focus or click the user's
  screen to drive it.
- To work in the Editor instead of a build: open the project in Unity Hub, press Play; leave `device.app`
  unset (profile `gemhunter.yaml` shows that mode) and the agent attaches to the running game.
- If the game changes upstream, `patch_game.py` stops with "expected the original code once": fix the patch,
  do not force it.

---

## 4. Contracts (change only by PR reviewed by every WP that depends on them)

### 4.1 Bridge protocol (TCP 127.0.0.1:8790, one command per line → one JSON object per line)

Authoritative list: top of `unity/PixelMindBridge/Runtime/PixelMindBridge.cs`. Python client:
`src/pixelmind/device/unity.py`; test double: `tests/fake_bridge.py` (keep it in sync with every change).

| Command | Reply (main fields) | Notes |
|---|---|---|
| `ping` | `frame`, `scene` | answered off the main thread: a frozen game still answers, with `frame` not moving |
| `info` | `width`, `height`, `product`, `unity`, `scene`, `input` | |
| `ui` | `screens[]`, `texts[]`, `elements[]` = `{path, kind, label, box:[x1,y1,x2,y2], interactable, covered_by}` | top-left origin, screen pixels |
| `state` | `values{ "Type.field": number/bool/short string }` | reflection over game MonoBehaviours, engine namespaces excluded, ≤ ~600 entries |
| `board` | `board{rows, cols, accepts_input, moves_left, cells[r][c], positions[r*cols+c]}` or `board:null` | from `IPixelMindBoard` |
| `tap X Y` | `{ok, method, hit}` | `method`: `event_system` (default) or `input_system` |
| `swipe X1 Y1 X2 Y2` | `{ok, method:"board_api", cell, dir}` or pointer drag reply | board cell → `IPixelMindSwipe` |
| `tap_path PATH` | | refused if covered |
| `back`, `restart`, `call Type.Method` | | `call` is for setup/debug only |
| `logs` | `logs[]`: `"CRASH: unhandled exception: <msg> \| <frame>"`, `"ERROR: ..."` | drained on read |
| `shot` | `{width, height, jpg}` base64 | |
| any, main thread stuck > 5 s | `{ok:false, code:"frozen"}` | FreezeOracle input |

Env vars read by the game: `PIXELMIND_BRIDGE=0` (off), `PIXELMIND_BRIDGE_PORT`, `PIXELMIND_SOUND=1`,
`PIXELMIND_INPUT=input_system`, `PIXELMIND_BUGS=a,b` (for injected bugs; WP4 reads it).

### 4.2 Game adapter (`unity/PixelMindBridge/Runtime/IPixelMindBoard.cs`)

`IPixelMindBoard`: `Rows`, `Cols` (rows count from the top), `KindAt(r,c)` → colour / `special:<rocket_h|rocket_v|tnt|ball|propeller>`
/ `blocker:<name>` / null, `ScreenPosition(r,c)` (Unity screen coords, bottom-left), `AcceptsInput`, `MovesLeft`.
`IPixelMindSwipe.Swipe(r, c, dRow, dCol)` → bool. Python side: `src/pixelmind/game/unity.py`.

### 4.3 Python contracts

`src/pixelmind/types.py` (`ScreenState`, `Element`, `Action`, `Decision`, `Finding`), `device/base.py`,
`decision/base.py`, `oracles/__init__.py` (`Oracle`). Bridge snapshot rides on `ScreenState.bridge`.

---

## 5. Work packages

Owners as agreed on 2026-12-13; scope updated for the Bridge pivot. Every task: branch `wpN/<name>`, test,
PR, reviewer from another WP. "Accept" = how the reviewer checks it.

### WP1 — Agent core, decision layers, integration, demo lead — **Deniz**

Files: `agent.py`, `decision/`, `game/unity.py`, `device/unity.py`, `perception/bridge.py`, `profiles/`.

| # | Task | Accept | By |
|---|---|---|---|
| 1.1 | Hierarchical run on `gemmatch3` (Jev/Qwen get Bridge texts + elements, not OCR) | run with `strategy: hierarchical` finishes, cost < $0.05, trace shows escalations | 21 Dec |
| 1.2 | Level end handling: win/lose popups → continue to next level without spending | 200-step run plays ≥2 levels, guards log no spend | 21 Dec |
| 1.3 | Record Royal Kingdom fallback video (phone, owner present) and Gem-Match3 backup video | two videos in the team drive | 22 Dec |
| 1.4 | Demo dry run lead | timing ≤ 20 min | 22 Dec |
| 1.5 (CS492) | Planner: use the Bridge `state` (counters, flags) for goals ("reach the shop", "spend 0 coins") | design note + test | Feb |

### WP2 — Test cases from code + vision fallback — **Eda**

The expert's idea: read the game's C# and derive test cases, then run them through the Bridge.

| # | Task | Accept | By |
|---|---|---|---|
| 2.1 | `src/pixelmind/testgen/` : collect C# files of a Unity project (skip `Plugins/`, `Library/`), extract UI handlers (`onClick.AddListener`, `IPointerClickHandler`, `[SerializeField] Button`), event names (`GameEvents.*`), counters (`_moveCount`, coins) | unit test on a small C# fixture (write our own fixture, not game code) — **done 2026-12-19**: `testgen/extract.py`, fixture `tests/fixtures/unity_project`, `pixelmind testgen extract <project>`. Not yet run on Gem-Match3 | 21 Dec |
| 2.2 | LLM (OpenRouter, cheap model) turns that into test cases, JSON schema: `{id, title, steps:[{action:"tap_label"\|"swipe_board"\|"wait"\|"back", arg}], expect:[{state:"LevelManager._moveCount", op:"decreases"}]}` | schema in `docs/testcase.schema.json`; 10 cases generated for Gem-Match3 — **code done 2026-12-19** (`testgen/generate.py`, schema, LLM tested with a mocked reply; `--offline` rule-based fallback). **Gem-Match3, 2026-12-20** (qwen3-vl-30b via OpenRouter, $0.005, `--level-path "Level 1,Play"`): first try without checks gave 10 schema-valid cases, 7 of them unusable (spent boosters/coins, checked events as values, swiped from the home screen). With `case_problems` checks: 7 cases kept, 5 dropped with reasons; run on the game: 3 pass, 4 fail, all 4 because the model uses code names for buttons that have other names on screen ("Start Level" is "Play"). **Open:** give the model the screen labels, 10 kept cases | 21 Dec |
| 2.3 | Executor: runs a case through `UnityBridgeDevice`, checks `expect` against `state`, writes pass/fail into the run report | 5 cases run green on Gem-Match3, 1 fails on an injected bug — **code done 2026-12-19** (`testgen/execute.py`, `pixelmind testgen run cases.json --profile profiles/gemmatch3.yaml`; `runs/testcases-*/report.md`, `junit.xml`, `results.json`). Fake Bridge: clean 3/3 pass, `free_purchase` and `settings_exception` caught. **Gem-Match3, 2026-12-19** (Unity 6000.3 build, `--offline --level-path "Level 1,Play"`): 10 cases → 3 pass (swap uses a move: `LevelManager._moveCount` and `InGameUIManager._moveCount` 30 → 29; settings opens), 7 blocked (buttons inside the settings panel or the level, offline rules do not open them first), 0 fail. **Open:** LLM cases (key), 1 case failing on a WP4 injected bug | 22 Dec |
| 2.4 (CS492) | Vision fallback for non-Bridge games: keep `perception/state.py` OCR path working; benchmark OCR vs Bridge accuracy on Gem-Match3 (Bridge = ground truth) | table in A&R/design report — **measured 2026-12-20** (`pixelmind bench-perception`, 9 frames, 4 screens, M-series Mac): buttons found 78% of 51, texts read exactly 71% of 69, character accuracy 73%, 49% of OCR texts on nothing the game drew (67% inside a level: the tiles), 0.31 s per frame. Misses: small numbers on art (goal counts, the heart's 5), "Main Menu" under its icon. Making it found two Bridge bugs (texts of closed screens were listed), fixed. **Open:** table into the Detailed Design Report (#29) | Feb |

### WP3 — Bridge (C#) and oracles — **Erenalp**

| # | Task | Accept | By |
|---|---|---|---|
| 3.1 | Fix rendering false alarm: magenta check must look for **solid rectangles** (missing texture), not magenta pixels on gems | `gemmatch3` 80-step run: 0 rendering findings; fake-game bug still caught (test) | 21 Dec |
| 3.2 | Freeze oracle on the Bridge: `ping` frame not moving for N s → finding (use the injected freeze bug) | test with `fake_bridge` + live check | 21 Dec |
| 3.3 | Crash oracle on Bridge `logs` ("CRASH:") with the stack line in the report | injected crash shows in report with stack | 21 Dec |
| 3.4 | Root-cause the Input System injection failure (§6) — use Unity's `InputTestFixture` approach or `InputSystem.QueueStateEvent` with correct timing; test in the Editor first | taps + swipes via `PIXELMIND_INPUT=input_system` work in Gem-Match3 without freezing | CS492 Jan |
| 3.5 | Input listener / recorder: Bridge records a human's taps (EventSystem + board swipes) to a replayable script | record 1 min, replay reaches the same screen | CS492 Feb |
| 3.6 | Android build of Gem-Match3 + Bridge over `adb forward tcp:8790 tcp:8790` | agent plays on an emulator | CS492 Feb |

### WP4 — Test game, adapter, injected bugs, ground truth — **Kerem**

All game changes go through `unity/games/gemmatch3/` (our adapter + `patch_game.py`), so every teammate's
clone is identical. Bug code is ours; it is activated by `PIXELMIND_BUGS`.

| # | Task | Accept | By |
|---|---|---|---|
| 4.1 | `unity/games/gemmatch3/PixelMindBugs.cs` (our code, copied by `patch_game.py`): reads `PIXELMIND_BUGS`, injects: `crash_settings` (exception when Settings opens), `freeze_shop` (main thread `while(true)` 10 s when the shop opens), `softlock_level_end` (win popup without a button), `missing_texture` (one tile sprite → magenta), `free_coins` (coins go up after a booster purchase = invariant breach) | each bug reproducible by hand; profile `bugs:` list switches them | 21 Dec |
| 4.2 | Ground truth: `docs/gemmatch3-bugs.md` — bug id, trigger, which oracle should catch it, expected step range | file exists, matches 4.1 | 21 Dec |
| 4.3 | Adapter checks: blockers/underlay (grass) goals, generators, `AcceptsInput` during booster animations | board JSON correct on 5 levels (screenshots) | 22 Dec |
| 4.4 | Second game (CS492): daltonbr/Match3 (MIT) adapter, to show the Bridge is not tied to one game | agent plays it | Feb |

### WP5 — Console, reporting, CI, evaluation, slides — **Engin**

| # | Task | Accept | By |
|---|---|---|---|
| 5.1 | Console: `gemmatch3` profile in the run picker; live view shows Bridge data (elements list, board grid, counters) next to the frame | demo flow from the console only | 21 Dec |
| 5.2 | Report: per finding, Bridge context (scene, last 5 actions, log stack) | `report.html` on an injected crash | 22 Dec |
| 5.3 | Benchmark `pixelmind bench-unity`: injected bugs × {PixelMind heuristic, random tapper} × 3 seeds → recall / false alarms / time / cost table | table in slides | 22 Dec |
| 5.4 | Slides (2–4 + demo backup) and status dashboard (slide 2), Gantt | dry run 22 Dec | 22 Dec |
| 5.5 | CI stays green; add `ruff` + `pytest` badge; website update | green on main | ongoing |

---

## 6. Known issues

| Issue | Detail | Owner |
|---|---|---|
| Input System injection broken | Virtual mouse: actions read the real mouse (it reports position every frame), so taps land at the real cursor. Virtual touchscreen: first touch froze Gem-Match3's main thread (managed infinite loop in an `Update`, not located). Game uses `ProcessEventsInFixedUpdate`; Bridge waits 40 ms between events and sets `backgroundBehavior = IgnoreFocus`. Default path avoids it. | WP3 (3.4) |
| Rendering oracle false alarm | 0.5% pure magenta from pink gems on Gem-Match3 | WP3 (3.1) |
| UI texts from hidden canvases | `ui.texts` includes "On/Off" from the inactive settings canvas (CanvasGroup alpha 0) | WP3 |
| `ESC`/back on desktop | `back` uses the Input System keyboard (same injection issue) or reflection (`OnBackPressed`, ...) | WP3 |
| Gem-Match3 levels are random | real level files are in a private bucket; every level is generated | accepted |

---

## 7. CS492 milestones (dates to be confirmed from the course page)

| Milestone | Goal |
|---|---|
| Jan | Input System injection fixed (3.4); win/lose loop robust; Jev/Qwen prompts tuned on Bridge data |
| Feb | Android build + emulator (3.6); second game (4.4); recorder (3.5); OCR vs Bridge benchmark (2.4) |
| Mar | Detailed design report; CI job runs PixelMind on a PR of the game and posts JUnit + report |
| Apr | Evaluation: recall / false alarms / cost vs random & monkey on ≥2 games with ≥10 injected bugs |
| May | Final report, demo, CS Fair |

---

## 8. How we work

- Branch per task `wpN/<short-name>` from `main`; PR with one reviewer from another WP; CI (`ruff`, `pytest`,
  fake-game smoke) must be green. Never commit to `main`.
- One GitHub issue per task row above (`wp1`..`wp5` labels); `scripts/create_issues.sh` creates the old set.
- Contracts (§4) change only with reviews from every dependent WP; update `tests/fake_bridge.py` together with
  the C# side.
- Logbook entry after each weekly sync.
- Ask before: new dependencies, anything on a real phone, new games, changing a contract, publishing anything.
