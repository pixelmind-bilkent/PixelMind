# Testing a game on an iPhone

PixelMind drives an iPhone through WebDriverAgent (WDA), the open-source XCTest server Appium uses.
WDA has to be built and signed with Xcode, so this needs a Mac with Xcode and a free Apple ID.
Android needs none of this (see `profiles/royalmatch.yaml`).

## One-time setup

1. **Free ~30 GB, then install Xcode** from the App Store. Open it once and accept the license.
   The iOS simulator runtimes are not needed; skip them.
2. **Point the command line at Xcode** and install the USB tools:
   ```bash
   sudo xcode-select -s /Applications/Xcode.app
   brew install libimobiledevice
   ```
3. **Sign in with your Apple ID** in Xcode → Settings → Accounts. A free account is enough;
   its signing certificate lasts 7 days, after which you run `scripts/ios_wda.sh` again.
4. **Find your team id.** In Xcode → Settings → Accounts, select the account; the team id is
   the 10-character code next to "(Personal Team)". Or:
   ```bash
   security find-certificate -c "Apple Development" -p | openssl x509 -noout -subject
   ```
   and take the `OU=` value.
5. **On the iPhone:** connect it with a cable, unlock it and tap **Trust**. Then turn on
   Settings → Privacy & Security → **Developer Mode** (it only appears after the phone has been
   connected to Xcode once) and restart when asked. Set Settings → Display → Auto-Lock to **Never**
   while testing.

## Every test session

```bash
PIXELMIND_TEAM_ID=ABCDE12345 scripts/ios_wda.sh
```

The first time, the build stops with an "untrusted developer" error: on the iPhone open
Settings → General → VPN & Device Management, trust your Apple ID, and run the script again.
When it prints `WebDriverAgent is up`, leave it running and in another terminal:

```bash
pixelmind ui        # pick "Royal Match (iPhone)" and press Start test
```

Check the game's bundle id with `curl -s localhost:8100/wda/activeAppInfo` while it is open,
and put it in `device.package` of the profile if it differs.

## What is different from Android

- iOS has no Back key. `back()` is the left-edge swipe; in a Unity game it usually does nothing.
- There is no logcat. A crash is detected when the game's process is gone; ANR-style freezes are
  caught by the freeze oracle from the screen alone.
- Screenshots are in pixels, taps in points. The driver converts using the screen scale.
