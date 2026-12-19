"""The RWR overlay: a tiny transparent window that decodes the receiver.

Text only - no panel, no border, nothing opaque.  It reads the RWR area of the
screen with the OCR built into Windows and shows, for each code it finds, the
vehicles that can carry that radar (at most three, as requested).

Screen pixels only: no memory reading and no input automation.
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from ..core import rwr
from . import theme, widgets

#: how often to look at the screen
POLL_MS = 900


def read_codes(image) -> list[str]:
    """OCR a ``QImage`` and return the RWR codes it contains.

    Kept in the UI layer because it needs Qt's image types; the pure-Python
    core (``rwr.recognize``) takes raw BGRA bytes instead.  The image is
    upscaled first: the receiver's glyphs are small and the recogniser reads
    them reliably only at about twice their native size.
    """
    if image is None or image.isNull():
        return []
    from PySide6.QtGui import QImage

    scaled = image
    if image.width() < 700:
        scaled = image.scaled(
            image.width() * 2, image.height() * 2,
            Qt.KeepAspectRatio, Qt.SmoothTransformation,
        )
    if scaled.format() != QImage.Format_ARGB32:
        scaled = scaled.convertToFormat(QImage.Format_ARGB32)
    pointer = scaled.constBits()
    raw = bytes(pointer[: scaled.sizeInBytes()])
    try:
        lines = rwr.recognize(raw, scaled.width(), scaled.height())
    except Exception:  # noqa: BLE001
        return []
    return rwr.extract_codes(lines)


class RegionSelector(QWidget):
    """Drag a rectangle over the RWR; Esc cancels."""

    def __init__(self, on_done) -> None:
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self._on_done = on_done
        self._origin: QPoint | None = None
        self._current: QPoint | None = None
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_DeleteOnClose, True)
        self.setCursor(Qt.CrossCursor)

    def start(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            self.setGeometry(screen.geometry())
        self.showFullScreen()
        self.activateWindow()

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(0, 0, 0, 120))
        painter.setPen(QPen(QColor(theme.current().accent), 2))
        painter.setFont(QFont(self.font().family(), 13, QFont.Bold))
        painter.drawText(
            self.rect().adjusted(0, 40, 0, 0),
            Qt.AlignHCenter | Qt.AlignTop,
            "拖动框选雷达告警接收器区域　·　Esc 取消",
        )
        if self._origin is not None and self._current is not None:
            rect = QRect(self._origin, self._current).normalized()
            painter.fillRect(rect, QColor(theme.current().accent_soft))
            painter.setPen(QPen(QColor(theme.current().accent), 2, Qt.DashLine))
            painter.drawRect(rect)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            self._origin = event.position().toPoint()
            self._current = self._origin
            self.update()

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._origin is not None:
            self._current = event.position().toPoint()
            self.update()

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._origin is None or event.button() != Qt.LeftButton:
            return
        rect = QRect(self._origin, event.position().toPoint()).normalized()
        self.close()
        if rect.width() >= 16 and rect.height() >= 16:
            origin = self.mapToGlobal(rect.topLeft())
            self._on_done((origin.x(), origin.y(), rect.width(), rect.height()))
        else:
            self._on_done(None)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key_Escape:
            self.close()
            self._on_done(None)


class RwrOverlay(QWidget):
    """The floating text window itself."""

    def __init__(self, ctx) -> None:
        super().__init__(
            None,
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool,
        )
        self.ctx = ctx
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self.setObjectName("RwrOverlay")
        self._lines: list[str] = []
        self._codes: list[str] = []
        self._drag: QPoint | None = None
        self._dragged = False
        self._busy = False
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self._tick)
        self.resize(270, 44)

        pos = ctx.settings.get("rwr_overlay_pos")
        if isinstance(pos, (list, tuple)) and len(pos) == 2:
            self.move(int(pos[0]), int(pos[1]))
        else:
            screen = QGuiApplication.primaryScreen()
            if screen is not None:
                geo = screen.availableGeometry()
                self.move(geo.right() - 320, geo.top() + 80)

        if ctx.settings.get("rwr_region") is None:
            ctx.settings.set("rwr_region", [])
        self.set_locked(bool(ctx.settings.get("rwr_locked", False)))

    # ---------------------------------------------------------------- public
    def start(self) -> None:
        self.reload_region()
        self.show()
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()
        self.hide()

    def reload_region(self) -> None:
        if not self.ctx.settings.get("rwr_region"):
            self.set_codes([])
            self._lines = ["未选择 RWR 区域"]

    def set_locked(self, locked: bool) -> None:
        self.ctx.settings.set("rwr_locked", bool(locked))
        self.setWindowFlag(Qt.WindowTransparentForInput, bool(locked))
        self.show() if self.isVisible() else None
        self.setToolTip("已锁定：鼠标穿透" if locked else "可拖动")

    # ------------------------------------------------------------------ data
    def set_codes(self, codes: list[str]) -> None:
        self._codes = codes
        if codes:
            self._lines = [rwr.format_code(code) for code in codes]
        else:
            self._lines = []
        self.resize(max(160, 250), max(30, 22 * len(self._lines) + 10))
        self.update()

    def _tick(self) -> None:
        if self._busy:
            return
        region = self.ctx.settings.get("rwr_region")
        if not (isinstance(region, (list, tuple)) and len(region) == 4):
            return
        screenshot = QGuiApplication.primaryScreen()
        if screenshot is None:
            return
        x, y, w, h = (int(v) for v in region)
        pixmap = screenshot.grabWindow(0, x, y, w, h)
        if pixmap.isNull():
            return
        self._busy = True
        widgets.run_task(
            self,
            read_codes,
            kwargs={"image": pixmap.toImage()},
            on_done=self._on_codes,
            on_error=lambda _message: self._on_codes([]),
            label="rwr-ocr",
        )

    def _on_codes(self, codes) -> None:
        self._busy = False
        if isinstance(codes, list):
            self.set_codes(codes)

    # ------------------------------------------------------------- painting
    def paintEvent(self, event) -> None:  # noqa: N802
        if not self._lines:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        font = QFont(self.font())
        font.setPointSizeF(10.0)
        font.setBold(True)
        painter.setFont(font)
        accent = QColor(theme.current().accent)
        outline = QColor(0, 0, 0, 235)
        y = 16
        for line in self._lines:
            path = QPainterPath()
            path.addText(6, y, font, line)
            painter.setPen(QPen(outline, 3.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawPath(path)
            painter.setPen(Qt.NoPen)
            painter.setBrush(accent)
            painter.drawPath(path)
            y += 22
        painter.end()

    # ---------------------------------------------------------------- mouse
    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton:
            self._drag = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            self._dragged = False

    def mouseMoveEvent(self, event) -> None:  # noqa: N802
        if self._drag is not None and event.buttons() & Qt.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag)
            self._dragged = True

    def mouseReleaseEvent(self, event) -> None:  # noqa: N802
        if self._drag is not None and self._dragged:
            pos = self.pos()
            self.ctx.settings.set("rwr_overlay_pos", [pos.x(), pos.y()])
        self._drag = None

    def closeEvent(self, event) -> None:  # noqa: N802
        self._timer.stop()
        super().closeEvent(event)
