"""Sistem run CxW Rust System per-OS: refresh bundle macOS, exec-bit POSIX,
nama aset release engine, safe extract, dan deteksi Android.
Jalankan: python -m unittest tests.test_rust_run_system -v
"""
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import launcher_core


class MacosBundleRefreshTest(unittest.TestCase):
    def test_bundle_refreshes_when_client_size_changes(self):
        tmp = Path(tempfile.mkdtemp(prefix="cxw-macos-bundle-"))
        old_root = launcher_core.RUST_SYSTEM_DIR
        launcher_core.RUST_SYSTEM_DIR = tmp / "data" / "cxw-rust-system"
        try:
            client = tmp / "cxw-rust-system"
            client.write_bytes(b"new client binary, longer than before")
            app = launcher_core._macos_rust_app_path(client)
            bundle_exe = app / "Contents" / "MacOS" / "cxw-rust-system"
            bundle_exe.parent.mkdir(parents=True)
            bundle_exe.write_bytes(b"old")
            # Same mtime on both (copy2 preserves mtimes): size must trigger refresh.
            ts = 1_700_000_000
            os.utime(client, (ts, ts))
            os.utime(bundle_exe, (ts, ts))
            codesign_calls = []
            with mock.patch.object(launcher_core.shutil, "which",
                                   lambda name: "/usr/bin/codesign" if name == "codesign" else None), \
                    mock.patch.object(launcher_core.subprocess, "run",
                                      lambda *a, **k: codesign_calls.append(a[0])):
                result = launcher_core.install_macos_rust_app(client)
            self.assertEqual(result, app)
            self.assertEqual(bundle_exe.read_bytes(), b"new client binary, longer than before")
            self.assertTrue(codesign_calls, "codesign harus dipanggil untuk bundle")
            self.assertIn(str(app), codesign_calls[0])
        finally:
            launcher_core.RUST_SYSTEM_DIR = old_root
            import shutil
            shutil.rmtree(tmp, ignore_errors=True)


class EnsureExecutableTest(unittest.TestCase):
    def test_chmods_when_not_executable_on_posix(self):
        calls = []
        target = Path("cxw-rust-system")
        with mock.patch.object(launcher_core.os, "name", "posix"), \
                mock.patch.object(launcher_core.os, "access", lambda p, m: False), \
                mock.patch.object(launcher_core.os, "chmod", lambda p, mode: calls.append((p, mode))):
            self.assertEqual(launcher_core._ensure_executable(target), target)
        self.assertEqual(calls, [(target, 0o755)])

    def test_no_chmod_when_already_executable_or_windows(self):
        calls = []
        target = Path("cxw-rust-system.exe")
        with mock.patch.object(launcher_core.os, "name", "posix"), \
                mock.patch.object(launcher_core.os, "access", lambda p, m: True), \
                mock.patch.object(launcher_core.os, "chmod", lambda p, mode: calls.append((p, mode))):
            launcher_core._ensure_executable(target)
        with mock.patch.object(launcher_core.os, "name", "nt"), \
                mock.patch.object(launcher_core.os, "chmod", lambda p, mode: calls.append((p, mode))):
            launcher_core._ensure_executable(target)
        self.assertEqual(calls, [])


class ReleaseAssetTest(unittest.TestCase):
    def test_asset_names_map_launcher_arch_to_engine_arch(self):
        with mock.patch.object(launcher_core, "_rust_game_version", lambda: "26.3"):
            self.assertEqual(
                launcher_core.rust_release_asset_names("linux", "amd64"),
                ["CxW-Rust-System-linux-x86_64-mc26.3.zip", "CxW-Rust-System-linux-x86_64.zip"])
            self.assertEqual(
                launcher_core.rust_release_asset_names("windows", "x64")[0],
                "CxW-Rust-System-windows-x64-mc26.3.zip")
            self.assertEqual(launcher_core.rust_release_asset_names("android", "arm64-v8a"), [])

    def test_select_skips_prerelease_and_prefers_mc_naming(self):
        def asset(name):
            return {"name": name, "browser_download_url": f"https://example.test/{name}"}
        releases = [
            {"tag_name": "v9.9.9", "prerelease": True,
             "assets": [asset("CxW-Rust-System-linux-x86_64-mc26.4.zip")]},
            {"tag_name": "v2.0.0", "assets": [
                asset("CxW-Rust-System-linux-x86_64.zip"),
                asset("CxW-Rust-System-linux-x86_64-mc26.3.zip"),
                asset("CxW-Rust-System-windows-x64-mc26.3.zip")]},
        ]
        release, chosen = launcher_core._select_rust_release_asset(releases, "linux", "amd64")
        self.assertEqual(release["tag_name"], "v2.0.0")
        self.assertEqual(chosen["name"], "CxW-Rust-System-linux-x86_64-mc26.3.zip")


class SafeExtractTest(unittest.TestCase):
    def test_traversal_member_is_refused(self):
        tmp = Path(tempfile.mkdtemp(prefix="cxw-zip-"))
        archive = tmp / "bad.zip"
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr("../evil.txt", "x")
            zf.writestr("ok.txt", "y")
        with self.assertRaises(RuntimeError):
            launcher_core._safe_extract_zip(archive, tmp / "out")
        self.assertFalse((tmp / "evil.txt").exists())

    def test_symlink_member_is_refused(self):
        tmp = Path(tempfile.mkdtemp(prefix="cxw-zip-"))
        archive = tmp / "link.zip"
        info = zipfile.ZipInfo("link")
        info.create_system = 3
        info.external_attr = 0o120777 << 16
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr(info, "/etc/passwd")
        with self.assertRaises(RuntimeError):
            launcher_core._safe_extract_zip(archive, tmp / "out")

    def test_plain_zip_extracts(self):
        tmp = Path(tempfile.mkdtemp(prefix="cxw-zip-"))
        archive = tmp / "ok.zip"
        with zipfile.ZipFile(archive, "w") as zf:
            zf.writestr("pkg/cxw-rust-system", "bin")
        launcher_core._safe_extract_zip(archive, tmp / "out")
        self.assertEqual((tmp / "out" / "pkg" / "cxw-rust-system").read_text(), "bin")


class AndroidDetectTest(unittest.TestCase):
    def test_android_env_detected(self):
        with mock.patch.dict(os.environ, {"ANDROID_ARGUMENT": "1"}):
            self.assertTrue(launcher_core._is_android())
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertFalse(launcher_core._is_android())


if __name__ == "__main__":
    unittest.main()
