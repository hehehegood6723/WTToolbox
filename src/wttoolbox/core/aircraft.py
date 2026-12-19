"""Aircraft details for the air-battle overlay.

Combines three bundled tables, all keyed by the game's vehicle code:

* the vehicle index (English name, nation, class),
* the Chinese names table,
* the wiki's flight-performance table (``aircraft_stats.json``) built by
  ``tools/build_aircraft_stats.py``.

What the wiki does not publish is shown as missing rather than guessed: RCS is
not listed per aircraft, and the pilot's G tolerance comes from the crew skill,
not the airframe.  The ``g_pos`` / ``g_neg`` values that do exist are the
airframe's 最大过载 limit and are labelled as such.
"""

from __future__ import annotations

import json
import threading

from . import appdirs, techtree

_LOCK = threading.RLock()
_STATS: dict | None = None
_INDEX: dict | None = None
_DATA: dict | None = None

NOT_RECORDED = "Wiki 未收录"
NO_PUBLIC_DATA = "无公开数据"

#: nation code -> Chinese label (same source the rest of the app uses)
NATION_LABELS = {
    "usa": "美国", "germany": "德国", "ussr": "苏联", "britain": "英国",
    "japan": "日本", "china": "中国", "italy": "意大利", "france": "法国",
    "sweden": "瑞典", "israel": "以色列", "finland": "芬兰",
}


def _asset(name: str) -> str:
    return appdirs.resource_path("assets", name)


def stats() -> dict:
    """``{slug: flight performance}`` - only the vehicles the wiki fills in."""
    global _STATS
    with _LOCK:
        if _STATS is None:
            try:
                with open(_asset("aircraft_stats.json"), encoding="utf-8") as fh:
                    _STATS = {
                        key.lower(): value
                        for key, value in json.load(fh).get("stats", {}).items()
                    }
            except (OSError, ValueError):
                _STATS = {}
        return _STATS


def _index() -> dict:
    global _INDEX
    with _LOCK:
        if _INDEX is None:
            try:
                with open(_asset("vehicles.json"), encoding="utf-8") as fh:
                    _INDEX = {
                        item["slug"].lower(): item
                        for item in json.load(fh).get("vehicles", [])
                    }
            except (OSError, ValueError):
                _INDEX = {}
        return _INDEX


def _data() -> dict:
    global _DATA
    with _LOCK:
        if _DATA is None:
            try:
                with open(_asset("vehicle_data.json"), encoding="utf-8") as fh:
                    _DATA = {
                        key.lower(): value
                        for key, value in json.load(fh).get("vehicles", {}).items()
                    }
            except (OSError, ValueError):
                _DATA = {}
        return _DATA


def details(slug: str) -> dict:
    """Everything we have about one aircraft, ready to display."""
    key = (slug or "").strip().lower()
    record = dict(stats().get(key, {}))
    index = _index().get(key, {})
    data = _data().get(key, {})
    record.update(
        {
            "slug": slug,
            "name": techtree.name_zh(slug) or index.get("name") or slug,
            "name_en": index.get("name", ""),
            "nation": NATION_LABELS.get(index.get("nation", ""), index.get("nation", "")),
            "rank": data.get("rank") or index.get("rank") or record.get("rank_raw"),
            "br": data.get("br") or _short_br(record.get("br_raw", "")),
            "has_stats": key in stats(),
        }
    )
    return record


def _short_br(raw: str) -> str:
    """"14.7（空）/14.7（空）..." -> "14.7（空）": the first mode shown."""
    text = (raw or "").split("<")[0].split("/")[0].strip()
    return text if "　" not in text else text.replace("\u3000", " ")


def _number(value) -> str:
    if value is None:
        return ""
    if isinstance(value, float) and value == int(value):
        value = int(value)
    return str(value)


def lines(slug: str) -> list[str]:
    """Compact lines for the overlay; every requested field gets a line."""
    info = details(slug)
    if not info.get("name"):
        return []
    rank = info.get("rank")
    br = info.get("br")
    header = " · ".join(
        part for part in (
            info["name"], info["nation"],
            f"{rank} 级" if rank else "",
            f"权重 {br}" if br else "",
        ) if part
    )
    out = [header]
    if info.get("has_stats"):
        speed = _number(info.get("max_speed"))
        alt = info.get("max_speed_alt")
        out.append(
            f"最大速度 {speed} km/h" + (f" @ {_number(alt)} m" if alt is not None else "")
        )
        out.append(
            "最大升限 " + (_number(info.get("ceiling")) + " m" if info.get("ceiling") else NOT_RECORDED)
            + "   起飞滑跑 " + (
                _number(info.get("takeoff_run")) + " m" if info.get("takeoff_run") else NOT_RECORDED
            )
        )
        g_pos, g_neg = info.get("g_pos"), info.get("g_neg")
        if g_pos is not None or g_neg is not None:
            out.append(
                f"机体最大过载 +{_number(g_pos) if g_pos is not None else '?'} / "
                + (f"-{_number(g_neg)} G" if g_neg is not None else "? G")
            )
    else:
        out.append("飞行性能：中文 Wiki 未填此机（仅 179 架有数据）")
    out.append(f"RCS：{NO_PUBLIC_DATA}   飞行员过载（未升级）：{NO_PUBLIC_DATA}")
    return out
