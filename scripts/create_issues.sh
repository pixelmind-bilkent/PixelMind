#!/usr/bin/env bash
# Puts the project plan on GitHub: one issue per task of the roadmap (T0.2 ... T3.9), with a work package
# label, a phase label, a milestone and an owner. Running it again is safe, it skips titles that exist.
#
#   bash scripts/create_issues.sh issues     labels, milestones and the issues
#   bash scripts/create_issues.sh board      a GitHub Projects board with every issue on it
#   bash scripts/create_issues.sh protect    main takes only pull requests with one review and green CI
#
# Needs the GitHub CLI: brew install gh && gh auth login. The board also needs: gh auth refresh -s project
# Owners: set the GitHub logins before the run, for example  DENIZ=login1 EDA=login2 bash scripts/...
# An empty login leaves that issue without an owner. Assign it later in the browser.
set -euo pipefail
REPO=pixelmind-bilkent/PixelMind
ORG=${REPO%/*}
DENIZ=${DENIZ:-} EDA=${EDA:-} ERENALP=${ERENALP:-} KEREM=${KEREM:-} ENGIN=${ENGIN:-}
DEMO="CS491 demo"
FINAL="CS492 final demo"

label() { gh label create "$1" --repo "$REPO" --color "$2" --description "$3" --force >/dev/null; }

milestone() {  # title, description, due date (optional)
  gh api "repos/$REPO/milestones?state=all" --jq '.[].title' | grep -Fxq "$1" && return 0
  gh api "repos/$REPO/milestones" -f title="$1" -f description="$2" ${3:+-f due_on="$3"} >/dev/null
}

issue() {  # task id, title, wp label, phase (0-3), owners (logins separated by commas), body
  local title="$1 $2" who stone=$DEMO
  if grep -Fxq "$title" <<<"$EXISTING"; then echo "exists   $title"; return 0; fi
  who=$(tr ',' '\n' <<<"$5" | grep -v '^$' | paste -sd, - || true)
  [ "$4" = 3 ] && stone=$FINAL
  gh issue create --repo "$REPO" --title "$title" --label "$3" --label "phase-$4" --milestone "$stone" \
    ${who:+--assignee "$who"} --body "$6" >/dev/null
  echo "created  $title"
}

issues() {
  label wp1 1f6feb "Agent core, decision layers, integration"
  label wp2 8250df "Test cases from code, vision benchmark"
  label wp3 bf8700 "PixelMind Bridge and oracles"
  label wp4 1a7f37 "Test game, adapter, injected bugs"
  label wp5 cf222e "Console, reporting, CI, benchmark"
  label team 6e7781 "Every member takes part"
  label phase-0 ededed "Get everyone running"
  label phase-1 ededed "Work for the CS491 demo"
  label phase-2 ededed "Demo practice and demo day"
  label phase-3 ededed "CS492"
  milestone "$DEMO" "First prototype shown in the CS491 demo" "2026-12-23T12:00:00Z"
  milestone "$FINAL" "All parts work together. Evaluation, Final Report and final demo"
  EXISTING=$(gh issue list --repo "$REPO" --state all --limit 500 --json title --jq '.[].title')
  local all="$DENIZ,$EDA,$ERENALP,$KEREM,$ENGIN"

  # ---- phase 0, get everyone running ----------------------------------------------------------------------
  issue T0.2 "Python setup on every laptop" team 0 "$all" \
'Clone the repo, create the environment and install the project as the README says. Run `pytest -q`, `ruff check src tests` and `pixelmind demo`.

Done when all three commands pass on your laptop and you posted a screenshot of the report in the team chat.'
  issue T0.3 "OpenRouter key and one run with the models" team 0 "$all" \
'Get the key from Deniz in a private message and put it in `.env`. This file stays out of git. Run `pixelmind demo` once with the hierarchical strategy.

Done when the run prints a cost and an escalation rate.'
  issue T0.4 "Unity and the Gem-Match3 test game" team 0 "$KEREM,$ERENALP,$DENIZ" \
'Install Unity 6000.0.x with build support for your system. Run `scripts/setup_gemmatch3.sh`. It clones the game outside this repo, patches it and builds it. Then run `pixelmind run profiles/gemmatch3.yaml --strategy heuristic --steps 80`.

Done when the run folder has at least 5 screens and at least 5 swaps in `actions.jsonl`.'
  issue T0.5 "Windows and Linux build of the test game" wp3 0 "$ERENALP" \
'Add a Windows build method next to the macOS one in `Editor/PixelMindBuild.cs`. Make the setup script choose the target by operating system. Check that `UnityBridgeDevice` starts an `.exe` with the same arguments.

Done when a teammate on Windows finishes T0.4.'
  issue T0.6 "Issues, project board and branch protection" wp5 0 "$ENGIN" \
'Create one issue per roadmap task with `scripts/create_issues.sh`. Open a GitHub Projects board for them. Protect `main` so that it takes only pull requests with one review and green CI. Add our supervisor to the organization.

Done when the board link is in the team chat.'

  # ---- phase 1, work for the demo -------------------------------------------------------------------------
  issue T1.1 "Injected bugs for Gem-Match3" wp4 1 "$KEREM" \
'Write `unity/games/gemmatch3/PixelMindBugs.cs`. It reads the list of bugs from the `PIXELMIND_BUGS` environment variable and does nothing when the list is empty. Planned bugs are a crash in settings, a freeze in the fortune wheel, a soft lock at the end of a level, a missing texture, free coins and a wrong move counter. Add `profiles/gemmatch3-bugs.yaml` with the bugs and the invariants.

Done when each bug can be triggered by hand and a clean build gives 0 findings in an 80 step run.'
  issue T1.2 "Ground truth file for the injected bugs" wp4 1 "$KEREM" \
'Write `docs/gemmatch3-bugs.md`. For each bug it gives the id, how to trigger it by hand, the oracle that should catch it and the expected severity. The benchmark takes its ground truth from this list.

Done when the file matches the code of T1.1.'
  issue T1.3 "Rendering oracle without false alarms" wp3 1 "$ERENALP" \
'The oracle reports pink gem art as a missing texture. Report a finding only for a solid block of placeholder colour that is roughly a rectangle. Keep the blank screen check. Add tests for a magenta square, for scattered magenta pixels and for the fake game.

Done when a clean Gem-Match3 run has 0 rendering findings and `pixelmind demo` still finds 5 of 5 bugs.'
  issue T1.4 "Freeze oracle from the Bridge" wp3 1 "$ERENALP" \
'For a Unity game, use the frame counter of the Bridge `ping` and the `frozen` reply instead of comparing frames. This adds a field to `Observation`, so WP1 and WP5 review the pull request. Add a freeze bug to `tests/fake_bridge.py`.

Done when a test with the fake Bridge passes and the freeze bug of T1.1 is caught on the real game.'
  issue T1.5 "Crash findings with the stack line" wp3 1 "$ERENALP" \
'Put the crash line and its first stack frame into the log excerpt of the finding. Merge crashes that have the same message.

Done when the report of a run with the settings crash shows the exception text and the frame.'
  issue T1.6 "Level loop on Gem-Match3" wp1 1 "$DENIZ" \
'Recognise the win and lose panels from the Bridge screens. Leave them through the exit that costs nothing. The agent does not press the button that buys extra moves with coins. Add a unit test for this.

Done when a 200 step run plays at least 2 levels and the coins do not go down because of the agent.'
  issue T1.7 "Hierarchical decisions on the Bridge" wp1 1 "$DENIZ" \
'Give Jev the Bridge labels and counters in its prompt. Give Qwen-VL the Bridge screenshot. Tune the stuck threshold.

Done when a 200 step run on Gem-Match3 costs less than $0.05, the escalation rate is between 5% and 30% and `actions.jsonl` has the layer of every step.'
  issue T1.8 "Counters from the Bridge state" wp1 1 "$DENIZ" \
'The reflected state has hundreds of values. Add a profile option that names the few values that become counters. The Bridge also has to report one level of nested objects, so plan this with WP3.

Done when coins, hearts, stars and moves left are correct on screen and in the report.'
  issue T1.9 "Read the game code for buttons, events and counters" wp2 1 "$EDA" \
'Scan the C# files of a Unity project without a compiler. Find buttons and their handlers, events with their producers and consumers, currency changes and scene loads. Test it on a small C# sample that we wrote ourselves.

Done when the scan of Gem-Match3 lists at least 20 buttons and the event table.'
  issue T1.10 "Test cases from the game model with an LLM" wp2 1 "$EDA" \
'Send the compact model of the game to a cheap model and ask for test cases in the format of `docs/testcase.schema.json`. Check every case before it is saved.

Done when there are 10 to 20 valid cases for Gem-Match3 for less than $0.02.'
  issue T1.11 "Run the test cases through the Bridge" wp2 1 "$EDA" \
'Run each case on the game through `UnityBridgeDevice` and check what it expects against the screen, the state and the logs. Write the results as JSON and as JUnit, one test per case.

Done when at least 80% of the cases pass on the clean build and the settings case fails with the crash message when that bug is on.'
  issue T1.12 "Console shows what the Bridge reports" wp5 1 "$ENGIN" \
'In the web console, show the buttons that the game reports, the board as a grid, the counters and the decision layer of every step. The profile list shows the Gem-Match3 profiles.

Done when a whole demo run is started and followed from the console only.'
  issue T1.13 "Benchmark on the Unity test game" wp5 1 "$ENGIN" \
'Add `pixelmind bench-unity`. For each injected bug alone and for the clean build, it runs PixelMind and a random baseline with several seeds. It writes recall, false alarms, steps to the first detection and cost into a table.

Done when the table exists and its numbers are on the slides with the date.'
  issue T1.14 "Slides and status dashboard for the demo" wp5 1 "$ENGIN" \
'Prepare 2 to 4 slides with the overview, the status dashboard on slide 2, the plan and the architecture. Add backup slides with screenshots. Use only measured numbers and give their dates.

Done when the slides were used in the practice run (T2.1).'
  issue T1.15 "Video of the screen adapter on a released game" wp1 1 "$DENIZ" \
'Record 2 to 3 minutes of the agent playing through screenshots and touch input on our own phone. The phone owner is present and all guards are on. Stop the automation after the recording.

Done when the video is in the team drive and the log shows that nothing was spent.'

  # ---- phase 2, demo --------------------------------------------------------------------------------------
  issue T2.1 "Practice run with a timer" team 2 "$all" \
'Run the whole presentation with a timer at least three times. Record a backup video of the live part.

Done when one run fits into the time and the backup video is in the team drive.'
  issue T2.2 "Code freeze before the demo" team 2 "$all" \
'After the evening of 22 December, merge only fixes for problems that block the demo.'
  issue T2.3 "Prepare the demo computer" wp1 2 "$DENIZ" \
'Build the game, put the key in `.env`, start the console and close other programs. Keep the heuristic strategy ready in case the network fails. Prepare a second computer in the same way.

Done when the demo runs from start to end on both computers.'

  # ---- phase 3, CS492 -------------------------------------------------------------------------------------
  issue T3.1 "Record and replay a human session" wp3 3 "$ERENALP" \
'Let the Bridge record the taps and board moves of a person and play them back as Bridge commands.

Done when a session of one minute is replayed to the same scene and the same counters.'
  issue T3.2 "Second test game" wp4 3 "$KEREM" \
'Add an adapter, a patch script and a profile for a second open source match three game. This shows that the Bridge does not depend on one game.

Done when the agent plays the game and it has at least 3 injected bugs.'
  issue T3.3 "Android build and emulator" wp3 3 "$ERENALP" \
'Build the test game for Android and reach the Bridge through a forwarded port. Use the Android log as a second source for crashes. Before this, make the spending guards apply to this build or remove the store from it.

Done when the agent plays on an emulator.'
  issue T3.4 "Screen adapter against Bridge ground truth" wp2 3 "$EDA" \
'Run the OCR perception on Gem-Match3 screenshots and compare it with what the Bridge reports. Measure the elements found, the text accuracy and the time per frame.

Done when the table is in the Detailed Design Report.'
  issue T3.5 "Planning towards goals" wp1 3 "$DENIZ" \
'Use the test cases and the screen graph to plan a path to a goal such as reaching the shop. Jev chooses among the planned actions.

Done when smoke goals are reached in fewer steps than in exploratory mode, and this is measured.'
  issue T3.6 "PixelMind in a CI pipeline" wp5 3 "$ENGIN" \
'A GitHub Action builds the game with the Bridge, runs the test cases and a 200 step exploration, uploads the report and the JUnit file and writes a comment on the pull request.

Done when a pull request on a private copy of the test game shows the PixelMind comment.'
  issue T3.7 "Input System injection" wp3 3 "$ERENALP" \
'Injected touches freeze the test game and injected mouse events have no effect. Reproduce this in a small scene and find the cause.

Done when taps and swipes work with `PIXELMIND_INPUT=input_system` and the game does not freeze.'
  issue T3.8 "Evaluation for the Final Report" wp5 3 "$all" \
'Measure recall and false alarms against a random baseline on at least 2 games and 10 bugs. Measure the cost against an agent that calls the VLM at every step. Repeat the runs with confidence thresholds from 0.1 to 0.6.

Done when the tables and plots are in the Final Report.'
  issue T3.9 "CS492 reports and CS Fair" team 3 "$all" \
'Write the Detailed Design Report and the Final Report with the user manual. Prepare the poster and the demo for the CS Fair. Take the dates from the course page.'
}

board() {
  local number
  number=$(gh project list --owner "$ORG" --format json --jq '.projects[] | select(.title == "PixelMind") | .number')
  [ -n "$number" ] || number=$(gh project create --owner "$ORG" --title "PixelMind" --format json --jq '.number')
  gh issue list --repo "$REPO" --state all --limit 500 --json url --jq '.[].url' | while read -r url; do
    gh project item-add "$number" --owner "$ORG" --url "$url" >/dev/null
  done
  echo "Board: https://github.com/orgs/$ORG/projects/$number"
  echo "In the browser: add a Review column, and add our supervisor under People in the organization."
}

protect() {
  gh api -X PUT "repos/$REPO/branches/main/protection" --input - >/dev/null <<'JSON'
{"required_status_checks": {"strict": false, "contexts": ["test"]},
 "enforce_admins": false,
 "required_pull_request_reviews": {"required_approving_review_count": 1},
 "restrictions": null}
JSON
  echo "main is protected: pull request, 1 review, CI job 'test'."
}

case "${1:-}" in
  issues | board | protect) "$1" ;;
  *) sed -n '2,11p' "$0"; exit 2 ;;
esac
