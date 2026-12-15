#!/usr/bin/env python3
"""Shareable Stage Builder stages (.sbstage).

  sbstage.py check FILE.sbstage           validate and print what it holds
  sbstage.py pack STAGE.json -o OUT.sbstage [--author NAME] [--description TEXT] [--preview PNG]

A .sbstage is a zip with:

  stage.json   the StageDoc (what the in-game editor exports, or a stage JSON packed here)
  meta.json    {"format": "sbstage", "format_version": 1, "name", "host", "needs_native", ...}
  preview.png  optional, at most 1280 x 720

It holds no game data: no baked stage file, ISO, save or patch. Whoever receives it bakes it from their own disc
(mu_export.py takes a .sbstage like a stage JSON). The in-game editor's Export writes one to
Mods/StageBuilder/exports/ (native/stagebuilder/sb_editor.c, sb_editor_export_sbstage).
"""
import argparse
import io
import json
import os
import struct
import sys
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

FORMAT = "sbstage"
FORMAT_VERSION = 1
MAX_TOTAL = 8 * 1024 * 1024      # bytes, all entries unpacked
MAX_ENTRIES = 64
MAX_PREVIEW = (1280, 720)
HOSTS = ("battlefield", "finaldestination", "dreamland", "yoshistory", "fountain")  # bake.HOSTS
# Files a stage must never carry: game data (baked stage files, discs, saves, patches) or code.
REFUSED_EXT = (".dat", ".iso", ".gcm", ".ciso", ".rvz", ".gci", ".xdelta", ".usd", ".dol", ".rel", ".gct",
               ".exe", ".dll", ".so", ".dylib", ".bat", ".sh", ".ps1", ".py")
ALLOWED = ("stage.json", "meta.json", "preview.png")


class SbStageError(ValueError):
    pass


def _png_size(data):
    if data[:8] != b"\x89PNG\r\n\x1a\n" or data[12:16] != b"IHDR":
        raise SbStageError("preview.png is not a PNG")
    return struct.unpack(">II", data[16:24])


def read(path_or_bytes):
    """(doc, meta, preview bytes or None) from a .sbstage, after validate()."""
    if isinstance(path_or_bytes, (bytes, bytearray)):
        raw = path_or_bytes
    else:
        with open(path_or_bytes, "rb") as f:
            raw = f.read()
    try:
        z = zipfile.ZipFile(io.BytesIO(raw))
    except zipfile.BadZipFile as e:
        raise SbStageError(f"not a .sbstage (zip): {e}") from None
    with z:
        infos = z.infolist()
        if len(infos) > MAX_ENTRIES:
            raise SbStageError(f"{len(infos)} entries; at most {MAX_ENTRIES}")
        total = 0
        files = {}
        for info in infos:
            name = info.filename
            if name.endswith("/"):
                continue
            if name.startswith(("/", "\\")) or ".." in name.replace("\\", "/").split("/") or ":" in name:
                raise SbStageError(f"unsafe path in the archive: {name!r}")
            if (info.external_attr >> 16) & 0o170000 == 0o120000:
                raise SbStageError(f"symlink in the archive: {name!r}")
            if name.lower().endswith(REFUSED_EXT):
                raise SbStageError(f"{name!r} is not allowed in a shared stage (no game data or programs)")
            if name not in ALLOWED:
                raise SbStageError(f"unexpected file {name!r} (a .sbstage holds {', '.join(ALLOWED)})")
            total += info.file_size
            if total > MAX_TOTAL:
                raise SbStageError(f"unpacks to more than {MAX_TOTAL // (1024 * 1024)} MB")
            files[name] = z.read(info)
    if "stage.json" not in files or "meta.json" not in files:
        raise SbStageError("a .sbstage needs stage.json and meta.json")
    try:
        doc = json.loads(files["stage.json"].decode("utf-8"))
        meta = json.loads(files["meta.json"].decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as e:
        raise SbStageError(f"bad JSON: {e}") from None
    validate(doc, meta)
    preview = files.get("preview.png")
    if preview is not None:
        w, h = _png_size(preview)
        if w > MAX_PREVIEW[0] or h > MAX_PREVIEW[1]:
            raise SbStageError(f"preview.png is {w} x {h}; at most {MAX_PREVIEW[0]} x {MAX_PREVIEW[1]}")
    return doc, meta, preview


def validate(doc, meta):
    if not isinstance(meta, dict) or meta.get("format") != FORMAT:
        raise SbStageError('meta.json must say "format": "sbstage"')
    v = meta.get("format_version")
    if not isinstance(v, int) or v < 1:
        raise SbStageError("meta.json needs a format_version")
    if v > FORMAT_VERSION:
        raise SbStageError(f"made by a newer Stage Builder (format {v}; this one reads up to {FORMAT_VERSION})")
    if not isinstance(doc, dict):
        raise SbStageError("stage.json must be a JSON object")
    host = doc.get("host", "battlefield")
    if host not in HOSTS:
        raise SbStageError(f"unknown host {host!r}")
    import bake
    try:
        bake.plan(doc, native=bool(meta.get("needs_native")))
    except Exception as e:  # bake reports bad input as exceptions
        raise SbStageError(f"stage.json does not bake: {e}") from None


def pack(doc, out, author=None, description=None, preview=None, needs_native=None):
    import bake
    import stagedoc
    plan, _warn = bake.plan(doc, native=True)
    if needs_native is None:
        st = plan.get("stats", {})
        needs_native = bool(st.get("native_behaviours") or st.get("native_objects") or any(
            isinstance(sh.get("behaviour"), dict) and sh["behaviour"].get("type") in stagedoc.NATIVE_ONLY
            for sh in doc.get("shapes", [])))
    meta = {"format": FORMAT, "format_version": FORMAT_VERSION, "name": doc.get("name", "Stage"),
            "host": doc.get("host", "battlefield"), "needs_native": needs_native, "made_with": "sbstage.py"}
    if author:
        meta["author"] = author
    if description:
        meta["description"] = description
    # Stored, not deflated: the game reads it itself (sb_editor_import_sbstage has no inflate), and it is small.
    with zipfile.ZipFile(out, "w", zipfile.ZIP_STORED) as z:
        z.writestr("stage.json", json.dumps(doc, indent=1))
        z.writestr("meta.json", json.dumps(meta, indent=1))
        if preview:
            z.write(preview, "preview.png")
    read(out)  # what we wrote must read back
    return meta


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("check")
    c.add_argument("file")
    p = sub.add_parser("pack")
    p.add_argument("stage")
    p.add_argument("-o", "--out", required=True)
    p.add_argument("--author")
    p.add_argument("--description")
    p.add_argument("--preview")
    a = ap.parse_args(argv)
    try:
        if a.cmd == "check":
            doc, meta, preview = read(a.file)
            print(f"{meta.get('name')}: {len(doc.get('shapes', []))} shapes, host {doc.get('host', 'battlefield')}, "
                  f"format {meta['format_version']}{', needs the native module' if meta.get('needs_native') else ''}"
                  f"{', preview' if preview else ''}")
        else:
            import mu_export
            pack(mu_export.load_doc(a.stage), a.out, a.author, a.description, a.preview)
            print(f"wrote {a.out}")
    except SbStageError as e:
        print(f"error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
