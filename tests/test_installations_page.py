"""Halaman Installation seperti 2.23.12.8: bar bawah Play/Edit/Folder
game/Hapus ada, dan New/Edit membuka dialog modal (bukan halaman penuh)."""
import os
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

try:
    from PyQt6.QtCore import QObject, pyqtSignal
    from PyQt6.QtWidgets import QApplication
    import main as launcher_main
    HAVE_QT = True
except Exception:  # noqa: BLE001
    HAVE_QT = False


class _Settings:
    def get(self, key, default=None):
        if key == "default_ram_mb":
            return 4096
        return default if default is not None else ""

    def set(self, key, value):
        pass

    def save(self):
        pass


class _Ctx(QObject):
    instances_changed = pyqtSignal()
    busy_changed = pyqtSignal(object)
    selected_changed = pyqtSignal()

    def __init__(self):
        super().__init__()
        self.instances = []
        self.settings = _Settings()
        self.busy = False
        self.launched = []

    def add_instance(self, inst):
        self.instances.append(inst)
        self.instances_changed.emit()

    def save_instances(self):
        pass

    def select(self, iid):
        pass

    def launch(self, inst):
        self.launched.append(inst)


@unittest.skipUnless(HAVE_QT, "PyQt6 tidak tersedia")
class InstallationsPageTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])
        launcher_main.VERSION_CACHE["list"] = [{"id": "1.21", "type": "release"}]

    def setUp(self):
        self.ctx = _Ctx()
        self.tab = launcher_main.InstallationsTab(self.ctx)

    def test_bottom_action_bar_present(self):
        self.assertEqual([self.tab.btns[k].text() for k in ("play", "edit", "folder", "delete")],
                         ["Play", "Edit", "Folder game", "Hapus"])

    def test_no_full_page_editor(self):
        self.assertFalse(hasattr(self.tab, "stack"))
        self.assertFalse(hasattr(self.tab, "_open_editor"))


if __name__ == "__main__":
    unittest.main()
