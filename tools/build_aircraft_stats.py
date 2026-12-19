"""Build the bundled per-aircraft performance table.

Run:  python tools/build_aircraft_stats.py

Source: the Chinese wiki's aircraft pages.  Each page carries the vehicle code
(``|载具ID=j_10c``) - the same code the rest of this project uses - and a
``{{Specs-Avia-Flight}}`` template plus a "机体限制" table (最大过载 + / -).
Fetched through ``generator=embeddedin`` on the template, 50 pages per request.

Output: ``src/wttoolbox/assets/aircraft_stats.json``
"""

from __future__ import annotations

import json
import os
import re
import time
import urllib.parse
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, "src", "wttoolbox", "assets", "aircraft_stats.json")
INDEX = os.path.join(ROOT, "src", "wttoolbox", "assets", "vehicles.json")

API = "https://wiki.biligame.com/warthunder/api.php"
TEMPLATE = "Template:Specs-Avia-Flight"
HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) ThunderKit/1.1",
    "Accept-Language": "zh-CN,zh;q=0.9",
}

SLUG_RE = re.compile(r"载具ID\s*=\s*([^\s|}]+)")
FLIGHT_RE = re.compile(r"\{\{Specs-Avia-Flight(.*?)\n\}\}", re.S)
#: keys we want from the flight template -> our field names
FLIGHT_FIELDS = {
    "最大速度": "max_speed",
    "最大速度的海拔": "max_speed_alt",
    "实用升限": "ceiling",
    "最大升限": "ceiling",
    "起飞滑跑距离": "takeoff_run",
    "回转时间": "turn_time",
    "爬升率": "climb_rate",
    "起飞重量": "takeoff_weight",
    "引擎": "engine",
}


def fetch_batch(continue_from: dict | None = None) -> tuple[dict[str, str], dict | None]:
    params = {
        "action": "query",
        "generator": "embeddedin",
        "geititle": TEMPLATE,
        "geilimit": "50",
        "prop": "revisions",
        "rvprop": "content",
        "rvslots": "main",
        "format": "json",
    }
    if continue_from:
        params.update(continue_from)
    url = API + "?" + urllib.parse.urlencode(params)
    request = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(request, timeout=60) as response:
        data = json.loads(response.read().decode("utf-8", "replace"))
    pages: dict[str, str] = {}
    for page in data.get("query", {}).get("pages", {}).values():
        content = ""
        try:
            content = page["revisions"][0]["slots"]["main"]["*"]
        except (KeyError, IndexError):
            continue
        title = page.get("title", "")
        if content:
            pages[title] = content
    cont = data.get("continue")
    return pages, cont


def number(raw: str):
    text = re.sub(r"<[^>]+>", "", (raw or "")).replace("&nbsp;", " ").strip()
    # the wiki writes thousands both ways: "1,2000" and "10 000"
    text = re.sub(r"(?<=\d)[\s,，](?=\d)", "", text)
    match = re.search(r"-?\d+(?:\.\d+)?", text)
    if not match:
        return None
    value = float(match.group(0))
    return int(value) if value == int(value) else value


def parse_page(content: str) -> dict | None:
    slug_match = SLUG_RE.search(content)
    if not slug_match:
        return None
    slug = slug_match.group(1).strip().lower()
    record: dict = {}
    # the infobox also carries the battle rating and the rank; vehicle_data.json
    # has neither for many top-tier aircraft
    info = re.search(r"\{\{\s*载具图鉴(.*?)\n\}\}", content, re.S)
    if info:
        box = info.group(1)
        br_match = re.search(r"\|\s*权重\s*=\s*([^\n|]+)", box)
        if br_match:
            record["br_raw"] = re.sub(r"\s+", " ", br_match.group(1).strip())
        rank_match = re.search(r"\|\s*载具等级\s*=\s*([^\n|]+)", box)
        if rank_match:
            record["rank_raw"] = rank_match.group(1).strip()
    flight = FLIGHT_RE.search(content)
    if flight:
        body = flight.group(1)
        for chunk in body.split("|"):
            if "=" not in chunk:
                continue
            key, value = chunk.split("=", 1)
            key = key.strip()
            field = FLIGHT_FIELDS.get(key)
            if not field:
                continue
            value = value.replace("&nbsp;", " ").strip()
            if field in ("engine",):
                record[field] = re.sub(r"\s+", " ", value)
            else:
                parsed = number(value)
                if parsed is not None:
                    record[field] = parsed
    # "机体限制" table: one row of 7 values; the last two are + and - max overload
    limit_index = content.find("最大过载")
    if limit_index >= 0:
        for line in content[limit_index:limit_index + 800].splitlines():
            stripped = line.strip()
            if not stripped.startswith("|") or stripped.count("||") < 5:
                continue
            values = [value.strip() for value in stripped.lstrip("|").split("||")]
            plus, minus = number(values[-2]), number(values[-1])
            if plus is not None:
                record["g_pos"] = plus
            if minus is not None:
                record["g_neg"] = minus
            break
    return {slug: record} if record else None


def main() -> int:
    print(f"  fetching pages that use {TEMPLATE} ...")
    raw: dict[str, dict] = {}
    cont = None
    pages_total = 0
    for _ in range(120):
        try:
            pages, cont = fetch_batch(cont)
        except Exception as exc:  # noqa: BLE001
            print(f"  batch failed: {type(exc).__name__}: {exc}")
            time.sleep(2)
            continue
        pages_total += len(pages)
        for title, content in pages.items():
            parsed = parse_page(content)
            if parsed:
                for slug, record in parsed.items():
                    raw.setdefault(slug, record)
        if not cont:
            break
    print(f"  read {pages_total} pages, {len(raw)} vehicle codes")

    with open(INDEX, encoding="utf-8") as fh:
        vehicles = json.load(fh)["vehicles"]
    known = {v["slug"].lower() for v in vehicles}
    matched = {slug: record for slug, record in raw.items() if slug in known}
    print(f"  matched {len(matched)}/{len(known)} vehicles")

    payload = {
        "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "source": "https://wiki.biligame.com/warthunder/ (Specs-Avia-Flight + 机体限制 tables)",
        "note": (
            "Per-aircraft flight performance from the Chinese wiki, keyed by the vehicle "
            "code. g_pos/g_neg is the airframe's 最大过载 limit, NOT the pilot's "
            "G tolerance (that comes from the crew skill and is not published here)."
        ),
        "count": len(matched),
        "stats": matched,
    }
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1)
    print(f"  wrote {OUT} ({os.path.getsize(OUT):,} bytes)")
    for slug in list(matched)[:4]:
        print(f"    {slug:24s} {matched[slug]}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
