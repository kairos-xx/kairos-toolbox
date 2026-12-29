#!/bin/bash
# Explicit local build only. No installation, image fetching, VM launch or global changes.
set -euo pipefail
cd "$(dirname "$0")/.."
if [ "$(uname -m)" != arm64 ] || [ "$(uname -s)" != Darwin ]; then
  echo 'Apple Silicon macOS is required.' >&2; exit 1
fi
DEST="${1:-.dist/Lorybird.app}"
if [ -e "$DEST" ]; then echo 'Refusing to overwrite an existing app.' >&2; exit 1; fi
swift build -c release --jobs 2
mkdir -p "$(dirname "$DEST")"
STAGE="$(mktemp -d "$(dirname "$DEST")/.lorybird-stage.XXXXXX")"
trap 'rm -rf -- "$STAGE"' EXIT
mkdir -p "$STAGE/Contents/MacOS" "$STAGE/Contents/Resources"
cp .build/release/Lorybird "$STAGE/Contents/MacOS/Lorybird"
cp .build/release/LorybirdGuest "$STAGE/Contents/Resources/LorybirdGuest"
cp -R provision "$STAGE/Contents/Resources/Provision"
cp Resources/Lorybird.icns Resources/LorybirdMenu.png Resources/AgentInstructions.md "$STAGE/Contents/Resources/"

cat > "$STAGE/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>Lorybird</string>
<key>CFBundleDisplayName</key><string>Lorybird</string>
<key>CFBundleIconFile</key><string>Lorybird.icns</string>
<key>CFBundleExecutable</key><string>Lorybird</string>
<key>CFBundleIdentifier</key><string>com.kairos.lorybird</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>0.1.0</string>
<key>CFBundleVersion</key><string>1</string>
<key>LSMinimumSystemVersion</key><string>14.0</string>
<key>LSUIElement</key><true/>

<key>NSHighResolutionCapable</key><true/>
</dict></plist>
PLIST
codesign --force --sign - "$STAGE/Contents/Resources/LorybirdGuest"
codesign --force --sign - --entitlements Lorybird.entitlements "$STAGE"
codesign --verify --strict "$STAGE"
# Same-volume atomic rename of our newly created bundle; never replace existing app.
if [ -e "$DEST" ]; then echo 'Output appeared during build; refusing replacement.' >&2; exit 1; fi
mv -n "$STAGE" "$DEST"
if [ -d "$STAGE" ]; then echo 'Output collision; not installed.' >&2; exit 1; fi
printf 'Built and signed %s\n' "$DEST"
