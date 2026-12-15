"""Penampil skin Minecraft 3D interaktif (renderer perspektif murni QPainter + numpy, tanpa OpenGL)."""
import base64
import json
import math

import numpy as np
import requests
from PyQt6.QtCore import QPointF, Qt, QThread, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QImage, QPainter, QTransform
from PyQt6.QtWidgets import (QComboBox, QFileDialog, QHBoxLayout, QLabel, QMessageBox,
                             QPushButton, QSizePolicy, QVBoxLayout, QWidget)

import config

HEADERS = {"User-Agent": config.USER_AGENT}


# ------------------------------------------------------------------ skin source
def default_skin_image() -> QImage:
    """Skin 'Steve'-like prosedural untuk fallback offline."""
    img = QImage(64, 64, QImage.Format.Format_ARGB32)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    skin, hair, shirt, pants, shoe = (QColor("#C58C6B"), QColor("#4B3320"), QColor("#00AAAA"),
                                      QColor("#3C3C9E"), QColor("#6E6E6E"))

    def fill(x, y, w, h, c):
        p.fillRect(x, y, w, h, c)
    fill(0, 0, 32, 16, skin)
    fill(8, 0, 8, 8, hair); fill(24, 8, 8, 8, hair)
    for x in (0, 8, 16):
        fill(x, 8, 8, 2, hair)
    fill(9, 12, 2, 1, QColor("white")); fill(13, 12, 2, 1, QColor("white"))
    fill(10, 12, 1, 1, QColor("#3A3A9A")); fill(13, 12, 1, 1, QColor("#3A3A9A"))
    fill(11, 14, 2, 1, QColor("#7A4B3A"))
    fill(16, 16, 24, 16, shirt)
    for x, y in ((40, 16), (32, 48)):
        fill(x, y, 16, 16, skin); fill(x, y + 4, 16, 4, shirt)
    for x, y in ((0, 16), (16, 48)):
        fill(x, y, 16, 16, pants); fill(x, y + 14, 16, 2, shoe)
    p.end()
    return img


def normalize_skin(img: QImage) -> QImage:
    """Pastikan 64x64 ARGB; skin lama 64x32 diubah (lengan/kaki kiri = cermin kanan)."""
    img = img.convertToFormat(QImage.Format.Format_ARGB32)
    if img.width() == 64 and img.height() == 64:
        return img
    if img.width() != 64 or img.height() != 32:
        return default_skin_image()
    out = QImage(64, 64, QImage.Format.Format_ARGB32)
    out.fill(Qt.GlobalColor.transparent)
    p = QPainter(out)
    p.drawImage(0, 0, img)

    def mirror(sx, sy, dx, dy):
        def blit(src_x, src_y, w, h, dst_x, dst_y):
            p.drawImage(dst_x, dst_y, img.copy(src_x, src_y, w, h).mirrored(True, False))
        blit(sx + 4, sy, 4, 4, dx + 4, dy)          # atas
        blit(sx + 8, sy, 4, 4, dx + 8, dy)          # bawah
        blit(sx + 8, sy + 4, 4, 12, dx, dy + 4)     # kanan baru = kiri lama (dicermin)
        blit(sx + 4, sy + 4, 4, 12, dx + 4, dy + 4)
        blit(sx, sy + 4, 4, 12, dx + 8, dy + 4)
        blit(sx + 12, sy + 4, 4, 12, dx + 12, dy + 4)
    mirror(0, 16, 16, 48)      # kaki
    mirror(40, 16, 32, 48)     # lengan
    p.end()
    return out


def fetch_skin(account: dict):
    """Kembalikan (png_bytes | None, slim). None => pakai skin default."""
    try:
        kind = account["type"]
        if kind == "microsoft":
            r = requests.get("https://sessionserver.mojang.com/session/minecraft/profile/"
                             + account["uuid"].replace("-", ""), headers=HEADERS, timeout=15)
            if r.ok:
                prop = next(p for p in r.json().get("properties", []) if p["name"] == "textures")
                skin = json.loads(base64.b64decode(prop["value"]))["textures"].get("SKIN")
                if skin:
                    png = requests.get(skin["url"], headers=HEADERS, timeout=15).content
                    return png, skin.get("metadata", {}).get("model") == "slim"
        elif kind == "elyby":
            name = account["username"]
            meta = requests.get(f"https://skinsystem.ely.by/textures/{name}", headers=HEADERS, timeout=15)
            if meta.ok and meta.json().get("SKIN"):
                skin = meta.json()["SKIN"]
                png = requests.get(skin["url"], headers=HEADERS, timeout=15).content
                return png, skin.get("metadata", {}).get("model") == "slim"
            r = requests.get(f"https://skinsystem.ely.by/skins/{name}.png", headers=HEADERS, timeout=15)
            if r.ok and r.content[:4] == b"\x89PNG":
                return r.content, False
    except Exception:
        pass
    return None, False


def upload_skin(account: dict, path: str, slim: bool):
    with open(path, "rb") as f:
        r = requests.post("https://api.minecraftservices.com/minecraft/profile/skins",
                          headers={"Authorization": f"Bearer {account['access_token']}", **HEADERS},
                          data={"variant": "slim" if slim else "classic"},
                          files={"file": ("skin.png", f, "image/png")}, timeout=60)
    if r.status_code not in (200, 204):
        raise RuntimeError(f"Upload gagal (HTTP {r.status_code}): {r.text[:200]}")


class _Job(QThread):
    done = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, fn, *args):
        super().__init__()
        self.fn, self.args = fn, args

    def run(self):
        try:
            self.done.emit(self.fn(*self.args))
        except Exception as e:
            self.failed.emit(str(e))


# ------------------------------------------------------------------ geometri model
def _regions(u, v, w, h, d):
    return {"front": (u + d, v + d, w, h), "back": (u + 2 * d + w, v + d, w, h),
            "right": (u, v + d, d, h), "left": (u + d + w, v + d, d, h),
            "top": (u + d, v, w, d), "bottom": (u + d + w, v, w, d)}


def _corners(face, x0, x1, y0, y1, z0, z1):
    return {
        "front": [(x0, y1, z1), (x1, y1, z1), (x1, y0, z1), (x0, y0, z1)],
        "back": [(x1, y1, z0), (x0, y1, z0), (x0, y0, z0), (x1, y0, z0)],
        "right": [(x0, y1, z0), (x0, y1, z1), (x0, y0, z1), (x0, y0, z0)],
        "left": [(x1, y1, z1), (x1, y1, z0), (x1, y0, z0), (x1, y0, z1)],
        "top": [(x0, y1, z0), (x1, y1, z0), (x1, y1, z1), (x0, y1, z1)],
        "bottom": [(x0, y0, z1), (x1, y0, z1), (x1, y0, z0), (x0, y0, z0)],
    }[face]


NORMALS = {"front": (0, 0, 1), "back": (0, 0, -1), "right": (-1, 0, 0),
           "left": (1, 0, 0), "top": (0, 1, 0), "bottom": (0, -1, 0)}


def _part_specs(slim: bool):
    aw = 3 if slim else 4
    # nama, uv dasar, uv overlay, (w,h,d), pusat, pivot, faktor ayunan, inflate overlay
    return [
        ("head", (0, 0), (32, 0), (8, 8, 8), (0, 28, 0), (0, 24, 0), 0, 0.5),
        ("body", (16, 16), (16, 32), (8, 12, 4), (0, 18, 0), (0, 18, 0), 0, 0.25),
        ("r_arm", (40, 16), (40, 32), (aw, 12, 4), (-(4 + aw / 2), 18, 0), (-(4 + aw / 2), 24, 0), 1, 0.25),
        ("l_arm", (32, 48), (48, 48), (aw, 12, 4), (4 + aw / 2, 18, 0), (4 + aw / 2, 24, 0), -1, 0.25),
        ("r_leg", (0, 16), (0, 32), (4, 12, 4), (-2, 6, 0), (-2, 12, 0), -1, 0.25),
        ("l_leg", (16, 48), (0, 48), (4, 12, 4), (2, 6, 0), (2, 12, 0), 1, 0.25),
    ]


def _rot_x(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[1, 0, 0], [0, c, -s], [0, s, c]])


def _rot_y(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]])


def _rot_z(a):
    c, s = math.cos(a), math.sin(a)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]])


# Urutan combo di panel: nama -> (label UI, kecepatan fase per tick timer).
ANIMATIONS = {
    "idle": ("Diam", 0.05),
    "walk": ("Berjalan", 0.14),
    "run": ("Berlari", 0.24),
    "jump": ("Melompat", 0.17),
    "sneak": ("Jongkok", 0.07),
    "swim": ("Berenang", 0.30),
    "attack": ("Menyerang", 0.32),
    "wave": ("Melambai", 0.20),
    "sit": ("Duduk", 0.06),
}
_SWING = {"r_arm": 1, "l_arm": -1, "r_leg": -1, "l_leg": 1}


def _animation_pose(animation, phase):
    """Pose satu fase: ({bagian: (rx, ry, rz, dy)}, lean, pivot_lean_y, skala_y, dy_global).

    Rotasi bagian diputar terhadap pivotnya; lean global diputar terhadap
    (0, pivot_lean_y, 0) — tanah untuk condong biasa, tengah badan untuk
    renang agar model tidak keluar bingkai — setelah pose bagian diterapkan.
    """
    s = math.sin(phase)
    poses = {name: [0.0, 0.0, 0.0, 0.0] for name in ("head", "body", "r_arm", "l_arm", "r_leg", "l_leg")}
    lean, lean_pivot_y, scale_y, g_dy = 0.0, 0.0, 1.0, 0.0
    upper = ("head", "body", "r_arm", "l_arm")
    if animation == "idle":
        for name in upper:
            poses[name][3] = s * 0.12
        poses["r_arm"][0] = s * 0.06
        poses["l_arm"][0] = -s * 0.06
    elif animation == "walk":
        for name, swing in _SWING.items():
            poses[name][0] = s * 0.75 * swing
        for name in upper:
            poses[name][3] = abs(s) * 0.25
    elif animation == "run":
        poses["r_leg"][0] = s * 1.05 * _SWING["r_leg"]
        poses["l_leg"][0] = s * 1.05 * _SWING["l_leg"]
        poses["r_arm"][0] = s * 0.95 * _SWING["r_arm"]
        poses["l_arm"][0] = s * 0.95 * _SWING["l_arm"]
        for name in upper:
            poses[name][3] = abs(s) * 0.45
        poses["head"][0] = -0.12
        lean = 0.22
    elif animation == "jump":
        air = s * s
        poses["r_leg"][0] = -0.60 * air
        poses["l_leg"][0] = 0.45 * air
        poses["r_arm"][0] = -2.0 * air
        poses["l_arm"][0] = -1.7 * air
        poses["head"][0] = -0.08 * air
        g_dy = air * 3.2
    elif animation == "sneak":
        lean, scale_y = 0.42, 0.82
        poses["head"][0] = -0.38
        poses["r_arm"][0] = 0.55 + s * 0.08
        poses["l_arm"][0] = 0.55 - s * 0.08
        poses["r_leg"][0] = s * 0.30 * _SWING["r_leg"]
        poses["l_leg"][0] = s * 0.30 * _SWING["l_leg"]
        for name in upper:
            poses[name][3] = -0.3
    elif animation == "swim":
        lean, lean_pivot_y = 1.15, 16.0
        poses["r_arm"][0] = phase
        poses["l_arm"][0] = phase + math.pi
        poses["r_leg"][0] = math.sin(phase * 2) * 0.35
        poses["l_leg"][0] = -math.sin(phase * 2) * 0.35
        poses["head"][0] = -0.85
    elif animation == "attack":
        poses["r_arm"][0] = -1.30 + s * 1.45
        poses["l_arm"][0] = s * 0.35
        poses["head"][1] = s * 0.40
        poses["body"][1] = s * 0.28
        poses["r_arm"][1] = s * 0.30
        poses["l_arm"][1] = s * 0.30
        poses["r_leg"][0] = 0.22
        poses["l_leg"][0] = -0.18
        for name in upper:
            poses[name][3] = -abs(s) * 0.2
    elif animation == "wave":
        poses["r_arm"][0] = -2.85
        poses["r_arm"][2] = -0.15 + math.sin(phase * 1.6) * 0.45
        poses["head"][2] = 0.14 + s * 0.03
        poses["l_arm"][0] = s * 0.06
        for name in upper:
            poses[name][3] = s * 0.10
    elif animation == "sit":
        poses["r_leg"][0] = -1.5
        poses["l_leg"][0] = -1.5
        poses["r_arm"][0] = 0.4
        poses["l_arm"][0] = 0.4
        poses["head"][0] = s * 0.05
        scale_y, g_dy = 0.85, -5.5
    return {k: tuple(v) for k, v in poses.items()}, (lean, lean_pivot_y, scale_y, g_dy)


def _homography(src, dst):
    A, b = [], []
    for (x, y), (X, Y) in zip(src, dst):
        A.append([x, y, 1, 0, 0, 0, -X * x, -X * y]); b.append(X)
        A.append([0, 0, 0, x, y, 1, -Y * x, -Y * y]); b.append(Y)
    h = np.linalg.solve(np.array(A, float), np.array(b, float))
    return np.append(h, 1.0).reshape(3, 3)


class SkinViewer3D(QWidget):
    HINT = "Klik kiri + drag: putar\nKlik kanan + drag: geser\nScroll: zoom  |  Klik ganda: reset"

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setMinimumSize(280, 400)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.animation = "idle"
        self.phase = 0.0
        self.reset_view()
        self._last = None
        self._faces = []
        self._timer = QTimer(self, interval=33)
        self._timer.timeout.connect(self._tick)
        self.set_skin(None, False)

    # ---- state
    def reset_view(self):
        self.yaw, self.pitch, self.zoom = -0.55, 0.12, 1.0
        self.pan = [0.0, 0.0]
        self.update()

    def set_animation(self, animation: str):
        if animation not in ANIMATIONS:
            animation = "idle"
        self.animation = animation
        self.phase = 0.0
        self._timer.start()
        self.update()

    def set_walking(self, on: bool):
        # Kompatibilitas API lama (toggle "Animasi berjalan").
        self.set_animation("walk" if on else "idle")

    @property
    def walking(self):
        return self.animation == "walk"

    def _tick(self):
        self.phase += ANIMATIONS[self.animation][1]
        self.update()

    def set_skin(self, png: bytes | None, slim: bool):
        img = QImage()
        if png:
            img.loadFromData(png)
        skin = normalize_skin(img) if not img.isNull() else default_skin_image()
        self.slim = slim
        self._build(skin)
        self.update()

    def _build(self, skin: QImage):
        faces = []
        for pi, (name, uv_b, uv_o, (w, h, d), c, pivot, swing, infl) in enumerate(_part_specs(self.slim)):
            for layer, (uv, g) in enumerate(((uv_b, 0.0), (uv_o, infl))):
                x0, x1 = c[0] - w / 2 - g, c[0] + w / 2 + g
                y0, y1 = c[1] - h / 2 - g, c[1] + h / 2 + g
                z0, z1 = c[2] - d / 2 - g, c[2] + d / 2 + g
                for face, (rx, ry, rw, rh) in _regions(uv[0], uv[1], w, h, d).items():
                    tex = skin.copy(rx, ry, rw, rh)
                    tex = tex.convertToFormat(QImage.Format.Format_ARGB32 if layer else QImage.Format.Format_RGB32)
                    faces.append({"pts": np.array(_corners(face, x0, x1, y0, y1, z0, z1), float),
                                  "n": np.array(NORMALS[face], float), "img": tex, "size": (rw, rh),
                                  "pivot": np.array(pivot, float), "part": name})
        self._faces = faces

    # ---- render
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform, False)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        W, H = self.width(), self.height()
        D = 90.0
        k = self.zoom * H * 0.78 / 34.0 * D
        cx, cy = W / 2 + self.pan[0], H * 0.48 + self.pan[1]
        R = _rot_x(self.pitch) @ _rot_y(self.yaw)
        center = np.array([0, 16, 0], float)
        cam = np.array([0, 0, D])
        poses, (lean, lean_pivot_y, scale_y, g_dy) = _animation_pose(self.animation, self.phase)
        R_lean = _rot_x(lean) if lean else None
        lean_pivot = np.array([0.0, lean_pivot_y, 0.0])

        def project(q):
            depth = D - q[..., 2]
            return np.stack([cx + k * q[..., 0] / depth, cy - k * q[..., 1] / depth], axis=-1)

        # bayangan lantai
        foot = R @ (np.array([0, 0, 0.0]) - center)
        fx, fy = project(foot)
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(QColor(0, 0, 0, 70))
        rw = k / D * 11
        p.drawEllipse(QPointF(fx, fy), rw, rw * 0.28 + abs(self.pitch) * rw * 0.4)

        drawlist = []
        for f in self._faces:
            pts, n = f["pts"], f["n"]
            rx, ry, rz, dy = poses.get(f["part"], (0.0, 0.0, 0.0, 0.0))
            if rx or ry or rz:
                Rp = _rot_z(rz) @ _rot_y(ry) @ _rot_x(rx)
                pts = (pts - f["pivot"]) @ Rp.T + f["pivot"]
                n = Rp @ n
            if dy:
                pts = pts + np.array([0.0, dy, 0.0])
            if scale_y != 1.0:
                pts = pts * np.array([1.0, scale_y, 1.0])
            if R_lean is not None:
                pts = (pts - lean_pivot) @ R_lean.T + lean_pivot
                n = R_lean @ n
            if g_dy:
                pts = pts + np.array([0.0, g_dy, 0.0])
            q = (pts - center) @ R.T
            nq = R @ n
            mid = q.mean(axis=0)
            if float(nq @ (cam - mid)) <= 0:
                continue
            drawlist.append((float(((cam - mid) ** 2).sum()), q, f))
        drawlist.sort(key=lambda t: -t[0])
        for _, q, f in drawlist:
            dst = project(q)
            rw_, rh_ = f["size"]
            try:
                Hm = _homography([(0, 0), (rw_, 0), (rw_, rh_), (0, rh_)], dst)
            except np.linalg.LinAlgError:
                continue
            p.setTransform(QTransform(Hm[0, 0], Hm[1, 0], Hm[2, 0], Hm[0, 1], Hm[1, 1], Hm[2, 1],
                                      Hm[0, 2], Hm[1, 2], Hm[2, 2]))
            p.drawImage(0, 0, f["img"])
        p.resetTransform()
        p.setPen(QColor(150, 150, 155))
        p.drawText(self.rect().adjusted(8, 0, -8, -6),
                   int(Qt.AlignmentFlag.AlignBottom | Qt.AlignmentFlag.AlignHCenter | Qt.TextFlag.TextWordWrap),
                   self.HINT)

    # ---- input
    def mousePressEvent(self, e):
        self._last = e.position()

    def mouseMoveEvent(self, e):
        if self._last is None:
            return
        dx, dy = e.position().x() - self._last.x(), e.position().y() - self._last.y()
        self._last = e.position()
        if e.buttons() & Qt.MouseButton.LeftButton:
            self.yaw += dx * 0.012
            self.pitch = max(-1.5, min(1.5, self.pitch + dy * 0.012))
        elif e.buttons() & Qt.MouseButton.RightButton:
            self.pan[0] += dx
            self.pan[1] += dy
        self.update()

    def mouseReleaseEvent(self, e):
        self._last = None

    def wheelEvent(self, e):
        self.zoom = max(0.4, min(4.0, self.zoom * 1.0012 ** e.angleDelta().y()))
        self.update()

    def mouseDoubleClickEvent(self, e):
        self.reset_view()

    def hideEvent(self, e):
        self._timer.stop()
        super().hideEvent(e)

    def showEvent(self, e):
        # Semua animasi (termasuk idle bernapas) berjalan saat terlihat.
        self._timer.start()
        super().showEvent(e)


class SkinPanel(QWidget):
    """Viewer + kontrol (pilihan animasi model, upload skin untuk akun Microsoft)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.account = None
        self.offline_skin_path = ""
        self.viewer = SkinViewer3D()
        self.info = QLabel("Belum ada akun.")
        self.info.setObjectName("subtle")
        self.info.setWordWrap(True)
        self.animation = QComboBox()
        self.animation.addItems([label for label, _speed in ANIMATIONS.values()])
        self.animation.setToolTip("Pilih animasi model (jalan, lari, lompat, berenang, dll).")
        self.animation.currentIndexChanged.connect(
            lambda i: self.viewer.set_animation(list(ANIMATIONS)[i]))
        self.reset = QPushButton("Reset kamera")
        self.reset.clicked.connect(self.viewer.reset_view)
        self.refresh = QPushButton("Muat ulang skin")
        self.refresh.clicked.connect(self.reload)
        self.model = QComboBox()
        self.model.addItems(["Classic (Steve)", "Slim (Alex)"])
        self.upload = QPushButton("Upload skin PNG...")
        self.upload.clicked.connect(self._upload)
        self.status = QLabel("")
        self.status.setObjectName("subtle")
        self.status.setWordWrap(True)

        side = QVBoxLayout()
        title = QLabel("Skin")
        title.setObjectName("h2")
        side.addWidget(title)
        side.addWidget(self.info)
        side.addSpacing(8)
        side.addWidget(QLabel("Animasi:"))
        side.addWidget(self.animation)
        for w in (self.reset, self.refresh):
            side.addWidget(w)
        side.addSpacing(12)
        side.addWidget(QLabel("Model skin untuk upload:"))
        side.addWidget(self.model)
        side.addWidget(self.upload)
        side.addWidget(self.status)
        side.addStretch(1)
        side_w = QWidget()
        side_w.setLayout(side)
        side_w.setFixedWidth(250)
        lay = QHBoxLayout(self)
        lay.addWidget(self.viewer, 1)
        lay.addWidget(side_w)

    def set_account(self, account, offline_skin_path=""):
        self.account = account
        self.offline_skin_path = offline_skin_path or ""
        self.reload()

    def reload(self):
        acc = self.account
        can_upload = bool(acc and acc["type"] == "microsoft")
        self.upload.setEnabled(can_upload)
        self.model.setEnabled(can_upload)
        self.upload.setToolTip("" if can_upload else "Upload skin hanya untuk akun Microsoft.")
        if not acc:
            self.info.setText("Belum ada akun. Pilih/masuk akun dari menu profil.")
            self.viewer.set_skin(None, False)
            return
        self.info.setText(f"{acc['username']}  -  {config_label(acc)}")
        if acc.get("type") == "offline" and self.offline_skin_path:
            image = QImage(self.offline_skin_path)
            if not image.isNull() and (image.width(), image.height()) in ((64, 64), (64, 32)):
                with open(self.offline_skin_path, "rb") as skin_file:
                    self.viewer.set_skin(skin_file.read(), False)
                self.status.setText("Custom offline skin")
                return
        self.status.setText("Mengambil skin...")
        self._job = _Job(fetch_skin, acc)
        self._job.done.connect(self._loaded)
        self._job.start()

    def _loaded(self, res):
        png, slim = res
        self.viewer.set_skin(png, slim)
        self.status.setText(("Model: Slim" if slim else "Model: Classic") if png else
                            "Skin asli tidak tersedia, memakai skin default.")

    def _upload(self):
        path, _ = QFileDialog.getOpenFileName(self, "Pilih skin PNG", "", "PNG (*.png)")
        if not path:
            return
        img = QImage(path)
        if img.isNull() or (img.width(), img.height()) not in ((64, 64), (64, 32)):
            QMessageBox.warning(self, "Skin tidak valid", "Skin harus berupa PNG 64x64 (atau 64x32).")
            return
        self.status.setText("Mengunggah skin...")
        self.upload.setEnabled(False)
        self._up = _Job(upload_skin, self.account, path, self.model.currentIndex() == 1)
        self._up.done.connect(lambda _: (self.status.setText("Skin berhasil diunggah."), self.reload()))
        self._up.failed.connect(lambda m: (self.status.setText(m), self.upload.setEnabled(True)))
        self._up.start()


def config_label(acc):
    import launcher_auth
    return launcher_auth.TYPE_LABELS.get(acc["type"], acc["type"])
