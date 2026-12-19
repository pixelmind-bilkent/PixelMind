#!/usr/bin/env bash
# Check a computer before the demo. It starts nothing and changes nothing.
#   ./scripts/demo_check.sh
# Every line is "ok" or "FIX" with what to do. The exit code is the number of FIX lines.
cd "$(dirname "$0")/.." || exit 1
game="${GEMMATCH3_DIR:-$HOME/Developer/GemMatch3}"
bad=0
ok()  { echo "ok   $1"; }
fix() { echo "FIX  $1"; bad=$((bad + 1)); }
free() { ! (exec 3<>"/dev/tcp/127.0.0.1/$1") 2>/dev/null; }

if command -v pixelmind >/dev/null; then ok "pixelmind is installed"; else fix "pixelmind not found: activate the venv, then uv pip install -e '.[dev]'"; fi
build=""
for f in "$game/Builds/GemMatch.app" "$game/Builds/GemMatch.exe" "$game/Builds/GemMatch.x86_64"; do
  [ -e "$f" ] && build="$f"
done
if [ -n "$build" ]; then ok "test game build: $build"; else fix "no test game build in $game/Builds: run ./scripts/setup_gemmatch3.sh"; fi
if [ -d "$game/Builds/Assets/Data" ]; then ok "game data folder is next to the build"; else fix "game data missing: run ./scripts/setup_gemmatch3.sh"; fi
# The build log is written by every build, so its time is the time of the build.
for f in unity/games/gemmatch3/*.cs unity/PixelMindBridge/Runtime/*.cs; do
  if [ -n "$build" ] && [ "$f" -nt "$game/Builds/build.log" ]; then
    fix "$f is newer than the build: run ./scripts/setup_gemmatch3.sh"
  fi
done
if free 8790; then ok "port 8790 (Bridge) is free"; else fix "port 8790 is in use: close the game that is still open"; fi
if free 8765; then ok "port 8765 (console) is free"; else echo "note port 8765 is in use: fine if the console is already open"; fi
# The key is only tested for being there. It is not printed.
if grep -qs '^OPENROUTER_API_KEY=..' .env; then ok "model key is in .env"
else echo "note no model key in .env: the run uses --strategy heuristic (no model, no cost)"; fi
for p in profiles/gemmatch3.yaml profiles/gemmatch3-bugs.yaml profiles/demo.yaml; do
  [ -f "$p" ] || fix "profile missing: $p"
done
[ "$bad" -eq 0 ] && echo "ready" || echo "$bad thing(s) to fix"
exit "$bad"
