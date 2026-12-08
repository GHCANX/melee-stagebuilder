#!/usr/bin/env python3
"""Local bridge server for editor/index.html: one-click Bake and Bake & Launch from your browser.

  python3 stagebuilder/serve.py --iso melee.iso [--melee path/to/melee_source.exe] [--port 8765]

Binds to 127.0.0.1 only. Opens editor/index.html at http://127.0.0.1:<port>/ and exposes:
  GET  /api/status   report whether --iso and --melee are configured
  POST /api/bake     bake the StageDoc JSON body into exported/<slug>/
  POST /api/launch   bake and launch Melee Unlocked with --mod-dir
  GET  /api/ingame   the native in-game editor's shapes (Mods/StageBuilder/ingame_stage.json beside the game)
                     and the last export from it

With --melee, a background thread also bakes exports asked for from the in-game editor (stage menu, Export):
the stage last launched from here plus the in-game shapes, into the output folder (stagebuilder/ingame.py).
"""
import argparse
import importlib
import json
import os
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
EDITOR_HTML = os.path.join(REPO, "editor", "index.html")
sys.path.insert(0, HERE)
import ingame  # noqa: E402
import iso as isolib  # noqa: E402
import mu_export  # noqa: E402
import stagedoc  # noqa: E402

_bake_lock = threading.Lock()


def export_fresh(*args, **kw):
    """mu_export.export with the baking code read again first. A server left running across a git pull would
    otherwise write plans in the old layout, which the rebuilt hsdtool refuses."""
    with _bake_lock:
        for m in (stagedoc, isolib, mu_export.bake, mu_export):
            importlib.reload(m)
        return mu_export.export(*args, **kw)


class IngameWatch:
    """Bakes exports the in-game editor asks for, and keeps the last result for the browser."""

    def __init__(self, mu_dir, iso_path=None, host_dat=None, out_dir="exported"):
        self.mu_dir, self.iso_path, self.host_dat, self.out_dir = mu_dir, iso_path, host_dat, out_dir
        self.last = None
        self.count = 0

    def poll(self):
        if not self.mu_dir or not (self.iso_path or self.host_dat):
            return None
        res = ingame.export_pending(self.mu_dir, lambda d, o: export_fresh(
            d, o, host_dat=self.host_dat, iso_path=self.iso_path, native=True), self.out_dir)
        if res is not None:
            self.count += 1
            res["id"] = self.count
            if res.get("ok"):
                res["slug"] = mu_export.slugify(res.get("name", "stage"))
            self.last = res
            print("in-game export:", res.get("zip") if res.get("ok") else "error: " + res.get("error", ""))
        return res

    def run(self, interval=1.0):
        import time
        while True:
            try:
                self.poll()
            except Exception as e:  # noqa: BLE001 - keep watching
                print("in-game export watch:", e)
            time.sleep(interval)


def make_handler(iso_path=None, host_dat=None, melee_exe=None, out_dir="exported", boot=True, game_dll=None,
                 watch=None):
    mu_dir = ingame.mu_dir_of(melee_exe)
    dll_info = {"path": game_dll, "outdated": not ingame.game_dll_current(game_dll)} if game_dll else None

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            pass

        def _send_json(self, code, payload):
            raw = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self):
            from urllib.parse import parse_qs, urlparse
            parsed = urlparse(self.path)
            if parsed.path in ("/", "/index.html"):
                with open(EDITOR_HTML, "rb") as f:
                    raw = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            if parsed.path == "/api/status":
                self._send_json(200, {
                    "ok": True,
                    "has_iso": bool(iso_path or host_dat),
                    "has_melee": bool(melee_exe and iso_path),
                    "out": out_dir,
                })
                return
            if parsed.path == "/api/ingame":
                p = ingame.path(mu_dir, ingame.INGAME) if mu_dir else None
                exists = bool(p and os.path.isfile(p))
                layer = ingame.read_layer_settled(mu_dir) if exists else None
                self._send_json(200, {
                    "ok": True,
                    "available": bool(mu_dir),
                    "path": p,
                    "exists": exists,
                    # false while the game is half way through writing it: the browser keeps what it has
                    "readable": layer is not None or not exists,
                    "mtime": os.path.getmtime(p) if exists else None,
                    "layer": {k: (layer or {}).get(k) or [] for k in ingame.PLACED} if layer is not None or not exists
                    else None,
                    "export": watch.last if watch else None,
                    "game_dll": dll_info,
                })
                return
            if parsed.path == "/api/stages":
                ex_dir = os.path.join(REPO, "examples")
                examples = sorted(n for n in os.listdir(ex_dir) if n.endswith(".json")) if os.path.isdir(ex_dir) else []
                self._send_json(200, {"ok": True, "examples": examples})
                return
            if parsed.path == "/api/stage":
                qs = parse_qs(parsed.query)
                name = os.path.basename((qs.get("name") or [""])[0])
                target = os.path.join(REPO, "examples", name)
                if not name.endswith(".json") or not os.path.isfile(target):
                    self.send_error(404)
                    return
                with open(target, "rb") as f:
                    raw = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            if parsed.path == "/api/download":
                qs = parse_qs(parsed.query)
                slug = mu_export.slugify((qs.get("slug") or [""])[0])
                zpath = os.path.join(out_dir, slug, slug + ".zip")
                if not os.path.isfile(zpath):
                    self.send_error(404)
                    return
                with open(zpath, "rb") as f:
                    raw = f.read()
                self.send_response(200)
                self.send_header("Content-Type", "application/zip")
                self.send_header("Content-Disposition", f'attachment; filename="{slug}.zip"')
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)
                return
            self.send_error(404)

        def do_POST(self):
            if self.path not in ("/api/bake", "/api/launch"):
                self.send_error(404)
                return
            length = int(self.headers.get("Content-Length", "0"))
            body = self.rfile.read(length)
            try:
                req = json.loads(body.decode("utf-8"))
                doc = req["doc"] if "doc" in req else req
                native = bool(req.get("native", False))
                mex = bool(req.get("mex", False))
            except Exception as e:
                self._send_json(400, {"ok": False, "error": f"bad JSON: {e}"})
                return
            if not iso_path and not host_dat:
                self._send_json(400, {"ok": False, "error": "server started without --iso or --host-dat"})
                return
            try:
                r = export_fresh(doc, out_dir, host_dat=host_dat, iso_path=iso_path, mex=mex, native=native)
            except (stagedoc.DocError, isolib.IsoError, Exception) as e:
                self._send_json(400, {"ok": False, "error": str(e)})
                return
            launched = False
            if self.path == "/api/launch":
                if not (melee_exe and iso_path):
                    self._send_json(400, {"ok": False, "error": "launch needs both --melee and --iso"})
                    return
                if mu_dir:
                    try:  # the in-game layer keeps only what this stage does not bake; exports start from it
                        ingame.remember_launch(mu_dir, doc, r.get("plan"))
                    except OSError as e:
                        r["warnings"].append(f"could not update the in-game editor's files: {e}")
                mu_export.launch(melee_exe, iso_path, r["files"], r["plan"].get("host", "battlefield"),
                                 boot=boot and not req.get("menu", False), game_dll=game_dll,
                                 stage_id=r.get("stage_id"))
                launched = True
            self._send_json(200, {
                "ok": True,
                "slug": mu_export.slugify(r["plan"]["name"]),
                "zip": r["zip"],
                "files": r["files"],
                "warnings": r["warnings"],
                "launched": launched,
            })

    return Handler


def main(argv=None):
    ap = argparse.ArgumentParser(description="Serve editor/index.html with one-click Bake & Launch (Linux/macOS/Windows)")
    ap.add_argument("--iso", default=os.environ.get("MELEE_ISO"), help="path to your Melee NTSC 1.02 ISO ($MELEE_ISO)")
    ap.add_argument("--host-dat", help="pre-extracted host .dat (for testing without an ISO)")
    ap.add_argument("--melee", default=os.environ.get("MELEE_UNLOCKED"),
                    help="Melee Unlocked install folder, game binary (melee_source / melee_source.exe) or launcher ($MELEE_UNLOCKED)")
    ap.add_argument("--menu", action="store_true",
                    help="Bake & Launch starts on the main menu instead of going straight into a match on the stage")
    ap.add_argument("--game-dll", default=os.environ.get("MELEE_GAME_DLL"), metavar="MELEE_GAME_SO",
                    help="game library to load (MELEE_GAME_DLL), e.g. a build with the native in-game editor; "
                         "default: the release's game-library/ build for the installed Melee Unlocked version")
    ap.add_argument("--no-ingame-editor", action="store_true",
                    help="do not load the release's bundled in-game editor library")
    ap.add_argument("-o", "--out", default="exported", help="output directory (default: exported/)")
    ap.add_argument("--port", type=int, default=8765, help="port on 127.0.0.1 (default: 8765)")
    ap.add_argument("--open", action="store_true", help="open the editor in your default browser")
    a = ap.parse_args(argv)
    melee_exe = mu_export.resolve_melee_exe(a.melee) if a.melee else None
    version = mu_export.mu_version(melee_exe) if melee_exe else None
    game_dll = None if a.no_ingame_editor else a.game_dll
    if melee_exe and not game_dll and not a.no_ingame_editor:
        game_dll = mu_export.bundled_game_dll(version)
    watch = IngameWatch(ingame.mu_dir_of(melee_exe), a.iso, a.host_dat, a.out) if melee_exe else None
    if watch:
        threading.Thread(target=watch.run, daemon=True).start()
    srv = ThreadingHTTPServer(("127.0.0.1", a.port), make_handler(a.iso, a.host_dat, melee_exe, a.out,
                                                                         boot=not a.menu, game_dll=game_dll,
                                                                         watch=watch))
    url = f"http://127.0.0.1:{a.port}/"
    print(f"Stage Builder running at {url}  (Ctrl+C to stop)")
    if melee_exe:
        print(f"Melee Unlocked: {version or 'version not found'} ({melee_exe})")
        for n in mu_export.mu_notes(version):
            print("note:", n)
        if game_dll:
            print(f"In-game editor: {game_dll}")
            if not ingame.game_dll_current(game_dll):
                print("warning: that game library is older than this editor (no live sync, ledges, Export or one-way shapes in "
                      "the game); rebuild it: python3 scripts/install_native_module.py <Melee Unlocked source> --build")
        elif not a.no_ingame_editor and mu_export.bundled_game_dll_versions() and \
                sys.platform.startswith("linux"):
            print("note: the in-game editor library in game-library/ is for Melee Unlocked "
                  f"{', '.join(mu_export.bundled_game_dll_versions())}, not {version or 'this install'}, so it is "
                  "off; download the matching release or build one (README, The editors)")
    if a.open:
        import webbrowser
        webbrowser.open(url)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        srv.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
