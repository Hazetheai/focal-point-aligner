#!/usr/bin/env bash
# Assemble the ready-made Mac app + zip: another Mac unzips and opens it, without the repo, Python, Node,
# Rust or Homebrew. The counterpart of scripts/pack_windows_portable.ps1. Apple silicon only. Never pushes.
#
#   FocalPointAligner-mac-vX.Y.Z/
#     Focal Point Aligner.app
#       Contents/Resources/app/           the Python app (aligner_core.py, api/, ...), licences, add-heic.sh
#       Contents/Resources/app/python/    a Python of its own, with requirements.txt installed
#     README.txt, LICENSE, THIRD_PARTY.md, THIRD_PARTY_LICENSES.txt
#     Samples/                            made-up pictures and a clip to try it with
#
#   ./scripts/pack_macos_portable.sh [--skip-build]     # --skip-build: use the .app of the last ./build_macos.sh
#
# Nothing is written into the .app once it is signed: src-tauri/src/lib.rs (write_outside_the_app) sends the
# settings, models and log to ~/Library/Application Support/<identifier>.
#
# The Python has to be one that works from any folder: python-build-standalone, as uv installs it
# (`uv python install 3.13`), or FPA_PACK_PYTHON=<its folder>. Not Homebrew's, not a venv, not python.org's.
# It is copied; the original stays as it is. PIP_CONSTRAINT=<file> pins the packages (such as to the Windows zip's).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
die() { echo "$*" >&2; exit 1; }

# The oldest macOS all packages run on. It decides which builds pip takes, whatever this Mac runs.
# OpenCV sets it: its builds for macOS 13 and 14 hold x264 and x265 (GPLv2), see THIRD_PARTY.md.
MIN_MACOS="15.0"

[ "$(uname -sm)" = "Darwin arm64" ] || die "Run this on a Mac with Apple silicon."
[ "${1:-}" = "--skip-build" ] || ./build_macos.sh

VERSION="$(plutil -extract version raw package.json)"
IDENTIFIER="$(plutil -extract identifier raw src-tauri/tauri.conf.json)"
BUILT="${CARGO_TARGET_DIR:-$ROOT/src-tauri/target}/release/bundle/macos/Focal Point Aligner.app"
[ -d "$BUILT" ] || die "Missing $BUILT - build first with ./build_macos.sh"
[ "$(plutil -extract CFBundleShortVersionString raw "$BUILT/Contents/Info.plist")" = "$VERSION" ] ||
  die "$BUILT is not version $VERSION. Build it with ./build_macos.sh"

BASE="${FPA_PACK_PYTHON:-$(ls -d "$HOME"/.local/share/uv/python/cpython-3.13.*-macos-aarch64-none 2>/dev/null | sort -V | tail -1)}"
[ -x "$BASE/bin/python3" ] || die "No Python to copy. Get one with: uv python install 3.13 (or set FPA_PACK_PYTHON)"
TAG="$(cd "$BASE/bin" && ls python3.?? | head -1)"     # python3.13
[ -f "$BASE/lib/lib$TAG.dylib" ] && [ -f "$BASE/lib/$TAG/LICENSE.txt" ] ||
  die "The Python in $BASE cannot be moved. Use one from python-build-standalone (uv python install 3.13)."

NAME="FocalPointAligner-mac-v$VERSION"
DEST="$ROOT/releases/$NAME"
ZIP="$ROOT/releases/$NAME.zip"
APP="$DEST/Focal Point Aligner.app"
IN="$APP/Contents/Resources/app"
echo "Assembling -> $DEST"
rm -rf "$DEST" "$ZIP"
mkdir -p "$DEST"
ditto "$BUILT" "$APP"
/usr/libexec/PlistBuddy -c "Set :LSMinimumSystemVersion $MIN_MACOS" "$APP/Contents/Info.plist"

# Python sources: the same files as in the Windows folder (tests/test_mac_app.py compares the lists)
mkdir -p "$IN/docs/user"
for f in \
  aligner_core.py arrange_auto.py batch.py tags.py data_files.py project.py phone_import.py montage_home.py \
  montage_link.py provenance.py focal_merge.py in_place.py file_versions.py interop_registry.py \
  import_download.py cli.py __init__.py requirements.txt LICENSE THIRD_PARTY.md package.json
do
  cp "$f" "$IN/"
done
mkdir "$IN/api"
cp api/*.py "$IN/api/"
cp docs/user/*.md "$IN/docs/user/"

# Python itself, without what the app never uses
echo "Copying Python from $BASE"
PY="$IN/python/bin/python3"
LIB="$IN/python/lib/$TAG"
mkdir -p "$IN/python/bin" "$IN/python/lib"
cp "$BASE/bin/$TAG" "$IN/python/bin/"
ln -s "$TAG" "$PY"
cp "$BASE/lib/lib$TAG.dylib" "$IN/python/lib/"
rsync -a --exclude site-packages --exclude test --exclude idlelib --exclude tkinter --exclude turtledemo \
  --exclude __pycache__ --exclude 'config-3*' "$BASE/lib/$TAG" "$IN/python/lib/"
chmod -R u+w "$IN/python"
cp scripts/mac_python_parts_licenses.txt "$LIB/LICENSE-PARTS.txt"
# The path it was installed at stands in these two: neither is needed to run
install_name_tool -id "@rpath/lib$TAG.dylib" "$IN/python/lib/lib$TAG.dylib" 2>/dev/null
codesign --force --sign - "$IN/python/lib/lib$TAG.dylib"
sed -i '' "s|$BASE|/install|g" "$LIB"/_sysconfigdata_*.py

echo "Installing requirements (this can take a few minutes)..."
grep -v "^pillow-heif" requirements.txt > "$IN/requirements.txt"
PIP="$(ls "$LIB"/ensurepip/_bundled/pip-*.whl)/pip"
"$PY" -E -s -B "$PIP" --isolated install --disable-pip-version-check --quiet \
  ${PIP_CONSTRAINT:+--constraint "$PIP_CONSTRAINT"} --no-compile --only-binary :all: \
  --platform "macosx_${MIN_MACOS/./_}_arm64" --target "$LIB/site-packages" -r "$IN/requirements.txt" pip
rm -rf "$LIB/ensurepip" "$LIB/site-packages/bin"
FOUND="$(find "$LIB/site-packages" -name 'libx26[45]*')"
[ -z "$FOUND" ] || die "GPL parts, not for this download: $FOUND"

# The HEIC reader holds x265 as well: the person gets it with this, in the version the app was tried with here
HEIC_VERSION="$(./venv/bin/python -c "from importlib.metadata import version; print(version('pillow-heif'))")"
cat > "$IN/add-heic.sh" <<EOF
# Gets the reader for iPhone photos in the HEIC format (pillow-heif) from pypi.org, for this app only.
# In Terminal:  sh "/Applications/Focal Point Aligner.app/Contents/Resources/app/add-heic.sh"
"\$(dirname "\$0")/python/bin/python3" -E -s -B -m pip --isolated install --disable-pip-version-check --no-cache-dir \\
  --index-url https://pypi.org/simple/ --only-binary :all: --no-deps --upgrade \\
  --target "\$HOME/Library/Application Support/$IDENTIFIER/packages" "pillow-heif==$HEIC_VERSION" &&
  echo "Done. Close Focal Point Aligner and open it again."
EOF

echo "Licence texts and samples..."
"$PY" -E -s -B scripts/license_texts.py "$IN/THIRD_PARTY_LICENSES.txt"
"$PY" -E -s -B scripts/make_help_demo.py --samples "$DEST/Samples/Balloons"
cp LICENSE THIRD_PARTY.md "$IN/THIRD_PARTY_LICENSES.txt" "$DEST/"

# Compiled ahead, since Python cannot keep its compiled files in the .app later. "unchecked": never made anew.
"$PY" -E -s -B -m compileall -q -j 3 --invalidation-mode unchecked-hash -s "$IN" \
  -x '/cv2/(load_config_py2|config-3)\.py$' "$IN"
"$PY" -E -s -B -c "import sys; sys.path.insert(0, sys.argv[1]); import api.app" "$IN" || die "The copied Python cannot load the app"

# Nothing of this computer, and nothing newer than the macOS named
FOUND="$(grep -rlF -e "$HOME" -e "$BASE" -e "$ROOT" "$APP" || true)"
[ -z "$FOUND" ] || die "Paths of this computer are in: $FOUND"
find "$APP" -type f \( -name '*.so' -o -name '*.dylib' -o -perm +111 \) -print0 | while IFS= read -r -d '' f; do
  file -b "$f" | grep -q Mach-O || continue
  lipo "$f" -verify_arch arm64 || die "Not for Apple silicon: $f"
  needs="$(otool -arch arm64 -l "$f" | awk '/minos/ {print $2; exit}')"
  [ "$(printf '%s\n' "$needs" "$MIN_MACOS" | sort -V | tail -1)" = "$MIN_MACOS" ] || die "Needs macOS $needs: $f"
  if otool -arch arm64 -L "$f" | tail -n +2 | grep -E "^\s+/(opt|usr/local|Users)/"; then die "Needs a library of this computer: $f"; fi
  codesign --verify --strict "$f" 2>/dev/null || codesign --force --sign - "$f"
done

cat > "$DEST/README.txt" <<EOF
Focal Point Aligner $VERSION for Mac (beta)
============================================

For Macs with Apple silicon (M1 or newer) and macOS ${MIN_MACOS%.0} (Sequoia) or newer.

1. Drag "Focal Point Aligner" into your Applications folder and open it.
2. The first time, macOS says it could not verify the app, because it isn't registered with Apple.
   Click Done (not Move to Trash). Open System Settings -> Privacy & Security, scroll down and click
   Open Anyway next to the app's name. Confirm with your password. After that it opens normally.
3. Choose an empty folder as working directory, press Add folders and choose Samples/Balloons.
   Click the balloon in each picture, then Export.

You don't need Python or anything else to start.

Clips need ffmpeg (free, not in this download)
  Install Homebrew (https://brew.sh), then type   brew install ffmpeg   in Terminal.
  Then close the app and open it again.

iPhone photos in the HEIC format
  With the app in Applications, paste this line into Terminal once (needs the internet) and press Enter:
    sh "/Applications/Focal Point Aligner.app/Contents/Resources/app/add-heic.sh"
  Then close the app and open it again. The reader isn't in this download because it has another
  licence (see THIRD_PARTY.md).

If something doesn't work
  Help -> Something not working? -> Check setup says what is missing.
  The window opens but stays empty, or macOS asks about one file after the other: close the app, paste
  this line into Terminal and open it again. It takes the "downloaded" mark off this one app:
    xattr -dr com.apple.quarantine "/Applications/Focal Point Aligner.app"
  Depth and Faces sorting download their models on first use.

To remove it, put the app in the Trash. Its settings are in your home folder, in
  Library/Application Support/$IDENTIFIER

This is a beta. It comes as it is, with no promise of support.
Licence: MIT (LICENSE). Parts made by others: THIRD_PARTY.md.
EOF

# Signed last: from here on a changed file would make macOS call the app damaged. "-" is a signature without a name.
codesign --force --sign - "$APP"
codesign --verify --deep --strict "$APP"

echo "Zipping -> $ZIP"
ditto -c -k --norsrc --noextattr --noqtn --noacl --keepParent "$DEST" "$ZIP"
echo ""
echo "Folder:       $DEST"
echo "Zip to share: $ZIP"
shasum -a 256 "$ZIP"
echo "Whoever gets the zip follows its README.txt: the app is not notarised, so macOS asks once."
