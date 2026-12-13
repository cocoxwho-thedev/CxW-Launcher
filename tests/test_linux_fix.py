"""Bagian 2 (Linux): stack limit anak, folder game per-user + migrasi saves,
self-heal folder tak bisa ditulis, --game-dir eksplisit, data dir XDG.
Bagian yang butuh POSIX asli diuji dengan modul resource palsu di host;
jalur POSIX nyata diuji terpisah di container Linux (lihat laporan)."""
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import config
import launcher_core


class StackHelpersTest(unittest.TestCase):
    def fake_resource(self, soft, hard):
        fake = types.ModuleType("resource")
        fake.RLIM_INFINITY = -1
        fake.RLIMIT_STACK = 3
        calls = []
        fake.getrlimit = lambda _r: (soft, hard)
        fake.setrlimit = lambda _r, limits: calls.append(limits)
        return fake, calls

    def test_preexec_raises_soft_to_target_when_hard_unlimited(self):
        fake, calls = self.fake_resource(8 * 1024 * 1024, -1)
        with mock.patch.dict(sys.modules, {"resource": fake}), \
                mock.patch.object(launcher_core.os, "name", "posix"):
            preexec = launcher_core.rust_stack_preexec()
            preexec()
        self.assertEqual(calls, [(launcher_core.RUST_SYSTEM_STACK_KIB * 1024, -1)])

    def test_preexec_caps_soft_at_hard_limit(self):
        hard = 64 * 1024 * 1024
        fake, calls = self.fake_resource(8 * 1024 * 1024, hard)
        with mock.patch.dict(sys.modules, {"resource": fake}), \
                mock.patch.object(launcher_core.os, "name", "posix"):
            launcher_core.rust_stack_preexec()()
        self.assertEqual(calls, [(hard, hard)])

    def test_preexec_noop_when_soft_already_enough(self):
        soft = launcher_core.RUST_SYSTEM_STACK_KIB * 1024
        fake, calls = self.fake_resource(soft, -1)
        with mock.patch.dict(sys.modules, {"resource": fake}), \
                mock.patch.object(launcher_core.os, "name", "posix"):
            launcher_core.rust_stack_preexec()()
        self.assertEqual(calls, [])

    def test_limits_text_and_none_off_posix(self):
        fake, _calls = self.fake_resource(8192 * 1024, -1)
        with mock.patch.dict(sys.modules, {"resource": fake}), \
                mock.patch.object(launcher_core.os, "name", "posix"):
            self.assertEqual(launcher_core._rust_stack_limits(), (8192 * 1024, -1))
            text = launcher_core.rust_stack_limits_text((8192 * 1024, -1))
        self.assertEqual(text, "soft=8192 KiB, hard=unlimited")
        self.assertIsNone(launcher_core.rust_stack_preexec())  # host Windows di CI ini


class RustJdkTest(unittest.TestCase):
    def _home_with(self, root: Path, javac: bool) -> Path:
        bin_dir = root / "java-25" / "bin"
        bin_dir.mkdir(parents=True)
        (bin_dir / "java.exe").write_bytes(b"MZ")
        if javac:
            (bin_dir / "javac.exe").write_bytes(b"MZ")
        return bin_dir / "java.exe"

    def test_jre_without_javac_downloads_jdk(self):
        tmp = Path(tempfile.mkdtemp(prefix="cxw-jdk-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        jre_exe = self._home_with(tmp / "jre", javac=False)
        jdk_exe = self._home_with(tmp / "jdk", javac=True)
        calls = []
        def fake_download(major, arch, kind, progress=None, cancel=None):
            calls.append((major, arch, kind))
            return jdk_exe
        with mock.patch.object(launcher_core, "resolve_java", return_value=jre_exe), \
                mock.patch.object(launcher_core, "_download_java_arch", fake_download):
            exe, home = launcher_core._ensure_rust_jdk()
        self.assertEqual(calls[0][2], "jdk")
        self.assertTrue((Path(home) / "bin" / "javac.exe").is_file())

    def test_existing_jdk_reused_without_download(self):
        tmp = Path(tempfile.mkdtemp(prefix="cxw-jdk-"))
        self.addCleanup(lambda: __import__("shutil").rmtree(tmp, ignore_errors=True))
        exe = self._home_with(tmp / "jdk", javac=True)
        with mock.patch.object(launcher_core, "resolve_java", return_value=exe), \
                mock.patch.object(launcher_core, "_download_java_arch",
                                  side_effect=AssertionError("tidak boleh unduh")):
            _exe, home = launcher_core._ensure_rust_jdk()
        self.assertEqual(Path(home), exe.parent.parent)


class GameDirTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cxw-game-dir-"))
        self.old = (launcher_core.RUST_SYSTEM_DIR, config.BASE_DIR, config.CACHE_DIR)
        launcher_core.RUST_SYSTEM_DIR = self.tmp / "data" / "cxw-rust-system"
        config.BASE_DIR = self.tmp / "data"
        config.CACHE_DIR = self.tmp / "cache"
        self.addCleanup(self.restore)

    def restore(self):
        launcher_core.RUST_SYSTEM_DIR, config.BASE_DIR, config.CACHE_DIR = self.old
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_primary_game_dir_created_and_writable(self):
        chosen, warning = launcher_core.ensure_rust_game_dir()
        self.assertEqual(chosen, launcher_core.RUST_SYSTEM_DIR / "game")
        self.assertEqual(warning, "")
        self.assertTrue((chosen / "saves").is_dir())

    def test_legacy_saves_migrated_once_without_overwrite(self):
        legacy = self.tmp / "opt" / "saves"
        (legacy / "World1").mkdir(parents=True)
        (legacy / "World1" / "level.dat").write_text("world", encoding="utf-8")
        (legacy / "keep.txt").write_text("baru", encoding="utf-8")
        chosen, _warning = launcher_core.ensure_rust_game_dir(legacy_saves=legacy)
        saves = chosen / "saves"
        self.assertEqual((saves / "World1" / "level.dat").read_text(encoding="utf-8"), "world")
        self.assertTrue((chosen / ".cxw-saves-migrated.json").is_file())
        # File baru di legacy setelah migrasi tidak ikut (sekali jalan, marker).
        (legacy / "late.txt").write_text("late", encoding="utf-8")
        (saves / "keep.txt").write_text("asli", encoding="utf-8")
        launcher_core.ensure_rust_game_dir(legacy_saves=legacy)
        self.assertFalse((saves / "late.txt").exists())
        self.assertEqual((saves / "keep.txt").read_text(encoding="utf-8"), "asli")

    def test_self_heal_when_primary_unwritable(self):
        blocker = self.tmp / "blocker"
        blocker.write_text("file", encoding="utf-8")
        launcher_core.RUST_SYSTEM_DIR = blocker / "cxw-rust-system"  # di bawah FILE
        chosen, warning = launcher_core.ensure_rust_game_dir()
        self.assertEqual(chosen, self.tmp / "data" / "cxw-rust-game")
        self.assertIn("tidak bisa ditulis", warning)
        self.assertTrue((chosen / "saves").is_dir())

    def test_launch_command_passes_game_dir_explicitly(self):
        exe = Path("C:/game/cxw-rust-system.exe")
        cmd, cwd = launcher_core.rust_launch_command(exe, ["--resources", "R"], game_dir=Path("G"))
        self.assertEqual(cmd[-2:], ["--game-dir", "G"])
        self.assertEqual(Path(cwd), Path("G"))
        cmd2, cwd2 = launcher_core.rust_launch_command(exe, ["--resources", "R"])
        self.assertNotIn("--game-dir", cmd2)
        self.assertEqual(Path(cwd2), exe.parent)


class XdgDataDirTest(unittest.TestCase):
    def test_linux_xdg_data_home_used(self):
        xdg = str(Path(tempfile.gettempdir()) / "cxw-xdg-data")  # absolut di host Windows/Linux
        with mock.patch.object(config.sys, "platform", "linux"), \
                mock.patch.dict(config.os.environ, {"XDG_DATA_HOME": xdg}, clear=False):
            result = config._app_data_dir()
        self.assertEqual(str(result), str(Path(xdg) / config.DATA_DIRECTORY_NAME))

    def test_linux_relative_xdg_ignored(self):
        with mock.patch.object(config.sys, "platform", "linux"), \
                mock.patch.dict(config.os.environ, {"XDG_DATA_HOME": "relative/path"}, clear=False):
            result = config._app_data_dir()
        self.assertTrue(str(result).endswith(str(Path(".local/share") / config.DATA_DIRECTORY_NAME)))


if __name__ == "__main__":
    unittest.main()
