#!/usr/bin/env sh
# Cross-platform POSIX launcher for Melee Stage Builder (Linux / macOS).
# Passes all arguments through to stagebuilder/serve.py.
set -eu
DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
if command -v python3 >/dev/null 2>&1; then
  exec python3 "$DIR/stagebuilder/serve.py" "$@"
elif command -v python >/dev/null 2>&1; then
  exec python "$DIR/stagebuilder/serve.py" "$@"
else
  echo "error: python3 is required" >&2
  exit 1
fi
