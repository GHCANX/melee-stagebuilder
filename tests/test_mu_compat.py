#!/usr/bin/env python3
"""Tests for scripts/mu_compat.py, the helper behind the watch-melee-unlocked workflow (no network)."""
import datetime
import os
import shutil
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "scripts"))
import mu_compat  # noqa: E402

BUMPED_FILES = (
    os.path.join("stagebuilder", "mu_export.py"),
    os.path.join("scripts", "install_native_module.py"),
    "README.md",
    os.path.join("docs", "stage_builder.md"),
)


def next_version(v):
    major, minor, patch = mu_compat.version_tuple(v)
    return f"{major}.{minor}.{patch + 1}"


class MuCompatTest(unittest.TestCase):
    def test_latest_tag_is_numeric_not_lexical(self):
        out = ("aaa\trefs/tags/v1.0.9\n"
               "bbb\trefs/tags/v1.0.62\n"
               "ccc\trefs/tags/v1.0.62^{}\n"
               "ddd\trefs/tags/v1.0.100-rc1\n"
               "eee\trefs/tags/nightly\n"
               "fff\trefs/tags/v1.0.7\n")
        self.assertEqual(mu_compat.latest_tag(out), "1.0.62")
        self.assertIsNone(mu_compat.latest_tag("abc\trefs/tags/nightly\n"))

    def test_tested_version_matches_exporter(self):
        sys.path.insert(0, os.path.join(REPO, "stagebuilder"))
        import mu_export
        self.assertEqual(mu_compat.tested_version(), mu_export.TESTED_MU_VERSION)

    def test_host_api(self):
        with tempfile.TemporaryDirectory() as d:
            hdr = os.path.join(d, mu_compat.HOST_API_HEADER)
            os.makedirs(os.path.dirname(hdr))
            with open(hdr, "w") as f:
                f.write("#pragma once\n/* MU_HOST_API_VERSION 7 in a comment */\n#define MU_HOST_API_VERSION 41\n")
            self.assertEqual(mu_compat.host_api(d), 41)
            with open(hdr, "w") as f:
                f.write("#define SOMETHING_ELSE 1\n")
            with self.assertRaises(SystemExit):
                mu_compat.host_api(d)

    def _copy_repo(self, d):
        for rel in BUMPED_FILES:
            os.makedirs(os.path.join(d, os.path.dirname(rel)), exist_ok=True)
            shutil.copyfile(os.path.join(REPO, rel), os.path.join(d, rel))

    def _read(self, d, rel):
        with open(os.path.join(d, rel), encoding="utf-8") as f:
            return f.read()

    def test_bump_updates_every_line(self):
        old = mu_compat.tested_version()
        new = next_version(old)
        with tempfile.TemporaryDirectory() as d:
            self._copy_repo(d)
            self.assertEqual(mu_compat.bump(new, 99, repo=d, today=datetime.date(2027, 1, 15)), old)
            self.assertEqual(mu_compat.tested_version(d), new)
            self.assertIn(f"Checked against v{new} (host API 99).", self._read(d, BUMPED_FILES[1]))
            readme = self._read(d, "README.md")
            self.assertIn(f"Tested with Melee Unlocked {new}.", readme)
            self.assertIn(f"(this exporter is checked against {new})", readme)
            docs = self._read(d, BUMPED_FILES[3])
            self.assertIn(f"Checked against Melee Unlocked {new} (January 2027;", docs)
            self.assertIn(f"{old} is ", docs)  # earlier releases stay in the host API list
            self.assertIn(f", {new} is 99)", docs)
            # Older than or the same as the tested release: refused, nothing written.
            with self.assertRaises(SystemExit):
                mu_compat.bump(new, 99, repo=d)

    def test_bump_keeps_crlf_line_ends(self):
        # Windows checkouts (core.autocrlf) have CRLF files; '$' must still match before \r\n.
        new = next_version(mu_compat.tested_version())
        with tempfile.TemporaryDirectory() as d:
            self._copy_repo(d)
            for rel in BUMPED_FILES:
                path = os.path.join(d, rel)
                with open(path, encoding="utf-8", newline="") as f:
                    text = f.read().replace("\r\n", "\n")
                with open(path, "w", encoding="utf-8", newline="") as f:
                    f.write(text.replace("\n", "\r\n"))
            mu_compat.bump(new, 41, repo=d)
            self.assertEqual(mu_compat.tested_version(d), new)
            for rel in BUMPED_FILES:
                with open(os.path.join(d, rel), "rb") as f:
                    data = f.read()
                self.assertEqual(data.count(b"\n"), data.count(b"\r\n"), rel)

    def test_bump_stops_when_a_line_moved(self):
        with tempfile.TemporaryDirectory() as d:
            self._copy_repo(d)
            with open(os.path.join(d, "README.md"), "w") as f:
                f.write("Nothing to update here.\n")
            with self.assertRaises(SystemExit):
                mu_compat.bump(next_version(mu_compat.tested_version()), 41, repo=d)


if __name__ == "__main__":
    unittest.main()
