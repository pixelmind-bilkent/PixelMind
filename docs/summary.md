# PixelMind on one page (20 December 2026)

For slides and the poster. Every number comes from a run on 20 December 2026, on Gem-Match3 with bugs that we
wrote ourselves. Details: [gemmatch3-bugs.md](gemmatch3-bugs.md). The live part of the demo:
[demo.md](demo.md).

## What it is

An agent that plays a 2D mobile game like a human tester and reports bugs with steps to reproduce. It thinks
only when it has to:

- **Rules first.** A board solver plays the level. Guards stop anything that could spend money.
- **Models when unsure.** A fast text model (Jev) decides next. It sends a step to a vision model (Qwen-VL)
  only when it is not sure.
- **Two ways to see the game.** With the PixelMind Bridge inside a Unity game, the agent reads buttons,
  counters and the board directly. Without it, OCR on screenshots (the vision fallback).

## What it finds

Crashes, freezes, soft locks (no way out), missing textures, and broken game rules ("a swap uses one move").
Each finding comes with a GIF clip, a screenshot, and a JUnit file for CI.

## Numbers

| | |
|---|---|
| Live run, 200 steps, rule-based | all 6 injected bugs, 233 s, $0 |
| Same with both models, 80 steps | all 6 injected bugs, 125 s, about US$0.002, 4% of steps sent to Qwen-VL |
| Vision fallback against the Bridge, 9 frames | 78% of buttons found, 71% of texts read exactly, 0.31 s per frame |

Benchmark: 28 runs of 150 steps, one injected bug per run, no model.

| | Our agent | Random taps |
|---|---|---|
| Bug runs that caught their bug | 12 of 12 | 8 of 12 |
| False alarms on the clean build | 0 in 2 | 0 in 2 |
| Highest level reached | level 3 | level 1 |

It also found bugs that the game has without ours. The newest is a crash on level 3 whose cause we have not
pinned down yet.

## Test cases from the game's code

- `testgen` reads the C# code and the Unity scene files and writes test cases: tap this button, swap on the
  board, check this counter. No model is needed (0.4 s), or a model writes them (between 0.5 and 2 US cents per
  generation on 20 December).
- Taps name the object on screen. Buttons that are hidden until another button is pressed get those taps first,
  read from the click handlers.
- Cases run through the Bridge and give pass or fail with a JUnit report.
- 12 of 13 rule-based cases pass on the clean build. The last one should pass now that the route to it is
  known, but this has not been run yet.

## Limits (say them)

- One game, six bugs that we wrote, and the agent tuned on the same game. Two runs per bug.
- The project goal is two games and ten bugs (Spring 2027).
- Model-written cases still expect numbers the model made up. Taking the checks from the clean build
  (`testgen record`) is built but not yet tried on the game.
- On a commercial game (Royal Kingdom, iPhone) the agent plays, but no oracle has fired yet.
