"""WT空战辅助 0.0.2 - a standalone air-battle companion.

Its own window, its own settings file, its own executable.  Two transparent
overlays do the work:

* the RWR box (top right) decodes the radar warning receiver off the screen,
  lists the vehicles that can carry that radar (at most three) and folds to one
  line when you press the fold button;
* the aircraft box (bottom left) shows the aircraft you are flying.

Screen pixels only: nothing here reads game memory or automates input.
"""

from __future__ import annotations

import os
import sys

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QFont, QIcon, QPainter, QPainterPath, QPixmap
from PySide6.QtWidgets import (
    QSizePolicy,
    QApplication,
    QCheckBox,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

# when running from source the package lives one level up
if not getattr(sys, "frozen", False):
    _SRC = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    if _SRC not in sys.path:
        sys.path.insert(0, _SRC)

from wttoolbox.core import aircraft, rwr, wtdata  # noqa: E402
from wttoolbox.core.settings import Settings  # noqa: E402
from wttoolbox.ui import theme  # noqa: E402
from wttoolbox.ui.context import AppContext  # noqa: E402
from wttoolbox.ui.dialogs.vehicle_picker import VehiclePickerDialog  # noqa: E402
from wttoolbox.ui.rwr_overlay import (  # noqa: E402
    AirInfoOverlay,
    RegionSelector,
    RwrOverlay,
)

APP_NAME = "WT空战辅助 0.0.2"
BASE = os.path.dirname(os.path.abspath(__file__))


def asset(name: str) -> str:
    """Locate a bundled file in source, onedir and onefile builds alike.

    This app's own assets must win over WTToolbox's: both ship an `icon.ico`
    and the toolkit's old orange one was being picked up for the window.
    """
    folders = []
    if getattr(sys, "frozen", False):
        folders.append(os.path.join(BASE, "airassist", "assets"))
    folders += [
        os.path.join(BASE, "assets"),
        os.path.join(BASE, "airassist", "assets"),
        os.path.join(os.path.dirname(BASE), "assets"),
    ]
    for folder in folders:
        candidate = os.path.join(folder, name)
        if os.path.isfile(candidate):
            return candidate
    return os.path.join(BASE, "assets", name)


ASSETS = os.path.dirname(asset("cover.png"))


def data_dir() -> str:
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    path = os.path.join(base, "WTAirAssist")
    os.makedirs(path, exist_ok=True)
    return path


def detect_aircraft_from_screen() -> str:
    """Read the aircraft name off the screen (scoreboard, spawn list, hangar...).

    The game does not expose the vehicle you are in to other programs - the
    client log is encrypted and replays only exist after the battle - so the
    only honest source is what the screen already shows.  Every known Chinese
    and English aircraft name is looked for in the OCR text; the longest match
    wins, so "歼-11B" is not mistaken for "歼-11".
    """
    try:
        from PySide6.QtGui import QGuiApplication, QImage

        from wttoolbox.core import rwr, techtree

        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return ""
        pixmap = screen.grabWindow(0)
        if pixmap.isNull():
            return ""
        image = pixmap.toImage()
        if image.isNull():
            return ""
        scaled = image
        if scaled.width() < 700:
            scaled = scaled.scaled(scaled.width() * 2, scaled.height() * 2)
        if scaled.format() != QImage.Format_ARGB32:
            scaled = scaled.convertToFormat(QImage.Format_ARGB32)
        pointer = scaled.constBits()
        raw = bytes(pointer[: scaled.sizeInBytes()])
        lines = rwr.recognize(raw, scaled.width(), scaled.height())
        text = "".join(lines).replace(" ", "").upper()
        if not text:
            return ""
        best = ""
        for slug, name in techtree.names_zh().items():
            key = name.replace(" ", "").upper()
            if len(key) >= 3 and key in text and len(key) > len(best):
                best = key
                best_slug = slug
        if best:
            return best_slug
        from wttoolbox.core import aircraft as air

        for slug, record in air._index().items():
            name = (record.get("name") or "").replace(" ", "").upper()
            if len(name) >= 4 and name in text and len(name) > len(best):
                best = name
                best_slug = slug
        return best_slug if best else ""
    except Exception:  # noqa: BLE001
        return ""


class Cover(QWidget):
    """The cover art, rounded and always scaled to the window width."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._pixmap = QPixmap(asset("cover.png"))
        self.setFixedHeight(340)

    def paintEvent(self, event) -> None:  # noqa: N802
        if self._pixmap.isNull():
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        painter.setRenderHint(QPainter.SmoothPixmapTransform, True)
        path = QPainterPath()
        path.addRoundedRect(self.rect(), 14, 14)
        painter.setClipPath(path)
        # fit the whole artwork, never crop the aircraft
        scaled = self._pixmap.scaled(
            self.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation
        )
        painter.drawPixmap(
            int((self.width() - scaled.width()) / 2),
            int((self.height() - scaled.height()) / 2),
            scaled,
        )
        painter.end()


class ControlWindow(QWidget):
    def __init__(self, ctx: AppContext) -> None:
        super().__init__(None)
        self.ctx = ctx
        self.settings = ctx.settings
        self._rwr: RwrOverlay | None = None
        self._info: AirInfoOverlay | None = None
        self.setWindowTitle(APP_NAME)
        icon = asset("icon.ico")
        if os.path.isfile(icon):
            self.setWindowIcon(QIcon(icon))
        self.resize(980, 560)
        self.setStyleSheet(
            """
            QWidget { background: #0b1220; color: #dbe6f5; font-size: 13px; }
            QPushButton { background: #16233a; border: 1px solid #2a3d5c;
                          border-radius: 8px; padding: 7px 10px; color: #dbe6f5;
                          font-size: 12px; }
            QPushButton:hover { background: #1d2f4c; border-color: #3c5e8c; }
            QPushButton#primary { background: #2f7bd6; color: #f4f9ff; font-weight: bold; }
            QPushButton#primary:hover { background: #3a88e6; }
            QLabel#hint { color: #7f95b3; font-size: 12px; }
            QLabel#value { color: #b9cbe4; }
            QCheckBox { color: #b9cbe4; }
            """
        )

        root = QVBoxLayout(self)
        root.setContentsMargins(16, 16, 16, 16)
        root.setSpacing(10)

        # the artwork is the app icon; no in-window banner

        row = QHBoxLayout()
        row.setSpacing(8)
        row.addWidget(self._button("框选 RWR 区域", self._pick_rwr, primary=True))
        row.addWidget(self._button("框选右上角区域", lambda: self._pick_box("air_rwr_rect")))
        row.addWidget(self._button("框选左下角区域", lambda: self._pick_box("air_info_rect")))
        root.addLayout(row)

        row2 = QHBoxLayout()
        row2.setSpacing(8)
        row2.addWidget(self._button("开启悬浮窗", self._start, primary=True))
        row2.addWidget(self._button("关闭悬浮窗", lambda: self._show(False)))
        row2.addWidget(self._button("重新识别当前战机", self._detect_aircraft))
        root.addLayout(row2)

        self.lock = QCheckBox("锁定悬浮窗（鼠标穿透，不能拖动/折叠）")
        self.lock.toggled.connect(self._set_locked)
        root.addWidget(self.lock)

        self.lbl_rwr = self._label()
        self.lbl_rwr_box = self._label()
        self.lbl_info_box = self._label()
        self.lbl_aircraft = self._label()
        for widget in (self.lbl_rwr, self.lbl_rwr_box, self.lbl_info_box, self.lbl_aircraft):
            root.addWidget(widget)
        root.addStretch(1)

        hint = QLabel(
            "只读屏幕像素：不读游戏内存、不注入、不自动操作。"
            "点「开启悬浮窗」会自动读取当前战机并显示两块区域；"
            "右上角可点 ▾/▸ 折叠；若读不到机型，按 Tab 打开计分板或回到机库后再点「重新识别当前战机」。"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)
        root.addWidget(hint)

        self._refresh()

    # ------------------------------------------------------------------ ui
    def _button(self, text: str, slot, primary: bool = False) -> QPushButton:
        button = QPushButton(text)
        if primary:
            button.setObjectName("primary")
        button.clicked.connect(slot)
        return button

    def _label(self) -> QLabel:
        label = QLabel()
        label.setObjectName("value")
        label.setWordWrap(True)
        return label

    # ------------------------------------------------------------- actions
    def _overlays(self) -> tuple[RwrOverlay, AirInfoOverlay]:
        if self._rwr is None:
            self._rwr = RwrOverlay(self.ctx)
        if self._info is None:
            self._info = AirInfoOverlay(self.ctx)
        return self._rwr, self._info

    def _pick_rwr(self) -> None:
        def done(rect):
            if not rect:
                return
            self.settings.set("rwr_region", list(rect))
            self._refresh()

        RegionSelector(done, hint="拖动框选雷达告警接收器（RWR）区域　·　Esc 取消").start()

    def _pick_box(self, key: str) -> None:
        label = "右上角显示区域" if key == "air_rwr_rect" else "左下角显示区域"

        def done(rect):
            if not rect:
                return
            self.settings.set(key, list(rect))
            self._refresh()

        RegionSelector(
            done, hint=f"拖动框选{label}（悬浮窗只能待在这块里）　·　Esc 取消"
        ).start()

    def _detect_aircraft(self) -> str:
        slug = detect_aircraft_from_screen()
        if slug:
            self.settings.set("air_aircraft", slug)
            if self._info is not None:
                self._info.refresh()
        self._refresh()
        return slug

    def _start(self) -> None:
        """One click: recognise the aircraft, then show both boxes."""
        slug = detect_aircraft_from_screen()
        if not slug:
            slug = self.settings.get("air_aircraft") or ""
        else:
            self.settings.set("air_aircraft", slug)
        rwr_overlay, info_overlay = self._overlays()
        rwr_overlay.start()
        info_overlay.start()
        if self._info is not None:
            self._info.refresh()
        self._refresh()

    def _show(self, show: bool) -> None:
        rwr_overlay, info_overlay = self._overlays()
        if show:
            rwr_overlay.start()
            info_overlay.start()
        else:
            rwr_overlay.stop()
            info_overlay.stop()
        self._refresh()

    def _set_locked(self, locked: bool) -> None:
        self.settings.set("air_rwr_locked", bool(locked))
        rwr_overlay, info_overlay = self._overlays()
        rwr_overlay.set_locked(locked)
        info_overlay.set_locked(locked)

    # -------------------------------------------------------------- status
    def _refresh(self) -> None:
        from wttoolbox.core import aircraft as air

        def box_text(key: str, label: str) -> str:
            raw = self.settings.get(key)
            if isinstance(raw, (list, tuple)) and len(raw) == 4:
                x, y, w, h = (int(v) for v in raw)
                return f"{label}：X {x}  Y {y}  宽 {w}  高 {h}"
            return f"{label}：未选择"

        self.lbl_rwr.setText(box_text("rwr_region", "RWR 区域"))
        self.lbl_rwr_box.setText(box_text("air_rwr_rect", "右上角区域"))
        self.lbl_info_box.setText(box_text("air_info_rect", "左下角区域"))
        slug = self.settings.get("air_aircraft") or ""
        if slug:
            info = air.details(slug)
            perf = "有性能数据" if info.get("has_stats") else "中文 Wiki 未填此机"
            self.lbl_aircraft.setText(f"当前战机：{info.get('name')}（{perf}）")
        else:
            self.lbl_aircraft.setText("当前战机：未选择")
        self.lock.blockSignals(True)
        self.lock.setChecked(bool(self.settings.get("air_rwr_locked",
                                                   self.settings.get("rwr_locked", False))))
        self.lock.blockSignals(False)

    def closeEvent(self, event) -> None:  # noqa: N802
        for overlay in (self._rwr, self._info):
            if overlay is not None:
                overlay.stop()
        event.accept()


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setApplicationDisplayName(APP_NAME)
    theme.apply_theme(app, theme.DARK)
    icon_path = asset("icon.ico")
    if os.path.isfile(icon_path):
        app.setWindowIcon(QIcon(icon_path))
    settings = Settings(os.path.join(data_dir(), "settings.json"))
    ctx = AppContext(settings)
    window = ControlWindow(ctx)
    window.show()
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
