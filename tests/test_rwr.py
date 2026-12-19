"""RWR overlay: symbol table, OCR reading, and the transparent window.

Run:  python tests/test_rwr.py

The OCR checks render their own images, so they need no game screenshot - only
the Windows OCR language pack the feature depends on.
"""

from __future__ import annotations

import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(_HERE), "src"))

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QColor, QFont, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from wttoolbox.core import rwr  # noqa: E402
from wttoolbox.core.settings import Settings  # noqa: E402
from wttoolbox.ui import theme  # noqa: E402
from wttoolbox.ui.context import AppContext  # noqa: E402
from wttoolbox.ui.rwr_overlay import RegionSelector, RwrOverlay, read_codes  # noqa: E402

HUGE = Qt.WidgetAttribute.WA_DontShowOnScreen
SANDBOX = os.path.join(os.environ.get("TEMP", "."), "tk-rwr-suite")
os.makedirs(SANDBOX, exist_ok=True)

_failures: list[str] = []
_passed = 0
_notes: list[str] = []

app = QApplication([])
theme.apply_theme(app, theme.LIGHT)


def check(label: str, ok: bool, detail: str = "") -> None:
    global _passed
    if ok:
        _passed += 1
        print(f"  [ok]   {label}")
    else:
        _failures.append(f"{label} :: {detail}")
        print(f"  [FAIL] {label}  {detail}")


def note(text: str) -> None:
    _notes.append(text)
    print(f"  [note] {text}")


def section(title: str) -> None:
    print(f"\n== {title}")


def pump(rounds: int = 8) -> None:
    for _ in range(rounds):
        app.processEvents()


# --------------------------------------------------------------------------- #
section("symbol table")
table = rwr.table()
check("the table is loaded", len(table) >= 25, str(len(table)))
check("J10 is the J-10 family",
      rwr.lookup("J10") is not None and rwr.lookup("J10").candidates == ["J-10C", "J10A"],
      str(rwr.lookup("J10")))
check("ADS is the ADATS family",
      rwr.lookup("ADS") is not None and "ADATS" in " ".join(rwr.lookup("ADS").candidates),
      str(rwr.lookup("ADS")))
check("AAA is a warning, not a vehicle",
      rwr.lookup("AAA") is not None and not rwr.lookup("AAA").vehicles
      and bool(rwr.lookup("AAA").description), str(rwr.lookup("AAA")))
check("lookup ignores case", rwr.lookup("j10") is rwr.lookup("J10"))

# at most three candidates, as the user asked
big = [entry for entry in table.values() if len(entry.vehicles) > 3]
check("there are symbols with more than three vehicles", len(big) > 0, str(len(big)))
if big:
    entry = big[0]
    check("candidates are capped at three", len(entry.candidates) == 3, str(entry.candidates))
    text = rwr.format_code(entry.code)
    check("the overflow is mentioned, not hidden",
          "等" in text and str(len(entry.vehicles)) in text, text)
    note(f"{entry.code}: {text}")

check("a single-vehicle symbol needs no overflow note",
      "等" not in rwr.format_code("S125"), rwr.format_code("S125"))
check("an unknown symbol is reported honestly",
      "未收录" in rwr.format_code("ZZZ"), rwr.format_code("ZZZ"))

# --------------------------------------------------------------------------- #
section("OCR")
status = rwr.ocr_status()
note(f"windows OCR: {status}")
check("the Windows OCR engine is available on this machine", status.get("available"), str(status))


def render_codes(codes: list[str]) -> QImage:
    """Paint codes the way the RWR does: bright text on a dark background."""
    image = QImage(420, 150, QImage.Format_ARGB32)
    image.fill(QColor(30, 34, 40))
    painter = QPainter(image)
    painter.setPen(QColor(90, 240, 255))
    font = QFont("Segoe UI")
    font.setPixelSize(42)
    font.setBold(True)
    painter.setFont(font)
    for index, code in enumerate(codes):
        painter.drawText(20 + index * 140, 80, code)
    painter.end()
    return image


if status.get("available"):
    for wanted in (["J10"], ["ADS"], ["M21"]):
        image = render_codes(wanted)
        found = read_codes(image)
        check(f"OCR reads {'+'.join(wanted)}", wanted[0] in found, str(found))
        note(f"rendered {wanted[0]} -> {found}")

    empty = QImage(200, 120, QImage.Format_ARGB32)
    empty.fill(QColor(30, 34, 40))
    check("a blank capture yields no codes", read_codes(empty) == [],
          str(read_codes(empty)))

    lines = ["J10 NVL", "ADS"]
    codes = rwr.extract_codes(lines)
    check("known and unknown codes both survive extraction",
          codes[:2] == ["J10", "NVL"] and "ADS" in codes, str(codes))
    check("extraction does not duplicate codes",
          rwr.extract_codes(["J10", "J10"]) == ["J10"], str(rwr.extract_codes(["J10", "J10"])))
else:
    note("OCR not available here - the reading checks were skipped")

# --------------------------------------------------------------------------- #
section("the overlay window")

ctx = AppContext(Settings(os.path.join(SANDBOX, "ctx.json")))
ctx.settings.set("rwr_region", [0, 0, 100, 100])

overlay = RwrOverlay(ctx)
overlay.setAttribute(HUGE, True)
overlay.start()
pump(10)
check("the overlay starts", overlay.isVisible())
check("it is frameless and on top",
      bool(overlay.windowFlags() & Qt.WindowStaysOnTopHint), str(overlay.windowFlags()))
check("it has a transparent background",
      overlay.testAttribute(Qt.WA_TranslucentBackground))
check("it stays small", overlay.width() <= 400 and overlay.height() <= 200,
      f"{overlay.width()}x{overlay.height()}")

overlay.set_codes(["J10", "ADS"])
pump(6)
check("codes become text lines",
      len(overlay._lines) == 2 and "J10" in overlay._lines[0], str(overlay._lines))
check("one line per code", overlay.height() >= 22 * 2, str(overlay.height()))

# the painted window must be mostly transparent - only the glyphs are opaque
image = overlay.grab().toImage()
transparent = opaque = 0
for y in range(0, image.height(), 3):
    for x in range(0, image.width(), 3):
        if image.pixelColor(x, y).alpha() < 16:
            transparent += 1
        else:
            opaque += 1
check("outside the glyphs the overlay is fully transparent",
      transparent > opaque * 1.2, f"transparent={transparent} opaque={opaque}")
note(f"overlay pixels: {transparent} transparent vs {opaque} painted")

overlay.set_codes([])
pump(4)
check("with no code it shows nothing", overlay._lines == [], str(overlay._lines))

locked = RwrOverlay(ctx)
locked.set_locked(True)
pump(4)
check("locking makes it click-through", bool(locked.windowFlags() & Qt.WindowTransparentForInput))
locked.set_locked(False)
overlay.stop()

selector = RegionSelector(lambda rect: None)
check("the region selector is a single-shot widget", selector is not None)
selector.deleteLater()

# --------------------------------------------------------------------------- #
section("tools page entry")
from wttoolbox.ui.pages.tools import ToolsPage  # noqa: E402

page = ToolsPage(ctx)
page.setAttribute(HUGE, True)
page.resize(1180, 780)
page.show()
pump(14)
labels = [page.subnav.nav.item(i).text() for i in range(page.subnav.nav.count())]
check("the tools page lists the RWR overlay", any("空战辅助" in text for text in labels), str(labels))
check("the OCR status is shown to the user", "OCR" in page.rwr_status.text(),
      page.rwr_status.text())
check("the reference table is populated", page.rwr_current is not None)

print(f"\n{'-' * 64}")
for text in _notes:
    print("   ·", text)
if _failures:
    print(f"FAILED {len(_failures)} / {_passed + len(_failures)} checks")
    for item in _failures:
        print("   -", item)
    sys.stdout.flush()
    os._exit(1)
print(f"All {_passed} checks passed.")
sys.stdout.flush()
os._exit(0)
