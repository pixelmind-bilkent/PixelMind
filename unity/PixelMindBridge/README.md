# PixelMind Bridge (Unity package)

Lets the PixelMind agent see and play a Unity game without screenshots or OCR. The game opens a TCP port on
localhost (8790) and answers one-line commands with JSON: `ui`, `state`, `board`, `tap X Y`, `swipe ...`,
`back`, `logs`, `shot`, `restart`, `call Type.Method`. Full list at the top of `Runtime/PixelMindBridge.cs`.

Verified on 2026-12-19 in Gem-Match3 (Unity 6000.0.32f1, macOS standalone build, Mono): `ui`, `state`,
`board`, `shot`, `logs`, `tap` (uGUI events) and `swipe` through `IPixelMindSwipe`. The PixelMind agent played
80 steps there (menus, level start, solver moves, specials). On the same day `ping` reported a 12 s hang of the
main thread as `stalled_ms`, `state` gave the coins, hearts and stars from `SaveManager._userData`, and `logs`
named the game's own stack frame for six different exceptions.

## Add it to a game (one line)

In the game project's `Packages/manifest.json`, under `"dependencies"`:

```json
"com.pixelmind.bridge": "file:/Users/<you>/Developer/PixelMind/unity/PixelMindBridge"
```

The Bridge starts itself when the game starts (`RuntimeInitializeOnLoadMethod`). It also:
- keeps the game running when its window has no focus (`Application.runInBackground`);
- mutes the game (`AudioListener.volume = 0`) unless `PIXELMIND_SOUND=1`.

`PIXELMIND_BRIDGE=0` switches it off, `PIXELMIND_BRIDGE_PORT` changes the port.

## The board (optional, game-side adapter)

A game with a tile board implements `IPixelMindBoard` on a component of its own (rows, cols, what is at a cell,
its screen position, whether the board accepts a move, moves left). Cell kinds: a colour (`"red"`),
`"special:<rocket_h|rocket_v|tnt|ball|propeller>"`, `"blocker:<name>"`, or null. The agent's match-3 solver then
plays the real board.

Implement `IPixelMindSwipe` too, and a swipe that starts on a board cell calls the game's own move code
instead of faking a finger. The adapter lives in the game project, not here (it uses the game's types).

## How input goes in

| Mode | Taps / buttons | Board moves | Status |
|---|---|---|---|
| default | uGUI pointer events through the EventSystem (a raycast picks the button, so covered buttons are not hit) | `IPixelMindSwipe`, else pointer drag events | works in Gem-Match3 |
| `PIXELMIND_INPUT=input_system` | virtual touchscreen through the Input System | same finger | **broken**: froze Gem-Match3's player on the first touch; the earlier virtual-mouse version lost to the real cursor |

`call` uses reflection and is for setup and debugging, not for playing.

## Desktop test build

Menu **PixelMind → Build macOS test build**, or from a terminal:

```bash
Unity -batchmode -quit -projectPath <game> -executeMethod PixelMind.Bridge.Editor.PixelMindBuild.MacOS
```

Writes `<game>/Builds/<Product>.app` (540x960 window, Mono, development build). Point `device.app` in the
profile at it and PixelMind starts and stops the game itself.

## Try it

```bash
pixelmind run profiles/gemmatch3.yaml --strategy heuristic --steps 80
```
