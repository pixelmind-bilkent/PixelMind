# Injected bugs in Gem-Match3 (ground truth)

We test PixelMind on Gem-Match3 with bugs that we put in ourselves. This file is the answer key. The benchmark
(`pixelmind bench-unity`) counts a bug as caught when one of the listed oracles reports a finding in a run where
only that bug is on.

The bugs live in `unity/games/gemmatch3/PixelMindBugs.cs`. `patch_game.py` copies the file into the local clone of
the game. The game itself is not in this repository. The file changes no game code. It adds button listeners,
listens on the game's event bus and looks for components in the scene.

## How to turn a bug on

The build reads the environment variable `PIXELMIND_BUGS`, a comma list of bug ids. Without it the build is the
clean game.

```bash
PIXELMIND_BUGS=crash_settings,wrong_moves ~/Developer/GemMatch3/Builds/GemMatch.app/Contents/MacOS/GemMatch
```

PixelMind sets the variable from the profile (`device.bugs`). `profiles/gemmatch3-bugs.yaml` turns all six on.

## The bugs

| Id | How to trigger it by hand | What goes wrong | Oracle | Severity |
|---|---|---|---|---|
| `crash_settings` | Main menu, press the Settings button | The panel opens, then the click handler throws a `NullReferenceException` with the message "PixelMind injected: settings" | crash | critical |
| `freeze_fortune` | Open the fortune wheel, press Spin | The main thread sleeps for 12 seconds, the game draws no frame in that time | freeze | critical |
| `softlock_level_end` | Win a level | The Level Completed panel shows and no button reacts any more, so the player cannot leave the level | soft_lock | major |
| `missing_texture` | Start a level | Every tile of one kind is a solid magenta square | rendering | minor |
| `free_coins` | Open a level panel, select a booster | The player gets 500 coins | invariant | major |
| `wrong_moves` | In a level, make a swap that matches | The move counter stays the same | invariant | major |

## Invariants that catch the last two

They are in `profiles/gemmatch3.yaml`, so the clean build is checked with the same rules.

- A swap that moves tiles uses one move. After a swap chosen by the board solver, `moves_left` must be lower
  than before. Two cases are left out. A swap that the game refuses changes no tile and is free. A swap that
  was sent while tiles were still falling is not judged.
- Selecting a booster does not change the coins.

## Bugs that the game already has

PixelMind also reported problems that we did not put in. We read the game code for each one. The profile lists
them under `known_findings`, so the benchmark counts them apart from false alarms. They were seen on
19 December 2026 in our build (Unity 6000.0.32f1, macOS, generated levels). The game was written for Unity
2022.3 and for phones, so some of them may come from our build. We have not reported them to the author.

| Finding | Where | What we read in the code |
|---|---|---|
| `NullReferenceException` when the coin bar inside the shop panel is pressed | `CoinResourceBar.DoOnClick`, line 46 | The check is `!_isClickAble && coinPanel != null`. A bar without a panel passes it and then uses the panel. Eda saw the same exception in her run (PR 2). |
| `NullReferenceException` on a Buy button of the shop | `InAppPurchasePanel.BuyBundle`, line 46 | `storeController` is empty, because the store does not start in a desktop build. No purchase is possible there. Eda saw it too. |
| `NullReferenceException` when the main menu loads after a won level | `ProgressBarPanel.GetRemainingTime`, line 88 | `_eventData` is empty when the timer calls the panel. We did not find out why. |
| `NullReferenceException` while the event bar on the main menu animates | `ProgressBarPanel`, lines 139 and 164 | Both lines are in async methods that keep running after a scene change has destroyed the panel. |
| `NullReferenceException` when a TNT and a rocket are merged | `TNTRocketMergeAction.Execute`, line 81 | The line stops an audio source. Seen in one run. We did not find out why it is empty. |
| Merging two boosters does not use a move | `InputHandler`, the merge branch of the swap | The branch returns before the game sends the move count change. Our invariant "combining two boosters uses one move" fails on the clean game. This may be a design choice of the author. |

## What is measured so far

We ran `pixelmind bench-unity profiles/gemmatch3-bugs.yaml --bugs all --seeds 2 --steps 150 --strategies
heuristic random` on the night of 19 to 20 December 2026. The build was the macOS build of Gem-Match3 (Unity
6000.0.32f1) on one MacBook. Each run had 150 steps and one bug switched on, or no bug for the clean build. There
were 28 runs. No model was called, so the cost was zero.

| | Rule-based agent | Random taps |
|---|---|---|
| Bug runs that caught their bug | 12 of 12 | 6 of 12 |
| Bugs caught at least once | 6 of 6 | 4 of 6 |
| False alarms on the clean build | 0 in 2 runs | 1 in 2 runs |
| Other findings on bug runs | 0 | 2 |
| Mean time per run | 156 s | 90 s |

| Bug | Rule-based agent, caught and mean first step | Random taps, caught and mean first step |
|---|---|---|
| `crash_settings` | 2 of 2, step 8 | 2 of 2, step 8 |
| `freeze_fortune` | 2 of 2, step 32 | 1 of 2, step 51 |
| `softlock_level_end` | 2 of 2, step 82 | 0 of 2 |
| `missing_texture` | 2 of 2, step 24 | 2 of 2, step 82 |
| `free_coins` | 2 of 2, step 32 | 1 of 2, step 4 |
| `wrong_moves` | 2 of 2, step 53 | 0 of 2 |

These numbers have limits.

- We wrote the bugs and we tuned the profile on the same game on the same day. This is not an independent test.
- Two seeds per case is a small sample.
- The three extra findings of random taps are soft lock reports. In one of them the Settings panel did not close
  for 25 actions on the clean build. We did not check if that is a false alarm or a real problem of the game.
- The exceptions that the game has by itself came up in most runs (`CoinResourceBar.DoOnClick` in 22 of 28).
  They are set aside as known and are not counted in the table.

In a separate run from the console with all six bugs on, the rule-based agent found all six in 200 steps
(19 December 2026, 242 s).
