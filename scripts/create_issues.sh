#!/usr/bin/env bash
# Creates the WP labels and the first-week issues from docs/roadmap.md on GitHub.
# Run once, after the team agrees on owners:  bash scripts/create_issues.sh
# Assign people afterwards in the GitHub UI (or add --assignee <login> below).
set -euo pipefail
REPO=pixelmind-bilkent/PixelMind

label() { gh label create "$1" --repo "$REPO" --color "$2" --description "$3" --force; }
label wp1 1f6feb "Agent core & decision layers"
label wp2 8250df "Perception"
label wp3 bf8700 "Device & oracles"
label wp4 1a7f37 "Test games & BugLab"
label wp5 cf222e "CI, reporting & evaluation"

issue() { gh issue create --repo "$REPO" --label "$1" --title "$2" --body "$3"; }

issue wp1 "Run the hierarchical agent with Jev + Qwen-VL on the fake game" \
"Get an OpenRouter key, put it in .env, run profiles/fakegame.yaml with strategy: hierarchical. Check escalation rate and cost in summary.json."
issue wp1 "Log Jev confidence vs. correctness (RQ3 groundwork)" \
"Store fast-layer probabilities per step and whether the VLM agreed, so we can tune confidence_threshold."
issue wp2 "Collect and label ~200 screenshots from the test games" \
"Boxes for tappable elements. Use Grounding DINO to pre-label, fix by hand."
issue wp2 "Benchmark element detectors" \
"Contour detector vs. OmniParser icon_detect_v3 (MIT) vs. Grounding DINO: recall and ms/frame on CPU. No Ultralytics (AGPL)."
issue wp3 "Android emulator + adb setup guide" \
"One machine with emulator (arm64 image on Apple Silicon). Document steps in docs/setup-android.md. Run profiles/android-example.yaml on any APK."
issue wp3 "Performance oracle (FR-17)" \
"Memory from dumpsys meminfo, frame times from SurfaceFlinger; thresholds in the profile."
issue wp4 "Build match3-unity as an Android APK" \
"https://github.com/iamehmetozdemir/match3-unity (MIT, Unity 6). Publish the APK as a GitHub release asset."
issue wp4 "BugLab Unity package: crash, freeze, missing texture, soft lock, invariant toggles" \
"One script + config file to switch each injected bug on. Write the ground-truth list next to each build."
issue wp5 "Make the CI workflow green on the first PR" \
".github/workflows/ci.yml: ruff + pytest + fake-game run, uploads runs/ as an artifact."
issue wp5 "Dashboard prototype from runs/*/summary.json" \
"Static page: findings, screen coverage, escalation rate, cost per run (FR-22). Link it from the project website."
