# CS2 Nade Sheet — авторежим CS2 через Game State Integration (GSI).
#
# Модуль не вмешивается в процесс игры: он только принимает локальные HTTP POST
# от CS2 (127.0.0.1) и помогает оверлею самому выбрать карту/сторону, а когда
# игра присылает позицию (режим наблюдателя: GOTV/демо) — показать расстояние
# до точки броска. Конфиг GSI кладётся в папку игры только по явной
# команде из Studio (кнопка «Установить конфиг GSI»).
from __future__ import annotations

import json
import math
import os
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlsplit

DEFAULT_GSI_PORT = 32123
DEFAULT_GSI_PATH = "/gsi"
CONNECT_TTL = 15.0  # больше heartbeat (10 с), чтобы статус не мигал между пакетами
MAX_BODY = 256 * 1024
CFG_NAME = "gamestate_integration_nade_sheet.cfg"

_MAP_ALIASES = {
    "dust2": "dust2", "dust_ii": "dust2", "dust": "dust2",
    "cbble": "cobblestone", "cobblestone": "cobblestone",
    "mirage": "mirage", "inferno": "inferno", "nuke": "nuke",
    "overpass": "overpass", "ancient": "ancient", "anubis": "anubis",
    "vertigo": "vertigo", "train": "train", "cache": "cache",
    "office": "office", "italy": "italy",
}
_PREFIXES = ("de_", "cs_", "ar_", "dz_", "gd_", "workshop_")


def map_slug_from_name(name: str) -> str:
    """'de_mirage' → 'mirage', 'cs_office' → 'office', 'de_cbble' → 'cobblestone'."""
    n = str(name or "").strip().lower().replace("\\", "/").rsplit("/", 1)[-1]
    if n.endswith(".bsp"):
        n = n[:-4]
    if not n:
        return ""
    for pref in _PREFIXES:
        if n.startswith(pref):
            n = n[len(pref):]
            break
    return _MAP_ALIASES.get(n, n)


def _as_float(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(x):
        return None
    return x


def _position_from(payload: dict) -> dict | None:
    player = payload.get("player") if isinstance(payload.get("player"), dict) else {}
    pos = player.get("position") or payload.get("player_position")
    if isinstance(pos, dict):
        x, y, z = _as_float(pos.get("x")), _as_float(pos.get("y")), _as_float(pos.get("z"))
        if x is not None and y is not None and z is not None:
            out = {"x": x, "y": y, "z": z}
            fwd = player.get("forward")
            if isinstance(fwd, dict):
                fx, fy, fz = _as_float(fwd.get("x")), _as_float(fwd.get("y")), _as_float(fwd.get("z"))
                if fx is not None and fy is not None and fz is not None:
                    out["forward"] = {"x": fx, "y": fy, "z": fz}
            return out
    if isinstance(pos, (list, tuple)) and len(pos) >= 3:
        x, y, z = _as_float(pos[0]), _as_float(pos[1]), _as_float(pos[2])
        if x is not None and y is not None and z is not None:
            return {"x": x, "y": y, "z": z}
    return None


def parse_gsi(payload: dict, now: float | None = None) -> dict:
    """Превращает JSON от CS2 GSI в компактное состояние для оверлея."""
    if not isinstance(payload, dict):
        payload = {}
    mp = payload.get("map") if isinstance(payload.get("map"), dict) else {}
    rnd = payload.get("round") if isinstance(payload.get("round"), dict) else {}
    player = payload.get("player") if isinstance(payload.get("player"), dict) else {}
    state = player.get("state") if isinstance(player.get("state"), dict) else {}
    team_raw = str(player.get("team") or "").strip().upper()
    team = "t" if team_raw == "T" else ("ct" if team_raw == "CT" else "")
    raw_map = str(mp.get("name") or "").strip()
    phase = str(rnd.get("phase") or "").strip().lower()
    health = state.get("health")
    try:
        health = int(health) if health is not None else None
    except (TypeError, ValueError):
        health = None
    return {
        "map_raw": raw_map,
        "map_slug": map_slug_from_name(raw_map),
        "team": team,
        "phase": phase,
        "health": health,
        "position": _position_from(payload),
        "updated": float(now if now is not None else time.time()),
    }


def parse_setpos(text: str) -> tuple[float, float, float] | None:
    if not text:
        return None
    parts = str(text).replace(",", " ").split()
    if len(parts) < 3:
        return None
    vals = [_as_float(parts[0]), _as_float(parts[1]), _as_float(parts[2])]
    if any(v is None for v in vals):
        return None
    return vals[0], vals[1], vals[2]


def distance_units(setpos: str, position) -> float | None:
    """Расстояние в игровых юнитах между setpos раскидки и позицией игрока."""
    if not position:
        return None
    p = parse_setpos(setpos)
    if p is None:
        return None
    if isinstance(position, dict):
        x, y, z = position.get("x"), position.get("y"), position.get("z")
    else:
        try:
            x, y, z = position[0], position[1], position[2]
        except Exception:  # noqa: BLE001
            return None
    try:
        return math.sqrt((float(x) - p[0]) ** 2 + (float(y) - p[1]) ** 2 + (float(z) - p[2]) ** 2)
    except (TypeError, ValueError):
        return None


def distance_meters(setpos: str, position) -> float | None:
    u = distance_units(setpos, position)
    if u is None:
        return None
    # В Source/CS2 1 юнит ≈ 1 дюйм = 0.0254 м.
    return u * 0.0254


def format_distance(setpos: str, position) -> str:
    m = distance_meters(setpos, position)
    if m is None:
        return ""
    if m < 1.0:
        return "до точки <1 м"
    if m < 100.0:
        return f"до точки {m:.0f} м"
    return f"до точки {m:.0f} м"


# ---------------------------------------------------------------- GSI server
class _GSIHandler(BaseHTTPRequestHandler):
    server_version = "NadeSheetGSI/1"

    def log_message(self, fmt, *args):  # noqa: A003
        return

    def _reply(self, code: int, obj: dict) -> None:
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass

    def do_GET(self):  # noqa: N802
        owner = getattr(self.server, "gsi_owner", None)
        if owner is None:
            return self._reply(404, {"ok": False, "error": "not found"})
        if urlsplit(self.path).path != "/health":
            return self._reply(404, {"ok": False, "error": "not found"})
        st = owner.last_state or {}
        return self._reply(200, {"ok": True, "enabled": True,
                                 "connected": owner.connected(),
                                 "map": st.get("map_slug", ""),
                                 "team": st.get("team", ""),
                                 "phase": st.get("phase", "")})

    def do_POST(self):  # noqa: N802
        owner = getattr(self.server, "gsi_owner", None)
        if owner is None:
            return self._reply(404, {"ok": False, "error": "not found"})
        if urlsplit(self.path).path != owner.path:
            return self._reply(404, {"ok": False, "error": "not found"})
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n <= 0 or n > MAX_BODY:
            return self._reply(413, {"ok": False, "error": "bad body size"})
        raw = self.rfile.read(n)
        try:
            payload = json.loads(raw.decode("utf-8", errors="replace"))
        except Exception:  # noqa: BLE001
            return self._reply(400, {"ok": False, "error": "bad json"})
        if owner.token:
            auth = payload.get("auth") if isinstance(payload, dict) else {}
            tok = str((auth or {}).get("token") or "") if isinstance(auth, dict) else ""
            if not secrets.compare_digest(tok, owner.token):
                return self._reply(403, {"ok": False, "error": "bad token"})
        try:
            state = parse_gsi(payload)
            owner.last_state = state
            owner._handle(state)
        except Exception:  # noqa: BLE001
            return self._reply(500, {"ok": False, "error": "parse error"})
        return self._reply(200, {"ok": True})


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    if os.name == "nt":
        allow_reuse_address = False


class GSIServer:
    """Локальный HTTP-приёмник GSI. start()/stop() можно звать повторно."""

    def __init__(self, port: int = DEFAULT_GSI_PORT, token: str = "",
                 path: str = DEFAULT_GSI_PATH, on_update=None):
        self.port = int(port)
        self.token = str(token or "")
        self.path = path if path.startswith("/") else "/" + path
        self.on_update = on_update
        self._callback = on_update
        self.last_state: dict | None = None
        self.last_rx = 0.0
        self.error = ""
        self.httpd = None
        self.thread = None
        self._lock = threading.Lock()

    def connected(self, ttl: float | None = None) -> bool:
        if ttl is None:
            ttl = CONNECT_TTL
        return bool(self.last_rx and (time.time() - self.last_rx) <= ttl)

    def _handle(self, state: dict) -> None:
        self.last_rx = time.time()
        cb = self._callback
        if cb is not None:
            cb(state)

    def start(self) -> tuple[bool, str]:
        with self._lock:
            if self.httpd is not None:
                return True, ""
            self.error = ""
            try:
                httpd = _Server(("127.0.0.1", self.port), _GSIHandler)
            except OSError as e:
                self.error = f"порт {self.port} занят: {e}"
                return False, self.error
            httpd.gsi_owner = self
            self.httpd = httpd
            self.thread = threading.Thread(target=httpd.serve_forever,
                                           kwargs={"poll_interval": 0.25},
                                           daemon=True, name="nade-gsi-http")
            self.thread.start()
            return True, ""

    def stop(self) -> None:
        with self._lock:
            httpd, self.httpd = self.httpd, None
            self.thread = None
        if httpd is not None:
            try:
                httpd.shutdown()
                httpd.server_close()
            except Exception:  # noqa: BLE001
                pass


# ------------------------------------------------------- CS2 config install
def render_gsi_cfg(port: int = DEFAULT_GSI_PORT, token: str = "",
                   path: str = DEFAULT_GSI_PATH) -> str:
    p = path if path.startswith("/") else "/" + path
    auth = ""
    if token:
        auth = (
            '    "auth"\n'
            '    {\n'
            f'        "token" "{token}"\n'
            '    }\n'
        )
    return (
        '"CS2 Nade Sheet"\n'
        '{\n'
        f'    "uri" "http://127.0.0.1:{int(port)}{p}"\n'
        '    "timeout" "5.0"\n'
        '    "buffer"  "0.1"\n'
        '    "throttle" "0.5"\n'
        '    "heartbeat" "10.0"\n'
        + auth +
        '    "data"\n'
        '    {\n'
        '        "provider" "1"\n'
        '        "map" "1"\n'
        '        "round" "1"\n'
        '        "player_id" "1"\n'
        '        "player_state" "1"\n'
        '        "player_position" "1"\n'
        '        "player_weapons" "0"\n'
        '        "player_match_stats" "0"\n'
        '    }\n'
        '}\n'
    )


def _steam_roots() -> list[Path]:
    out: list[Path] = []
    env = os.environ.get("NADE_SHEET_STEAM_DIR")
    if env:
        out.append(Path(env).expanduser())
    home = Path.home()
    if os.name == "nt":
        try:
            import winreg  # type: ignore
            for hive, key in ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam"),
                              (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam"),
                              (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam")):
                try:
                    with winreg.OpenKey(hive, key) as k:
                        for val in ("SteamPath", "InstallPath"):
                            try:
                                p = str(winreg.QueryValueEx(k, val)[0] or "")
                            except OSError:
                                continue
                            if p:
                                out.append(Path(p))
                except OSError:
                    continue
        except Exception:  # noqa: BLE001
            pass
        for pf in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
            if pf:
                out.append(Path(pf) / "Steam")
    else:
        out += [
            home / ".steam" / "steam",
            home / ".steam" / "root",
            home / ".local" / "share" / "Steam",
            home / ".var" / "app" / "com.valvesoftware.Steam" / ".local" / "share" / "Steam",
            home / "snap" / "steam" / "common" / ".local" / "share" / "Steam",
        ]
    seen: set[str] = set()
    res: list[Path] = []
    for p in out:
        try:
            key = str(p.resolve())
        except OSError:
            key = str(p)
        if key not in seen and p.is_dir():
            seen.add(key)
            res.append(p)
    return res


def _vdf_library_paths(path: Path) -> list[Path]:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    out = []
    for m in re.finditer(r'"path"\s+"([^"]+)"', text):
        raw = m.group(1).replace("\\\\", "\\")
        try:
            out.append(Path(raw))
        except Exception:  # noqa: BLE001
            pass
    return out


def find_cs2_gsi_dirs() -> list[Path]:
    """Ищет папки game/csgo/cfg установленной CS2 (Steam/Flatpak/Snap)."""
    cands: list[Path] = []
    env = os.environ.get("NADE_SHEET_CS2_DIR")
    if env:
        # Явный путь полностью заменяет авто-поиск (в т.ч. в тестах, чтобы
        # remove_gsi_cfg() не трогал реальную установку CS2).
        p = Path(env).expanduser()
        cands.append(p if p.name.lower() == "cfg" else p / "game" / "csgo" / "cfg")
        cands.append(p / "csgo" / "cfg")
    else:
        for root in _steam_roots():
            libs = [root]
            for vdf in (root / "steamapps" / "libraryfolders.vdf",
                        root / "SteamApps" / "libraryfolders.vdf"):
                libs += _vdf_library_paths(vdf)
            for lib in libs:
                cands.append(lib / "steamapps" / "common" / "Counter-Strike Global Offensive"
                             / "game" / "csgo" / "cfg")
    seen: set[str] = set()
    res: list[Path] = []
    for p in cands:
        try:
            if not p.is_dir():
                continue
            key = str(p.resolve())
        except OSError:
            continue
        if key not in seen:
            seen.add(key)
            res.append(p)
    return res


def find_cs2_cfg_dir() -> Path | None:
    dirs = find_cs2_gsi_dirs()
    return dirs[0] if dirs else None


def install_gsi_cfg(cfg_dir: str | Path | None = None, port: int = DEFAULT_GSI_PORT,
                    token: str = "", path: str = DEFAULT_GSI_PATH) -> dict:
    p = Path(cfg_dir).expanduser() if cfg_dir else find_cs2_cfg_dir()
    if p is None:
        return {"ok": False, "error": "папка CS2 game/csgo/cfg не найдена — укажи её вручную"}
    if not p.is_dir():
        return {"ok": False, "error": f"папка не найдена: {p}"}
    target = p / CFG_NAME
    try:
        text = render_gsi_cfg(port, token, path)
        tmp = target.with_name(target.name + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, target)
    except OSError as e:
        return {"ok": False, "error": f"не удалось записать {target}: {e}"}
    return {"ok": True, "path": str(target), "dir": str(p)}


def remove_gsi_cfg(cfg_dir: str | Path | None = None) -> dict:
    dirs = [Path(cfg_dir).expanduser()] if cfg_dir else find_cs2_gsi_dirs()
    removed = []
    errors = []
    for p in dirs:
        target = p / CFG_NAME
        if target.is_file():
            try:
                target.unlink()
                removed.append(str(target))
            except OSError as e:
                errors.append(str(e))
    if not dirs:
        return {"ok": False, "error": "папка CS2 game/csgo/cfg не найдена"}
    return {"ok": not errors, "removed": removed, "error": "; ".join(errors)}
