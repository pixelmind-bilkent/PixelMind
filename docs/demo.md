# Demo script

A plan for the live part of the demo (issues 23, 24 and 25). The times below come from runs on one MacBook on
20 and 22 December 2026. The course page sets the total length: check it and cut from the end of the list if needed.
After the evening of 22 December, merge only fixes for problems that block the demo (issue 24).

## Before (issue 25, on both computers)

1. `git pull` on `main`, then `uv pip install -e ".[dev]"` and `pytest -q` (all pass, about 2.5 min).
2. Build the game: `UNITY=<path to Unity 6> ./scripts/setup_gemmatch3.sh`. Check that
   `~/Developer/GemMatch3/Builds/GemMatch.app` opens.
3. Put the OpenRouter key in `.env` (only for part 5). Never show `.env` on the projector.
4. Clean `runs/` of old runs you do not want in **Past tests** (it is not in git).
5. Run `pixelmind ui` and open <http://localhost:8765>. Close other programs and notifications.
6. Do one full run of part 1 and keep it: it is the backup if the live run goes wrong.
7. Have the backup video (issue 23) open in a second window.

## 1. The agent finds bugs on its own (about 5 min)

- Console, **Test bench**. Game: *Gem-Match3 with injected bugs*. Who decides: *Our code only*. **Start test**.
- What to show while it runs:
  - the phone view with the box of the element the agent is about to tap;
  - the step card: what was decided, by which layer, and why, and the checks that ran at this step;
  - the bug list, the **Seen again** list above it, and the flag on the film strip where a bug was caught;
  - the three layouts (top right). **Film**: the run frame by frame, click a frame or a flag to look back.
    **Report**: the bugs and a table of every step. **Map**: the screens the agent found and where the bugs are.
- At the end the page says how many bugs were found. **New test** goes back to the start page.
- What to expect (run of 22 December, 120 steps, 145 s): all 6 injected bugs of the demo profile, at steps 3,
  10, 14, 21, 30 and 84. The first swap came at step 21, after 32 s. The soft lock comes last, because it needs
  a finished level. There were also two bugs that the game has without ours (`CoinResourceBar` and "combining
  two boosters uses one move").
- Say that the bugs are ours, written to test PixelMind (docs/gemmatch3-bugs.md). The demo profile switches on
  six of the twelve, because some of them hide each other. The game also has bugs of its own, and the agent
  finds some of them too.

## 2. The report (about 1 min)

- **Past tests**, open the run. Show one finding with its GIF clip and screenshot.
- `report.html` and `junit.xml` are in the run folder: the junit file is what a CI system reads.

## 3. Test cases from the game's code (about 2 min)

```bash
pixelmind testgen generate ~/Developer/GemMatch3 --offline -n 20 --level-path "Level 1,Play" --out cases.json
pixelmind testgen run cases.json --profile profiles/gemmatch3.yaml
```

- `generate` reads the C# code and the scene files: no game and no model needed, under a second.
- Open `cases.json` and show one case. Each tap names the object on screen, and the buttons that must be
  pressed first come from the click handlers (Settings → Exit → Quit).
- `run` opens the game and runs the cases. Not timed with the 13 current cases yet: run it once before the
  demo. Leave it out if time is short.
- Do not claim that model-written cases pass: on 20 December they did not. `testgen record`, which takes the
  checks from the clean build, has not been tried on the game yet.

## 4. Numbers (about 1 min, a slide)

Benchmark of 22 December: twelve bugs, one bug per run, 150 steps, no model. One run per bug for both.

| | Our agent | Random taps |
|---|---|---|
| Bugs found, of 12 | 12 | 4 |
| Bugs found that need a played level, of 8 | 8 | 1 |
| False alarms on the clean build | 0 | 0 |

Say how small this is: one run per bug, one game, bugs we wrote, and the agent tuned on the same game. In the
first run of that evening the agent missed one bug because a rule of ours had a wrong pattern. We fixed the
rule and measured that bug again (docs/gemmatch3-bugs.md).

## 5. With the models (optional, about 3 min)

- Who decides: *Jev, Qwen-VL when unsure*. **Start test**. One run of 155 steps on 22 December found 6 of 6 bugs in the
  first 51 steps (67 s) for about US$0.002. Qwen-VL decided 7 of the 155 steps and Jev 8. Our own code decided
  the rest.
- If the network fails, go back to *Our code only*: everything above works without it.

## If something goes wrong

| Problem | What to do |
|---|---|
| The game crashes during a run | Nothing: the agent restarts it and goes on. Say so: crashes are findings. |
| The console says it lost the game | Stop, start a new test. The report so far is saved. |
| No network | *Our code only* needs none. Skip part 5. |
| The live run is slow or stuck | Open the run from step 6 of "Before" under **Past tests**, or play the backup video. |
