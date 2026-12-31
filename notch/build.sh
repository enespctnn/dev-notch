#!/bin/zsh
# ./build.sh            builds ~/Applications/Dev Notch.app for this Mac and (re)starts its launchd job (label from
#                       DEV_NOTCH_LABEL, set in the untracked notch/local.env; app.devnotch.notch by default).
#                       It loads poll-control.html from this folder's parent at launch: page edits need only a restart.
# ./build.sh --release  builds the download: dist/Dev Notch.app with the page and scripts inside, no personal settings,
#                       zipped as dist/Dev-Notch-<version>.zip. Nothing is installed or started.
set -e
HERE="${0:A:h}"; ROOT="${HERE:h}" # resolved before the cd, since $0 may be relative
cd "$HERE"
[[ -f local.env ]] && source local.env # this Mac's own launchd label, kept out of the repo
xml() { local s="${1//&/&amp;}"; print -r -- "${s//</&lt;}"; } # a folder may have & or < in its name
RELEASE=0; [[ "$1" == "--release" ]] && RELEASE=1
VERSION=$(cat "$ROOT/VERSION" 2>/dev/null || echo 1.0)
if (( RELEASE )); then
  APP="$ROOT/dist/Dev Notch.app"; BUNDLE_ID=app.devnotch; LABEL=app.devnotch.notch
  rm -rf "$ROOT/dist"
else
  APP="$HOME/Applications/Dev Notch.app"; BUNDLE_ID=${DEV_NOTCH_LABEL:-app.devnotch.notch}; LABEL=$BUNDLE_ID
  PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"; mkdir -p "$HOME/Library/LaunchAgents" # a new Mac has no such folder
fi
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources" "$HOME/Library/Application Support/dev-notch" # dev-notch holds the single-instance lock

if (( RELEASE )); then # one binary for Apple silicon and Intel
  T=$(mktemp -d)
  swiftc -O -swift-version 5 -target arm64-apple-macos13 PollNotch.swift -o "$T/arm64"
  swiftc -O -swift-version 5 -target x86_64-apple-macos13 PollNotch.swift -o "$T/x86_64"
  lipo -create "$T/arm64" "$T/x86_64" -output "$APP/Contents/MacOS/DevNotch"
else
  swiftc -O -swift-version 5 PollNotch.swift -o "$APP/Contents/MacOS/DevNotch"
fi

# app icon: draw at 1024, scale into an iconset, pack as icns
ICONSET=$(mktemp -d)/AppIcon.iconset; mkdir -p "$ICONSET"
swift icon.swift "$ICONSET/full.png"
for sz in 16 32 128 256 512; do
  sips -z $sz $sz "$ICONSET/full.png" --out "$ICONSET/icon_${sz}x${sz}.png" >/dev/null
  sips -z $((sz*2)) $((sz*2)) "$ICONSET/full.png" --out "$ICONSET/icon_${sz}x${sz}@2x.png" >/dev/null
done
rm "$ICONSET/full.png"
iconutil -c icns "$ICONSET" -o "$APP/Contents/Resources/AppIcon.icns"
# With the Dark icon style macOS 26+ turns an icns' yellow tile black. AppIcon.icon has its own dark version, but only Xcode's
# actool compiles it: without Xcode the app has the icns alone.
CAR=$(mktemp -d); ICON_NAME=""; rm -f "$APP/Contents/Resources/Assets.car"
if xcrun actool AppIcon.icon --compile "$CAR" --app-icon AppIcon --output-partial-info-plist "$CAR/p.plist" --platform macosx --minimum-deployment-target 13.0 --target-device mac >/dev/null 2>&1 && [[ -f "$CAR/Assets.car" ]]; then
  cp "$CAR/Assets.car" "$APP/Contents/Resources/"; ICON_NAME="<key>CFBundleIconName</key><string>AppIcon</string>"
else
  echo "No Xcode: the icon's tile turns black with macOS's Dark icon style"
fi
cp shim.js "$APP/Contents/Resources/shim.js"
cp vendor/xterm.js vendor/xterm.css vendor/xterm-LICENSE "$APP/Contents/Resources/" # the Terminal tab loads these when it opens

EXTRA=""
if (( RELEASE )); then
  # the download carries its own page and scripts; personal settings live in config.json on each Mac, not here
  cp "$ROOT/poll-control.html" "$APP/Contents/Resources/index.html"
  mkdir -p "$APP/Contents/Resources/bin"
  cp "$ROOT"/scripts/{tg-cleanup.py,claude-review.py,spotify-library.py,claude-sessions.py,clear-sessions.py,claude-skills.py,card-flow.py,sentry-issues.py,openseo-audit.py,slack-todos.py,automerge.py,notchdb.py,calendar-brief.py,google-calendar.py,now-playing.py} "$APP/Contents/Resources/bin/"
  chmod +x "$APP/Contents/Resources/bin/"*.py
  cp -R "$ROOT/skills" "$APP/Contents/Resources/skills" # card-flow links skills/card-fix into ~/.claude/skills
  EXTRA="<key>DevNotchLabel</key><string>$LABEL</string>"
else
  # the dev build has no page of its own: remember the source page, so a copy opened from Finder still loads it
  EXTRA="<key>DevNotchPage</key><string>$(xml "$ROOT")/poll-control.html</string>"
fi
cat > "$APP/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>CFBundleIdentifier</key><string>$BUNDLE_ID</string>
  <key>CFBundleName</key><string>Dev Notch</string>
  <key>CFBundleDisplayName</key><string>Dev Notch</string>
  <key>CFBundleIconFile</key><string>AppIcon</string>
  $ICON_NAME
  <key>NSAppleEventsUsageDescription</key><string>Dev Notch controls Spotify, shows the browser tab that is playing and opens Claude Code sessions in Terminal.</string>
  <key>NSCalendarsFullAccessUsageDescription</key><string>Dev Notch shows your meetings in the notch and on its Calendar tab. It only reads them.</string>
  <key>NSCalendarsUsageDescription</key><string>Dev Notch shows your meetings in the notch and on its Calendar tab. It only reads them.</string>
  <key>CFBundleExecutable</key><string>DevNotch</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>$VERSION</string>
  <key>CFBundleVersion</key><string>$VERSION</string>
  <key>LSMinimumSystemVersion</key><string>13.0</string>
  <key>LSUIElement</key><true/>
  $EXTRA
</dict></plist>
EOF
codesign --force --deep --sign - "$APP" >/dev/null

if (( RELEASE )); then
  ditto -c -k --keepParent "$APP" "$ROOT/dist/Dev-Notch-$VERSION.zip"
  echo "Built $ROOT/dist/Dev-Notch-$VERSION.zip"
  exit 0
fi

# keep the Settings tab's "Open at login" choice across rebuilds
RUN_AT_LOAD=true
[[ -f "$PLIST" ]] && RUN_AT_LOAD=$(plutil -extract RunAtLoad raw "$PLIST" 2>/dev/null || echo true)
KEEP=""; [[ $RUN_AT_LOAD == true ]] && KEEP="<key>KeepAlive</key><dict><key>SuccessfulExit</key><false/></dict>" # it implies RunAtLoad, so not with Open at login off
cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array><string>$(xml "$APP")/Contents/MacOS/DevNotch</string><string>$(xml "$ROOT")/poll-control.html</string></array>
  <key>RunAtLoad</key><$RUN_AT_LOAD/>
  $KEEP
  <key>ProcessType</key><string>Interactive</string>
  <key>StandardErrorPath</key><string>$HOME/Library/Logs/dev-notch.log</string>
</dict></plist>
EOF
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
for _ in {1..50}; do launchctl print "gui/$(id -u)/$LABEL" >/dev/null 2>&1 || break; sleep .2; done # bootout returns before the old copy has quit, and bootstrap fails until then
launchctl bootstrap "gui/$(id -u)" "$PLIST"
launchctl kickstart "gui/$(id -u)/$LABEL" # starts it now even when it is off at login
touch "$APP" # macOS keeps showing the old icon while the folder's date is the same
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f "$APP"
echo "Dev Notch built and started"
