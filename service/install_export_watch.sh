#!/bin/sh
# Install and start the Stage Builder export watcher as a systemd user service.
# Usage: install_export_watch.sh [OUTDIR]   (default: ~/Melee/Exported Stages)
set -e
here=$(cd "$(dirname "$0")" && pwd)
repo=$(cd "$here/.." && pwd)
out=${1:-"$HOME/Melee/Exported Stages"}
mkdir -p "$out" "$HOME/.config/systemd/user"
sed -e "s|@REPO@|$repo|" -e "s|@OUT@|$out|" "$here/stage-builder-export-watch.service" \
    > "$HOME/.config/systemd/user/stage-builder-export-watch.service"
systemctl --user daemon-reload
systemctl --user enable --now stage-builder-export-watch.service
echo "watching; exports go to: $out"
