#!/usr/bin/env bash
# Check melee-stagebuilder against a Melee Unlocked checkout (a vX.Y.Z tag, with submodules):
#   scripts/mu_check.sh /path/to/melee-unlocked
# Installs the native module and builds melee_game.so (GCC 14), checks that the editor is in the library,
# builds hsdtool and runs the unit tests. Logs go to mu_build.log and mu_tests.log in the current folder.
# Used by .github/workflows/watch-melee-unlocked.yml, and safe to run by hand.
set -euo pipefail
mu=$(cd "$1" && pwd)
repo=$(cd "$(dirname "$0")/.." && pwd)
logs=$(pwd)
py=${PYTHON:-python3}

echo "== install the native module and build melee_game.so"
"$py" "$repo/scripts/install_native_module.py" "$mu" --build --cpu "${MU_CPU:-SSE2}" 2>&1 | tee "$logs/mu_build.log"
so="$mu/build-stagebuilder/melee_game.so"
test -f "$so" || { echo "error: $so was not built"; exit 1; }
# The editor's entry points must be in the library (module compiled in) and the stock stages hooked.
syms=$(nm "$so")  # not piped into grep -q: with pipefail, nm's SIGPIPE would fail the check
for sym in sb_attach_runtime mu_gr_stagebuilder; do
  grep -q " $sym\$" <<<"$syms" || { echo "error: $sym is not in melee_game.so"; exit 1; }
done
for f in grbattle grlast; do
  grep -q sb_attach_runtime "$mu/sourceport/extern/melee/src/melee/gr/$f.c" \
    || { echo "error: the $f.c hook is not patched in"; exit 1; }
done
echo "host API: $("$py" "$repo/scripts/mu_compat.py" host-api "$mu")"

echo "== build hsdtool and run the unit tests"
(cd "$repo" && dotnet build -c Release hsdtool && "$py" -m unittest discover -s tests -v) 2>&1 | tee "$logs/mu_tests.log"
echo "== all checks passed"
