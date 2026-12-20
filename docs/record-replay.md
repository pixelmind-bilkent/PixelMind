# Record and replay a human session: design note (issue 26)

Issue 26 asks the Bridge to record a person's taps and board moves and play them back as Bridge commands. It
is done when a one-minute session replays to the same scene and the same counters. This note says what that
takes in Gem-Match3. It was written from the game's code and the Bridge source on 20 December 2026. Nothing
here is built or tried yet.

## What the code says

**Input.** The game reads the new Input System: `InputManager` listens to `PlayerInputs.Player.Click`, bound
to `<Touchscreen>/Press` and the mouse. Our Bridge sends taps through the Input System and falls back to
`EventSystem` events for older games (`PixelMindBridge.cs`, "input fallback"). Recording therefore has to
listen to the Input System, not to `Input.GetMouseButton`.

**Randomness.** Three sources decide the board, and a replay only reaches the same counters if all three
repeat:

| Where | What | Can the Bridge control it? |
|---|---|---|
| `SpawnHandler` line 77 and others | `UnityEngine.Random.Range` (new tiles that fall in) | Yes: `Random.InitState(seed)` when the level scene loads. |
| `RandomLevelGenerator` line 65 | `Unity.Mathematics.Random` seeded with `DateTime.Now.Ticks`: our build generates every level, so every run gets a new board | No. Our patch (`unity/games/gemmatch3/patch_game.py`) would have to take the seed from an environment variable, as the injected bugs already read `PIXELMIND_BUGS`. |
| `ItemMovement` line 332 | `new System.Random()` for the shuffle when no move is left | No. Same patch, or accept that a session with a shuffle does not replay. |

**Timing.** Animations and cascades take frames, not fixed seconds. A replay that sends the moves at the
recorded times will swipe while the board is still moving. The `board` reply already has `accepts_input`. The
runner uses it before a swap (`CaseRunner._ready_board`), and a replay must do the same.

## Proposal

1. **Seed.** The patch reads `PIXELMIND_SEED` and uses it for the level generator and the shuffle. The Bridge
   calls `Random.InitState(seed)` when a scene loads. With no variable the game behaves as today.
2. **Record (Bridge, C#).** A new `record start` / `record stop` command. While recording, the Bridge
   subscribes to `InputSystem.onEvent` and keeps each press and release with the frame number and the position.
   On release it turns the pair into one entry:
   - a **tap** on a UI element: store the element's path from the same raycast `ui` uses. Replay by path, not by
     position, so a slightly different layout still works;
   - a **swipe** on the board: store the two cells, using `board` positions. Replay by cell.
   `record stop` returns the list as JSON, plus the seed and the `state` values at the end.
3. **Replay (Python).** `pixelmind replay session.json --profile ...`:
   1. restore the clean save (`fresh_data`) and start the game with the seed;
   2. send each entry as `tap_path` (after a `ui` call: the Bridge resolves the path from the last `ui` reply) or
      `swipe`, waiting for `accepts_input` before each board move and for the
      screen to change after each tap;
   3. compare the end `state` values and the scene with the recording;
   4. write a report like a test case, so a replay can sit in CI next to the generated cases.
4. **Check.** Done for issue 26 when a one-minute session on the clean build replays with the same scene and the
   same counters three times in a row.

## Open questions

- **The person's own taps.** Does the Bridge see them on the Mac build, where the "touch" is a mouse click?
  `InputSystem.onEvent` should see the mouse, but nobody has tried it.
- **Offers and shop.** A recording may contain taps on spending buttons. The test build has no real store,
  but the replay should still refuse labels that `UNSAFE_LABEL` matches, as the case runner does.
- **Owners.** The Bridge part is WP3 (Erenalp), and the Input System hook overlaps with issue 32. The Python
  replay and the report are WP2 work.
