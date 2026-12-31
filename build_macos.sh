#!/usr/bin/env bash
# Build the unsigned Tauri macOS .app (React UI + Python FastAPI via project ./venv).
set -euo pipefail
ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

if [ ! -x "./venv/bin/python" ]; then
  echo "Create ./venv first:"
  echo "  python3 -m venv venv && ./venv/bin/pip install -r requirements.txt"
  exit 1
fi

if [ ! -d web/node_modules ]; then
  npm --prefix web install
fi
if [ ! -d node_modules ]; then
  npm install
fi

# Keep Vite public docs (pages + screenshots in img/) in sync with canonical docs/user
rm -rf web/public/docs/user
mkdir -p web/public/docs
cp -R docs/user web/public/docs/user

# shellcheck disable=SC1090
source "$HOME/.cargo/env" 2>/dev/null || true
# Rust writes where its parts lay on this computer into the program: leave the user name out
CARGO_ENCODED_RUSTFLAGS="$(printf -- '--remap-path-prefix=%s=cargo\037--remap-path-prefix=%s=app' "${CARGO_HOME:-$HOME/.cargo}" "$ROOT")"
export CARGO_ENCODED_RUSTFLAGS
npm run build

APP="${CARGO_TARGET_DIR:-$ROOT/src-tauri/target}/release/bundle/macos/Focal Point Aligner.app"
echo ""
echo "App bundle: $APP"
echo "Unsigned: if macOS blocks the first open, System Settings → Privacy & Security → Open Anyway."
echo "Needs this checkout + ./venv (or set FPA_ROOT / FPA_PYTHON)."
echo "Quick launch: ./scripts/open-app.sh"
