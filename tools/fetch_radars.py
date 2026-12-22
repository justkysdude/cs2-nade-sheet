#!/usr/bin/env python3
"""Скачивает 2D-радары csnades.gg и координаты точек броска.

Для каждой карты берутся страницы всех типов гранат. Из Next.js-данных
извлекаются игровые радары (game radar, не simpleRadar) и объекты раскидок
с полями throwFrom/throwTo/bounces. Радары сохраняются в data/radars/,
а координаты добавляются в data/lineups.json по id раскидки.

Использование:
    python3 tools/fetch_radars.py
    python3 tools/fetch_radars.py --maps mirage,nuke
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import fetch_csnades as cs  # noqa: E402

RADAR_DIR = ROOT / "data" / "radars"
INDEX_PATH = RADAR_DIR / "index.json"
LINEUPS_PATH = ROOT / "data" / "lineups.json"
CACHE_DIR = Path(os.environ.get("NADE_RADAR_CACHE", "/tmp/opencode/csn_radar_cache"))
TYPES = ("smokes", "flashbangs", "molotovs", "hegrenades")
RADAR_BG = (27, 18, 32, 255)
MAX_WIDTH = 1024


def _flight_text(html: str) -> str:
    chunks = re.findall(r'self\.__next_f\.push\((\[1,".*?"\])\)</script>', html, re.S)
    parts = []
    for chunk in chunks:
        try:
            parts.append(json.loads(chunk)[1])
        except Exception:  # noqa: BLE001
            pass
    return "".join(parts)


def _find_array(text: str, key: str, first_is) -> list | None:
    """Находит массив по ключу, пропуская неподходящие вхождения."""
    pos = 0
    needle = f'"{key}":['
    dec = json.JSONDecoder()
    while True:
        i = text.find(needle, pos)
        if i < 0:
            return None
        try:
            # needle already includes '[', so parse from the bracket itself.
            arr, _end = dec.raw_decode(text[i + len(needle) - 1:])
        except Exception:  # noqa: BLE001
            pos = i + 1
            continue
        if isinstance(arr, list) and (not arr or first_is(arr[0])):
            return arr
        pos = i + 1


def _page(map_slug: str, typ: str) -> str:
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache = CACHE_DIR / f"{map_slug}-{typ}.html"
    if cache.is_file() and cache.stat().st_size > 1000:
        return cache.read_text(encoding="utf-8", errors="replace")
    url = f"{cs.BASE}/{map_slug}/{typ}/"
    raw = cs.fetch_bytes(url).decode("utf-8", "replace")
    cache.write_text(raw, encoding="utf-8")
    return raw


def fetch_map(map_slug: str) -> tuple[list[dict], dict[str, dict]]:
    radars: list[dict] | None = None
    positions: dict[str, dict] = {}
    for typ in TYPES:
        try:
            html = _page(map_slug, typ)
        except Exception as e:  # noqa: BLE001
            print(f"! {map_slug}/{typ}: {e}", file=sys.stderr)
            continue
        text = _flight_text(html)
        if radars is None:
            arr = _find_array(
                text, "radars",
                lambda x: isinstance(x, dict) and x.get("type") == "game")
            if arr:
                radars = [x for x in arr if x.get("type") == "game"]
        arr = _find_array(
            text, "nades",
            lambda x: isinstance(x, dict) and bool(x.get("id")))
        if arr:
            for rec in arr:
                rid = str(rec.get("id") or "").strip()
                if rid:
                    positions[rid] = rec
    return radars or [], positions


def _save_radar(url: str, out_base: Path) -> tuple[Path, int, int]:
    from PIL import Image  # type: ignore
    raw = cs.fetch_bytes(url)
    im = Image.open(io.BytesIO(raw)).convert("RGBA")
    bg = Image.new("RGBA", im.size, RADAR_BG)
    bg.alpha_composite(im)
    im = bg.convert("RGB")
    if im.width > MAX_WIDTH:
        im = im.resize((MAX_WIDTH, max(1, round(im.height * MAX_WIDTH / im.width))),
                       Image.Resampling.LANCZOS)
    out = out_base.with_suffix(".jpg")
    out.parent.mkdir(parents=True, exist_ok=True)
    im.save(out, "JPEG", quality=88, optimize=True)
    return out, im.width, im.height


def _level_of(rec: dict) -> int:
    for key in ("throwFrom", "throwTo"):
        val = rec.get(key)
        if isinstance(val, dict):
            levels = val.get("levels")
            if isinstance(levels, list) and levels:
                try:
                    return int(levels[0])
                except (TypeError, ValueError):
                    pass
    return 1


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--maps", default="", help="через запятую; по умолчанию все")
    args = ap.parse_args()
    wanted = ([x.strip() for x in args.maps.split(",") if x.strip()]
              if args.maps else [slug for slug, _name in cs.MAPS])
    names = dict(cs.MAPS)
    RADAR_DIR.mkdir(parents=True, exist_ok=True)

    index: dict = {}
    all_positions: dict[str, dict[str, dict]] = {}
    for map_slug in wanted:
        t0 = time.time()
        radars, positions = fetch_map(map_slug)
        all_positions[map_slug] = positions
        entries = []
        for i, rad in enumerate(radars, 1):
            img = (rad.get("image") or {})
            url = str(img.get("url") or "").strip()
            if not url:
                continue
            out, width, height = _save_radar(url, RADAR_DIR / f"{map_slug}_{i}")
            entries.append({
                "level": i,
                "file": out.name,
                "width": width,
                "height": height,
                "source": url,
            })
        if entries:
            index[map_slug] = {"name": names.get(map_slug, map_slug.title()),
                               "radars": entries}
        print(f"  {map_slug:12s} radars:{len(entries):2d}  positions:{len(positions):4d}"
              f"  ({time.time() - t0:.1f}s)", flush=True)

    # Сохраняем/обновляем общий индекс (частичный прогон не теряет остальные карты).
    if INDEX_PATH.is_file():
        try:
            old = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
            if isinstance(old.get("maps"), dict):
                old["maps"].update(index)
                index = old["maps"]
        except Exception:  # noqa: BLE001
            pass
    payload = {
        "version": 1,
        "generatedAt": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "source": "https://csnades.gg (game radar images)",
        "maps": index,
    }
    INDEX_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=1) + "\n",
                          encoding="utf-8")

    # Добавляем координаты в lineups.json.
    if LINEUPS_PATH.is_file():
        data = json.loads(LINEUPS_PATH.read_text(encoding="utf-8"))
        by_id: dict[str, dict] = {}
        by_slug: dict[tuple[str, str], dict] = {}
        for slug, posmap in all_positions.items():
            for rid, rec in posmap.items():
                by_id[rid] = rec
                s = str(rec.get("slug") or "").strip()
                if s:
                    by_slug[(slug, s)] = rec
        changed = 0
        for rec in data.get("lineups", []):
            hit = by_id.get(str(rec.get("id") or ""))
            if hit is None:
                hit = by_slug.get((str(rec.get("map") or ""),
                                   str(rec.get("slug") or "")))
            if hit is None:
                continue
            for key in ("throwFrom", "throwTo", "bounces", "beginner", "small"):
                if key in hit:
                    rec[key] = hit[key]
            rec["level"] = _level_of(hit)
            changed += 1
        LINEUPS_PATH.write_text(
            json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"  coordinates added to {changed} lineups")

    print(f"\nRadars: {len(index)} maps -> {INDEX_PATH}")
    return 0 if index else 1


if __name__ == "__main__":
    raise SystemExit(main())
