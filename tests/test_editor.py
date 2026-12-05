#!/usr/bin/env python3
"""Tests for editor/index.html: JS syntax, vocabulary parity with stagedoc.py/bake.py, and STARTER bake check."""
import json
import os
import re
import shutil
import subprocess
import sys
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EDITOR_HTML = os.path.join(REPO, "editor", "index.html")
sys.path.insert(0, os.path.join(REPO, "stagebuilder"))
import bake  # noqa: E402
import stagedoc  # noqa: E402


def _extract_script():
    with open(EDITOR_HTML, encoding="utf-8") as f:
        html = f.read()
    m = re.search(r"<script>([\s\S]*?)</script>", html)
    if not m:
        raise AssertionError("No <script> block found in editor/index.html")
    return m.group(1)


class EditorTests(unittest.TestCase):
    def test_js_syntax_and_vocabulary_parity(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        script = _extract_script()
        # Check full syntax and extract pure constants + STARTER + lineCount logic
        probe = r"""
const fs = require("fs");
const html = fs.readFileSync(process.argv[1], "utf8");
const src = html.match(/<script>([\s\S]*?)<\/script>/)[1];
// 1. Validate complete JS syntax
new Function(src);
// 2. Evaluate the pure vocabulary/geometry prefix up to `// ---- state ----`
const prefix = src.split("// ---- state ----")[0];
const out = new Function(prefix + "\nreturn {KINDS, SOLIDITY, TEXTURES, PROP_KINDS, MUSIC, BACKGROUNDS, BEHAVIOURS, ITEMS, MAX_LINES, STARTER};")();
process.stdout.write(JSON.stringify(out));
"""
        res = subprocess.run([node, "-e", probe, EDITOR_HTML], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        ed = json.loads(res.stdout)
        self.assertEqual(ed["KINDS"], stagedoc.KINDS)
        self.assertEqual(ed["SOLIDITY"], stagedoc.SOLIDITY)
        self.assertEqual(ed["TEXTURES"], stagedoc.TEXTURES)
        self.assertEqual(ed["PROP_KINDS"], stagedoc.PROP_KINDS)
        self.assertEqual(ed["MUSIC"], stagedoc.MUSIC)
        self.assertEqual(ed["BACKGROUNDS"], bake.BACKGROUNDS)
        self.assertEqual(ed["BEHAVIOURS"], stagedoc.BEHAVIOURS)
        self.assertEqual(ed["ITEMS"], stagedoc.ITEMS)
        self.assertEqual(ed["MAX_LINES"], bake.MAX_LINES - bake.LIVE_POOL_LINES)

        # STARTER must bake with no warnings
        plan, warn = bake.plan(ed["STARTER"])
        self.assertEqual(warn, [], f"STARTER produced warnings: {warn}")
        self.assertGreater(plan["stats"]["lines"], 1)

    def test_binary_stagedoc_unpack_in_browser(self):
        node = shutil.which("node")
        if not node:
            self.skipTest("node not installed")
        with open(os.path.join(REPO, "examples", "demo.json"), encoding="utf-8") as f:
            demo = json.load(f)
        blob = stagedoc.pack(demo)
        import base64
        b64 = base64.b64encode(blob).decode("ascii")
        probe = r"""
const fs = require("fs");
const html = fs.readFileSync(process.argv[1], "utf8");
const src = html.match(/<script>([\s\S]*?)<\/script>/)[1];
const prefix = src.split("// ---- state ----")[0];
const fnMatch = src.match(/function unpackStageDoc\(buf\) \{[\s\S]*?\n\}/);
if (!fnMatch) throw new Error("unpackStageDoc not found");
const unpack = new Function(prefix + "\n" + fnMatch[0] + "\nreturn unpackStageDoc;")();
const raw = Buffer.from(process.argv[2], "base64");
const ab = raw.buffer.slice(raw.byteOffset, raw.byteOffset + raw.byteLength);
process.stdout.write(JSON.stringify(unpack(ab)));
"""
        res = subprocess.run([node, "-e", probe, EDITOR_HTML, b64], capture_output=True, text=True)
        self.assertEqual(res.returncode, 0, res.stderr)
        doc = json.loads(res.stdout)
        plan, _ = bake.plan(doc)
        self.assertEqual(plan["name"], demo["name"])
        self.assertEqual(plan["stats"]["shapes"], len(demo["shapes"]))


if __name__ == "__main__":
    unittest.main()
