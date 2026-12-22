"""2D-схема карты: радары csnades.gg и точки броска.

Модуль не требует Pillow: он только читает индекс радаров и нормализованные
координаты из data/lineups.json. Отрисовкой занимаются оверлеи (Cairo/Tk).
"""
from __future__ import annotations

import json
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
