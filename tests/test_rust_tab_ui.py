"""UI Bagian 1/2: tombol utama 'Install' bila belum prepared, dialog
fast-exit 'No prepared game files'. Butuh PyQt6; dilewati bila tidak ada.
Jalankan: python -m unittest tests.test_rust_tab_ui -v
"""
import json
import os
import sys
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6.QtWidgets import QApplication
    import launcher_core
    import main as launcher_main
    try:
        from tests.test_rust_resources import write_complete
    except ImportError:
        from test_rust_resources import write_complete
    HAVE_QT = True
except Exception:  # noqa: BLE001 - lingkungan tanpa Qt: tes UI dilewati
    HAVE_QT = False


class _Settings:
    def __init__(self, mc_dir):
        self._mc_dir = mc_dir

    def get(self, key, default=None):
        return default if default is not None else ""

    @property
    def minecraft_dir(self):
        return self._mc_dir


@unittest.skipUnless(HAVE_QT, "PyQt6 tidak tersedia")
class RustTabUiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="cxw-rust-ui-"))
        self.old = (launcher_core.RUST_SYSTEM_DIR, launcher_core.LEGACY_RUST_DIR,
                    launcher_core.RUST_MINECRAFT_DIR, launcher_core._rust_contract_cache,
                    launcher_core._find_rust_system_executable)
        launcher_core.RUST_SYSTEM_DIR = self.tmp / "cxw-rust-system"
        launcher_core.LEGACY_RUST_DIR = self.tmp / "minecraft-rust-edition"
        launcher_core.RUST_MINECRAFT_DIR = launcher_core.RUST_SYSTEM_DIR / "minecraft"
        launcher_core._rust_contract_cache = {
            "schema": 7, "output_version": 5, "minecraft": "26.3", "engine_version": "9.9.9"}
        exe = self.tmp / launcher_core.RUST_SYSTEM_BINARY
        exe.write_bytes(b"MZ")
        launcher_core._find_rust_system_executable = lambda settings=None: (exe, "test")
        self.ctx = ctx = SimpleNamespace(
            settings=_Settings(str(self.tmp / "mc")),
            log=SimpleNamespace(emit=lambda *a: None),
            accounts=SimpleNamespace(active=None),
            report_activity=lambda *a: None,
            finish_activity=lambda *a: None)
        self.tab = launcher_main.RustEditionTab(ctx)
        self.final = launcher_core.RUST_SYSTEM_DIR / ".local" / "cxw-rust-system" / "26.3"

    def tearDown(self):
        (launcher_core.RUST_SYSTEM_DIR, launcher_core.LEGACY_RUST_DIR,
         launcher_core.RUST_MINECRAFT_DIR, launcher_core._rust_contract_cache,
         launcher_core._find_rust_system_executable) = self.old
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_install_label_when_not_prepared(self):
        self.assertEqual(self.tab.play.text(), "Install")
        # Folder setengah jadi (cancel di tengah) -> tetap Install, folder dibuang.
        (self.final / "assets").mkdir(parents=True)
        self.tab._refresh_status()
        self.assertEqual(self.tab.play.text(), "Install")
        self.assertFalse(self.final.exists())

    def test_play_label_when_prepared(self):
        write_complete(self.final)
        self.tab._refresh_status()
        self.assertEqual(self.tab.play.text(), "Play")

    def test_rust_tab_has_no_skins_navbar(self):
        # Satu halaman Play langsung di bawah banner, tanpa navbar Play/Skins.
        self.assertFalse(hasattr(self.tab, "_rust_tab_buttons"))
        self.assertFalse(hasattr(self.tab, "skin_panel"))

    def test_installation_tab_install_state_when_not_prepared(self):
        tab = launcher_main.RustInstallationTab(self.ctx)
        self.assertEqual(tab.install_btn.text(), "Install")
        self.assertTrue(tab.install_btn.isEnabled())

    def test_installation_tab_installed_state_when_prepared(self):
        write_complete(self.final)
        (launcher_core.RUST_SYSTEM_DIR / launcher_core.RUST_PREPARE_BINARY).write_bytes(b"MZ")
        tab = launcher_main.RustInstallationTab(self.ctx)
        self.assertEqual(tab.install_btn.text(), "Installed")
        self.assertFalse(tab.install_btn.isEnabled())

    def _install_tab_hierarchy(self):
        """Pasang tab Play + Installation di satu jendela seperti MainWindow
        (referensi langsung rust_play_tab), agar _refresh_play_tab bekerja."""
        from PyQt6.QtWidgets import QMainWindow
        window = QMainWindow()
        window.rust_play_tab = self.tab
        install_tab = launcher_main.RustInstallationTab(self.ctx)
        self.tab.setParent(window)
        install_tab.setParent(window)
        window.show()
        self.app.processEvents()
        return window, install_tab

    def test_play_tab_refreshes_on_show(self):
        # Install selesai di tempat lain (tab Installation): tombol masih
        # Install sampai tab Play ditampilkan lagi, lalu harus menjadi Play.
        self.assertEqual(self.tab.play.text(), "Install")
        write_complete(self.final)
        self.assertEqual(self.tab.play.text(), "Install")
        from PyQt6.QtGui import QShowEvent
        self.tab.showEvent(QShowEvent())
        self.assertEqual(self.tab.play.text(), "Play")

    def test_installation_done_turns_play_button_to_play(self):
        _window, install_tab = self._install_tab_hierarchy()
        self.assertEqual(self.tab.play.text(), "Install")
        write_complete(self.final)
        (launcher_core.RUST_SYSTEM_DIR / launcher_core.RUST_PREPARE_BINARY).write_bytes(b"MZ")
        install_tab._on_done({})
        self.assertEqual(self.tab.play.text(), "Play")

    def test_installation_cancelled_refreshes_play_button(self):
        _window, install_tab = self._install_tab_hierarchy()
        write_complete(self.final)
        install_tab._on_cancelled()
        self.assertEqual(self.tab.play.text(), "Play")

    def test_installation_failed_refreshes_play_button(self):
        _window, install_tab = self._install_tab_hierarchy()
        write_complete(self.final)
        with unittest.mock.patch.object(launcher_main.QMessageBox, "warning",
                                         lambda *a, **k: None):
            install_tab._on_failed("boom")
        self.assertEqual(self.tab.play.text(), "Play")

    def _run_install_worker(self, client_path, client_source, prepare_path,
                            installed_tag="", latest_tag=""):
        calls = {"install": [], "prepare": []}
        worker = launcher_main.RustInstallWorker(self.ctx.settings)
        done = []
        worker.done.connect(lambda _info: done.append(True))
        with unittest.mock.patch.object(
                launcher_core, "_find_rust_system_executable",
                lambda settings=None: (client_path, client_source)), \
             unittest.mock.patch.object(
                launcher_core, "rust_system_prepare_executable",
                lambda settings=None: prepare_path), \
             unittest.mock.patch.object(
                launcher_core, "rust_engine_release_tag",
                lambda: installed_tag), \
             unittest.mock.patch.object(
                launcher_core, "latest_rust_engine_tag",
                lambda: latest_tag), \
             unittest.mock.patch.object(
                launcher_core, "install_rust_system_release",
                lambda *a, **k: calls["install"].append(True)), \
             unittest.mock.patch.object(
                launcher_core, "ensure_rust_system_prepared",
                lambda *a, **k: calls["prepare"].append(True)):
            worker.run()
        self.assertEqual(done, [True])
        return calls

    def test_install_worker_downloads_when_engine_is_stale_bundle(self):
        # Sisa binary bundel lama di samping launcher tidak boleh menimpa
        # unduhan release resmi terbaru.
        bundled_client = self.tmp / "bundled" / launcher_core.RUST_SYSTEM_BINARY
        bundled_prepare = self.tmp / "bundled" / launcher_core.RUST_PREPARE_BINARY
        calls = self._run_install_worker(bundled_client, "bundled", bundled_prepare)
        self.assertEqual(calls["install"], [True])
        self.assertEqual(calls["prepare"], [True])

    def test_install_worker_skips_download_for_current_data_copy(self):
        data_client = launcher_core.RUST_SYSTEM_DIR / launcher_core.RUST_SYSTEM_BINARY
        data_prepare = launcher_core.RUST_SYSTEM_DIR / launcher_core.RUST_PREPARE_BINARY
        calls = self._run_install_worker(data_client, "data", data_prepare,
                                         installed_tag="v26.3.1", latest_tag="v26.3.1")
        self.assertEqual(calls["install"], [])
        self.assertEqual(calls["prepare"], [True])

    def test_install_worker_redownloads_outdated_data_copy(self):
        # Salinan data dari release lama (atau tanpa marker) diganti dengan
        # rilis stabil terbaru saat Install ditekan.
        data_client = launcher_core.RUST_SYSTEM_DIR / launcher_core.RUST_SYSTEM_BINARY
        data_prepare = launcher_core.RUST_SYSTEM_DIR / launcher_core.RUST_PREPARE_BINARY
        calls = self._run_install_worker(data_client, "data", data_prepare,
                                         installed_tag="v26.3", latest_tag="v26.3.1")
        self.assertEqual(calls["install"], [True])
        calls = self._run_install_worker(data_client, "data", data_prepare,
                                         installed_tag="", latest_tag="v26.3.1")
        self.assertEqual(calls["install"], [True])

    def test_install_worker_keeps_data_copy_when_tag_check_fails(self):
        # Offline: pemeriksaan tag gagal -> engine yang ada tetap dipakai.
        data_client = launcher_core.RUST_SYSTEM_DIR / launcher_core.RUST_SYSTEM_BINARY
        data_prepare = launcher_core.RUST_SYSTEM_DIR / launcher_core.RUST_PREPARE_BINARY
        calls = self._run_install_worker(data_client, "data", data_prepare,
                                         installed_tag="v26.3", latest_tag="")
        self.assertEqual(calls["install"], [])
        self.assertEqual(calls["prepare"], [True])

    def test_skin_panel_animation_choices(self):
        from skin_viewer_3d import ANIMATIONS, SkinPanel
        panel = SkinPanel()
        labels = [panel.animation.itemText(i) for i in range(panel.animation.count())]
        self.assertEqual(labels, [label for label, _speed in ANIMATIONS.values()])
        self.assertGreaterEqual(len(labels), 8)
        panel.animation.setCurrentIndex(labels.index("Berenang"))
        self.assertEqual(panel.viewer.animation, "swim")
        panel.animation.setCurrentIndex(labels.index("Berjalan"))
        self.assertEqual(panel.viewer.animation, "walk")
        self.assertTrue(panel.viewer.walking)

    def test_skin_animation_poses_cover_all_parts(self):
        from skin_viewer_3d import ANIMATIONS, _animation_pose
        for name in ANIMATIONS:
            poses, (_lean, _pivot, _scale, _dy) = _animation_pose(name, 1.0)
            self.assertEqual(set(poses),
                             {"head", "body", "r_arm", "l_arm", "r_leg", "l_leg"})
            self.assertTrue(all(len(v) == 4 for v in poses.values()))
        _poses, swim = _animation_pose("swim", 0.0)
        self.assertGreater(swim[0], 1.0)    # condong horizontal
        self.assertEqual(swim[1], 16.0)      # pivot tengah badan
        walk = _animation_pose("walk", 1.57)[0]
        self.assertAlmostEqual(walk["r_leg"][0], -0.75, places=5)

    def test_mods_layout_bridge_mirrors_parity_tree(self):
        mods = self.tmp / "mods"
        old = mods / "cxw-rust-system/src/test/java/dev/horizonlab/parity"
        old.mkdir(parents=True)
        (old / "ParityData.java").write_text("package dev.cxwrustlab.parity;")
        launcher_core._bridge_rust_mods_layout(mods)
        new = mods / "cxw-rust-system/src/test/java/dev/cxwrustlab/parity/ParityData.java"
        self.assertTrue(new.is_file())
        launcher_core._bridge_rust_mods_layout(mods)
        self.assertTrue((old / "ParityData.java").is_file())

    @unittest.skipIf(os.name == "nt", "exec-bit hanya relevan di POSIX")
    def test_play_label_when_prepared_but_client_not_executable(self):
        # Binary hasil unduhan zip bisa kehilangan bit executable: status
        # Play harus memulihkannya, bukan menampilkan Not available.
        write_complete(self.final)
        exe = self.tab._executable()
        os.chmod(exe, 0o644)
        self.tab._refresh_status()
        self.assertEqual(self.tab.play.text(), "Play")
        self.assertTrue(os.access(exe, os.X_OK))

    def test_installation_tab_android_unavailable(self):
        tab = launcher_main.RustInstallationTab(self.ctx)
        with unittest.mock.patch.dict(os.environ, {"ANDROID_ARGUMENT": "1"}):
            tab._refresh_status()
        self.assertIn("belum tersedia di Android", tab.status.text())
        self.assertFalse(tab.install_btn.isEnabled())

    def test_edition_tab_order_play_skins_installation(self):
        from PyQt6.QtWidgets import QWidget
        page = launcher_main.EditionPage("CXW RUST SYSTEM")
        for name in ("Play", "Skins", "Installation"):
            page.add_tab(name, QWidget())
        self.assertEqual(list(page.buttons), ["Play", "Skins", "Installation"])

    def test_launcher_app_icon_is_app_logo(self):
        qicon = launcher_main.launcher_app_icon()
        self.assertFalse(qicon.isNull())
        self.assertFalse(qicon.pixmap(32, 32).isNull())

    def test_install_click_prepares_without_launching(self):
        # Belum terinstal: klik tombol Install -> mulai install (jalur
        # download engine seperti tab Installation), game TIDAK dibuka.
        calls = []
        self.tab._start_install = lambda: calls.append(True)
        self.tab._play()
        self.assertEqual(calls, [True])
        self.assertIsNone(self.tab._rust_process)

    def test_edition_tab_labels_not_clipped(self):
        from PyQt6.QtWidgets import QWidget
        page = launcher_main.EditionPage("CXW RUST SYSTEM")
        page.add_tab("Play", QWidget())
        page.add_tab("Skins", QWidget())
        page.resize(900, 300)
        page.show()
        self.app.processEvents()
        for name in ("Play", "Skins"):
            btn = page.buttons[name]
            self.assertGreaterEqual(btn.width(), btn.fontMetrics().horizontalAdvance(name) + 20)

    def test_fast_exit_no_resources_offers_reprepare(self):
        self.assertTrue(launcher_main._rust_no_resources(
            "ERROR CxW Rust System: CxW Rust System's prepared game files are missing: "
            "no cxw-rust-resources.json in X"))
        self.assertFalse(launcher_main._rust_no_resources("game closed normally"))
        offered = []
        self.tab._offer_reprepare = lambda: offered.append(True)
        self.tab._rust_log_path = self.tmp / "cxw-rust-system.log"
        self.tab._rust_log_path.write_text(
            "prepared game files are missing: no cxw-rust-resources.json\n", encoding="utf-8")
        process = SimpleNamespace(poll=lambda: 0)
        self.tab._rust_process = process
        self.tab._rust_started_at = time.monotonic()
        self.tab._check_rust_process()
        self.assertEqual(offered, [True])


if __name__ == "__main__":
    unittest.main()
