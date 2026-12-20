# Demo day

The CS491 demo is on Wednesday 23 December 2026 from 12:20 to 12:40 Turkey time, on Zoom. The run of show is in
[roadmap.md](roadmap.md), section 2. This page is the checklist for the computer that shows the live part.

## The day before

Do these steps on the demo computer and on one second computer.

```bash
git checkout demo/day && git pull
source .venv/bin/activate
uv pip install -e ".[dev]"
./scripts/setup_gemmatch3.sh        # Windows: scripts\setup_gemmatch3.ps1
./scripts/demo_check.sh             # every line must say ok
pixelmind run profiles/gemmatch3-bugs.yaml --strategy heuristic --steps 200
```

The last command is one full rehearsal of the live part. It needs no network and no model key, and it costs
nothing. It takes about four minutes.

## Ten minutes before

1. Close every other program. Turn notifications off.
2. Run `./scripts/demo_check.sh`. Port 8790 must be free, so no old game window may be open.
3. Start the console with `pixelmind ui`. It opens http://127.0.0.1:8765.
4. Pick "Gem-Match3 with injected bugs" and "Rule-based, no models". Do not press Start yet.
5. Open the report of the rehearsal run in a second browser tab (Past tests in the console).
6. Share the browser window in Zoom, not the whole screen.

## The live part

Press Start test. The game window opens next to the browser at 540 by 960. Leave it alone, the agent plays it
through the Bridge.

What the audience sees, with the step numbers of our run on 19 December 2026 (macOS, all six bugs on, 200
steps, rule-based decisions):

| Step | What happens on screen | Finding |
|---|---|---|
| 3 | The agent presses Settings on the main menu | Crash (injected exception) |
| 15 | It selects a booster in the level panel and the coins go up by 500 | Invariant, coins changed |
| 53 | One tile kind on the board is solid magenta | Rendering, missing texture |
| 54 | A swap removes tiles and the move counter stays at 30 | Invariant, move not counted |
| 124 | The level is won and no button reacts any more | Soft lock |
| 133 | The agent presses Spin on the fortune wheel and the game hangs for 12 seconds | Freeze |

The step numbers change a little from run to run. In that run the agent also reported one exception that the
game has by itself (`CoinResourceBar.DoOnClick`). [gemmatch3-bugs.md](gemmatch3-bugs.md) lists these.

The whole run takes about four minutes. We have three minutes in the run of show. So we start the run, talk over
the first findings, and show the rest from the report of the rehearsal run.

## If something breaks

| Problem | What we do |
|---|---|
| The game window does not open | Run `./scripts/demo_check.sh`. Most of the time an old game still holds port 8790. |
| The console does not load | Run the agent from the terminal with the `pixelmind run` line above. |
| The game build is broken | Show the backup video. After the demo, build the game again with `./scripts/setup_gemmatch3.sh`. |
| The computer fails | Switch to the second computer. |
| Nothing runs | Show the backup video and the report of the rehearsal run. |
| The model key or the network fails | Stay on "Rule-based, no models". The live part does not need the network. |

## After the run

Open the report from Past tests. It has every finding with a short clip, the steps to reproduce it and the
JUnit file for a CI job.

The phone is not part of the live demo. Royal Kingdom on the iPhone is shown as a video only.
