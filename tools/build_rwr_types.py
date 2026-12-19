"""Build the bundled RWR threat-type table.

Run:  python tools/build_rwr_types.py

Source: the Chinese wiki's RWR page (wiki.biligame.com/warthunder/雷达告警接收器),
whose "RWR 显示威胁对应类型" table lists, for every symbol the radar warning
receiver can show, the vehicle kind, the vehicles that carry that radar and the
radar's name.  That is exactly the mapping the overlay needs.

Output: ``src/wttoolbox/assets/rwr_types.json``

The first element of the vehicle list is kept first because the wiki lists them
in a deliberate order; the UI shows at most three of them, as requested.
"""

from __future__ import annotations

import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "src", "wttoolbox", "assets", "rwr_types.json")
INDEX = os.path.join(ROOT, "src", "wttoolbox", "assets", "vehicles.json")

PAGE = "雷达告警接收器"
API = "https://wiki.biligame.com/warthunder/api.php"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) ThunderKit/1.1",
    "Accept-Language": "zh-CN,zh;q=0.9",
}

#: Nation markers the Chinese wiki prefixes to a vehicle name.  They are flags in
#: the game; kept out of the plain name so a list stays readable.
MARKERS = "◄▄◊◔␗○●△▲◡▅▀▁▂▃▆▇█"

KIND_LABELS = {
    "防空车": "防空载具",
    "飞机": "飞机",
    "其他": "其他",
}


def fetch_wikitext() -> str:
    url = API + "?" + urllib.parse.urlencode(
        {"action": "parse", "page": PAGE, "prop": "wikitext", "format": "json"}
    )
    request = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(request, timeout=60) as response:
        data = json.loads(response.read().decode("utf-8", "replace"))
    return data.get("parse", {}).get("wikitext", {}).get("*", "")


def slug_names() -> dict[str, str]:
    """vehicle slug -> display name, so ``{{JDC|slug}}`` can be resolved."""
    with open(INDEX, encoding="utf-8") as fh:
        index = json.load(fh)
    names = {v["slug"].lower(): v["name"] for v in index.get("vehicles", [])}
    zh_path = os.path.join(os.path.dirname(INDEX), "vehicle_names_zh.json")
    if os.path.isfile(zh_path):
        try:
            with open(zh_path, encoding="utf-8") as fh:
                zh = json.load(fh).get("names", {})
            names.update({key.lower(): value for key, value in zh.items()})
        except (OSError, ValueError):
            pass
    return names


def _strip_comments(text: str) -> str:
    return re.sub(r"<!--.*?-->", "", text, flags=re.S)


def _links_to_text(text: str) -> str:
    """``[[A|B]]`` -> ``B``, ``[[A]]`` -> ``A``."""
    def repl(match: re.Match) -> str:
        inner = match.group(1)
        return inner.split("|", 1)[1] if "|" in inner else inner
    return re.sub(r"\[\[([^\[\]]+)\]\]", repl, text)


def _templates(text: str, names: dict[str, str]) -> str:
    """Resolve the two templates the table uses, drop the rest."""
    def repl_jdc(match: re.Match) -> str:
        slug = match.group(1).strip()
        return names.get(slug.lower(), slug)
    text = re.sub(r"\{\{\s*JDC\s*\|\s*([^}|]+)\s*\}\}", repl_jdc, text)
    # {{-}} is just a visual separator between vehicles
    text = text.replace("{{-}}", "\n")
    return text


def _clean_cell(cell: str, names: dict[str, str]) -> str:
    cell = _strip_comments(cell)
    # a wiki cell can carry inline styles:  style="..." | content
    cell = re.sub(r'^[^|]*style="[^"]*"\s*\|\s*', "", cell.strip())
    cell = _templates(cell, names)
    cell = _links_to_text(cell)
    cell = html.unescape(cell)
    cell = re.sub(r"<br\s*/?>", "\n", cell, flags=re.I)
    cell = re.sub(r"<[^>]+>", " ", cell)
    return cell.strip()


def split_vehicles(text: str) -> list[str]:
    out: list[str] = []
    for piece in re.split(r"[\n，,、;；]+", text):
        name = piece.strip().strip(MARKERS).strip()
        if name and name not in out:
            out.append(name)
    return out


def parse_table(wikitext: str, names: dict[str, str]) -> dict:
    start = wikitext.find("RWR 显示威胁对应类型")
    if start < 0:
        return {}
    start = wikitext.rfind("{|", 0, start)
    end = wikitext.find("\n|}", start)
    table = wikitext[start:end]
    rows = table.split("\n|-")

    entries: dict[str, dict] = {}
    current_kind = ""
    headers_seen = 0
    for row in rows:
        raw_cells = [c for c in row.split("\n|")]
        # drop the leading "{|" noise of the first pseudo-row
        cells: list[str] = []
        for cell in raw_cells:
            cell = cell.strip()
            if cell.startswith("{|") or cell.startswith("!"):
                continue
            if not cell:
                continue
            cells.append(cell)
        if not cells:
            continue

        # "rowspan=8 | 防空车" introduces a kind for the next rows
        kind_match = re.match(r'rowspan="(\d+)"\s*\|\s*(.*)', cells[0])
        if kind_match:
            current_kind = _clean_cell(kind_match.group(2), names)
            cells = cells[1:]
        if not cells:
            continue
        # header row: the column names
        if cells[0].startswith("对应载具类型"):
            headers_seen += 1
            continue

        if len(cells) >= 3:
            code_raw, vehicles_raw, radar_raw = cells[0], cells[1], cells[2]
        elif len(cells) == 2:
            # the J10 row keeps the code and the vehicles in one cell
            code_raw, radar_raw = cells[0], cells[1]
            vehicles_raw = ""
        else:
            continue

        code_text = _clean_cell(code_raw, names)
        lines = [line.strip() for line in code_text.splitlines() if line.strip()]
        code = lines[0].strip() if lines else ""
        if not code or len(code) > 12 or not re.match(r"^[A-Za-z0-9][A-Za-z0-9 \-]*$", code):
            continue
        vehicles = split_vehicles(_clean_cell(vehicles_raw, names))
        if not vehicles and len(lines) > 1:
            vehicles = split_vehicles(" ".join(lines[1:]))
        # a name cell sometimes holds two designations separated only by a space
        # ("J-10C J10A"): split it when every half carries a digit
        if len(vehicles) == 1 and " " in vehicles[0]:
            parts = vehicles[0].split()
            if len(parts) >= 2 and all(re.search(r"\d", part) for part in parts):
                vehicles = parts
        # "其他" rows such as AAA / Naval / AI describe a warning rather than
        # name a vehicle ("防空载具扫描、跟踪告警"); keep that as a description
        # so it is never shown as if it were an aircraft.
        description = ""
        if KIND_LABELS.get(current_kind, current_kind) == "其他":
            joined = "、".join(vehicles)
            if "告警" in joined:
                description = joined
                vehicles = []
        radar = _clean_cell(radar_raw, names) if radar_raw else ""
        entry = {
            "code": code,
            "kind": KIND_LABELS.get(current_kind, current_kind),
            "vehicles": vehicles,
            "radar": re.sub(r"\s+", " ", radar),
        }
        if description:
            entry["description"] = description
        entries[code] = entry
    return entries


def main() -> int:
    names = slug_names()
    print(f"  fetching wiki page '{PAGE}' ...")
    wikitext = fetch_wikitext()
    if not wikitext:
        print("  !! could not fetch the page")
        return 1
    entries = parse_table(wikitext, names)
    print(f"  parsed {len(entries)} symbol entries")
    if not entries:
        return 1
    payload = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source": f"https://wiki.biligame.com/warthunder/{PAGE} (RWR 显示威胁对应类型)",
        "note": (
            "Symbol -> radar kind, carrying vehicles and radar name, as listed on the "
            "wiki. The overlay shows at most three vehicles per symbol."
        ),
        "count": len(entries),
        "types": entries,
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1)
    print(f"  wrote {OUT} ({os.path.getsize(OUT):,} bytes)")
    for code in list(entries)[:6] + list(entries)[-4:]:
        e = entries[code]
        print(f"    {code:10s} [{e['kind']}] {e['vehicles'][:3]}  radar={e['radar'][:30]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
