#!/usr/bin/env python3
"""Helpers for following new Melee Unlocked releases (used by .github/workflows/watch-melee-unlocked.yml).

  python3 scripts/mu_compat.py latest [--remote URL]     newest vX.Y.Z tag of hero88go/melee-unlocked
  python3 scripts/mu_compat.py tested                    the release this repo was last checked against
  python3 scripts/mu_compat.py host-api MU_CHECKOUT      MU_HOST_API_VERSION of a Melee Unlocked checkout
  python3 scripts/mu_compat.py bump VERSION HOST_API     point the code and docs at a new release

`bump` rewrites TESTED_MU_VERSION (stagebuilder/mu_export.py), the "Checked against" lines of
scripts/install_native_module.py, README.md and docs/stage_builder.md, and adds the release to the docs'
host API list. It stops with an error if any of those lines has moved, so the workflow opens an issue
instead of a half-done pull request.
"""
import argparse
import datetime
import os
import re
import subprocess
import sys

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MU_REMOTE = "https://github.com/Hero88go/melee-unlocked"
TAG_RE = re.compile(r"refs/tags/v(\d+)\.(\d+)\.(\d+)$")
TESTED_RE = re.compile(r'^TESTED_MU_VERSION = "([\d.]+)"$', re.M)
HOST_API_RE = re.compile(r"^\s*#\s*define\s+MU_HOST_API_VERSION\s+(\d+)\b", re.M)
HOST_API_HEADER = os.path.join("port", "runtime", "abi", "mu_host.h")


def version_tuple(v):
    return tuple(int(x) for x in v.lstrip("v").split("."))


def latest_tag(ls_remote_output):
    """Newest release version (without the v) in `git ls-remote --tags` output, or None."""
    versions = []
    for line in ls_remote_output.splitlines():
        m = TAG_RE.search(line.strip())
        if m:
            versions.append(tuple(int(x) for x in m.groups()))
    if not versions:
        return None
    return ".".join(str(x) for x in max(versions))


def tested_version(repo=REPO):
    with open(os.path.join(repo, "stagebuilder", "mu_export.py"), encoding="utf-8") as f:
        m = TESTED_RE.search(f.read())
    if not m:
        raise SystemExit("error: TESTED_MU_VERSION not found in stagebuilder/mu_export.py")
    return m.group(1)


def host_api(mu_checkout):
    path = os.path.join(mu_checkout, HOST_API_HEADER)
    if not os.path.isfile(path):
        raise SystemExit(f"error: {path} not found (has Melee Unlocked moved its host API header?)")
    with open(path, encoding="utf-8") as f:
        m = HOST_API_RE.search(f.read())
    if not m:
        raise SystemExit(f"error: MU_HOST_API_VERSION not found in {path}")
    return int(m.group(1))


def _sub_once(text, pattern, repl, where):
    new, n = re.subn(pattern, repl, text, flags=re.M)
    if n == 0:
        raise SystemExit(f"error: {where}: the line to update was not found; update it by hand")
    return new


def _edit(repo, rel, edits):
    path = os.path.join(repo, rel)
    with open(path, encoding="utf-8", newline="") as f:
        raw = f.read()
    crlf = "\r\n" in raw  # Windows checkouts (core.autocrlf): edit on \n, write the file's own line ends
    text = raw.replace("\r\n", "\n")
    for pattern, repl in edits:
        text = _sub_once(text, pattern, repl, rel)
    with open(path, "w", encoding="utf-8", newline="") as f:
        f.write(text.replace("\n", "\r\n") if crlf else text)


def bump(version, api, repo=REPO, today=None):
    """Point the exporter, install script, README and docs at Melee Unlocked `version` (host API `api`)."""
    if not re.fullmatch(r"\d+\.\d+\.\d+", version):
        raise SystemExit(f"error: {version!r} is not a X.Y.Z version")
    old = tested_version(repo)
    if version_tuple(version) <= version_tuple(old):
        raise SystemExit(f"error: {version} is not newer than {old}")
    month = (today or datetime.date.today()).strftime("%B %Y")
    v = re.escape(old)
    _edit(repo, os.path.join("stagebuilder", "mu_export.py"),
          [(TESTED_RE.pattern, f'TESTED_MU_VERSION = "{version}"')])
    _edit(repo, os.path.join("scripts", "install_native_module.py"),
          [(r"Checked against v[\d.]+ \(host API \d+\)\.", f"Checked against v{version} (host API {api}).")])
    _edit(repo, "README.md",
          [(rf"^Tested with Melee Unlocked {v}\.", f"Tested with Melee Unlocked {version}."),
           (rf"hold {v}: ", f"hold {version}: "),
           (rf"\(this exporter is checked against {v}\)", f"(this exporter is checked against {version})")])
    docs = os.path.join("docs", "stage_builder.md")
    with open(os.path.join(repo, docs), encoding="utf-8") as f:
        has_api = re.search(rf"\b{re.escape(version)} is \d+\b", f.read())
    edits = [(r"^Checked against Melee Unlocked [\d.]+ \([A-Z][a-z]+ \d{4};",
              f"Checked against Melee Unlocked {version} ({month};")]
    if not has_api:
        edits.append((r"(same host API as the install \((?:[\d.]+ is \d+, )*[\d.]+ is \d+)\)",
                      rf"\1, {version} is {api})"))
    _edit(repo, docs, edits)
    return old


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("latest", help="newest vX.Y.Z tag of Melee Unlocked")
    p.add_argument("--remote", default=MU_REMOTE)
    sub.add_parser("tested", help="the Melee Unlocked release this repo was last checked against")
    p = sub.add_parser("host-api", help="MU_HOST_API_VERSION of a Melee Unlocked checkout")
    p.add_argument("mu_checkout")
    p = sub.add_parser("bump", help="point code and docs at a new Melee Unlocked release")
    p.add_argument("version")
    p.add_argument("host_api", type=int)
    a = ap.parse_args(argv)
    if a.cmd == "latest":
        out = subprocess.run(["git", "ls-remote", "--tags", a.remote], check=True,
                             capture_output=True, text=True).stdout
        v = latest_tag(out)
        if v is None:
            raise SystemExit(f"error: no vX.Y.Z tags at {a.remote}")
        print(v)
    elif a.cmd == "tested":
        print(tested_version())
    elif a.cmd == "host-api":
        print(host_api(a.mu_checkout))
    else:
        old = bump(a.version, a.host_api)
        print(f"Melee Unlocked {old} -> {a.version} (host API {a.host_api})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
