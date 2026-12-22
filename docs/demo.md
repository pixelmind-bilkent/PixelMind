# Demo script

A plan for the live part of the demo (issues 23, 24 and 25). The times below come from runs on one MacBook on
20 December 2026. The course page sets the total length: check it and cut from the end of the list if needed.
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

- Console, **Test bench**. Game: *Gem-Match3 with injected bugs*. Who decides: *Rules*. **Start test**.
- What to show while it runs:
  - the phone view with the box of the element the agent is about to tap;
  - the step card: what was decided, by which layer, and why;
  - the bug list, and the flag on the film strip at the step where a bug was caught;
  - the three layouts (top right). **Film**: the run frame by frame, click a frame or a flag to look back.
    **Report**: the bugs and a table of every step. **Map**: the screens the agent found and where the bugs are.
- At the end the page says how many bugs were found. **New test** goes back to the start page.
- What to expect (run of 20 December, 200 steps, 233 s): all 6 injected bugs, at steps 1, 7, 14, 23, 67 and 83.
  There was also one exception the game has without our bugs (`CoinResourceBar`). The agent reached level 4.
- Say that the six bugs are ours, written to test PixelMind (docs/gemmatch3-bugs.md). The game also has bugs of
  its own, and the agent finds some of them too.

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

Benchmark of 20 December: 28 runs of 150 steps, one bug per run, no model.

| | Our agent | Random taps |
|---|---|---|
| Bug runs that caught their bug | 12 of 12 | 8 of 12 |
| False alarms on the clean build | 0 in 2 | 0 in 2 |
| Highest level reached | level 3 | level 1 |

Say how small this is: two runs per bug, one game, bugs we wrote, and the agent tuned on the same game.

## 5. With the models (optional, about 3 min)

- Who decides: *Jev, Qwen-VL when unsure*. **Start test**. One run of 80 steps on 20 December found 6 of 6 bugs in 125 s for about
  US$0.002, with 4% of the steps sent to Qwen-VL.
- If the network fails, go back to *Rules*: everything above works without it.

## If something goes wrong

| Problem | What to do |
|---|---|
| The game crashes during a run | Nothing: the agent restarts it and goes on. Say so: crashes are findings. |
| The console says it lost the game | Stop, start a new test. The report so far is saved. |
| No network | Rule-based decisions need none. Skip part 5. |
| The live run is slow or stuck | Open the run from step 6 of "Before" under **Past tests**, or play the backup video. |
