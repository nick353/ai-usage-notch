#!/bin/bash
# Build a standalone Universal Binary (Apple Silicon + Intel) macOS app bundle and DMG
# for AI Usage Notch — no Hammerspoon required.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
VERSION="${1:-1.2.0}"
APP_NAME="AI Usage Notch"
BIN_NAME="AIUsageNotch"
BUNDLE_ID="com.nick353.ai-usage-notch"
DIST_DIR="$ROOT/dist"
BUILD_DIR="$DIST_DIR/build"
APP_BUNDLE="$DIST_DIR/${APP_NAME}.app"
DMG_NAME="AI-Usage-Notch-${VERSION}-universal.dmg"
DMG_PATH="$DIST_DIR/$DMG_NAME"

mkdir -p "$BUILD_DIR"
rm -rf "$APP_BUNDLE" "$DMG_PATH"

echo "==> Compiling Universal Binary (arm64 + x86_64)..."
swiftc -O -parse-as-library \
  -target arm64-apple-macosx13.0 \
  "$ROOT/macos/AIUsageNotchApp.swift" \
  -framework AppKit -framework Foundation -framework ServiceManagement \
  -o "$BUILD_DIR/${BIN_NAME}-arm64"

swiftc -O -parse-as-library \
  -target x86_64-apple-macosx13.0 \
  "$ROOT/macos/AIUsageNotchApp.swift" \
  -framework AppKit -framework Foundation -framework ServiceManagement \
  -o "$BUILD_DIR/${BIN_NAME}-x86_64"

mkdir -p "$APP_BUNDLE/Contents/MacOS" "$APP_BUNDLE/Contents/Resources/scripts"
lipo -create \
  "$BUILD_DIR/${BIN_NAME}-arm64" \
  "$BUILD_DIR/${BIN_NAME}-x86_64" \
  -output "$APP_BUNDLE/Contents/MacOS/${BIN_NAME}"
chmod +x "$APP_BUNDLE/Contents/MacOS/${BIN_NAME}"

echo "==> Bundling collector and configuration template..."
cp "$ROOT/scripts/collect.py" "$APP_BUNDLE/Contents/Resources/scripts/collect.py"
chmod +x "$APP_BUNDLE/Contents/Resources/scripts/collect.py"
cp "$ROOT/config.example.json" "$APP_BUNDLE/Contents/Resources/config.example.json"

echo "==> Generating app icon..."
ICONSET="$BUILD_DIR/AppIcon.iconset"
rm -rf "$ICONSET"
mkdir -p "$ICONSET"
python3 - "$ICONSET" <<'PY'
import os, sys, subprocess, math
iconset = sys.argv[1]
try:
    from PIL import Image, ImageDraw
    def render(size, out):
        im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        d = ImageDraw.Draw(im)
        pad = int(size * 0.08)
        rad = int(size * 0.22)
        d.rounded_rectangle([pad, pad, size - pad, size - pad], radius=rad, fill=(14, 15, 20, 255), outline=(48, 52, 66, 255), width=max(1, size // 64))
        cx, cy = size // 2, size // 2
        r = int(size * 0.30)
        w = max(2, int(size * 0.085))
        bbox = [cx - r, cy - r, cx + r, cy + r]
        d.arc(bbox, start=0, end=360, fill=(52, 56, 68, 255), width=w)
        d.arc(bbox, start=-90, end=195, fill=(92, 204, 115, 255), width=w)
        r2 = int(size * 0.16)
        bbox2 = [cx - r2, cy - r2, cx + r2, cy + r2]
        d.arc(bbox2, start=-90, end=140, fill=(97, 173, 250, 255), width=max(2, int(w * 0.75)))
        im.save(out)
    for sz in (16, 32, 128, 256, 512):
        render(sz, os.path.join(iconset, f"icon_{sz}x{sz}.png"))
        render(sz * 2, os.path.join(iconset, f"icon_{sz}x{sz}@2x.png"))
except Exception as e:
    print("Icon fallback:", e)
PY

if [ -f "$ICONSET/icon_512x512@2x.png" ] && command -v iconutil >/dev/null 2>&1; then
  iconutil -c icns "$ICONSET" -o "$APP_BUNDLE/Contents/Resources/AppIcon.icns" || true
fi

cat > "$APP_BUNDLE/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleDevelopmentRegion</key>
  <string>en</string>
  <key>CFBundleExecutable</key>
  <string>${BIN_NAME}</string>
  <key>CFBundleIconFile</key>
  <string>AppIcon</string>
  <key>CFBundleIdentifier</key>
  <string>${BUNDLE_ID}</string>
  <key>CFBundleInfoDictionaryVersion</key>
  <string>6.0</string>
  <key>CFBundleName</key>
  <string>${APP_NAME}</string>
  <key>CFBundleDisplayName</key>
  <string>${APP_NAME}</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleShortVersionString</key>
  <string>${VERSION}</string>
  <key>CFBundleVersion</key>
  <string>${VERSION}</string>
  <key>LSMinimumSystemVersion</key>
  <string>13.0</string>
  <key>LSUIElement</key>
  <true/>
  <key>NSHighResolutionCapable</key>
  <true/>
</dict>
</plist>
EOF

if [ -n "${DEVELOPER_ID_IDENTITY:-}" ]; then
  echo "==> Signing with Developer ID (Hardened Runtime)..."
  codesign --force --deep --options runtime --timestamp --sign "$DEVELOPER_ID_IDENTITY" "$APP_BUNDLE"
else
  echo "==> Ad-hoc code signing (set DEVELOPER_ID_IDENTITY to sign & notarize)..."
  codesign --force --deep --sign - "$APP_BUNDLE"
fi

if [ "${SKIP_DMG:-0}" != "1" ]; then
  echo "==> Creating DMG..."
  STAGE="$BUILD_DIR/dmg-stage"
  rm -rf "$STAGE"
  mkdir -p "$STAGE"
  cp -R "$APP_BUNDLE" "$STAGE/"
  ln -s /Applications "$STAGE/Applications"
  hdiutil create -volname "$APP_NAME" -srcfolder "$STAGE" -ov -format UDZO "$DMG_PATH" >/dev/null
  if [ -n "${DEVELOPER_ID_IDENTITY:-}" ]; then
    codesign --force --timestamp --sign "$DEVELOPER_ID_IDENTITY" "$DMG_PATH"
    if [ -n "${NOTARY_PROFILE:-}" ]; then
      echo "==> Submitting DMG for Apple notarization (profile: $NOTARY_PROFILE)..."
      xcrun notarytool submit "$DMG_PATH" --keychain-profile "$NOTARY_PROFILE" --wait
      xcrun stapler staple "$DMG_PATH"
    fi
  fi
  shasum -a 256 "$DMG_PATH" > "$DMG_PATH.sha256"
  echo "==> Built: $DMG_PATH"
  cat "$DMG_PATH.sha256"
fi

echo "==> App bundle ready: $APP_BUNDLE"
lipo -info "$APP_BUNDLE/Contents/MacOS/${BIN_NAME}"
