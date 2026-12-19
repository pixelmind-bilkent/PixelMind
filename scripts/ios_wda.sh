#!/usr/bin/env bash
# Build WebDriverAgent onto the connected iPhone, start it, and forward port 8100 over USB.
# One-time setup (Xcode, Apple ID, Developer Mode) is in docs/ios-setup.md.
#
#   PIXELMIND_TEAM_ID=ABCDE12345 scripts/ios_wda.sh
#
# Leave it running while you test; Ctrl+C stops WDA and the port forward.
# The full xcodebuild output goes to $WDA_DIR/last-run.log.
set -euo pipefail

TEAM="${PIXELMIND_TEAM_ID:?Set PIXELMIND_TEAM_ID to your Apple team id (docs/ios-setup.md, step 4)}"
WDA_DIR="${WDA_DIR:-$HOME/Developer/WebDriverAgent}"
BUNDLE="com.pixelmind.$(whoami | tr -cd 'a-z0-9').WebDriverAgentRunner"   # must be unique per Apple ID

# Use Xcode without `sudo xcode-select`: DEVELOPER_DIR picks it for this script only.
if ! xcodebuild -version >/dev/null 2>&1; then
  [ -d /Applications/Xcode.app ] || { echo "Install Xcode from the App Store first."; exit 1; }
  export DEVELOPER_DIR=/Applications/Xcode.app/Contents/Developer
fi
xcodebuild -version | head -1
command -v iproxy >/dev/null || { echo "Missing iproxy: brew install libimobiledevice"; exit 1; }

UDID="$(idevice_id -l | head -1)"
[ -n "$UDID" ] || { echo "No iPhone found. Plug it in, unlock it and tap Trust."; exit 1; }

if [ ! -d "$WDA_DIR" ]; then
  git clone --depth 1 https://github.com/appium/WebDriverAgent.git "$WDA_DIR"
fi

echo "iPhone $UDID -> WebDriverAgent ($BUNDLE)"
iproxy 8100 8100 -u "$UDID" >/dev/null 2>&1 &
PROXY=$!
trap 'kill $PROXY 2>/dev/null || true' EXIT

# `test` builds, installs and runs the WDA test host; it keeps running until Ctrl+C.
xcodebuild -project "$WDA_DIR/WebDriverAgent.xcodeproj" -scheme WebDriverAgentRunner \
  -destination "id=$UDID" -allowProvisioningUpdates \
  DEVELOPMENT_TEAM="$TEAM" CODE_SIGN_STYLE=Automatic PRODUCT_BUNDLE_IDENTIFIER="$BUNDLE" \
  test 2>&1 | tee "$WDA_DIR/last-run.log" | grep --line-buffered -E "ServerURLHere|error:|Testing failed|Signing|BUILD|trust|Trust" \
  | sed -u 's/.*ServerURLHere->\(.*\)<-ServerURLHere.*/WebDriverAgent is up: \1 (forwarded to http:\/\/127.0.0.1:8100)/'
