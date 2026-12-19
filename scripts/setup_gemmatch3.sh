#!/usr/bin/env bash
# Clone, patch and build Gem-Match3 with the PixelMind Bridge (macOS). The game stays outside this repo.
#   ./scripts/setup_gemmatch3.sh            # -> ~/Developer/GemMatch3/Builds/GemMatch.app
# Env: GEMMATCH3_DIR (default ~/Developer/GemMatch3), UNITY (default Unity 6000.0.32f1 from Unity Hub).
# First run imports the whole project: 10-20 minutes. Needs Unity 6000.0.x with Mac build support (default).
set -euo pipefail
repo="$(cd "$(dirname "$0")/.." && pwd)"
game="${GEMMATCH3_DIR:-$HOME/Developer/GemMatch3}"
unity="${UNITY:-/Applications/Unity/Hub/Editor/6000.0.32f1/Unity.app/Contents/MacOS/Unity}"
case "$game" in "$repo"*) echo "keep the game outside the PixelMind repo (license)"; exit 1;; esac
[ -x "$unity" ] || { echo "Unity not found at $unity (set UNITY=...)"; exit 1; }
[ -d "$game/.git" ] || git clone --depth 1 https://github.com/Rimaethon/Gem-Match3.git "$game"
python3 "$repo/unity/games/gemmatch3/patch_game.py" "$game" "$repo/unity/PixelMindBridge"
log="$game/Builds/build.log"; mkdir -p "$game/Builds"
echo "building (log: $log)"
"$unity" -batchmode -nographics -quit -projectPath "$game" \
  -executeMethod PixelMind.Bridge.Editor.PixelMindBuild.MacOS -logFile "$log" || { grep -E "error CS|Error" "$log" | head; exit 1; }
# The game reads and writes its data relative to the folder holding the .app.
mkdir -p "$game/Builds/Assets" && rsync -a --exclude '*.meta' "$game/Assets/Data" "$game/Builds/Assets/"
echo "done: $game/Builds/GemMatch.app  ->  pixelmind run profiles/gemmatch3.yaml"
