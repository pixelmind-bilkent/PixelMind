# Clone, patch and build Gem-Match3 with the PixelMind Bridge on Windows. The game stays outside this repo.
#   powershell -ExecutionPolicy Bypass -File scripts\setup_gemmatch3.ps1     # -> %USERPROFILE%\Developer\GemMatch3\Builds\GemMatch.exe
# Env: GEMMATCH3_DIR (default %USERPROFILE%\Developer\GemMatch3), UNITY (default Unity 6000.0.32f1 from Unity Hub).
# Needs Unity 6000.0.x with "Windows Build Support (Mono)", git and python on the PATH.
# First run imports the whole project: 10-20 minutes.
$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
$game = if ($env:GEMMATCH3_DIR) { $env:GEMMATCH3_DIR } else { Join-Path $env:USERPROFILE "Developer\GemMatch3" }
$unity = if ($env:UNITY) { $env:UNITY } else { "C:\Program Files\Unity\Hub\Editor\6000.0.32f1\Editor\Unity.exe" }
if ($game.StartsWith($repo)) { throw "keep the game outside the PixelMind repo (license)" }
if (-not (Test-Path $unity)) { throw "Unity not found at $unity (set UNITY=...)" }
if (-not (Test-Path (Join-Path $game ".git"))) { git clone --depth 1 https://github.com/Rimaethon/Gem-Match3.git $game }
python (Join-Path $repo "unity\games\gemmatch3\patch_game.py") $game (Join-Path $repo "unity\PixelMindBridge")
$builds = Join-Path $game "Builds"
New-Item -ItemType Directory -Force -Path $builds | Out-Null
$log = Join-Path $builds "build.log"
Write-Host "building (log: $log)"
$run = Start-Process -FilePath $unity -Wait -PassThru -ArgumentList @(
    "-batchmode", "-nographics", "-quit", "-projectPath", "`"$game`"",
    "-executeMethod", "PixelMind.Bridge.Editor.PixelMindBuild.Windows", "-logFile", "`"$log`"")
if ($run.ExitCode -ne 0) { Select-String -Path $log -Pattern "error CS|Error" | Select-Object -First 10; throw "build failed" }
# The game reads and writes its data relative to the folder holding the .exe.
$data = Join-Path $builds "Assets\Data"
New-Item -ItemType Directory -Force -Path $data | Out-Null
Copy-Item -Path (Join-Path $game "Assets\Data\*") -Destination $data -Recurse -Force -Exclude "*.meta"
Write-Host "done: $builds\GemMatch.exe  ->  pixelmind run profiles\gemmatch3.yaml"
