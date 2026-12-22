# PixelMind on one page (22 December 2026)

For slides and the poster. Every number comes from a run on 20 or 22 December 2026, on Gem-Match3 with bugs that we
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
| Live run with six bugs on, 120 steps, our code only (22 December) | all 6 injected bugs, 145 s, $0 |
| Same with both models, 155 steps (22 December) | all 6 injected bugs in the first 51 steps, 197 s, about US$0.002, 7 steps decided by Qwen-VL |
| Vision fallback against the Bridge, 9 frames (20 December) | 78% of buttons found, 71% of texts read exactly, 0.31 s per frame |

Benchmark of 22 December: twelve injected bugs, one bug per run, 150 steps, no model, one run per bug for both.

| | Our agent | Random taps |
|---|---|---|
| Bugs found, of 12 | 12 | 4 |
| Bugs found that need a played level, of 8 | 8 | 1 |
| False alarms on the clean build | 0 | 0 |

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

- One game, twelve bugs that we wrote, and the agent tuned on the same game. One run per bug in the comparison.
- One bug was missed in the first run of the benchmark because of a wrong pattern in a rule of ours. We fixed it
  and measured that bug again.
- The project goal is two games (Spring 2027). We have one.
- Model-written cases still expect numbers the model made up. Taking the checks from the clean build
  (`testgen record`) is built but not yet tried on the game.
- On a commercial game (Royal Kingdom, iPhone) the agent plays, but no oracle has fired yet.
