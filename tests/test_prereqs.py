#!/usr/bin/env python3
"""Tests for stagebuilder/prereqs.py (the launchers' Pillow and .NET 10 check) and the bundled game library lookup.

No network: the .NET download itself runs in CI's launcher job, on a Debian image with nothing installed.
"""
import io
import os
import sys
import tarfile
import tempfile
import unittest
from unittest import mock

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(REPO, "stagebuilder"))
import mu_export  # noqa: E402
import prereqs  # noqa: E402

RELEASES = {"releases": [
    {"release-version": "8.0.34",
     "runtime": {"version": "8.0.34", "files": [
         {"name": "dotnet-runtime-linux-x64.tar.gz", "url": "https://x/rt-linux.tgz", "hash": "AB"},
         {"name": "dotnet-runtime-win-x64.exe", "url": "https://x/rt.exe", "hash": "CD"},
         {"name": "dotnet-runtime-win-x64.zip", "url": "https://x/rt-win.zip", "hash": "EF"}]},
     "sdk": {"version": "8.0.428", "files": [
         {"name": "dotnet-sdk-linux-x64.tar.gz", "url": "https://x/sdk-linux.tgz", "hash": "12"}]}},
    {"release-version": "8.0.33", "runtime": {"version": "8.0.33", "files": [
        {"name": "dotnet-runtime-osx-arm64.tar.gz", "url": "https://x/old-osx.tgz", "hash": "34"}]}},
]}


class DotnetTest(unittest.TestCase):
    def test_has_major_runtime_and_sdk(self):
        runtimes = ("Microsoft.AspNetCore.App 10.0.1 [/usr/lib/dotnet/shared/Microsoft.AspNetCore.App]\n"
                    "Microsoft.NETCore.App 9.0.1 [/usr/lib/dotnet/shared/Microsoft.NETCore.App]\n")
        self.assertFalse(prereqs.has_major(runtimes, "Microsoft.NETCore.App"))  # ASP.NET 10 alone is not enough
        self.assertTrue(prereqs.has_major(runtimes + "Microsoft.NETCore.App 10.0.1 [/x]\n", "Microsoft.NETCore.App"))
        # hsdtool rolls forward to a newer major runtime, and a newer SDK builds net10.0.
        self.assertTrue(prereqs.has_major("Microsoft.NETCore.App 11.0.0 [/x]\n", "Microsoft.NETCore.App"))
        self.assertTrue(prereqs.has_major("10.0.100 [/usr/lib/dotnet/sdk]\n", None))
        self.assertFalse(prereqs.has_major("8.0.428 [/usr/lib/dotnet/sdk]\n", None))
        self.assertFalse(prereqs.has_major("", None))

    def test_pick_download_newest_archive_for_rid(self):
        self.assertEqual(prereqs.pick_download(RELEASES, "runtime", "linux-x64"),
                         ("8.0.34", "https://x/rt-linux.tgz", "ab"))
        self.assertEqual(prereqs.pick_download(RELEASES, "runtime", "win-x64")[1], "https://x/rt-win.zip")
        self.assertEqual(prereqs.pick_download(RELEASES, "sdk", "linux-x64")[0], "8.0.428")
        self.assertEqual(prereqs.pick_download(RELEASES, "runtime", "osx-arm64")[0], "8.0.33")
        with self.assertRaises(SystemExit):
            prereqs.pick_download(RELEASES, "sdk", "osx-arm64")

    def test_rid(self):
        cases = [("linux", "x86_64", "linux-x64"), ("linux", "aarch64", "linux-arm64"),
                 ("darwin", "arm64", "osx-arm64"), ("win32", "AMD64", "win-x64")]
        for plat, machine, rid in cases:
            with mock.patch.object(prereqs.sys, "platform", plat), \
                    mock.patch.object(prereqs.platform, "machine", return_value=machine), \
                    mock.patch.object(prereqs.platform, "libc_ver", return_value=("glibc", "2.39")), \
                    mock.patch.object(prereqs.os.path, "exists", return_value=False):
                self.assertEqual(prereqs.dotnet_rid(), rid)

    def test_archive_paths_outside_the_folder_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = os.path.join(tmp, "bad.tar.gz")
            with tarfile.open(archive, "w:gz") as t:
                data = b"x"
                info = tarfile.TarInfo("../escaped")
                info.size = len(data)
                t.addfile(info, io.BytesIO(data))
            dest = os.path.join(tmp, "dotnet")
            os.makedirs(dest)
            with self.assertRaises(SystemExit):
                prereqs._safe_extract(archive, dest)
            self.assertFalse(os.path.exists(os.path.join(tmp, "escaped")))

    def test_find_dotnet_skips_a_dotnet_older_than_10(self):
        prereqs._found.clear()
        listings = {"/a/dotnet": "Microsoft.NETCore.App 8.0.22 [/a]\n", "/b/dotnet": "Microsoft.NETCore.App 10.0.2 [/b]\n"}
        with mock.patch.object(prereqs, "dotnet_candidates", return_value=["/a/dotnet", "/b/dotnet"]), \
                mock.patch.object(prereqs, "_list", side_effect=lambda c, what: listings[c]):
            self.assertEqual(prereqs.find_dotnet(need_sdk=False), "/b/dotnet")
        prereqs._found.clear()

    def test_check_only_reports(self):
        prereqs._found.clear()
        with mock.patch.object(prereqs, "find_dotnet", return_value=None), \
                mock.patch.object(prereqs, "pillow_ok", return_value=True), \
                mock.patch.object(prereqs, "install_dotnet") as install, \
                mock.patch("sys.stderr", new_callable=io.StringIO) as err:
            self.assertEqual(prereqs.main(["--check"]), 1)
        install.assert_not_called()
        self.assertIn(".NET 10", err.getvalue())


class BundledGameLibraryTest(unittest.TestCase):
    def test_lookup_by_installed_version(self):
        with tempfile.TemporaryDirectory() as tmp:
            so = os.path.join(tmp, "melee_game-mu1.0.62-linux-x86_64.so")
            open(so, "wb").close()
            with mock.patch.object(mu_export, "GAME_LIBRARY_DIR", tmp), \
                    mock.patch.object(mu_export.sys, "platform", "linux"), \
                    mock.patch.object(mu_export.platform, "machine", return_value="x86_64"):
                self.assertEqual(mu_export.bundled_game_dll("1.0.62"), so)
                self.assertIsNone(mu_export.bundled_game_dll("1.0.63"))
                self.assertIsNone(mu_export.bundled_game_dll(None))
                self.assertEqual(mu_export.bundled_game_dll_versions(), ["1.0.62"])
            with mock.patch.object(mu_export, "GAME_LIBRARY_DIR", tmp), \
                    mock.patch.object(mu_export.sys, "platform", "win32"):
                self.assertIsNone(mu_export.bundled_game_dll("1.0.62"))


if __name__ == "__main__":
    unittest.main()
