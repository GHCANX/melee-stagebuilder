#!/usr/bin/env python3
"""Watch a memory card and turn every Stage Builder export into an .xdelta as soon as it is saved.

Exports are the `SBX <name> <slot>` saves the builder ISO's Menu > Export writes. Each becomes
`<OUTDIR>/<name>_<slot>.xdelta` (plus `.stagedoc`, the editable stage). Outputs are written atomically and
only when their content changed, so re-exporting a stage replaces its xdelta and restarts re-convert nothing.

Card: a Dolphin GCI folder (Config/Dolphin.ini SlotA = 8, `<user dir>/GC/USA/Card A`) or a raw card
image (SlotA = 1, MemcardAPath). Without --card the Slippi Online Dolphin's slot A setting is used.

Usage:
    export_watch.py -o OUTDIR [--card PATH] [--once] [--interval 2] [--no-notify]
"""
import argparse
import configparser
import hashlib
import os
import shutil
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import gccard  # noqa: E402
from gci2xdelta import doc_name, extract  # noqa: E402

DOLPHIN_USER_DIRS = ["~/.config/SlippiOnline", "~/.local/share/dolphin-emu", "~/.dolphin-emu"]


def detect_card():
    for u in map(os.path.expanduser, DOLPHIN_USER_DIRS):
        ini = os.path.join(u, "Config", "Dolphin.ini")
        if not os.path.exists(ini):
            continue
        cp = configparser.ConfigParser(strict=False, interpolation=None)
        cp.read(ini)
        core = cp["Core"] if cp.has_section("Core") else {}
        slot = core.get("SlotA", "8").strip()
        if slot == "8":
            return os.path.join(u, "GC", "USA", "Card A")
        if slot == "1":
            return core.get("MemcardAPath", "").strip() or os.path.join(u, "GC", "MemoryCardA.USA.raw")
        raise SystemExit(f"{ini}: slot A is not a memory card (SlotA = {slot}); pass --card")
    raise SystemExit("no Dolphin user dir found; pass --card")


def write_atomic(path, data):
    if os.path.exists(path) and open(path, "rb").read() == data:
        return False
    tmp = path + ".part"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, path)
    return True


def notify(enabled, msg):
    print(msg, flush=True)
    if enabled and shutil.which("notify-send"):
        subprocess.run(["notify-send", "-a", "Stage Builder", "Stage exported", msg], check=False)


def scan(card, outdir, seen, pending, note):
    """Convert exports whose save changed. A save is converted once it reads the same on two scans."""
    try:
        items = gccard.saves(card)
    except (OSError, ValueError) as e:
        print(f"card read failed (retrying): {e}", file=sys.stderr, flush=True)
        return 0
    n = 0
    for name, data, key in items:
        if not name.startswith("SBX ") or seen.get(name) == key:
            continue
        digest = hashlib.sha1(data).digest()
        if pending.get(name) != digest:      # changed since the last scan: wait until the write settles
            pending[name] = digest
            continue
        try:
            res = extract(data)
        except ValueError as e:
            print(f"{name}: {e} (retried when the save changes)", file=sys.stderr, flush=True)
            seen[name] = key
            pending.pop(name, None)
            continue
        if res is None:
            seen[name] = key
            continue
        slot, xd, doc = res
        stem = os.path.join(outdir, f"{doc_name(doc) or name[4:].replace(' ', '_')}_{slot}")
        changed = write_atomic(stem + ".xdelta", xd)
        write_atomic(stem + ".stagedoc", doc)
        seen[name] = key
        pending.pop(name, None)
        if changed:
            n += 1
            notify(note, f"{name} -> {stem}.xdelta ({len(xd):,} bytes, slot {slot})")
    return n


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("-o", "--outdir", required=True)
    ap.add_argument("--card", help="GCI folder, .gci file or raw card image (default: from Dolphin.ini)")
    ap.add_argument("--once", action="store_true", help="convert what is on the card now and exit")
    ap.add_argument("--interval", type=float, default=2.0, help="seconds between card scans")
    ap.add_argument("--no-notify", action="store_true", help="no desktop notifications")
    a = ap.parse_args()
    card = os.path.expanduser(a.card) if a.card else detect_card()   # re-detected each scan below
    outdir = os.path.expanduser(a.outdir)
    os.makedirs(outdir, exist_ok=True)
    seen, pending = {}, {}
    if a.once:
        scan(card, outdir, seen, pending, False)       # first pass records, second converts
        n = scan(card, outdir, seen, pending, False)
        print(f"{n} new or changed export(s); {len(seen)} export save(s) on {card}")
        return 0
    print(f"watching {card} -> {outdir}", flush=True)
    while True:          # only new or changed xdeltas notify, so a restart does not re-announce old exports
        if not a.card:   # follow a change of Dolphin's slot A setting without a restart
            try:
                new = detect_card()
            except SystemExit as e:
                print(e, file=sys.stderr, flush=True)
                new = card
            if new != card:
                print(f"card changed: watching {new}", flush=True)
                card = new
        scan(card, outdir, seen, pending, not a.no_notify)
        time.sleep(a.interval)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        pass
