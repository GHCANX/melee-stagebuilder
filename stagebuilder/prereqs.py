#!/usr/bin/env python3
"""Check, and with your OK install, what Stage Builder needs besides Python: Pillow and .NET 10.

stagebuilder.sh and stagebuilder.bat run this before the editor server (they find or install Python 3.10+
themselves). It can also be run on its own:

  python3 stagebuilder/prereqs.py          check, and ask before installing anything missing
  python3 stagebuilder/prereqs.py --yes    install what is missing without asking (STAGEBUILDER_YES=1 does the same)
  python3 stagebuilder/prereqs.py --check  only report; exit 1 if something is missing

.NET is needed to run hsdtool. A release download ships hsdtool prebuilt and needs the .NET 10 runtime; a git
checkout builds it, which needs the .NET 10 SDK. When neither is found, the newest .NET 10 build is downloaded
from Microsoft (builds.dotnet.microsoft.com, checked against the SHA-512 in Microsoft's release list) and
unpacked into ~/.dotnet: no administrator rights, nothing outside that folder changes. Pillow is installed
with pip (--user), or from the system's package manager where pip refuses (PEP 668).
"""
import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HSDTOOL_DIR = os.path.join(REPO, "hsdtool")
HSDTOOL_DLL = os.path.join(HSDTOOL_DIR, "bin", "Release", "net10.0", "hsdtool.dll")
DOTNET_CHANNEL = "10.0"
RELEASES_URL = f"https://builds.dotnet.microsoft.com/dotnet/release-metadata/{DOTNET_CHANNEL}/releases.json"
USER_DOTNET_DIR = os.path.join(os.path.expanduser("~"), ".dotnet")
EXE = ".exe" if os.name == "nt" else ""

# Pillow from the system package manager, for Pythons where pip --user is refused (PEP 668).
PILLOW_PACKAGES = [
    ("apt-get", ["apt-get", "install", "-y", "python3-pil"]),
    ("dnf", ["dnf", "install", "-y", "python3-pillow"]),
    ("pacman", ["pacman", "-S", "--needed", "--noconfirm", "python-pillow"]),
    ("zypper", ["zypper", "--non-interactive", "install", "python3-Pillow"]),
    ("apk", ["apk", "add", "py3-pillow"]),
    ("brew", ["brew", "install", "pillow"]),
]


def hsdtool_needs_build():
    """True when hsdtool has to be built here (a git checkout), False for a release's prebuilt one."""
    if not os.path.exists(HSDTOOL_DLL):
        return True
    dll_mtime = os.path.getmtime(HSDTOOL_DLL)
    for name in os.listdir(HSDTOOL_DIR):
        if name.endswith((".cs", ".csproj")):
            if os.path.getmtime(os.path.join(HSDTOOL_DIR, name)) > dll_mtime:
                return True
    return False


def dotnet_candidates():
    seen, out = set(), []
    for c in (shutil.which("dotnet"), os.path.join(USER_DOTNET_DIR, "dotnet" + EXE),
              os.path.join(os.environ.get("ProgramFiles", r"C:\Program Files"), "dotnet", "dotnet.exe")
              if os.name == "nt" else "/usr/local/share/dotnet/dotnet"):
        if c and os.path.isfile(c) and os.path.realpath(c) not in seen:
            seen.add(os.path.realpath(c))
            out.append(c)
    return out


def _major(version):
    try:
        return int(version.split(".")[0])
    except ValueError:
        return 0


def has_major(listing, name, major=DOTNET_CHANNEL.split(".")[0]):
    """Whether `dotnet --list-runtimes` / `--list-sdks` output holds a `major`.x or newer entry (name = the
    runtime name, or None for SDK lines, which start with the version). hsdtool rolls forward to a newer major
    runtime (RollForward=Major), and a newer SDK builds net10.0."""
    for line in listing.splitlines():
        parts = line.split()
        if name:
            if len(parts) >= 2 and parts[0] == name and _major(parts[1]) >= int(major):
                return True
        elif parts and _major(parts[0]) >= int(major):
            return True
    return False


def _list(dotnet, what):
    try:
        return subprocess.run([dotnet, what], capture_output=True, text=True, timeout=60).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


_found = {}


def find_dotnet(need_sdk=None):
    """Path of a dotnet that has .NET 10 (the SDK when hsdtool must be built), or None."""
    if need_sdk is None:
        need_sdk = hsdtool_needs_build()
    if need_sdk in _found and os.path.isfile(_found[need_sdk]):
        return _found[need_sdk]
    for c in dotnet_candidates():
        if need_sdk:
            ok = has_major(_list(c, "--list-sdks"), None)
        else:
            ok = has_major(_list(c, "--list-runtimes"), "Microsoft.NETCore.App")
        if ok:
            _found[need_sdk] = c
            return c
    return None


def dotnet_rid():
    """Microsoft's runtime identifier for this machine, e.g. linux-x64, osx-arm64, win-x64."""
    machine = platform.machine().lower()
    arch = {"x86_64": "x64", "amd64": "x64", "aarch64": "arm64", "arm64": "arm64", "armv7l": "arm",
            "x86": "x86", "i686": "x86", "i386": "x86"}.get(machine)
    if not arch:
        raise SystemExit(f"error: no .NET build for this CPU ({machine}); install .NET 10 yourself: "
                         "https://dotnet.microsoft.com/download/dotnet/10.0")
    if sys.platform.startswith("win"):
        return f"win-{arch}"
    if sys.platform == "darwin":
        return f"osx-{arch}"
    musl = "musl" in (platform.libc_ver()[0] or "") or os.path.exists("/etc/alpine-release")
    return f"linux-{'musl-' if musl else ''}{arch}"


def pick_download(releases, kind, rid):
    """(version, url, sha512) of the newest .NET 10 `kind` ("runtime" or "sdk") archive for `rid`."""
    want = f"dotnet-{kind}-{rid}." + ("zip" if rid.startswith("win") else "tar.gz")
    for rel in releases["releases"]:
        block = rel.get(kind)
        if not block:
            continue
        for f in block.get("files", []):
            if f.get("name") == want:
                return block["version"], f["url"], f["hash"].lower()
    raise SystemExit(f"error: Microsoft's .NET {DOTNET_CHANNEL} list has no {want}; install .NET 10 yourself: "
                     "https://dotnet.microsoft.com/download/dotnet/10.0")


def _safe_extract(archive, dest):
    dest_real = os.path.realpath(dest)

    def inside(name):
        target = os.path.realpath(os.path.join(dest, name))
        if target != dest_real and not target.startswith(dest_real + os.sep):
            raise SystemExit(f"error: unexpected path in the .NET archive: {name}")

    if archive.endswith(".zip"):
        with zipfile.ZipFile(archive) as z:
            for n in z.namelist():
                inside(n)
            z.extractall(dest)
    else:
        with tarfile.open(archive) as t:
            for m in t.getmembers():
                inside(m.name)
            if hasattr(tarfile, "data_filter"):
                t.extractall(dest, filter="tar")
            else:
                t.extractall(dest)


def install_dotnet(kind, dest=USER_DOTNET_DIR):
    """Download and unpack the newest .NET 10 runtime or SDK into `dest`; returns the dotnet path."""
    rid = dotnet_rid()
    with urllib.request.urlopen(RELEASES_URL, timeout=60) as r:
        releases = json.load(r)
    version, url, sha512 = pick_download(releases, kind, rid)
    print(f"Downloading .NET {kind} {version} ({rid}) from {url}")
    os.makedirs(dest, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        archive = os.path.join(tmp, url.rsplit("/", 1)[-1])
        h = hashlib.sha512()
        with urllib.request.urlopen(url, timeout=600) as r, open(archive, "wb") as f:
            while chunk := r.read(1 << 20):
                h.update(chunk)
                f.write(chunk)
        if h.hexdigest() != sha512:
            raise SystemExit("error: the .NET download does not match Microsoft's SHA-512; nothing was installed")
        _safe_extract(archive, dest)
    dotnet = os.path.join(dest, "dotnet" + EXE)
    print(f"Installed .NET {kind} {version} in {dest}")
    return dotnet


def pillow_ok():
    try:
        import PIL  # noqa: F401
        return True
    except ImportError:
        return False


def _sudo(cmd):
    if os.name != "nt" and cmd[0] != "brew" and hasattr(os, "geteuid") and os.geteuid() != 0:
        if not shutil.which("sudo"):
            return None
        return ["sudo", *cmd]
    return cmd


def install_pillow():
    r = subprocess.run([sys.executable, "-m", "pip", "install", "--user", "-r",
                        os.path.join(REPO, "requirements.txt")])
    if r.returncode == 0 and _pillow_importable():
        return True
    for tool, cmd in PILLOW_PACKAGES:
        if shutil.which(tool):
            cmd = _sudo(cmd)
            if cmd is None:
                break
            print("pip could not install Pillow; trying:", " ".join(cmd))
            if subprocess.run(cmd).returncode == 0 and _pillow_importable():
                return True
            break
    return False


def _pillow_importable():
    # A fresh interpreter, so a package installed by this run is found.
    return subprocess.run([sys.executable, "-c", "import PIL"], capture_output=True).returncode == 0


def ask(question, yes):
    if yes:
        return True
    if not sys.stdin or not sys.stdin.isatty():
        print(question + " [not asking: no terminal; run with --yes or STAGEBUILDER_YES=1 to install]")
        return False
    try:
        return input(question + " [Y/n] ").strip().lower() in ("", "y", "yes")
    except EOFError:
        return False


def main(argv=None):
    ap = argparse.ArgumentParser(description="Check and install Stage Builder's prerequisites (Pillow, .NET 10)")
    ap.add_argument("--yes", action="store_true", default=os.environ.get("STAGEBUILDER_YES") == "1",
                    help="install what is missing without asking")
    ap.add_argument("--check", action="store_true", help="only report what is missing")
    a = ap.parse_args(argv)
    missing = []

    if not pillow_ok():
        if a.check or not ask("Pillow (Python imaging library) is missing. Install it?", a.yes) \
                or not install_pillow():
            missing.append("Pillow: python3 -m pip install --user -r requirements.txt "
                           "(or your system's python3-pil / python3-pillow package)")

    need_sdk = hsdtool_needs_build()
    kind = "sdk" if need_sdk else "runtime"
    label = ".NET 10 SDK (this is a git checkout, so hsdtool is built here)" if need_sdk else ".NET 10 runtime"
    if not find_dotnet(need_sdk):
        if a.check or not ask(f"The {label} is missing. Download it from Microsoft into {USER_DOTNET_DIR}?",
                              a.yes):
            missing.append(f"{label}: https://dotnet.microsoft.com/download/dotnet/10.0")
        else:
            install_dotnet(kind)
            if not find_dotnet(need_sdk):
                missing.append(f"{label}: installed in {USER_DOTNET_DIR}, but it does not run here; "
                               "see https://learn.microsoft.com/dotnet/core/install/linux for its dependencies")

    if missing:
        print("Stage Builder still needs:", file=sys.stderr)
        for m in missing:
            print("  - " + m, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
