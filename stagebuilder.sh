#!/usr/bin/env sh
# Melee Stage Builder launcher for Linux and macOS.
#
# Finds Python 3.10+ (and offers to install it with your package manager), then runs stagebuilder/prereqs.py,
# which checks Pillow and .NET 10 and offers to install them, then starts stagebuilder/serve.py with all your
# arguments. Set STAGEBUILDER_YES=1 to install without asking.
set -eu
DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"

find_python() {
  for c in python3 python python3.14 python3.13 python3.12 python3.11 python3.10; do
    if command -v "$c" >/dev/null 2>&1 &&
       "$c" -c 'import sys; sys.exit(sys.version_info < (3, 10))' >/dev/null 2>&1; then
      command -v "$c"
      return 0
    fi
  done
  return 1
}

ask() {
  [ "${STAGEBUILDER_YES:-}" = 1 ] && return 0
  if [ ! -t 0 ]; then
    echo "$1 [not asking: no terminal; set STAGEBUILDER_YES=1 to install]" >&2
    return 1
  fi
  printf '%s [Y/n] ' "$1"
  read -r answer || return 1
  case "$answer" in ""|[Yy]|[Yy][Ee][Ss]) return 0 ;; *) return 1 ;; esac
}

as_root() {
  if [ "$(id -u)" = 0 ]; then "$@"
  elif command -v sudo >/dev/null 2>&1; then sudo "$@"
  else echo "error: need root (or sudo) to run: $*" >&2; return 1
  fi
}

install_python() {
  if command -v apt-get >/dev/null 2>&1; then as_root apt-get update && as_root apt-get install -y python3
  elif command -v dnf >/dev/null 2>&1; then as_root dnf install -y python3
  elif command -v pacman >/dev/null 2>&1; then as_root pacman -S --needed --noconfirm python
  elif command -v zypper >/dev/null 2>&1; then as_root zypper --non-interactive install python311
  elif command -v apk >/dev/null 2>&1; then as_root apk add python3
  elif command -v brew >/dev/null 2>&1; then brew install python
  else
    echo "error: no package manager found to install Python; get it from https://www.python.org/downloads/" >&2
    return 1
  fi
}

if ! PY="$(find_python)"; then
  if ask "Python 3.10 or newer is required and was not found. Install it with your package manager?" &&
     install_python && PY="$(find_python)"; then
    :
  else
    echo "error: Stage Builder needs Python 3.10 or newer: https://www.python.org/downloads/" >&2
    exit 1
  fi
fi

"$PY" "$DIR/stagebuilder/prereqs.py"
exec "$PY" "$DIR/stagebuilder/serve.py" "$@"
