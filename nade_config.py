# CS2 Nade Sheet — единая конфигурация для Linux/Windows и приложения-Студии.
from __future__ import annotations

import copy
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import uuid
from pathlib import Path


def _base_dir() -> Path:
    env = os.environ.get("NADE_SHEET_HOME")
    if env:
        return Path(env).expanduser().resolve()
    return Path(__file__).resolve().parent


BASE_DIR = _base_dir()
DATA_DIR = Path(os.environ.get("NADE_SHEET_DATA_DIR") or (BASE_DIR / "data"))
IMG_DIR = Path(os.environ.get("NADE_SHEET_IMG") or (DATA_DIR / "img"))
DATA_PATH = Path(os.environ.get("NADE_SHEET_DATA") or (DATA_DIR / "lineups.json"))
FAV_PATH = Path(os.environ.get("NADE_SHEET_FAV") or (DATA_DIR / "favorites.json"))
CONFIG_PATH = Path(os.environ.get("NADE_SHEET_CONFIG") or (DATA_DIR / "config.json"))
CUSTOM_PATH = Path(os.environ.get("NADE_SHEET_CUSTOM") or (DATA_DIR / "custom_lineups.json"))
VERSION_PATH = BASE_DIR / "VERSION"
APP_NAME = "CS2 Nade Sheet"
APP_ID = "cs2-nade-sheet"

TYPE_ORDER = ["smoke", "flash", "molotov", "he"]
TYPE_LABEL = {"smoke": "Дым", "flash": "Флеш", "molotov": "Молотов", "he": "ХЕ"}
TYPE_BADGE = {"smoke": "ДЫМ", "flash": "ФЛЕШ", "molotov": "МОЛОТОВ", "he": "ХЕ"}
SIDE_LABEL = {"t": "T", "ct": "CT", "any": "T/CT"}
SIDE_VALUES = ["t", "ct", "any"]

# Действия оверлея, для которых можно переназначить клавиши.
ACTIONS = [
    {"id": "toggle", "group": "Основное", "label": "Показать / скрыть оверлей",
     "default": "Super+F1", "cmd": "toggle",
     "hint": "Скрывает или показывает панель поверх игры"},
    {"id": "toggle_help", "group": "Основное", "label": "Показать / скрыть помощь (все бинды)",
     "default": "Super+Shift+F1", "cmd": "toggle-help",
     "hint": "Окно со списком всех горячих клавиш и кнопок"},
    {"id": "open_studio", "group": "Основное", "label": "Открыть конструктор (Студию)",
     "default": "Super+Shift+F2", "cmd": "studio",
     "hint": "Редактор биндов, внешнего вида и своих раскидок"},
    {"id": "next_map", "group": "Навигация", "label": "Следующая карта",
     "default": "Super+F2", "cmd": "next-map", "hint": "Листать карты по кругу"},
    {"id": "prev_map", "group": "Навигация", "label": "Предыдущая карта",
     "default": "Super+F3", "cmd": "prev-map", "hint": "Листать карты назад"},
    {"id": "next_type", "group": "Навигация", "label": "Следующий тип гранаты",
     "default": "Super+F4", "cmd": "next-type", "hint": "Все → Дым → Флеш → Молотов → ХЕ"},
    {"id": "prev_type", "group": "Навигация", "label": "Предыдущий тип гранаты",
     "default": "Super+Shift+F4", "cmd": "prev-type", "hint": "Тип гранаты назад"},
    {"id": "prev_page", "group": "Навигация", "label": "Предыдущая страница",
     "default": "Super+F5", "cmd": "prev-page", "hint": "Листать карточки назад"},
    {"id": "next_page", "group": "Навигация", "label": "Следующая страница",
     "default": "Super+F6", "cmd": "next-page", "hint": "Листать карточки вперёд"},
    {"id": "next_side", "group": "Навигация", "label": "Сторона: Все → T → CT",
     "default": "Super+F7", "cmd": "next-side", "hint": "Фильтр по стороне"},
    {"id": "toggle_search", "group": "Поиск и избранное", "label": "Поиск по словам (ввод / выход)",
     "default": "Super+F11", "cmd": "toggle-search",
     "hint": "Пока идёт ввод, клавиатура у оверлея; Enter/Esc возвращают её игре"},
    {"id": "toggle_fav_only", "group": "Поиск и избранное", "label": "Только избранные на карте",
     "default": "Super+F12", "cmd": "toggle-fav-only",
     "hint": "Звёздочка ☆/★ на карточке добавляет раскидку в избранное"},
    {"id": "toggle_images", "group": "Оформление и сервис", "label": "Фото-подсказки вкл / выкл",
     "default": "Super+F9", "cmd": "toggle-images",
     "hint": "Текстовый компактный режим без картинок"},
    {"id": "toggle_mouse", "group": "Оформление и сервис", "label": "Режим мыши вкл / выкл",
     "default": "Super+F10", "cmd": "toggle-mouse",
     "hint": "Вкл — вся панель ловит мышь и колесо; выкл — только кнопки"},
    {"id": "reload", "group": "Оформление и сервис", "label": "Обновить базу, картинки, конфиг",
     "default": "Super+F8", "cmd": "reload",
     "hint": "Перечитать lineups.json, свои раскидки и настройки"},
]
ACTION_BY_ID = {a["id"]: a for a in ACTIONS}
DEFAULT_BINDS = {a["id"]: a["default"] for a in ACTIONS}

DEFAULT_THEME = {
    "accent": "#ff85a2",
    "bg": "#150e17",
    "panel_border": "#5a3c53",
    "text": "#fce8f2",
    "muted": "#b89aa8",
    "dim": "#8f7488",
    "card_bg": "#1d141f",
    "card_border": "#3d2b3a",
    "console_bg": "#0c0810",
    "chip_bg": "#2b1e29",
    "chip_border": "#4a3545",
    "warn": "#f9e2af",
}

DEFAULT_LAYOUT = {
    "panel_width": 720,
    "margin": 16,
    "opacity": 0.88,
    "font_scale": 1.0,
    "card_gap": 10,
    "thumb_width": 296,
    "show_images": True,
}

DEFAULT_TEXTS = {
    "title": "CS2 · ШПАРГАЛКА ПО РАСКИДКАМ",
    "footer_hint": "",
}

DEFAULT_UPDATER = {
    "manifest_url": "",
    "auto_check": False,
    "channel": "stable",
    "public_key": "",
}

DEFAULT_CONFIG = {
    "version": 1,
    "keybinds": DEFAULT_BINDS,
    "theme": DEFAULT_THEME,
    "layout": DEFAULT_LAYOUT,
    "texts": DEFAULT_TEXTS,
    "updater": DEFAULT_UPDATER,
}


def read_version() -> str:
    env = os.environ.get("NADE_SHEET_VERSION")
    if env:
        return env.strip()
    try:
        v = VERSION_PATH.read_text(encoding="utf-8").strip()
        if v:
            return v
    except OSError:
        pass
    return "0.0.0"


APP_VERSION = read_version()


def _deep_merge(base: dict, over: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (over or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


_HEX_RE = re.compile(r"^#[0-9a-fA-F]{6}$")


def valid_color(v, fallback: str) -> str:
    s = str(v or "").strip()
    return s if _HEX_RE.match(s) else fallback


def clamp(v, lo, hi, fallback):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return fallback
    return max(lo, min(hi, x))


def normalize_config(cfg: dict) -> dict:
    c = _deep_merge(DEFAULT_CONFIG, cfg if isinstance(cfg, dict) else {})
    # keybinds
    kb = {}
    for a in ACTIONS:
        val = normalize_binding(c.get("keybinds", {}).get(a["id"], a["default"]))
        if not val:
            val = a["default"]
        kb[a["id"]] = val
    c["keybinds"] = kb
    # theme
    th = c.get("theme") or {}
    th2 = {}
    for k, dv in DEFAULT_THEME.items():
        th2[k] = valid_color(th.get(k), dv)
    c["theme"] = th2
    # layout
    lay = c.get("layout") or {}
    c["layout"] = {
        "panel_width": int(clamp(lay.get("panel_width"), 520, 1400, 720)),
        "margin": int(clamp(lay.get("margin"), 0, 120, 16)),
        "opacity": round(clamp(lay.get("opacity"), 0.35, 1.0, 0.88), 2),
        "font_scale": round(clamp(lay.get("font_scale"), 0.75, 1.5, 1.0), 2),
        "card_gap": int(clamp(lay.get("card_gap"), 4, 24, 10)),
        "thumb_width": int(clamp(lay.get("thumb_width"), 180, 460, 296)),
        "show_images": bool(lay.get("show_images", True)),
    }
    # texts
    tx = c.get("texts") or {}
    c["texts"] = {
        "title": str(tx.get("title") or DEFAULT_TEXTS["title"])[:120],
        "footer_hint": str(tx.get("footer_hint") or "")[:120],
    }
    # updater
    up = c.get("updater") or {}
    c["updater"] = {
        "manifest_url": str(up.get("manifest_url") or "").strip()[:500],
        "auto_check": bool(up.get("auto_check", False)),
        "channel": str(up.get("channel") or "stable").strip()[:40] or "stable",
        "public_key": str(up.get("public_key") or "").strip()[:200],
    }
    c["version"] = 1
    return c


def load_config() -> dict:
    raw = {}
    try:
        raw = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        raw = {}
    return normalize_config(raw)


def save_config(cfg: dict) -> dict:
    cfg = normalize_config(cfg)
    CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = CONFIG_PATH.with_suffix(CONFIG_PATH.suffix + ".tmp")
    tmp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    os.replace(tmp, CONFIG_PATH)
    return cfg


# -------------------------------------------------------------- keybindings
_MOD_ORDER = ["Super", "Ctrl", "Alt", "Shift"]
_MOD_ALIASES = {
    "super": "Super", "mod4": "Super", "mod": "Super", "win": "Super", "windows": "Super",
    "cmd": "Super", "meta": "Super", "$mod": "Super",
    "ctrl": "Ctrl", "control": "Ctrl", "ctl": "Ctrl",
    "alt": "Alt", "mod1": "Alt", "option": "Alt",
    "shift": "Shift",
}
_KEY_ALIASES = {
    "escape": "Escape", "esc": "Escape", "return": "Return", "enter": "Return",
    "space": "Space", "tab": "Tab", "backspace": "BackSpace", "delete": "Delete",
    "insert": "Insert", "home": "Home", "end": "End", "page_up": "Page_Up",
    "page_down": "Page_Down", "up": "Up", "down": "Down", "left": "Left", "right": "Right",
    "minus": "minus", "equal": "equal", "comma": "comma", "period": "period",
    "slash": "slash", "backslash": "backslash",
}


def normalize_binding(text) -> str | None:
    """Приводит 'mod4+shift+f1' → 'Super+Shift+F1'. Возвращает None если бинд невалиден."""
    s = str(text or "").strip()
    if not s:
        return None
    parts = [p.strip() for p in s.split("+") if p.strip()]
    if not parts:
        return None
    key = parts[-1]
    mods = parts[:-1]
    if len(key) == 1:
        key = key.upper()
    else:
        kl = key.lower()
        if kl in _KEY_ALIASES:
            key = _KEY_ALIASES[kl]
        elif re.fullmatch(r"f([1-9]|1[0-9]|2[0-4])", kl):
            key = kl.upper()
        elif re.fullmatch(r"[A-Za-z0-9_]+", key):
            key = key.capitalize() if len(key) > 1 and kl not in ("xf86audioraisevolume",) else key
            if kl.startswith("xf86"):
                key = kl[:1] + kl[1:]
    canon_mods = []
    for m in mods:
        cm = _MOD_ALIASES.get(m.lower())
        if cm is None:
            return None
        if cm not in canon_mods:
            canon_mods.append(cm)
    canon_mods.sort(key=lambda m: _MOD_ORDER.index(m))
    if not re.fullmatch(r"[^\s+]+", key):
        return None
    return "+".join(canon_mods + [key])


def validate_keybinds(kb: dict) -> tuple[dict, list[str]]:
    errors = []
    out = {}
    seen: dict[str, str] = {}
    for a in ACTIONS:
        aid = a["id"]
        raw = kb.get(aid, a["default"])
        norm = normalize_binding(raw)
        if not norm:
            errors.append(f"{a['label']}: неверный бинд «{raw}» (пример: Super+Shift+F1)")
            norm = a["default"]
        low = norm.lower()
        if low in seen:
            errors.append(f"Бинд {norm} назначен дважды: {seen[low]} и {a['label']}")
        else:
            seen[low] = a["label"]
        out[aid] = norm
    return out, errors


def sway_binding(binding: str) -> str:
    b = normalize_binding(binding) or ""
    parts = b.split("+")
    if not parts:
        return b
    mods = []
    for m in parts[:-1]:
        mods.append("Mod4" if m == "Super" else ("Control" if m == "Ctrl" else m))
    return "+".join(mods + [parts[-1]])


def short_binding(binding: str) -> str:
    b = normalize_binding(binding) or str(binding)
    return b.replace("Super+", "")


def render_sway_conf(cfg: dict | None = None, run_script: str | None = None) -> str:
    cfg = normalize_config(cfg or load_config())
    rs = run_script or str((BASE_DIR / "run.sh").resolve())
    kb, errors = validate_keybinds(cfg["keybinds"])
    if errors:
        raise ValueError("; ".join(errors))
    lines = [
        "# CS2 Nade Sheet — сгенерировано приложением (Студия → Бинды).",
        "# Ручные правки будут перезаписаны при сохранении биндов в Студии.",
        "# Управление: см. кнопку ? в оверлее или %s toggle-help." % rs,
    ]
    for a in ACTIONS:
        b = sway_binding(kb[a["id"]])
        lines.append(
            f"# {a['label']}\n"
            f"bindsym --to-code {b} exec {rs} {a['cmd']}"
        )
    return "\n".join(lines) + "\n"


def _sway_dir() -> Path:
    cfg_home = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
    return cfg_home / "sway"


def default_sway_conf_path() -> Path:
    return _sway_dir() / "nade-sheet.conf"


def default_sway_config_path() -> Path:
    return _sway_dir() / "config"


def ensure_sway_include(config_path: str | Path | None = None,
                        conf_path: str | Path | None = None) -> dict:
    """Один раз добавляет в конец ~/.config/sway/config строку include для
    nade-sheet.conf, если её там ещё нет. Перед правкой — резервная копия
    config.bak-nade-sheet (создаётся один раз, не перезаписывается)."""
    conf_p = Path(conf_path).expanduser() if conf_path else default_sway_conf_path()
    cfg_p = Path(config_path).expanduser() if config_path else default_sway_config_path()
    try:
        text = cfg_p.read_text(encoding="utf-8")
    except FileNotFoundError:
        return {"ok": False, "changed": False, "path": str(cfg_p),
                "error": "конфиг Sway не найден"}
    except OSError as e:
        return {"ok": False, "changed": False, "path": str(cfg_p), "error": str(e)}
    try:
        conf_res = conf_p.resolve()
    except OSError:
        conf_res = conf_p
    for raw in text.splitlines():
        s = raw.strip()
        if not s or s.startswith("#") or not s.startswith("include "):
            continue
        target = s[len("include "):].strip().strip('"\'')
        try:
            t_res = Path(target).expanduser().resolve()
        except OSError:
            continue
        if t_res == conf_res:
            return {"ok": True, "changed": False, "path": str(cfg_p), "backup": None}
    backup = cfg_p.with_name(cfg_p.name + ".bak-nade-sheet")
    backup_path = None
    try:
        if not backup.exists():
            shutil.copy2(cfg_p, backup)
        backup_path = str(backup)
        sep = "" if (not text or text.endswith("\n")) else "\n"
        new_text = (text + sep
                    + "\n# CS2 Nade Sheet overlay (шпаргалка по раскидкам)\n"
                    + f"include {conf_p}\n")
        tmp = cfg_p.with_name(cfg_p.name + ".tmp-nade-sheet")
        tmp.write_text(new_text, encoding="utf-8")
        try:
            os.chmod(tmp, cfg_p.stat().st_mode & 0o777)
        except OSError:
            pass
        os.replace(tmp, cfg_p)
    except OSError as e:
        return {"ok": False, "changed": False, "path": str(cfg_p),
                "backup": backup_path, "error": str(e)}
    return {"ok": True, "changed": True, "path": str(cfg_p), "backup": backup_path}


def write_sway_conf(cfg: dict | None = None, path: str | Path | None = None,
                    run_script: str | None = None) -> dict:
    p = Path(path).expanduser() if path else default_sway_conf_path()
    text = render_sway_conf(cfg, run_script)
    p.parent.mkdir(parents=True, exist_ok=True)
    backup = None
    if p.exists():
        backup = p.with_name(p.name + ".bak")
        try:
            shutil.copy2(p, backup)
        except OSError:
            backup = None
    tmp = p.with_name(p.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, p)
    return {"path": str(p), "backup": str(backup) if backup else None, "chars": len(text)}


def reload_sway(swaymsg: str | None = None) -> tuple[bool, str]:
    exe = swaymsg or shutil.which("swaymsg")
    if not exe:
        return False, "swaymsg не найден (это не Sway/Wayland?)"
    env = os.environ.copy()
    if not env.get("SWAYSOCK"):
        sock = Path(env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}") / "sway-ipc.%d.%d.sock" % (
            os.getuid(), 0)
        # Точное имя сокола обычно содержит PID Sway; если SWAYSOCK не задан,
        # пробуем найти подходящий сокет в runtime-каталоге.
        runtime = Path(env.get("XDG_RUNTIME_DIR") or f"/run/user/{os.getuid()}")
        cands = sorted(runtime.glob("sway-ipc.*.sock")) if runtime.exists() else []
        if cands:
            env["SWAYSOCK"] = str(cands[0])
    try:
        r = subprocess.run([exe, "reload"], env=env, capture_output=True, text=True, timeout=10)
        if r.returncode == 0:
            return True, "swaymsg reload выполнен"
        return False, (r.stderr or r.stdout or f"код {r.returncode}").strip()
    except Exception as e:  # noqa: BLE001
        return False, f"swaymsg reload: {e!r}"


# ---------------------------------------------------------- custom lineups
def _parse_console(console: str) -> tuple[str, str]:
    pos = ang = ""
    for part in (console or "").split(";"):
        part = part.strip()
        if part.lower().startswith("setpos "):
            pos = part[7:].strip()
        elif part.lower().startswith("setang "):
            ang = part[7:].strip()
    return pos, ang


def _slugify(s: str) -> str:
    s = (s or "").strip().lower().replace("→", " ").replace("-", " ")
    s = re.sub(r"[^\w]+", "-", s, flags=re.UNICODE).strip("-")
    return s[:60] or "custom"


def normalize_custom_lineup(data: dict, existing: dict | None = None) -> dict:
    now = time.strftime("%Y-%m-%dT%H:%M:%S")
    r = dict(existing or {})
    r.update(data or {})
    rid = str(r.get("id") or "").strip()
    if not rid or not re.fullmatch(r"custom_[A-Za-z0-9_-]+", rid):
        rid = "custom_" + uuid.uuid4().hex[:12]
    typ = str(r.get("type") or "smoke").strip().lower()
    if typ not in TYPE_ORDER:
        typ = "smoke"
    side = str(r.get("side") or "any").strip().lower()
    if side not in SIDE_VALUES:
        side = "any"
    con = str(r.get("console") or "").strip()
    if con and not re.match(r"^(setpos\s+[-0-9.]+\s+[-0-9.]+\s+[-0-9.]+)(\s*;\s*setang\s+[-0-9.]+\s+[-0-9.]+\s+[-0-9.]+)?\s*$", con, re.I):
        # оставляем как описание/примечание, но не даём сломать card render
        con = con[:500]
    pos, ang = _parse_console(con)
    has_pos = bool(pos and ang)
    src_f = str(r.get("titleFrom") or "").strip()[:120]
    tgt = str(r.get("titleTo") or "").strip()[:120]
    out = {
        "id": rid,
        "source": "custom",
        "sourceUrl": str(r.get("sourceUrl") or "").strip()[:500],
        "community": False,
        "custom": True,
        "map": str(r.get("map") or "mirage").strip().lower(),
        "type": typ,
        "side": side,
        "titleFrom": src_f,
        "titleTo": tgt,
        "technique": str(r.get("technique") or "left").strip()[:40],
        "movement": str(r.get("movement") or "stationary").strip()[:40],
        "precision": str(r.get("precision") or "precise").strip()[:40],
        "airTime": r.get("airTime") if isinstance(r.get("airTime"), (int, float)) else 0,
        "description": str(r.get("description") or "").strip()[:4000],
        "console": con,
        "setpos": pos,
        "setang": ang,
        "hasSetpos": has_pos,
        "slug": _slugify(str(r.get("slug") or f"{tgt or 'custom'}-from-{src_f or 'custom'}")),
        "video": str(r.get("video") or "").strip()[:500],
        "youtube": str(r.get("youtube") or "").strip()[:80],
        "author": str(r.get("author") or "").strip()[:120],
        "createdAt": r.get("createdAt") or now,
        "updatedAt": now,
    }
    for k in ("imageFile", "imageName"):
        if r.get(k):
            out[k] = str(r[k])[:200]
    return out


def load_custom_lineups() -> list[dict]:
    try:
        raw = json.loads(CUSTOM_PATH.read_text(encoding="utf-8"))
    except Exception:
        return []
    items = raw.get("lineups") if isinstance(raw, dict) else raw
    if not isinstance(items, list):
        return []
    out = []
    used = set()
    for it in items:
        if not isinstance(it, dict):
            continue
        r = normalize_custom_lineup(it, it)
        if r["id"] in used:
            continue
        used.add(r["id"])
        out.append(r)
    return out


def save_custom_lineups(items: list[dict]) -> list[dict]:
    out = []
    used = set()
    for it in items:
        r = normalize_custom_lineup(it, it)
        if r["id"] in used:
            r["id"] = "custom_" + uuid.uuid4().hex[:12]
        used.add(r["id"])
        out.append(r)
    CUSTOM_PATH.parent.mkdir(parents=True, exist_ok=True)
    tmp = CUSTOM_PATH.with_suffix(CUSTOM_PATH.suffix + ".tmp")
    tmp.write_text(json.dumps({"version": 1, "lineups": out}, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    os.replace(tmp, CUSTOM_PATH)
    return out


def upsert_custom_lineup(payload: dict) -> dict:
    items = load_custom_lineups()
    rid = str(payload.get("id") or "").strip()
    for i, ex in enumerate(items):
        if ex["id"] == rid:
            merged = normalize_custom_lineup(payload, ex)
            items[i] = merged
            save_custom_lineups(items)
            return merged
    new = normalize_custom_lineup(payload, None)
    items.append(new)
    save_custom_lineups(items)
    return new


def delete_custom_lineup(rid: str) -> bool:
    items = load_custom_lineups()
    kept = [r for r in items if r["id"] != rid]
    if len(kept) == len(items):
        return False
    save_custom_lineups(kept)
    img = IMG_DIR / f"{rid}.jpg"
    try:
        if img.exists():
            img.unlink()
    except OSError:
        pass
    return True


def import_custom_image(src: str, rid: str) -> str:
    """Копирует/конвертирует картинку в data/img/<rid>.jpg. Возвращает путь или ''."""
    srcp = Path(src).expanduser()
    if not srcp.is_file():
        raise FileNotFoundError(str(srcp))
    IMG_DIR.mkdir(parents=True, exist_ok=True)
    dst = IMG_DIR / f"{rid}.jpg"
    try:
        from PIL import Image  # type: ignore
        im = Image.open(srcp)
        im = im.convert("RGB")
        max_w = 1280
        if im.width > max_w:
            im = im.resize((max_w, int(im.height * max_w / im.width)), Image.LANCZOS)
        im.save(dst, "JPEG", quality=88)
    except Exception:
        shutil.copyfile(srcp, dst)
    return str(dst)


def custom_image_path(rid: str) -> Path:
    return IMG_DIR / f"{rid}.jpg"


# -------------------------------------------------------- overlay IPC/helper
def runtime_dir() -> Path:
    env = os.environ.get("XDG_RUNTIME_DIR")
    if env:
        return Path(env)
    if os.name == "posix":
        return Path(f"/run/user/{os.getuid()}")
    return Path(os.environ.get("TEMP") or os.environ.get("TMP") or ".")


def ipc_uses_tcp() -> bool:
    """На Windows (и при NADE_SHEET_IPC=tcp) IPC идёт через 127.0.0.1 + файл порта.

    В Windows-сборках Python модуль socket обычно не содержит AF_UNIX, поэтому
    общий Unix-сокет там недоступен. На Linux остаётся Unix-сокет.
    """
    return os.name == "nt" or os.environ.get("NADE_SHEET_IPC", "").lower() == "tcp"


def overlay_socket_path() -> Path:
    if ipc_uses_tcp():
        return runtime_dir() / "cs2-nade-sheet.port"
    return runtime_dir() / "cs2-nade-sheet.sock"


def overlay_request(req: dict, timeout: float = 2.0) -> dict:
    p = overlay_socket_path()
    if not p.exists():
        return {"ok": False, "error": "оверлей не запущен (нет сокета)"}
    s = None
    try:
        if ipc_uses_tcp():
            port = int(p.read_text(encoding="ascii").strip())
            s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            s.settimeout(timeout)
            s.connect(("127.0.0.1", port))
        else:
            s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            s.settimeout(timeout)
            s.connect(str(p))
        s.sendall((json.dumps(req, ensure_ascii=False) + "\n").encode("utf-8"))
        buf = b""
        while b"\n" not in buf and len(buf) < 131072:
            ch = s.recv(8192)
            if not ch:
                break
            buf += ch
        if not buf.strip():
            return {"ok": False, "error": "пустой ответ оверлея"}
        return json.loads(buf.decode("utf-8").split("\n", 1)[0])
    except Exception as e:  # noqa: BLE001
        return {"ok": False, "error": str(e)}
    finally:
        if s is not None:
            try:
                s.close()
            except OSError:
                pass


def project_env() -> dict:
    env = os.environ.copy()
    env.setdefault("XDG_RUNTIME_DIR", str(runtime_dir()))
    env.setdefault("WAYLAND_DISPLAY", "wayland-1")
    env.setdefault("NADE_SHEET_HOME", str(BASE_DIR))
    return env


def python_executable() -> str:
    return sys.executable or shutil.which("python3") or "python3"


def studio_command() -> list[str]:
    app = BASE_DIR / "nade_sheet_app.py"
    return [python_executable(), str(app)]
