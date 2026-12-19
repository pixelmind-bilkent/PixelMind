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

MEASURED
