"""The air-battle overlays: transparent, text-only, confined to chosen areas.

Two small windows, both frameless, always on top and fully transparent except
for the glyphs:

* the **RWR box** (top right by convention) shows what the radar warning
  receiver reports, decoded to the vehicles that carry that radar.  It is
  collapsible: a small ▾/▸ button on the first line switches between one line
  and the full list, so it never grows down over the radar display.
* the **aircraft box** (bottom left by convention) shows the aircraft you are
  flying: speed, ceiling, take-off run, BR, rank, nation, name and what the
  wiki knows about G limits - with fields it does not cover marked as missing.

Both boxes are bounded by a rectangle the player picks once; they can be dragged
inside it but never beyond it.  Screen pixels only: no memory reading, no input
automation.
"""

from __future__ import annotations

from PySide6.QtCore import QPoint, QRect, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QGuiApplication, QPainter, QPainterPath, QPen
from PySide6.QtWidgets import QWidget

from ..core import aircraft, rwr
from . import theme, widgets

#: how often to look at the screen
POLL_MS = 900
#: vertical step of one text line
LINE_H = 22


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
    """Drag a rectangle on screen; Esc cancels."""

    def __init__(self, on_done, hint: str = "拖动框选区域　·　Esc 取消") -> None:
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        self._on_done = on_done
        self._hint = hint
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
            self.rect().adjusted(0, 40, 0, 0), Qt.AlignHCenter | Qt.AlignTop, self._hint
        )
        if self._origin is not None and self._current is not None:
            box = QRect(self._origin, self._current).normalized()
            painter.fillRect(box, QColor(theme.current().accent_soft))
            painter.setPen(QPen(QColor(theme.current().accent), 2, Qt.DashLine))
            painter.drawRect(box)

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
        box = QRect(self._origin, event.position().toPoint()).normalized()
        self.close()
        if box.width() >= 16 and box.height() >= 16:
            origin = self.mapToGlobal(box.topLeft())
            self._on_done((origin.x(), origin.y(), box.width(), box.height()))
        else:
            self._on_done(None)

    def keyPressEvent(self, event) -> None:  # noqa: N802
        if event.key() == Qt.Key_Escape:
            self.close()
            self._on_done(None)


class _TextBox(QWidget):
    """Transparent text-only window confined to a saved rectangle."""

    rect_key = ""
    pos_key = ""
    default_size = (300, 120)

    def __init__(self, ctx) -> None:
        super().__init__(None, Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
        self.ctx = ctx
        self.setAttribute(Qt.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WA_ShowWithoutActivating, True)
        self._lines: list[str] = []
        self._drag = None
        self._dragged = False
        self._locked = False
        self.resize(*self.default_size)
        saved = ctx.settings.get(self.pos_key)
        if isinstance(saved, (list, tuple)) and len(saved) == 2:
            self.move(int(saved[0]), int(saved[1]))

    # bounds ------------------------------------------------------------- #
    def saved_rect(self) -> QRect:
        raw = self.ctx.settings.get(self.rect_key)
        if isinstance(raw, (list, tuple)) and len(raw) == 4:
            x, y, w, h = (int(v) for v in raw)
            if w >= 40 and h >= 20:
                return QRect(x, y, w, h)
        return QRect()

    def clamp_into_box(self) -> None:
        box = self.saved_rect()
        if not box.isValid():
            return
        width = min(max(self.width(), 120), box.width())
        height = min(max(self.height(), 20), box.height())
        x = min(max(self.x(), box.left()), box.right() - width + 1)
        y = min(max(self.y(), box.top()), box.bottom() - height + 1)
        self.setGeometry(x, y, width, height)

    # painting ----------------------------------------------------------- #
    def visible_lines(self) -> list[str]:
        return self._lines

    def paint_lines(self, painter: QPainter) -> int:
        font = QFont(self.font())
        font.setPointSizeF(9.5)
        font.setBold(True)
        painter.setFont(font)
        fill = QColor(theme.current().accent)
        outline = QColor(0, 0, 0, 235)
        y = 16
        for line in self.visible_lines():
            if y > self.height() + LINE_H * 4:
                break
            path = QPainterPath()
            path.addText(6, y, font, line)
            painter.setPen(QPen(outline, 3.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
            painter.drawPath(path)
            painter.setPen(Qt.NoPen)
            painter.setBrush(fill)
            painter.drawPath(path)
            y += LINE_H
        return y

    # interaction -------------------------------------------------------- #
    def set_locked(self, locked: bool) -> None:
        self._locked = bool(locked)
        self.setWindowFlag(Qt.WindowTransparentForInput, bool(locked))
        if self.isVisible():
            self.show()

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
            self.clamp_into_box()
            pos = self.pos()
            self.ctx.settings.set(self.pos_key, [pos.x(), pos.y()])
        self._drag = None


class RwrOverlay(_TextBox):
    """Top-right box: RWR codes, collapsible."""

    rect_key = "air_rwr_rect"
    pos_key = "air_rwr_pos"

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self._codes: list[str] = []
        self._collapsed = bool(ctx.settings.get("air_rwr_collapsed", False))
        self._busy = False
        self._timer = QTimer(self)
        self._timer.setInterval(POLL_MS)
        self._timer.timeout.connect(self._tick)
        self.resize(300, LINE_H + 10)

    # public -------------------------------------------------------------- #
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

    def set_codes(self, codes: list[str]) -> None:
        self._codes = list(codes)
        self._lines = [rwr.format_code(code) for code in codes] if codes else []
        self._relayout()

    def set_locked(self, locked: bool) -> None:
        super().set_locked(locked)
        self.ctx.settings.set("air_rwr_locked", bool(locked))

    @property
    def collapsed(self) -> bool:
        return self._collapsed

    def toggle_collapsed(self) -> None:
        self._collapsed = not self._collapsed
        self.ctx.settings.set("air_rwr_collapsed", self._collapsed)
        self._relayout()

    def visible_lines(self) -> list[str]:
        if self._collapsed and self._lines:
            return self._lines[:1]
        return self._lines

    def _relayout(self) -> None:
        box = self.saved_rect()
        needed = LINE_H * max(1, len(self.visible_lines())) + 10
        width = box.width() if box.isValid() else self.width()
        height = min(box.height(), needed) if box.isValid() else needed
        self.resize(width, height)
        self.clamp_into_box()
        self.update()

    # OCR ----------------------------------------------------------------- #
    def _tick(self) -> None:
        if self._busy:
            return
        region = self.ctx.settings.get("rwr_region")
        if not (isinstance(region, (list, tuple)) and len(region) == 4):
            return
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        x, y, w, h = (int(v) for v in region)
        pixmap = screen.grabWindow(0, x, y, w, h)
        if pixmap.isNull():
            return
        self._busy = True
        widgets.run_task(
            self, read_codes, kwargs={"image": pixmap.toImage()},
            on_done=self._on_codes, on_error=lambda _m: self._on_codes([]),
            label="rwr-ocr",
        )

    def _on_codes(self, codes) -> None:
        self._busy = False
        if isinstance(codes, list):
            self.set_codes(codes)

    # painting ------------------------------------------------------------ #
    def paintEvent(self, event) -> None:  # noqa: N802
        if not self._lines:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        self.paint_lines(painter)
        # fold button on the right of the first line
        if len(self._lines) > 1 or self._collapsed:
            font = QFont(self.font())
            font.setPointSizeF(10.0)
            font.setBold(True)
            painter.setFont(font)
            rect = self._fold_rect()
            glyph = "▸" if self._collapsed else "▾"
            path = QPainterPath()
            path.addText(rect.x() + 6, 16, font, glyph)
            painter.setPen(QPen(QColor(0, 0, 0, 235), 3.0))
            painter.drawPath(path)
            painter.setPen(Qt.NoPen)
            painter.setBrush(QColor(theme.current().accent))
            painter.drawPath(path)
        painter.end()

    def _fold_rect(self) -> QRect:
        return QRect(self.width() - 22, 0, 22, LINE_H)

    def mousePressEvent(self, event) -> None:  # noqa: N802
        if event.button() == Qt.LeftButton and self._fold_rect().contains(
            event.position().toPoint()
        ):
            self.toggle_collapsed()
            return
        super().mousePressEvent(event)


class AirInfoOverlay(_TextBox):
    """Bottom-left box: the aircraft being flown."""

    rect_key = "air_info_rect"
    pos_key = "air_info_pos"

    def __init__(self, ctx) -> None:
        super().__init__(ctx)
        self._timer = QTimer(self)
        self._timer.setInterval(1500)
        self._timer.timeout.connect(self.refresh)
        self.resize(330, LINE_H * 5 + 10)

    def start(self) -> None:
        self.refresh()
        self.show()
        self._timer.start()

    def stop(self) -> None:
        self._timer.stop()
        self.hide()

    def refresh(self) -> None:
        slug = self.ctx.settings.get("air_aircraft") or ""
        lines = aircraft.lines(slug) if slug else []
        self._lines = lines or ["未选择当前战机"]
        box = self.saved_rect()
        needed = LINE_H * len(self._lines) + 10
        height = min(box.height(), needed) if box.isValid() else needed
        self.resize(box.width() if box.isValid() else 330, height)
        self.clamp_into_box()
        self.update()

    def paintEvent(self, event) -> None:  # noqa: N802
        if not self._lines:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing, True)
        self.paint_lines(painter)
        painter.end()
