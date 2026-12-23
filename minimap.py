"""2D-схема карты: радары csnades.gg и точки броска.

Модуль не требует Pillow: он только читает индекс радаров и нормализованные
координаты из data/lineups.json. Отрисовкой занимаются оверлеи (Cairo/Tk).
"""
from __future__ import annotations

import json
import math
import os
from pathlib import Path


def _base_dir() -> Path:
    """Каталог приложения. В .exe (PyInstaller) данные лежат рядом с exe,
    поэтому уважаем NADE_SHEET_HOME, а не путь внутри _internal."""
    env = os.environ.get("NADE_SHEET_HOME")
    if env:
        return Path(env).expanduser().resolve()
    return Path(__file__).resolve().parent


BASE_DIR = _base_dir()
RADAR_DIR = BASE_DIR / "data" / "radars"
INDEX_PATH = RADAR_DIR / "index.json"

_INDEX: dict | None = None


def radar_index() -> dict:
    global _INDEX
    if _INDEX is None:
        try:
            raw = json.loads(INDEX_PATH.read_text(encoding="utf-8"))
            maps = raw.get("maps") if isinstance(raw, dict) else None
            _INDEX = maps if isinstance(maps, dict) else {}
        except Exception:  # noqa: BLE001
            _INDEX = {}
    return _INDEX


def reset_cache() -> None:
    """Сбрасывает кэш индекса (после reload/обновления data/radars)."""
    global _INDEX
    _INDEX = None


def radar_for(map_slug: str, level: int = 1) -> dict | None:
    """Возвращает описание радара для карты и уровня (1 — верх, 2 — низ)."""
    info = radar_index().get(str(map_slug or ""))
    if not isinstance(info, dict):
        return None
    radars = info.get("radars")
    if not isinstance(radars, list) or not radars:
        return None
    try:
        want = int(level or 1)
    except (TypeError, ValueError):
        want = 1
    pick = None
    for rad in radars:
        if not isinstance(rad, dict):
            continue
        try:
            if int(rad.get("level", 1)) == want:
                pick = rad
                break
        except (TypeError, ValueError):
            continue
    if pick is None:
        pick = next((r for r in radars if isinstance(r, dict)), None)
    if pick is None:
        return None
    path = RADAR_DIR / str(pick.get("file") or "")
    if not path.is_file():
        return None
    return {
        "path": path,
        "width": int(pick.get("width") or 0),
        "height": int(pick.get("height") or 0),
        "level": int(pick.get("level") or 1),
        "name": str(info.get("name") or map_slug),
    }


def _point(value) -> tuple[float, float] | None:
    if not isinstance(value, dict):
        return None
    try:
        x = float(value.get("x"))
        y = float(value.get("y"))
    except (TypeError, ValueError):
        return None
    if not (0.0 <= x <= 1000.0 and 0.0 <= y <= 1000.0):
        return None
    return x, y


def _level(value, default: int = 1) -> int:
    if isinstance(value, dict):
        levels = value.get("levels")
        if isinstance(levels, list) and levels:
            try:
                return int(levels[0])
            except (TypeError, ValueError):
                pass
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def points(lineup: dict) -> dict | None:
    """Точки для мини-карты: from/to/bounces в шкале 0…1000.

    None означает, что для этой раскидки схемы нет (например, community-видео
    без координат).
    """
    if not isinstance(lineup, dict):
        return None
    src = _point(lineup.get("throwFrom"))
    dst = _point(lineup.get("throwTo"))
    if src is None and dst is None:
        return None
    bounces = []
    for item in lineup.get("bounces") or []:
        pt = _point(item)
        if pt is not None:
            bounces.append(pt)
    level = _level(lineup.get("level", lineup.get("throwFrom")), 1)
    return {"from": src, "to": dst, "bounces": bounces, "level": level}


def has_minimap(lineup: dict) -> bool:
    pts = points(lineup)
    if pts is None:
        return False
    return radar_for(str(lineup.get("map") or ""), pts["level"]) is not None


def fit_box(width: int, height: int, size: float) -> tuple[float, float, float, float]:
    """Вписывает радар в квадрат size×size: (x, y, w, h) внутри квадрата."""
    if width <= 0 or height <= 0:
        return 0.0, 0.0, size, size
    scale = min(float(size) / width, float(size) / height)
    w = width * scale
    h = height * scale
    return (size - w) / 2.0, (size - h) / 2.0, w, h


def to_pixels(pt: tuple[float, float], box: tuple[float, float, float, float]) -> tuple[float, float]:
    """Переводит точку 0…1000 в пиксели внутри вписанного радара."""
    x, y, w, h = box
    return x + pt[0] / 1000.0 * w, y + pt[1] / 1000.0 * h


# --------------------------------------------------------------- геометрия
# Направление взгляда и расстояние до цели для текстовой подсказки «где встать».
# Радар csnades — вид сверху без поворота: запад-восток по x, север-юг по y.
# Масштаб «мировые координаты ↔ радар» подбирается методом наименьших квадратов
# по самим раскидкам (setpos + throwFrom), поэтому метры получаются честные.
_CAL_CACHE: dict[str, tuple | None] = {}
_CAL_SIG: dict[str, tuple] = {}

DIRS = ("север", "северо-восток", "восток", "юго-восток",
        "юг", "юго-запад", "запад", "северо-запад")


def _calibration(map_slug: str, lineups) -> tuple | None:
    """Коэффициенты (a, b, c, d, e, f): radar_x = a*x+b*y+c, radar_y = d*x+e*y+f."""
    rows = []
    for r in lineups or ():
        if str(r.get("map") or "") != map_slug or not r.get("throwFrom"):
            continue
        try:
            x, y, _z = (float(v) for v in str(r.get("setpos") or "").split()[:3])
            pf = r["throwFrom"]
            px, py = float(pf["x"]), float(pf["y"])
        except Exception:  # noqa: BLE001
            continue
        rows.append((x, y, px, py))
    if len(rows) < 8:
        return None
    A, B = [], []
    for x, y, px, py in rows:
        A.append([x, y, 1.0, 0.0, 0.0, 0.0])
        B.append(px)
        A.append([0.0, 0.0, 0.0, x, y, 1.0])
        B.append(py)
    n = [[0.0] * 6 for _ in range(6)]
    rhs = [0.0] * 6
    for row, val in zip(A, B):
        for i in range(6):
            if not row[i]:
                continue
            rhs[i] += row[i] * val
            for j in range(6):
                n[i][j] += row[i] * row[j]
    m = [n[i][:] + [rhs[i]] for i in range(6)]
    for i in range(6):
        p = max(range(i, 6), key=lambda k: abs(m[k][i]))
        if abs(m[p][i]) < 1e-9:
            return None
        m[i], m[p] = m[p], m[i]
        piv = m[i][i]
        m[i] = [v / piv for v in m[i]]
        for k in range(6):
            if k != i and m[k][i]:
                f = m[k][i]
                m[k] = [m[k][j] - f * m[i][j] for j in range(7)]
    a, b, c, d, e, f = (m[i][6] for i in range(6))
    if abs(a * e - b * d) < 1e-12:
        return None
    return (a, b, c, d, e, f)


def calibration(map_slug: str, lineups) -> tuple | None:
    sig = (id(lineups), len(lineups) if hasattr(lineups, "__len__") else 0)
    if _CAL_SIG.get(map_slug) != sig:
        _CAL_CACHE[map_slug] = _calibration(map_slug, lineups)
        _CAL_SIG[map_slug] = sig
    return _CAL_CACHE.get(map_slug)


def world_of(pt, cal) -> tuple[float, float] | None:
    """Радарная точка 0…1000 → мировые координаты."""
    if not pt or cal is None:
        return None
    a, b, c, d, e, f = cal
    try:
        px, py = float(pt[0]) - c, float(pt[1]) - f
    except Exception:  # noqa: BLE001
        return None
    det = a * e - b * d
    return ((e * px - b * py) / det, (-d * px + a * py) / det)


def direction_word(angle: float) -> str:
    """Угол от севера по часовой стрелке → «северо-восток»."""
    return DIRS[int((angle + 22.5) // 45) % 8]


def aim_geometry(lineup: dict, lineups) -> dict | None:
    """{'dir': «запад», 'dist': 44} — куда смотреть и как далеко цель.

    Направление берётся из setang (куда смотрел прицел при броске), иначе из
    линии «старт → цель». Расстояние — по координатам, в метрах (± пара метров).
    """
    if not isinstance(lineup, dict):
        return None
    map_slug = str(lineup.get("map") or "")
    cal = calibration(map_slug, lineups)
    start = _point(lineup.get("throwFrom"))
    target = _point(lineup.get("throwTo"))
    out: dict = {}
    dx = dy = None
    yaw = None
    try:
        ang = str(lineup.get("setang") or "").split()
        if len(ang) >= 2:
            yaw = float(ang[1])
    except Exception:  # noqa: BLE001
        yaw = None
    if cal is not None and start and target:
        w1 = world_of(start, cal)
        w2 = world_of(target, cal)
        if w1 and w2:
            dx, dy = w2[0] - w1[0], w2[1] - w1[1]
            dist = (dx * dx + dy * dy) ** 0.5 / 39.37
            if 0.5 <= dist <= 400.0:
                out["dist"] = int(round(dist / 5.0) * 5) if dist >= 12 else int(round(dist))
    if yaw is not None:
        # Source: yaw 0 — на восток (+x), растёт против часовой; север — +y.
        out["dir"] = direction_word((90.0 - yaw) % 360.0)
    elif dx is not None and dy is not None:
        out["dir"] = direction_word(math.degrees(math.atan2(dx, dy)) % 360.0)
    return out or None
