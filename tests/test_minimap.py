#!/usr/bin/env python3
"""Тесты 2D-схемы: радары, координаты и настройка show_minimap."""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ.setdefault("NADE_SHEET_HOME", REPO)

import minimap as mm  # noqa: E402
import nade_config as ncfg  # noqa: E402

fails: list[str] = []


def check(name: str, cond: bool, extra: str = "") -> None:
    if cond:
        print("PASS", name)
    else:
        print("FAIL", name, extra)
        fails.append(name)


# --- конфиг
cfg = ncfg.normalize_config({})
check("show_minimap defaults to true", cfg["layout"].get("show_minimap") is True,
      str(cfg["layout"].get("show_minimap")))
cfg2 = ncfg.normalize_config({"layout": {"show_minimap": False}})
check("show_minimap can be turned off", cfg2["layout"]["show_minimap"] is False)

# --- радары
idx = mm.radar_index()
check("radar index is not empty", bool(idx), str(len(idx)))
old_home = os.environ.get("NADE_SHEET_HOME")
os.environ["NADE_SHEET_HOME"] = "/tmp/nade-home-test"
check("minimap honours NADE_SHEET_HOME for frozen exe",
      mm._base_dir() == Path("/tmp/nade-home-test").resolve(), str(mm._base_dir()))
if old_home is None:
    os.environ.pop("NADE_SHEET_HOME", None)
else:
    os.environ["NADE_SHEET_HOME"] = old_home
mm.reset_cache()
check("radar index reloads after reset", mm.radar_index().get("mirage") is not None)
check("radar index has 13 maps", len(idx) == 13, str(sorted(idx)))
for slug in ("mirage", "dust2", "inferno", "nuke", "vertigo", "train",
             "cache", "cobblestone", "office", "italy"):
    info = mm.radar_for(slug, 1)
    check(f"radar {slug}", bool(info and info["path"].is_file()),
          str(info))
for slug in ("thera", "mills", "contact", "grail", "jura"):
    check(f"removed map {slug} has no radar", slug not in idx)
nuke_low = mm.radar_for("nuke", 2)
check("nuke has a lower-level radar", bool(nuke_low and nuke_low["level"] == 2),
      str(nuke_low))

# --- геометрия
box = mm.fit_box(1000, 500, 200)
check("fit_box keeps aspect ratio", abs(box[2] - 200) < 1e-6 and abs(box[3] - 100) < 1e-6,
      str(box))
check("fit_box centers vertically", abs(box[1] - 50) < 1e-6, str(box))
check("to_pixels maps 0..1000", mm.to_pixels((0, 0), (10, 20, 100, 200)) == (10.0, 20.0)
      and mm.to_pixels((1000, 1000), (10, 20, 100, 200)) == (110.0, 220.0))

# --- координаты раскидок
raw = json.loads(ncfg.DATA_PATH.read_text(encoding="utf-8"))
lineups = raw.get("lineups") or []
check("lineups loaded", len(lineups) >= 1260, str(len(lineups)))
by_map: dict[str, int] = {}
bad = []
for rec in lineups:
    pts = mm.points(rec)
    if pts is None:
        continue
    by_map[rec["map"]] = by_map.get(rec["map"], 0) + 1
    if not mm.has_minimap(rec):
        bad.append((rec.get("map"), rec.get("id")))
    for key in ("from", "to"):
        if pts[key] is not None and not (0 <= pts[key][0] <= 1000 and 0 <= pts[key][1] <= 1000):
            bad.append((rec.get("map"), rec.get("id"), key))
check("most lineups have throw coordinates", sum(by_map.values()) >= 790, str(sum(by_map.values())))
check("every coordinated lineup has a radar", not bad, str(bad[:5]))
for slug in ("thera", "mills", "contact", "grail", "jura"):
    check(f"removed map {slug} absent", not any(r.get("map") == slug for r in lineups))

# --- парсер координат
sample = {"map": "mirage", "throwFrom": {"x": 595, "y": 965, "levels": [1]},
          "throwTo": {"x": 499, "y": 445, "levels": [1]},
          "bounces": [{"x": 444, "y": 100, "levels": [1]}], "level": 1}
pts = mm.points(sample)
check("points parses from/to/bounces", pts == {"from": (595.0, 965.0), "to": (499.0, 445.0),
                                               "bounces": [(444.0, 100.0)], "level": 1}, str(pts))
check("points rejects missing coords", mm.points({"map": "mirage"}) is None)
check("points rejects out-of-range", mm.points({"throwFrom": {"x": 1200, "y": 10}}) is None)
check("points supports from-only", mm.points({"throwFrom": {"x": 10, "y": 20}})["to"] is None)

print()
print("RESULT:", "ALL PASS" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
