"""Bagian 1: folder resource setengah jadi tidak boleh dianggap 'prepared'.

Kriteria kelengkapan meniru kontrak engine (crates/cxw-rust-prepare
check.rs + client damaged_prepared): manifest schema/minecraft, stamp
output_version, semua extras, tanpa *.json top-level kosong.
Jalankan: python -m unittest tests.test_rust_resources -v
"""
import json
import struct
import sys
import tempfile
import threading
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import launcher_core


def _png(width=1024, height=1024):
    return b"\x89PNG\r\n\x1a\n\x00\x00\x00\x0dIHDR" + struct.pack(">II", width, height) + b"\x00" * 8


def write_complete(resources: Path, *, schema=7, output_version=5, minecraft="26.3"):
    resources.mkdir(parents=True, exist_ok=True)
    (resources / "cxw-rust-resources.json").write_text(
        json.dumps({"schema": schema, "minecraft": minecraft}), encoding="utf-8")
    (resources / "cxw-rust-prepare.json").write_text(
        json.dumps({"output_version": output_version}), encoding="utf-8")
    (resources / "facts.json").write_text("{}", encoding="utf-8")
    assets = resources / "assets"
    for pack in launcher_core.RUST_BUILT_IN_PACKS:
        target = assets / pack
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(b"PKzip")
    background = assets / "minecraft/textures/gui/title/background"
    background.mkdir(parents=True, exist_ok=True)
    for face in range(6):
        (background / f"panorama_{face}.png").write_bytes(_png())
    (background / "panorama_overlay.png").write_bytes(b"overlay")
    font = assets / "minecraft/font"
    font.mkdir(parents=True, exist_ok=True)
    (font / "unifont.zip").write_bytes(b"zip")
    (assets / "pack.mcmeta").write_text("{}", encoding="utf-8")
    (assets / "minecraft/sounds.json").write_text("{}", encoding="utf-8")
    return resources


class RustResourcesBase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cxw-rust-test-"))
        self.old = (launcher_core.RUST_SYSTEM_DIR, launcher_core.LEGACY_RUST_DIR,
                    launcher_core.RUST_MINECRAFT_DIR, launcher_core._rust_contract_cache)
        launcher_core.RUST_SYSTEM_DIR = self.tmp / "data" / "cxw-rust-system"
        launcher_core.LEGACY_RUST_DIR = self.tmp / "data" / "minecraft-rust-edition"
        launcher_core.RUST_MINECRAFT_DIR = launcher_core.RUST_SYSTEM_DIR / "minecraft"
        launcher_core._rust_contract_cache = {
            "schema": 7, "output_version": 5, "minecraft": "26.3", "engine_version": "9.9.9"}
        (launcher_core.RUST_SYSTEM_DIR / "mods").mkdir(parents=True)  # skip mods copy

    def tearDown(self):
        (launcher_core.RUST_SYSTEM_DIR, launcher_core.LEGACY_RUST_DIR,
         launcher_core.RUST_MINECRAFT_DIR, launcher_core._rust_contract_cache) = self.old
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    @property
    def final(self):
        return launcher_core.RUST_SYSTEM_DIR / ".local" / "cxw-rust-system" / "26.3"

    @property
    def tmpdir(self):
        return self.final.with_name("26.3.tmp")


class CompletenessTest(RustResourcesBase):
    def test_complete_folder_passes(self):
        write_complete(self.final)
        self.assertTrue(launcher_core._rust_resources_complete(self.final))
        self.assertEqual(launcher_core.rust_system_resources(), self.final)

    def test_half_prepared_folder_fails_and_is_deleted(self):
        # Keadaan lama yang lolos cek lama (folder + subfolder saja).
        (self.final / "assets").mkdir(parents=True)
        self.assertFalse(launcher_core._rust_resources_complete(self.final))
        self.assertIsNone(launcher_core.rust_system_resources())
        self.assertFalse(self.final.exists())

    def test_missing_stamp_fails(self):
        write_complete(self.final)
        (self.final / "cxw-rust-prepare.json").unlink()
        self.assertFalse(launcher_core._rust_resources_complete(self.final))

    def test_stale_schema_fails(self):
        write_complete(self.final, schema=6)
        self.assertFalse(launcher_core._rust_resources_complete(self.final))

    def test_missing_extra_fails(self):
        write_complete(self.final)
        (self.final / "assets/minecraft/sounds.json").unlink()
        self.assertFalse(launcher_core._rust_resources_complete(self.final))

    def test_empty_top_level_json_fails(self):
        write_complete(self.final)
        (self.final / "gameplay-facts.json").write_text("", encoding="utf-8")
        self.assertFalse(launcher_core._rust_resources_complete(self.final))

    def test_bad_marker_fails_good_marker_passes(self):
        write_complete(self.final)
        (self.final / ".cxw-prepared").write_text(
            json.dumps({"minecraft_version": "26.2"}), encoding="utf-8")
        self.assertFalse(launcher_core._rust_resources_complete(self.final))
        (self.final / ".cxw-prepared").write_text(
            json.dumps({"minecraft_version": "26.3", "engine_version": "9.9.9"}), encoding="utf-8")
        self.assertTrue(launcher_core._rust_resources_complete(self.final))

    def test_no_children_fallback(self):
        other = self.final.parent / "9.9"
        write_complete(other, minecraft="9.9")
        self.assertIsNone(launcher_core.rust_system_resources())
        self.assertTrue(other.exists())  # versi lain tidak ikut terhapus


class EnsurePreparedTest(RustResourcesBase):
    def stub_downloads(self):
        old = (launcher_core.resolve_java, launcher_core._rust_ensure_minecraft_files,
               launcher_core.rust_system_prepare_executable, launcher_core.rust_system_lock_source)
        launcher_core.resolve_java = lambda *a, **k: str(self.tmp / "java" / "bin" / "java")
        launcher_core._rust_ensure_minecraft_files = lambda *a, **k: self.tmp / "server.jar"
        launcher_core.rust_system_prepare_executable = lambda settings=None: self.tmp / "fake-prepare"
        launcher_core.rust_system_lock_source = lambda: self.tmp / "research-lock.json"
        (self.tmp / "research-lock.json").write_text("{}", encoding="utf-8")
        self.addCleanup(lambda: setattr(launcher_core, "resolve_java", old[0]))
        self.addCleanup(lambda: setattr(launcher_core, "_rust_ensure_minecraft_files", old[1]))
        self.addCleanup(lambda: setattr(launcher_core, "rust_system_prepare_executable", old[2]))
        self.addCleanup(lambda: setattr(launcher_core, "rust_system_lock_source", old[3]))
        return old

    def output_of(self, cmd):
        return Path(cmd[cmd.index("--output") + 1])

    def test_cancel_mid_prepare_leaves_no_final_folder(self):
        self.stub_downloads()

        def run(cmd, cwd, env, cancel, log, tag):
            out = self.output_of(cmd)
            (out / "assets").mkdir(parents=True)  # hasil setengah jadi
            cancel.set()
            raise launcher_core.JavaDownloadCancelled("dibatalkan")

        old = launcher_core._run_rust_command
        launcher_core._run_rust_command = run
        self.addCleanup(lambda: setattr(launcher_core, "_run_rust_command", old))
        with self.assertRaises(launcher_core.JavaDownloadCancelled):
            launcher_core.ensure_rust_system_prepared("", None, threading.Event(), None)
        self.assertFalse(self.final.exists())
        self.assertFalse(self.tmpdir.exists())
        self.assertIsNone(launcher_core.rust_system_resources())
        self.assertFalse(launcher_core.rust_system_status()["prepared"])

    def test_success_writes_marker_and_renames(self):
        self.stub_downloads()

        def run(cmd, cwd, env, cancel, log, tag):
            write_complete(self.output_of(cmd))
            return 0, ["done"]

        old = launcher_core._run_rust_command
        launcher_core._run_rust_command = run
        self.addCleanup(lambda: setattr(launcher_core, "_run_rust_command", old))
        result = launcher_core.ensure_rust_system_prepared("", None, threading.Event(), None)
        self.assertEqual(result, self.final)
        self.assertFalse(self.tmpdir.exists())
        marker = json.loads((self.final / ".cxw-prepared").read_text(encoding="utf-8"))
        self.assertEqual(marker["minecraft_version"], "26.3")
        self.assertEqual(marker["engine_version"], "9.9.9")
        self.assertTrue(marker["prepared_at"])
        self.assertTrue(launcher_core.rust_system_status()["prepared"])

    def test_exit_zero_but_incomplete_is_rejected(self):
        self.stub_downloads()

        def run(cmd, cwd, env, cancel, log, tag):
            out = self.output_of(cmd)
            (out / "assets").mkdir(parents=True)  # exit 0 tapi tidak lengkap
            return 0, []

        old = launcher_core._run_rust_command
        launcher_core._run_rust_command = run
        self.addCleanup(lambda: setattr(launcher_core, "_run_rust_command", old))
        with self.assertRaises(RuntimeError):
            launcher_core.ensure_rust_system_prepared("", None, threading.Event(), None)
        self.assertFalse(self.final.exists())
        self.assertFalse(self.tmpdir.exists())


if __name__ == "__main__":
    unittest.main()
