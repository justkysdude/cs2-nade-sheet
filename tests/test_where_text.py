#!/usr/bin/env python3
"""«Где встать»: текст подсказки и геометрия (направление/расстояние).

Проверяем, что для каждой раскидки из базы текст собирается без ошибок, что
направление прицела считается по setang, а расстояние — по координатам и
радару (калибровка по всем раскидкам карты).
"""
import json
import math
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

import minimap as mm  # noqa: E402
import nade_config as ncfg  # noqa: E402

fails = []


def check(name, cond, extra=""):
    if cond:
        print("PASS", name)
    else:
        print("FAIL", name, extra)
        fails.append(name)


raw = json.loads(ncfg.DATA_PATH.read_text(encoding="utf-8"))
lineups = raw["lineups"]
by_id = {r["id"]: r for r in lineups}

# ---------------------------------------------------------------- направление
check("8 румбов по кругу", [mm.direction_word(a) for a in (0, 45, 90, 135, 180, 225, 270, 315)]
      == ["север", "северо-восток", "восток", "юго-восток",
          "юг", "юго-запад", "запад", "северо-запад"])

# Source: yaw 0 — на восток, yaw 90 — на север, yaw -90/270 — на юг.
geo = mm.aim_geometry({"map": "mirage", "setang": "0 0 0"}, lineups)
check("yaw 0 — смотрим на восток", geo and geo["dir"] == "восток", str(geo))
geo = mm.aim_geometry({"map": "mirage", "setang": "0 90 0"}, lineups)
check("yaw 90 — на север", geo and geo["dir"] == "север", str(geo))
geo = mm.aim_geometry({"map": "mirage", "setang": "0 -90 0"}, lineups)
check("yaw -90 — на юг", geo and geo["dir"] == "юг", str(geo))

# ---------------------------------------------------------------- калибровка
official = [r for r in lineups if r.get("hasSetpos") and r.get("throwFrom")]
check("в базе есть раскидки с координатами", len(official) > 600, str(len(official)))
worst = 0.0
errs = []
for r in official:
    cal = mm.calibration(r["map"], lineups)
    if cal is None:
        continue
    w = mm.world_of(mm._point(r["throwFrom"]), cal)
    x, y, _z = (float(v) for v in r["setpos"].split()[:3])
    ex = cal[0] * x + cal[1] * y + cal[2] - r["throwFrom"]["x"]
    ey = cal[3] * x + cal[4] * y + cal[5] - r["throwFrom"]["y"]
    errs.append(math.hypot(ex, ey))
errs.sort()
med = errs[len(errs) // 2]
check("калибровка радар↔мир точная (медиана < 12/1000)", med < 12.0, f"median={med:.1f}")
bad = sum(1 for e in errs if e > 120.0)
check("выбросов в координатах единицы (≤ 10 из 786)", bad <= 10, f"bad={bad} worst={errs[-1]:.1f}")

# ---------------------------------------------------------------- текст
r = by_id["nade_10eecffc13df"]  # Mirage A Ramp -> Jungle
txt = ncfg.lineup_where_text(r, lineups)
check("официальная: позиция, направление, цель и метры",
      txt.startswith("Встань на «A Ramp»") and "лицом на " in txt
      and "Цель — «Jungle»" and " м." in txt, txt)
check("расстояние правдоподобное (10…100 м)", 10 <= mm.aim_geometry(r, lineups)["dist"] <= 100,
      str(mm.aim_geometry(r, lineups)))

com = next(x for x in lineups if x.get("community"))
txt = ncfg.lineup_where_text(com, lineups)
check("community без координат: без направления и метров",
      txt.startswith("Встань на «") and "лицом" not in txt and " м." not in txt, txt)

txt = ncfg.lineup_where_text({"id": "x", "map": "mirage"}, lineups)
check("без данных — ориентир на правый кадр",
      txt == "Встань как на правом кадре (точка броска).", txt)

# все раскидки: текст собирается и не разрастается
longest = max(len(ncfg.lineup_where_text(x, lineups)) for x in lineups)
check("текст для всех 1267 раскидок и короткий (< 110 символов)", longest < 110, f"max={longest}")

# ---------------------------------------------------------------- кэш
mm._CAL_SIG.clear()
cal1 = mm.calibration("mirage", lineups)
cal2 = mm.calibration("mirage", lineups)
check("калибровка кэшируется", cal1 is cal2 and cal1 is not None)

print()
print("RESULT:", "ALL PASS" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
