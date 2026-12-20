"""Prepare a local clone of Gem-Match3 (github.com/Rimaethon/Gem-Match3) for PixelMind.

Gem-Match3 is CC BY-NC-ND 4.0: we never publish the game or a modified copy. This script changes each
teammate's own local clone; only this script and our adapter live in the PixelMind repo.

Changes (each is idempotent, so the script can run twice):
  1. Packages/manifest.json: drop com.unity.feature.2d (its pixel-perfect package does not compile on Unity 6),
     keep its other 2D packages, add the PixelMind Bridge as a local package.
  2. Two scripts call editor-only APIs outside #if UNITY_EDITOR, which blocks a player build: guard them.
  3. Levels come from a private S3 bucket (Access Denied since 2025): without a level file the game now plays
     levels from its own RandomLevelGenerator instead of greying out the level button.
  4. Copy our board adapter (GemMatch3Board.cs) and our injected bugs (PixelMindBugs.cs) into
     Assets/PixelMindAdapter. The bugs do nothing unless the environment variable PIXELMIND_BUGS names them.

Usage: python patch_game.py <path to the Gem-Match3 clone> <path to PixelMind/unity/PixelMindBridge>
"""

from __future__ import annotations

import collections
import json
import shutil
import sys
from pathlib import Path


def read(path: Path) -> str:
    return path.read_text(encoding="utf-8-sig")


def write(path: Path, text: str) -> None:
    bom = path.read_bytes().startswith(b"\xef\xbb\xbf")  # keep the file as Unity/Rider saved it
    path.write_text(text, encoding="utf-8-sig" if bom else "utf-8")


def replace_once(path: Path, old: str, new: str) -> None:
    text = read(path)
    if new in text:
        return
    if text.count(old) != 1:
        sys.exit(f"{path}: expected the original code once, found it {text.count(old)} times; the game changed?")
    write(path, text.replace(old, new))


def patch_manifest(game: Path, bridge: Path) -> None:
    manifest = game / "Packages" / "manifest.json"
    m = json.loads(manifest.read_text(), object_pairs_hook=collections.OrderedDict)
    deps = m["dependencies"]
    if deps.pop("com.unity.feature.2d", None) is not None:
        # The members of the 2D feature for Unity 6000.0, minus pixel-perfect.
        for name, version in {
            "com.unity.2d.animation": "10.1.4", "com.unity.2d.psdimporter": "9.0.3", "com.unity.2d.sprite": "1.0.0",
            "com.unity.2d.spriteshape": "10.0.7", "com.unity.2d.tilemap": "1.0.0", "com.unity.2d.aseprite": "1.1.7",
        }.items():
            deps.setdefault(name, version)
    deps["com.pixelmind.bridge"] = f"file:{bridge.resolve()}"
    m["dependencies"] = collections.OrderedDict(sorted(deps.items()))
    manifest.write_text(json.dumps(m, indent=2) + "\n")


def patch_scripts(game: Path) -> None:
    s = game / "Assets" / "_Scripts"
    for f in (s / "Utility" / "LevelCreator.cs", s / "Data Classes" / "BoardSpriteSaveData.cs"):
        replace_once(f, "using UnityEditor;\n", "#if UNITY_EDITOR\nusing UnityEditor;\n#endif\n")
    replace_once(
        s / "Utility" / "LevelCreator.cs",
        '                AssetDatabase.CreateAsset(itemTileDataSO, tilePath +subPath+ itemData.ItemPrefab.name + ".asset");',
        '#if UNITY_EDITOR\n                AssetDatabase.CreateAsset(itemTileDataSO, tilePath +subPath+ itemData.ItemPrefab.name'
        ' + ".asset");\n#endif',
    )
    draw = "            EditorGUI.DrawRect(rect, value == CellType.SPAWNER   ? Color.green\n"
    f = s / "Data Classes" / "BoardSpriteSaveData.cs"
    text = read(f)
    if "#if UNITY_EDITOR\n" + draw not in text:
        start = text.index(draw)
        end = text.index(": Color.gray);", start) + len(": Color.gray);")
        text = text[:start] + "#if UNITY_EDITOR\n" + text[start:end] + "\n#endif" + text[end:]
        write(f, text)

    save = s / "Managers" / "SaveManager.cs"
    replace_once(
        save,
        "        else\n        {\n            _hasNewLevel = false;\n        }\n        _isDataInitialized = true;",
        "        else\n        {\n            // PixelMind: the level files live in a private S3 bucket; without them, play generated levels.\n"
        "            _hasNewLevel = true;\n            _currentLevelData = null;\n        }\n        _isDataInitialized = true;",
    )
    replace_once(save, "        return _currentLevelData.GoalSaveData.GoalIDs;",
                 "        return _currentLevelData?.GoalSaveData.GoalIDs ?? new int[0];")
    replace_once(save, "        return _currentLevelData.GoalSaveData.GoalAmounts;",
                 "        return _currentLevelData?.GoalSaveData.GoalAmounts ?? new int[0];")
    replace_once(
        s / "Managers" / "LevelManager.cs",
        "            if(shouldGenerateRandomLevel)\n",
        "            if(shouldGenerateRandomLevel || _levelData == null)  // PixelMind: no level file -> generated level\n",
    )


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    game, bridge = Path(sys.argv[1]).expanduser(), Path(sys.argv[2]).expanduser()
    if not (game / "Assets" / "_Scripts").is_dir() or not (bridge / "package.json").is_file():
        sys.exit("give the Gem-Match3 clone and the PixelMindBridge package folder")
    patch_manifest(game, bridge)
    patch_scripts(game)
    adapter = game / "Assets" / "PixelMindAdapter"
    adapter.mkdir(exist_ok=True)
    for ours in ("GemMatch3Board.cs", "PixelMindBugs.cs"):  # the bugs sleep unless PIXELMIND_BUGS names them
        shutil.copy(Path(__file__).with_name(ours), adapter / ours)
    print(f"patched {game}")


if __name__ == "__main__":
    main()
