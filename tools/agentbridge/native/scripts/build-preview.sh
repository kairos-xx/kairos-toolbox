#!/bin/bash
# Builds the synthetic preview as a local app bundle. Nothing is installed or launched.
set -euo pipefail
cd "$(dirname "$0")/.."
if [ "$(uname -s)" != Darwin ]; then
  echo 'macOS is required.' >&2; exit 1
fi
DEST="${1:-.dist/AgentBridge Review Preview.app}"
if [ -e "$DEST" ]; then echo 'Refusing to overwrite an existing app.' >&2; exit 1; fi
swift build -c release --product ReviewPreview
mkdir -p "$(dirname "$DEST")"
STAGE="$(mktemp -d "$(dirname "$DEST")/.preview-stage.XXXXXX")"
trap 'rm -rf -- "$STAGE"' EXIT
mkdir -p "$STAGE/Contents/MacOS"
cp .build/release/ReviewPreview "$STAGE/Contents/MacOS/ReviewPreview"
cat > "$STAGE/Contents/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleName</key><string>AgentBridge Review Preview</string>
<key>CFBundleDisplayName</key><string>AgentBridge Review Preview</string>
<key>CFBundleExecutable</key><string>ReviewPreview</string>
<key>CFBundleIdentifier</key><string>com.kairos.agentbridge.review-preview</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleShortVersionString</key><string>0.1.0</string>
<key>CFBundleVersion</key><string>1</string>
<key>LSMinimumSystemVersion</key><string>14.0</string>
<key>NSHighResolutionCapable</key><true/>
</dict></plist>
PLIST
codesign --force --sign - "$STAGE"
codesign --verify --strict "$STAGE"
chmod 755 "$STAGE"
mv "$STAGE" "$DEST"
trap - EXIT
echo "$DEST"
