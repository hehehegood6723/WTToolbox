"""RWR symbol lookup and on-screen recognition.

The radar warning receiver in War Thunder prints a short code (``J10``,
``ADS``, ``AAA`` ...) for each emitter.  This module turns such a code into the
vehicles that can carry that radar, using the table built by
``tools/build_rwr_types.py``, and reads the codes off the screen with the OCR
engine built into Windows.

Screen reading is deliberate: the overlay only looks at pixels the player can
already see.  It does not read game memory, inject anything or automate input.
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import threading
from dataclasses import dataclass, field

from ..core import appdirs

_LOCK = threading.RLock()
_TABLE: dict | None = None

#: how many candidate vehicles to show per symbol
MAX_CANDIDATES = 3

#: Codes the game shows but the wiki table does not (yet) cover.  Kept as a
#: separate, clearly-named mapping so an unverified guess never masquerades as
#: table data.
ALIAS_NOTES = {
    "NVL": "Wiki 对照表未收录（可能是水面舰艇告警）",
}


@dataclass
class Entry:
    code: str
    kind: str
    vehicles: list[str] = field(default_factory=list)
    radar: str = ""
    description: str = ""

    @property
    def candidates(self) -> list[str]:
        return self.vehicles[:MAX_CANDIDATES]

    def summary(self) -> str:
        """One-line text for the overlay."""
        if self.vehicles:
            names = self.vehicles[:MAX_CANDIDATES]
            text = "，".join(names)
            if len(self.vehicles) > MAX_CANDIDATES:
                text += f" 等{len(self.vehicles)}种"
            return text
        if self.description:
            return self.description
        return self.radar or "—"


def table() -> dict[str, Entry]:
    global _TABLE
    with _LOCK:
        if _TABLE is None:
            path = appdirs.resource_path("assets", "rwr_types.json")
            entries: dict[str, Entry] = {}
            try:
                with open(path, encoding="utf-8") as fh:
                    raw = json.load(fh)
                for code, item in (raw.get("types") or {}).items():
                    entries[code.upper()] = Entry(
                        code=code,
                        kind=item.get("kind", ""),
                        vehicles=list(item.get("vehicles") or []),
                        radar=item.get("radar", ""),
                        description=item.get("description", ""),
                    )
            except (OSError, ValueError):
                entries = {}
            _TABLE = entries
        return _TABLE


def lookup(code: str) -> Entry | None:
    return table().get((code or "").strip().upper())


def format_code(code: str) -> str:
    """``J10`` -> ``J10 → J-10C，J10A``; unknown codes say so honestly."""
    entry = lookup(code)
    if entry is None:
        note = ALIAS_NOTES.get(code.upper(), "Wiki 对照表未收录该代号")
        return f"{code.upper()} · {note}"
    return f"{entry.code} → {entry.summary()}"


# --------------------------------------------------------------------------- #
# OCR (Windows.Media.Ocr through the winsdk binding)
# --------------------------------------------------------------------------- #

_ocr_started = threading.Lock()
_engine = None
_ocr_note = ""


def ocr_status() -> dict:
    """Is the Windows OCR engine usable, and in which language?"""
    global _engine, _ocr_note
    with _ocr_started:
        if _engine is not None:
            return {"available": True, "language": _engine[1], "note": ""}
        try:
            from winsdk.windows.media.ocr import OcrEngine

            languages = list(OcrEngine.available_recognizer_languages)
            pick = None
            for language in languages:
                if language.language_tag.lower().startswith(("en", "zh")):
                    pick = language
                    break
            if pick is None and languages:
                pick = languages[0]
            engine = (
                OcrEngine.try_create_from_language(pick)
                if pick is not None
                else OcrEngine.try_create_from_user_profile_languages()
            )
            if engine is None:
                _ocr_note = "没有可用的 Windows OCR 语言包"
                return {"available": False, "language": "", "note": _ocr_note}
            _engine = (engine, pick.language_tag if pick else "user-profile")
            return {"available": True, "language": _engine[1], "note": ""}
        except Exception as exc:  # noqa: BLE001
            _ocr_note = f"无法初始化 Windows OCR：{type(exc).__name__}: {exc}"
            return {"available": False, "language": "", "note": _ocr_note}


async def _recognize_bytes(raw: bytes, width: int, height: int) -> list[str]:
    from winsdk.windows.graphics.imaging import (
        BitmapAlphaMode,
        BitmapPixelFormat,
        SoftwareBitmap,
    )
    from winsdk.windows.storage.streams import DataWriter

    writer = DataWriter()
    writer.write_bytes(raw)
    buffer = writer.detach_buffer()
    bitmap = SoftwareBitmap.create_copy_from_buffer(
        buffer, BitmapPixelFormat.BGRA8, width, height, BitmapAlphaMode.PREMULTIPLIED
    )
    engine, _language = _engine
    result = await engine.recognize_async(bitmap)
    return [line.text for line in result.lines]


def recognize(raw_bgra: bytes, width: int, height: int) -> list[str]:
    """OCR a BGRA image; returns the text lines.  Safe to call from a worker."""
    if _engine is None and not ocr_status().get("available"):
        return []
    return asyncio.run(_recognize_bytes(raw_bgra, width, height))


#: RWR symbols are short alphanumeric tokens: J10, M29, F16, 9K3, 93, S125,
#: Attacker.  One letter plus digits is common, so the pattern must allow it.
_TOKEN_RE = re.compile(r"[A-Za-z0-9]{2,10}")


def extract_codes(lines: list[str]) -> list[str]:
    """Pull RWR symbols out of OCR text, in order of appearance.

    Known symbols always come through.  A symbol the wiki table does not cover
    is still shown - honestly marked as uncollected - because otherwise the
    overlay would go blank on exactly the code the player is staring at (the
    user's own screenshot reads ``NVL``, which the table lacks).

    The recogniser writes ``J10`` as ``J 10`` often enough that spaces inside a
    symbol have to be tried both ways before the tokens are given up on.
    """
    known = table()
    found: list[str] = []

    def accept(token: str) -> None:
        if token in found:
            return
        if token in known:
            found.append(token)
        elif 2 <= len(token) <= 6 and sum(1 for char in token if char.isalpha()) >= 2:
            found.append(token)

    for raw in lines:
        line = (raw or "").upper()
        compact = re.sub(r"\s+", "", line)
        if compact in known:
            accept(compact)
            continue
        tokens = _TOKEN_RE.findall(line)
        index = 0
        while index < len(tokens):
            # "J 10" -> "J10" when the joined pair is a known symbol
            if index + 1 < len(tokens):
                joined = tokens[index] + tokens[index + 1]
                if joined in known:
                    accept(joined)
                    index += 2
                    continue
            accept(tokens[index])
            index += 1
    return found
