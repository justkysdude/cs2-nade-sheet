#!/usr/bin/env python3
"""CS2 Nade Sheet Studio — отдельное приложение-конструктор (Linux / Windows).

Запускает локальный веб-интерфейс на 127.0.0.1 (stdlib, без внешних зависимостей)
и открывает его в системном браузере. Внутри: бинды, оформление, свои раскидки,
обновления кода/приложения, управление оверлеем.
"""
from __future__ import annotations

import argparse
import base64
import json
import mimetypes
import os
import re
import secrets
import shutil
import signal
import socket
import subprocess
import sys
import threading
import time
import traceback
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

BASE_DIR = Path(os.environ.get("NADE_SHEET_HOME") or Path(__file__).resolve().parent).resolve()
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))
os.environ.setdefault("NADE_SHEET_HOME", str(BASE_DIR))

import nade_config as ncfg  # noqa: E402
import updater  # noqa: E402

# В Windows .exe/pythonw без консоли stdout/stderr могут быть None, а в
# cp1251/cp1252 — принудительно UTF-8, чтобы русские сообщения не роняли запуск.
for _stream_name in ("stdout", "stderr"):
    if getattr(sys, _stream_name, None) is None:
        try:
            setattr(sys, _stream_name, open(os.devnull, "w", encoding="utf-8"))
        except OSError:
            pass
for _stream in (sys.stdout, sys.stderr):
    try:
        if _stream is not None and hasattr(_stream, "reconfigure"):
            _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:  # noqa: BLE001
        pass


def log_error(name: str, text: str) -> None:
    """Ошибки запуска/сервера — в data/<name>: у .exe и pythonw нет консоли."""
    try:
        p = ncfg.DATA_DIR / name
        p.parent.mkdir(parents=True, exist_ok=True)
        with p.open("a", encoding="utf-8") as fh:
            fh.write(f"\n[{time.strftime('%Y-%m-%d %H:%M:%S')}]\n{text}\n")
    except Exception:  # noqa: BLE001
        pass

TEMPLATE_PATH = BASIS_TEMPLATE = None
for cand in (BASE_DIR / "studio.html", Path(__file__).resolve().parent / "studio.html"):
    if cand.is_file():
        TEMPLATE_PATH = cand
        break

CONSOLE_RE = re.compile(
    r"^setpos\s+[-0-9.]+\s+[-0-9.]+\s+[-0-9.]+"
    r"(\s*;\s*setang\s+[-0-9.]+\s+[-0-9.]+\s+[-0-9.]+)?\s*$", re.I)
MAX_IMAGE_BYTES = 15 * 1024 * 1024


class JobState:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.data: dict = {"running": False, "kind": "", "progress": 0,
                           "total": 0, "message": "", "log": [], "result": None}
        self.restart_requested = False
        # Оверлей выгружен из Студии — закрываемся сразу, не ждём сторожа.
        self.stop_requested = False

    def snapshot(self) -> dict:
        with self.lock:
            return json.loads(json.dumps(self.data, ensure_ascii=False))

    def start(self, kind: str, func) -> bool:
        with self.lock:
            if self.data.get("running"):
                return False
            self.data = {"running": True, "kind": kind, "progress": 0, "total": 0,
                         "message": "запуск…", "log": [], "result": None,
                         "startedAt": time.strftime("%Y-%m-%dT%H:%M:%S")}

        def runner():
            try:
                res = func()
            except Exception as e:  # noqa: BLE001
                res = {"ok": False, "error": f"{e}", "trace": traceback.format_exc()[-2000:]}
            with self.lock:
                self.data["running"] = False
                self.data["result"] = res
                self.data["message"] = ("готово" if res.get("ok") else
                                        ("ошибка: " + str(res.get("error") or "")))
                self.data["log"].append(self.data["message"])
        threading.Thread(target=runner, daemon=True, name=f"nade-job-{kind}").start()
        return True

    def set(self, **kw) -> None:
        with self.lock:
            self.data.update(kw)

    def log(self, line: str) -> None:
        with self.lock:
            self.data["log"].append(str(line)[:500])
            self.data["log"] = self.data["log"][-80:]

    def progress(self, done: int, total: int) -> None:
        with self.lock:
            self.data["progress"] = int(done)
            self.data["total"] = int(total or 0)


JOB = JobState()


_LINEUP_COUNT: list = [None, None]  # [mtime, count]


def _lineup_count() -> int:
    """Сколько раскидок в базе — для предпросмотра Studio (с кэшем по mtime)."""
    try:
        mtime = ncfg.DATA_PATH.stat().st_mtime
    except OSError:
        return 0
    if _LINEUP_COUNT[0] != mtime:
        try:
            raw = json.loads(ncfg.DATA_PATH.read_text(encoding="utf-8"))
            _LINEUP_COUNT[1] = len(raw.get("lineups") or [])
        except Exception:  # noqa: BLE001
            _LINEUP_COUNT[1] = 0
        _LINEUP_COUNT[0] = mtime
    return int(_LINEUP_COUNT[1] or 0)


def _maps_for_studio() -> list[dict]:
    out = []
    try:
        raw = json.loads(ncfg.DATA_PATH.read_text(encoding="utf-8"))
        for m in (raw.get("meta") or {}).get("maps") or []:
            out.append({"slug": m.get("slug"), "name": m.get("name") or m.get("slug")})
    except Exception:  # noqa: BLE001
        pass
    known = {m["slug"] for m in out}
    for r in ncfg.load_custom_lineups():
        if r.get("map") and r.get("map") not in known:
            out.append({"slug": r["map"], "name": r["map"].title()})
            known.add(r["map"])
    return out


def _backup_dir_cfg() -> str:
    try:
        return str(ncfg.load_config()["studio"].get("backup_dir") or "").strip()
    except Exception:  # noqa: BLE001
        return ""


def _backup_settings(cfg: dict | None = None) -> dict:
    """Сохранять ли старую версию перед обновлением и куда."""
    st = (cfg or ncfg.load_config())["studio"]
    mode = str(st.get("update_backup_mode") or "nearby").strip().lower()
    if mode not in ncfg.BACKUP_MODES:
        mode = "nearby"
    return {"enabled": bool(st.get("update_backup", True)),
            "mode": mode,
            "dir": str(st.get("backup_dir") or "").strip()}


def _backups() -> list[dict]:
    try:
        return updater.list_backups(ncfg.BASE_DIR, extra=_backup_dir_cfg(), limit=12)
    except Exception:  # noqa: BLE001
        return []


def api_state() -> dict:
    cfg = ncfg.load_config()
    actions = []
    for a in ncfg.ACTIONS:
        item = dict(a)
        item["binding"] = cfg["keybinds"].get(a["id"], a["default"])
        actions.append(item)
    overlay = ncfg.overlay_request({"cmd": "status"}, timeout=1.0)
    if not overlay.get("ok"):
        overlay = {"ok": False, "visible": False, "error": overlay.get("error") or "не запущен"}
    customs = ncfg.load_custom_lineups()
    for r in customs:
        r["hasImage"] = ncfg.custom_image_path(r["id"]).is_file()
        try:
            r["guide"] = ncfg.lineup_guide(r)
        except Exception:  # noqa: BLE001
            r["guide"] = []
    try:
        conflicts = ncfg.sway_conflicts(cfg["keybinds"])
    except Exception:  # noqa: BLE001
        conflicts = []
    return {
        "ok": True,
        "version": ncfg.APP_VERSION,
        "platform": updater.platform_key(),
        "isWindows": os.name == "nt",
        "frozen": bool(getattr(sys, "frozen", False)),
        "firstRun": not ncfg.CONFIG_PATH.exists(),
        "configPath": str(ncfg.CONFIG_PATH),
        "dataDir": str(ncfg.DATA_DIR),
        "config": cfg,
        "actions": actions,
        "bindConflicts": conflicts,
        "maps": _maps_for_studio(),
        "lineupCount": _lineup_count(),
        "customs": customs,
        "overlay": overlay,
        "update": update_snapshot(),
        "dev": ncfg.is_dev_machine(),
        "updateState": updater.read_update_state(),
        "backups": _backups(),
        "backupDir": _backup_dir_cfg(),
        "backupSettings": _backup_settings(cfg),
        "job": JOB.snapshot(),
    }


def api_save_binds(payload: dict) -> tuple[int, dict]:
    cfg = ncfg.load_config()
    incoming = payload.get("keybinds")
    if not isinstance(incoming, dict):
        return 400, {"ok": False, "error": "ожидается объект keybinds"}
    merged = dict(cfg["keybinds"])
    for aid, val in incoming.items():
        if aid in ncfg.ACTION_BY_ID:
            merged[aid] = val
    norm, errors = ncfg.validate_keybinds(merged)
    if errors:
        return 400, {"ok": False, "errors": errors, "error": "; ".join(errors)}
    cfg["keybinds"] = norm
    cfg = ncfg.save_config(cfg)
    notes = []
    if os.name != "nt":
        plain = [f"{ncfg.ACTION_BY_ID[aid]['label']} ({val})"
                 for aid, val in cfg["keybinds"].items()
                 if ncfg.mouse_button(val) and not ncfg.binding_mods(val)]
        if plain:
            notes.append("Внимание: Sway забирает кнопку мыши у всех приложений, поэтому без "
                         "модификатора она не назначается (в игре сломается клик): "
                         + ", ".join(plain) + ". Добавь, например, Super+.")
    if os.name != "nt" and os.environ.get("NADE_SHEET_SKIP_SWAY") != "1":
        try:
            w = ncfg.write_sway_conf(cfg)
            notes.append(f"Записан {w['path']}" + (f" (резервная копия: {w['backup']})" if w.get("backup") else ""))
        except Exception as e:  # noqa: BLE001
            return 500, {"ok": False, "error": f"конфиг сохранён, но не удалось записать sway-конфиг: {e}"}
        try:
            inc = ncfg.ensure_sway_include()
            if inc.get("changed"):
                notes.append("include добавлен в " + inc["path"]
                             + (f" (резервная копия: {inc['backup']})" if inc.get("backup") else ""))
            elif not inc.get("ok"):
                notes.append("include в конфиг Sway не добавлен: " + str(inc.get("error", "?")))
        except Exception as e:  # noqa: BLE001
            notes.append(f"include в конфиг Sway не добавлен: {e}")
        ok_r, msg_r = ncfg.reload_sway()
        notes.append("Sway: " + (("перечитан — " + msg_r) if ok_r else ("не перечитан — " + msg_r)))
    if os.name != "nt" and os.environ.get("NADE_SHEET_SKIP_SWAY") != "1":
        try:
            conflicts = ncfg.sway_conflicts(cfg["keybinds"])
            if conflicts:
                notes.append("Внимание: конфликты с биндами Sway: " + "; ".join(
                    f"{c['label']} ({c['binding']}) — {Path(c['path']).name}:{c['line']}"
                    for c in conflicts[:6]) + (" …" if len(conflicts) > 6 else ""))
        except Exception:  # noqa: BLE001
            pass
    ov = ncfg.overlay_request({"cmd": "reload"}, timeout=2.0)
    if ov.get("ok"):
        notes.append("Оверлей перечитал конфиг")
    else:
        notes.append("Оверлей сейчас не запущен — бинды применятся при запуске")
    return 200, {"ok": True, "notes": notes, "state": api_state()}


def api_save_appearance(payload: dict) -> tuple[int, dict]:
    cfg = ncfg.load_config()
    for section in ("theme", "layout", "texts"):
        part = payload.get(section)
        if isinstance(part, dict):
            cfg[section].update(part)
    cfg = ncfg.save_config(cfg)
    ov = ncfg.overlay_request({"cmd": "reload"}, timeout=2.0)
    note = ("Оверлей перечитал оформление" if ov.get("ok")
            else "Оверлей сейчас не запущен — оформление применится при запуске")
    return 200, {"ok": True, "notes": [note], "state": api_state()}


def api_profile_import(mode: str, data: bytes) -> tuple[int, dict]:
    res = ncfg.import_profile_bytes(data, mode=mode)
    if not res.get("ok"):
        return 400, {"ok": False, "error": res.get("error") or "не удалось импортировать профиль",
                     "state": api_state()}
    ov = ncfg.overlay_request({"cmd": "reload"}, timeout=2.0)
    notes = [f"Профиль импортирован ({'замена' if res['mode'] == 'replace' else 'объединение'}): "
             f"избранное — {res['favorites']}, своих раскидок — {res['customCount']}, "
             f"картинок — {res['images']}."]
    notes += res.get("notes") or []
    notes.append("Оверлей перечитал данные" if ov.get("ok")
                 else "Оверлей не запущен — данные появятся при запуске")
    return 200, {"ok": True, "result": res, "notes": notes, "state": api_state()}


def api_reset(payload: dict) -> tuple[int, dict]:
    section = str(payload.get("section") or "all")
    cfg = ncfg.load_config()
    if section in ("binds", "all"):
        cfg["keybinds"] = dict(ncfg.DEFAULT_BINDS)
    if section in ("appearance", "all"):
        cfg["theme"] = dict(ncfg.DEFAULT_THEME)
        cfg["layout"] = dict(ncfg.DEFAULT_LAYOUT)
        cfg["texts"] = dict(ncfg.DEFAULT_TEXTS)
    cfg = ncfg.save_config(cfg)
    notes = []
    if section in ("binds", "all") and os.name != "nt" and os.environ.get("NADE_SHEET_SKIP_SWAY") != "1":
        try:
            ncfg.write_sway_conf(cfg)
            try:
                inc = ncfg.ensure_sway_include()
                if inc.get("changed"):
                    notes.append("include добавлен в " + inc["path"])
            except Exception:  # noqa: BLE001
                pass
            ok_r, msg_r = ncfg.reload_sway()
            notes.append("Sway: " + ("перечитан" if ok_r else msg_r))
        except Exception as e:  # noqa: BLE001
            notes.append(f"sway-конфиг не обновлён: {e}")
    ov = ncfg.overlay_request({"cmd": "reload"}, timeout=2.0)
    notes.append("Оверлей перечитал настройки" if ov.get("ok") else "Оверлей не запущен")
    return 200, {"ok": True, "notes": notes, "state": api_state()}


def _decode_image_data(data_url: str) -> tuple[bytes, str]:
    s = str(data_url or "")
    mime = "image/png"
    if s.startswith("data:"):
        m = re.match(r"^data:([^;,]+)?(;base64)?,(.*)$", s, re.S)
        if not m:
            raise ValueError("некорректные данные изображения")
        mime = m.group(1) or "image/png"
        if not m.group(2):
            raise ValueError("изображение должно быть base64")
        raw = base64.b64decode(m.group(3), validate=False)
    else:
        raw = base64.b64decode(s, validate=False)
    if len(raw) > MAX_IMAGE_BYTES:
        raise ValueError("картинка больше 15 МБ")
    ext = mimetypes.guess_extension(mime) or ".png"
    return raw, ext


def api_import_custom_url(payload: dict) -> tuple[int, dict]:
    url = str((payload or {}).get("url") or "").strip()
    try:
        rec = ncfg.lineup_from_url(url)
    except ValueError as e:
        return 400, {"ok": False, "error": str(e)}
    except Exception as e:  # noqa: BLE001
        return 502, {"ok": False, "error": f"не удалось загрузить ссылку: {e}"}
    image_urls = rec.pop("imageUrls", [])
    existing = next((x for x in ncfg.load_custom_lineups()
                     if str(x.get("sourceUrl") or "") == url), None)
    if existing is not None:
        return 200, {"ok": True, "id": existing["id"], "existing": True,
                     "notes": ["Эта раскидка уже импортирована — открыл её для правки"],
                     "warnings": [], "state": api_state()}
    rid = "custom_import_" + ncfg.secrets_token()
    rec["id"] = rid
    ncfg.upsert_custom_lineup(rec)
    warnings = []
    if image_urls:
        try:
            ncfg.download_lineup_image(image_urls, rid)
        except Exception as e:  # noqa: BLE001
            warnings.append(f"раскидка импортирована, но картинка не скачалась: {e}")
    ov = ncfg.overlay_request({"cmd": "reload"}, timeout=2.0)
    notes = ["Импортировано с csnades.gg"]
    notes.append("Оверлей обновлён и показывает раскидку" if ov.get("ok")
                 else "Оверлей не запущен — раскидка появится при запуске")
    return 200, {"ok": True, "id": rid, "notes": notes, "warnings": warnings,
                 "state": api_state()}


def api_save_custom(payload: dict) -> tuple[int, dict]:
    d = dict(payload or {})
    d.pop("imageData", None)
    d.pop("hasImage", None)
    map_slug = re.sub(r"[^a-z0-9_]+", "_", str(d.get("map") or "").strip().lower()).strip("_")
    if not re.fullmatch(r"[a-z0-9_]{2,32}", map_slug):
        return 400, {"ok": False, "error": "карта: латиница/цифры/подчёркивание, 2–32 символа"}
    if not str(d.get("titleTo") or "").strip():
        return 400, {"ok": False, "error": "укажи «Куда кидать» (titleTo)"}
    if not str(d.get("titleFrom") or "").strip():
        return 400, {"ok": False, "error": "укажи «Откуда кидать» (titleFrom)"}
    con = str(d.get("console") or "").strip()
    if con and not CONSOLE_RE.match(con):
        return 400, {"ok": False, "error": "консоль: формат setpos X Y Z; setang P Y R (числа через точку)"}
    d["map"] = map_slug
    air = d.get("airTime")
    if air not in (None, ""):
        try:
            d["airTime"] = max(0.0, min(30.0, float(air)))
        except (TypeError, ValueError):
            d["airTime"] = 0
    else:
        d["airTime"] = 0
    rid = str(d.get("id") or "").strip()
    if rid and not re.fullmatch(r"custom_[A-Za-z0-9_-]+", rid):
        d["id"] = ""
    notes = []
    warnings = []
    level = "smoke"
    side = "any"
    src = str(d.get("titleFrom") or "").strip()
    dst = str(d.get("titleTo") or "").strip()
    d.setdefault("technique", "left")
    d.setdefault("movement", "stationary")
    d.setdefault("precision", "precise")
    d.setdefault("author", "")
    d.setdefault("description", "")
    d.setdefault("console", "")
    d.setdefault("youtube", "")
    d.setdefault("sourceUrl", "")
    d["source"] = "custom"
    d["custom"] = True
    d["community"] = False
    try:
        saved = ncfg.upsert_custom_lineup(d)
    except Exception as e:  # noqa: BLE001
        return 400, {"ok": False, "error": f"не удалось сохранить раскидку: {e}"}
    rid = saved["id"]
    if payload.get("imageData"):
        try:
            raw, ext = _decode_image_data(payload["imageData"])
            tmp_dir = Path(os.environ.get("TEMP") or os.environ.get("TMP") or "/tmp") / "nade-sheet-uploads"
            tmp_dir.mkdir(parents=True, exist_ok=True)
            tmp = tmp_dir / f"{rid}_{secrets.token_hex(4)}{ext}"
            tmp.write_bytes(raw)
            ncfg.import_custom_image(str(tmp), rid)
            try:
                tmp.unlink()
            except OSError:
                pass
            saved["imageName"] = str(payload.get("imageName") or "upload" + ext)[:200]
            ncfg.upsert_custom_lineup(saved)
            notes.append("Картинка-подсказка сохранена")
        except Exception as e:  # noqa: BLE001
            warnings.append(f"раскидка сохранена, но картинка не загрузилась: {e}")
    ov = ncfg.overlay_request({"cmd": "reload"}, timeout=2.0)
    notes.append("Оверлей обновлён и показывает раскидку" if ov.get("ok")
                 else "Оверлей не запущен — раскидка появится при запуске")
    st = api_state()
    return 200, {"ok": True, "id": rid, "notes": notes, "warnings": warnings,
                 "state": st}


def api_delete_custom(payload: dict) -> tuple[int, dict]:
    rid = str(payload.get("id") or "").strip()
    if not re.fullmatch(r"custom_[A-Za-z0-9_-]+", rid):
        return 400, {"ok": False, "error": "некорректный id"}
    ok = ncfg.delete_custom_lineup(rid)
    if not ok:
        return 404, {"ok": False, "error": "раскидка не найдена"}
    # чистим избранное от удалённого id
    try:
        raw = json.loads(ncfg.FAV_PATH.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            changed = False
            for m, ids in list(raw.items()):
                if isinstance(ids, list) and rid in ids:
                    raw[m] = [i for i in ids if i != rid]
                    changed = True
                if isinstance(raw.get(m), list) and not raw[m]:
                    raw.pop(m, None)
            if changed:
                ncfg.FAV_PATH.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except Exception:  # noqa: BLE001
        pass
    ov = ncfg.overlay_request({"cmd": "reload"}, timeout=2.0)
    return 200, {"ok": True, "notes": ["Удалено" + (" · оверлей обновлён" if ov.get("ok") else "")],
                 "state": api_state()}


def _overlay_launch_args(cmd: str) -> list[str] | None:
    """Команда запуска оверлея, если он ещё не запущен (Linux/Windows, exe/скрипт)."""
    if os.name == "nt":
        if getattr(sys, "frozen", False):
            # Единая сборка: оверлей — тот же exe с флагом --overlay.
            if Path(sys.executable).name.lower().startswith("cs2nadesheet"):
                args = [sys.executable, "--overlay"]
                if cmd == "hide":
                    args.append("--hidden")
                return args
            for name in ("CS2NadeSheetOverlay.exe", "OverlayWindows.exe"):
                cand = BASE_DIR / name
                if cand.is_file():
                    return [str(cand)]
            return None
        script = BASE_DIR / "overlay_win.py"
        if script.is_file():
            pyw = Path(sys.executable).with_name("pythonw.exe")
            exe = str(pyw if pyw.is_file() else sys.executable)
            return [exe, str(script)]
        return None
    run_sh = BASE_DIR / "run.sh"
    if run_sh.is_file():
        # toggle при выключенном оверлее запускает его видимым (как show),
        # чтобы кнопка «Показать / скрыть» в Студии работала ожидаемо.
        return [str(run_sh), "start", "--hidden"] if cmd == "hide" else [str(run_sh), "start"]
    return None


def api_overlay(payload: dict) -> tuple[int, dict]:
    cmd = str(payload.get("cmd") or "status").strip()
    allowed = {"status", "toggle", "show", "hide", "reload", "toggle_help", "open_help",
               "close_help", "open_studio", "next_map", "prev_map", "next_type",
               "next_page", "prev_page", "next_side", "toggle_mouse", "toggle_images",
               "toggle_big", "open_big", "close_big",
               "toggle_search", "toggle_fav_only", "toggle_video", "set_video",
               "toggle_focus", "set_focus", "quit"}
    if cmd not in allowed:
        return 400, {"ok": False, "error": "неизвестная команда оверлея"}
    msg = {"cmd": cmd}
    if cmd == "quit" and payload.get("arg"):
        msg["arg"] = str(payload.get("arg"))[:20]
    resp = ncfg.overlay_request(msg, timeout=2.0)
    if not resp.get("ok") and cmd in ("toggle", "show"):
        args = _overlay_launch_args(cmd)
        if args:
            kwargs = dict(cwd=str(BASE_DIR), stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL)
            if os.name == "nt":
                kwargs["creationflags"] = (
                    getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                    | getattr(subprocess, "DETACHED_PROCESS", 0))
            else:
                kwargs["start_new_session"] = True
            subprocess.Popen(args, **kwargs)
            for _ in range(20):
                time.sleep(0.25)
                resp = ncfg.overlay_request({"cmd": "status"}, timeout=1.0)
                if resp.get("ok"):
                    break
            if resp.get("ok") and cmd == "show":
                resp = ncfg.overlay_request({"cmd": "show"}, timeout=1.5)
            if not resp.get("ok"):
                resp = ncfg.overlay_request({"cmd": cmd}, timeout=1.5)
    if resp.get("ok") and cmd == "quit":
        # «Выгрузить оверлей» — закрываем и Студию, чтобы сайт не остался
        # висеть и оверлей нельзя было запустить заново к уже мёртвой панели.
        JOB.stop_requested = True
    if resp.get("ok"):
        resp = api_state()
    return (200 if resp.get("ok") else 500), resp


def api_save_studio(payload: dict) -> tuple[int, dict]:
    """Настройки самой Studio: язык, тема, стартовая вкладка, браузер."""
    cfg = ncfg.load_config()
    if "studio" in payload and isinstance(payload["studio"], dict):
        cfg["studio"].update(payload["studio"])
    cfg["studio"] = ncfg.normalize_config(cfg)["studio"]
    ncfg.save_config(cfg)
    return 200, {"ok": True, "notes": ["Настройки Studio сохранены"], "state": api_state()}


def _pick_folder(start: str) -> str:
    """Системный выбор папки: PowerShell на Windows, zenity/kdialog на Linux."""
    start = str(start or "").strip()
    if os.environ.get("NADE_SHEET_NO_DIALOG"):
        return ""  # тесты и скрипты: без всплывающих окон
    if os.name == "nt":
        esc = start.replace("'", "''")
        ps = ("Add-Type -AssemblyName System.Windows.Forms;"
              "$d = New-Object System.Windows.Forms.FolderBrowserDialog;"
              f"if ('{esc}') {{ $d.SelectedPath = '{esc}' }};"
              "$d.Description = 'Куда сохранять резервные копии';"
              "if ($d.ShowDialog() -eq [System.Windows.Forms.DialogResult]::OK)"
              " { Write-Output $d.SelectedPath }")
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", ps],
                               capture_output=True, text=True, timeout=120,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            return (r.stdout or "").strip().splitlines()[0].strip() if r.stdout else ""
        except Exception:  # noqa: BLE001
            return ""
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return ""  # без графической сессии диалог не покажется
    candidates = [["zenity", "--file-selection", "--directory", f"--filename={start or ''}/"],
                  ["kdialog", "--getexistingdirectory", start or str(Path.home())],
                  ["yad", "--file", "--directory", f"--filename={start or ''}/"]]
    for cmd in candidates:
        if not shutil.which(cmd[0]):
            continue
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, timeout=120)
        except Exception:  # noqa: BLE001
            continue
        return (r.stdout or "").strip() if r.returncode == 0 else ""
    return ""


def api_backup_dir(payload: dict) -> tuple[int, dict]:
    """Куда класть резервные копии. Пустая строка — рядом с приложением."""
    raw = str(payload.get("dir") or "").strip()
    if raw:
        p = Path(raw).expanduser()
        try:
            p.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            return 400, {"ok": False, "error": f"папка недоступна: {e}"}
        if not os.access(p, os.W_OK):
            return 400, {"ok": False, "error": f"нет прав на запись: {p}"}
        raw = str(p.resolve())
    cfg = ncfg.load_config()
    cfg["studio"]["backup_dir"] = raw
    ncfg.save_config(cfg)
    note = f"Резервные копии: {raw}" if raw else "Резервные копии рядом с приложением"
    return 200, {"ok": True, "notes": [note], "state": api_state()}


def api_backup_pick(payload: dict) -> tuple[int, dict]:
    path = _pick_folder(str(payload.get("start") or _backup_dir_cfg()
                             or ncfg.BASE_DIR.parent))
    if not path:
        return 200, {"ok": False, "cancelled": True, "path": "", "error": "папка не выбрана"}
    return 200, {"ok": True, "path": path}


def api_backup_now(payload: dict) -> tuple[int, dict]:
    root = str(payload.get("dir") or _backup_dir_cfg() or "").strip()
    try:
        path = updater.make_backup(ncfg.BASE_DIR, root, label=str(payload.get("label") or ""))
    except Exception as e:  # noqa: BLE001
        return 500, {"ok": False, "error": f"не удалось сделать копию: {e}"}
    return 200, {"ok": True, "path": path, "notes": [f"Резервная копия: {path}"],
                 "state": api_state()}


def api_backup_delete(payload: dict) -> tuple[int, dict]:
    path = str(payload.get("path") or "").strip()
    if not path:
        return 400, {"ok": False, "error": "не указана резервная копия"}
    try:
        updater.remove_backup(path, extra=_backup_dir_cfg(), target_dir=ncfg.BASE_DIR)
    except Exception as e:  # noqa: BLE001
        return 400, {"ok": False, "error": str(e)}
    return 200, {"ok": True, "notes": ["Резервная копия удалена"], "state": api_state()}


def api_updater_save(payload: dict) -> tuple[int, dict]:
    cfg = ncfg.load_config()
    up = cfg["updater"]
    if "manifest_url" in payload:
        up["manifest_url"] = str(payload.get("manifest_url") or "").strip()
    if "channel" in payload:
        up["channel"] = str(payload.get("channel") or "stable").strip() or "stable"
    if "auto_check" in payload:
        up["auto_check"] = bool(payload.get("auto_check"))
    if "public_key" in payload:
        up["public_key"] = str(payload.get("public_key") or "").strip()
    st = cfg["studio"]
    if "update_backup" in payload:
        st["update_backup"] = bool(payload.get("update_backup"))
    if "update_backup_mode" in payload:
        mode = str(payload.get("update_backup_mode") or "nearby").strip().lower()
        st["update_backup_mode"] = mode if mode in ncfg.BACKUP_MODES else "nearby"
    cfg = ncfg.save_config(cfg)
    return 200, {"ok": True, "notes": ["Настройки обновлений сохранены"], "state": api_state()}


def api_updater_check() -> tuple[int, dict]:
    cfg = ncfg.load_config()
    up = cfg["updater"]
    chk = updater.check_for_update(up["manifest_url"], channel=up.get("channel") or "stable",
                                   public_key=up.get("public_key") or "")
    _remember_update(chk)
    return (200 if chk.get("ok") else 400), {"ok": bool(chk.get("ok")), "check": chk,
                                              "error": chk.get("error") or ""}


# ------------------------------------------------------------------ updates
# Кэш проверки: Studio и оверлей показывают «есть новая версия», не дёргая
# GitHub при каждом запросе страницы.
UPDATE_LOCK = threading.Lock()
UPDATE_CACHE: dict = {"ok": False, "available": False, "latest": "", "current": "",
                      "checkedAt": "", "error": "", "notes": ""}


def _remember_update(chk: dict) -> dict:
    snap = {
        "ok": bool(chk.get("ok")),
        "available": bool(chk.get("available")),
        "latest": str(chk.get("latest") or ""),
        "current": str(chk.get("current") or ncfg.APP_VERSION),
        "checkedAt": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "error": str(chk.get("error") or ""),
        "notes": str(chk.get("notes") or "")[:300],
    }
    with UPDATE_LOCK:
        UPDATE_CACHE.update(snap)
    return snap


def update_snapshot() -> dict:
    with UPDATE_LOCK:
        return dict(UPDATE_CACHE)


AUTO_CHECK_EVERY = 6 * 3600  # автопроверка не чаще раза в 6 часов


def refresh_update_cache(max_age: float | None = None) -> dict:
    """Проверка манифеста. max_age — брать локальный кэш, если он свежее."""
    cfg = ncfg.load_config()
    up = cfg["updater"]
    try:
        chk = updater.check_for_update(up["manifest_url"], channel=up.get("channel") or "stable",
                                       public_key=up.get("public_key") or "",
                                       max_age=max_age)
    except Exception as e:  # noqa: BLE001
        chk = {"ok": False, "available": False, "latest": "", "error": str(e),
               "current": ncfg.APP_VERSION}
    return _remember_update(chk)


def _update_watch_loop() -> None:
    time.sleep(1.5)
    while True:
        try:
            cfg = ncfg.load_config()
            if cfg["updater"].get("auto_check", True):
                refresh_update_cache(max_age=AUTO_CHECK_EVERY)
        except Exception:  # noqa: BLE001
            pass
        time.sleep(3 * 3600)


def _restart_studio_cmd(port: int) -> list[str]:
    if getattr(sys, "frozen", False):
        # В собранном .exe sys.executable — сам exe; путь к __file__ (в _MEIPASS)
        # передавать нельзя, иначе argparse увидит лишний аргумент.
        return [sys.executable, "--no-browser", "--port", str(port)]
    if os.environ.get("NADE_SHEET_COMBINED") == "1":
        # В режиме «Studio + оверлей» перезапускаем лаунчер, иначе новый сервер
        # останется без наблюдения за оверлеем.
        return [sys.executable, str(Path(__file__).resolve().parent / "nade_launcher.py"),
                "--no-browser", "--port", str(port)]
    return [sys.executable, str(Path(__file__).resolve()), "--no-browser", "--port", str(port)]


def _overlay_restart_after_update() -> str:
    if os.name == "nt":
        return ""
    run_sh = BASE_DIR / "run.sh"
    if not run_sh.is_file():
        return ""
    try:
        r = subprocess.run([str(run_sh), "apply-restart"], cwd=str(BASE_DIR),
                           capture_output=True, text=True, timeout=20)
        return (r.stdout or r.stderr or "").strip()[:500]
    except Exception as e:  # noqa: BLE001
        return f"overlay restart error: {e}"


def _backup_plan(payload: dict) -> tuple[bool, str, dict]:
    """Нужна ли копия старой версии и куда её класть (настройки Studio)."""
    st = ncfg.load_config()["studio"]
    if not bool(st.get("update_backup", True)):
        return False, "", {}
    mode = str(st.get("update_backup_mode") or "nearby").strip().lower()
    if mode == "ask":
        # Studio спрашивает папку перед установкой и присылает её; пусто —
        # значит пользователь выбрал «сохранить рядом».
        return True, str(payload.get("backup_dir") or "").strip(), {}
    if mode == "custom":
        # Своя папка: пустая настройка — снова рядом с приложением.
        return True, str(st.get("backup_dir") or "").strip(), {}
    return True, "", {}


def start_install_job(port: int, payload: dict) -> tuple[int, dict]:
    cfg = ncfg.load_config()
    up = cfg["updater"]
    no_restart = bool(payload.get("no_restart"))
    frozen = bool(getattr(sys, "frozen", False))
    backup, backup_root, _plan_note = _backup_plan(payload)

    def job():
        JOB.set(message="проверка манифеста…", progress=0, total=0)
        JOB.log("Проверка обновлений…")
        total_seen = {"n": 0}

        def progress(done, total):
            total_seen["n"] = int(total or total_seen["n"] or 0)
            JOB.progress(done, total)
            pct = int(done * 100 / total) if total else 0
            JOB.set(message=f"скачивание… {pct}%")

        def status(msg):
            JOB.set(message=msg)
            JOB.log(msg)

        if frozen:
            JOB.set(message="скачивание…")
            res = updater.perform_update_deferred(
                up["manifest_url"], channel=up.get("channel") or "stable",
                public_key=up.get("public_key") or "",
                target_dir=ncfg.BASE_DIR,
                exe_name=Path(sys.executable).name,
                wait_pid=os.getpid(),
                progress=progress,
                backup=backup,
                backup_root=backup_root,
                restart_token=Handler.token,
                restart_port=port,
                status=status,
            )
        else:
            if not no_restart:
                # Та же вкладка после перезапуска: токен и порт не меняются.
                updater.write_restart_marker(ncfg.BASE_DIR, Handler.token, port)
            JOB.set(message="скачивание…")
            res = updater.perform_update(
                up["manifest_url"], channel=up.get("channel") or "stable",
                public_key=up.get("public_key") or "",
                target_dir=ncfg.BASE_DIR,
                restart_cmd=(None if no_restart else _restart_studio_cmd(port)),
                wait_pid=None if no_restart else os.getpid(),
                progress=progress,
                backup=backup,
                backup_root=backup_root,
                status=status,
            )
        size = (res.get("check", {}).get("size") or total_seen["n"] or 0)
        JOB.set(progress=size, total=size)
        if res.get("pending"):
            _remember_update({"ok": True, "available": False, "latest": res.get("toVersion"),
                              "current": ncfg.APP_VERSION, "error": ""})
            JOB.set(message="перезапуск…")
            JOB.log(f"Обновление {res.get('toVersion')} скачано и проверено")
            if res.get("backup"):
                JOB.log("Старая версия сохранится: " + str(res.get("backup")))
            JOB.log("Закрываю приложение, папка заменится автоматически…")
            JOB.restart_requested = True
        elif res.get("updated"):
            JOB.log(f"Файлы обновлены: {res.get('fromVersion')} → {res.get('toVersion')}")
            if res.get("backup"):
                JOB.log("Копия прошлой версии: " + str(res.get("backup")))
            _remember_update({"ok": True, "available": False, "latest": res.get("toVersion"),
                              "current": res.get("toVersion") or ncfg.APP_VERSION, "error": ""})
            if not no_restart and os.name != "nt":
                msg = _overlay_restart_after_update()
                if msg:
                    JOB.log("Оверлей: " + msg)
            if not no_restart:
                # Та же вкладка после перезапуска: токен и порт не меняются,
                # иначе браузер открывал второй таб с новой ссылкой.
                updater.write_restart_marker(ncfg.BASE_DIR, Handler.token, port)
                JOB.restart_requested = True
                JOB.log("Перезапуск Студии…")
        elif res.get("ok"):
            JOB.log("Установлена актуальная версия")
        else:
            JOB.log("Ошибка: " + str(res.get("error")))
        return res

    if not up.get("manifest_url"):
        return 400, {"ok": False, "error": "не задан URL манифеста обновлений"}
    if not JOB.start("install", job):
        return 409, {"ok": False, "error": "другая операция обновления уже выполняется"}
    return 200, {"ok": True, "started": True, "backup": backup,
                 "backupRoot": backup_root}


def start_rollback_job(port: int, payload: dict) -> tuple[int, dict]:
    backup = str(payload.get("backup") or "").strip()
    if not backup or not Path(backup).is_dir():
        return 400, {"ok": False, "error": "резервная копия не найдена"}
    no_restart = bool(payload.get("no_restart"))

    frozen = bool(getattr(sys, "frozen", False))

    def job():
        JOB.set(message="откат…")
        JOB.log(f"Откат из {backup}")
        if frozen:
            res = updater.perform_rollback_deferred(backup, ncfg.BASE_DIR,
                                                    exe_name=Path(sys.executable).name,
                                                    wait_pid=os.getpid(),
                                                    restart_token=Handler.token,
                                                    restart_port=port)
        else:
            res = updater.rollback_update(backup, ncfg.BASE_DIR,
                                          restart_cmd=(None if no_restart else _restart_studio_cmd(port)),
                                          restart_token=("" if no_restart else Handler.token),
                                          restart_port=port)
        if res.get("ok") and res.get("pending"):
            JOB.log(f"Восстановлю версию {res.get('toVersion')} после выхода")
            JOB.restart_requested = True
            return res
        if res.get("ok"):
            JOB.log(f"Восстановлена версия {res.get('toVersion')}")
            if not no_restart and os.name != "nt":
                msg = _overlay_restart_after_update()
                if msg:
                    JOB.log("Оверлей: " + msg)
            if not no_restart:
                JOB.restart_requested = True
                JOB.log("Перезапуск Студии…")
        else:
            JOB.log("Ошибка отката")
        return res

    if not JOB.start("rollback", job):
        return 409, {"ok": False, "error": "другая операция обновления уже выполняется"}
    return 200, {"ok": True, "started": True}


HTML_CSP = ("default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
            "img-src 'self' data: blob:; connect-src 'self'; font-src 'self' data:")


class Handler(BaseHTTPRequestHandler):
    server_version = "NadeSheetStudio/" + ncfg.APP_VERSION
    token = ""

    def log_message(self, fmt, *args):  # noqa: A003
        if os.environ.get("NADE_SHEET_STUDIO_VERBOSE") == "1":
            sys.stderr.write("[studio] " + (fmt % args) + "\n")

    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").strip().lower()
        if host.startswith("["):  # IPv6: [::1]:8765
            host = host[1:].split("]", 1)[0]
        else:
            host = host.split(":", 1)[0]
        return host in ("127.0.0.1", "localhost", "::1")

    def _token_ok(self) -> bool:
        tok = self.headers.get("X-Nade-Token") or ""
        if not tok:
            q = urllib.parse.urlparse(self.path).query
            tok = urllib.parse.parse_qs(q).get("token", [""])[0]
        return secrets.compare_digest(tok, self.token)

    def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None) -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", HTML_CSP)
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _json(self, code: int, obj: dict) -> None:
        self._send(code, json.dumps(obj, ensure_ascii=False).encode("utf-8"),
                   "application/json; charset=utf-8")

    def _read_json(self) -> dict:
        try:
            n = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            n = 0
        if n <= 0 or n > 30 * 1024 * 1024:
            return {}
        raw = self.rfile.read(n)
        try:
            obj = json.loads(raw.decode("utf-8") or "{}")
            return obj if isinstance(obj, dict) else {}
        except Exception:  # noqa: BLE001
            return {}

    def do_GET(self):  # noqa: N802
        if not self._host_ok():
            return self._json(403, {"ok": False, "error": "forbidden host"})
        path = urllib.parse.urlparse(self.path).path
        if path in ("/", "/index.html"):
            html = self._render_html()
            return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8")
        if path == "/favicon.ico":
            return self._send(204, b"", "image/x-icon")
        if path == "/api/ping":
            return self._json(200, {"ok": True, "version": ncfg.APP_VERSION})
        if path.startswith("/api/"):
            if not self._token_ok():
                return self._json(403, {"ok": False, "error": "нужен токен сессии"})
            try:
                if path == "/api/state":
                    return self._json(200, api_state())
                if path == "/api/updater/job":
                    return self._json(200, {"ok": True, "job": JOB.snapshot()})
                if path == "/api/profile/export":
                    data = ncfg.build_profile_zip()
                    fname = "cs2-nade-sheet-profile-" + time.strftime("%Y%m%d-%H%M%S") + ".zip"
                    return self._send(200, data, "application/zip",
                                      {"Content-Disposition": f'attachment; filename="{fname}"'})
                if path == "/api/custom/image":
                    q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
                    rid = (q.get("id") or [""])[0]
                    if not re.fullmatch(r"custom_[A-Za-z0-9_-]+", rid):
                        return self._json(400, {"ok": False, "error": "bad id"})
                    img = ncfg.custom_image_path(rid)
                    if not img.is_file():
                        return self._json(404, {"ok": False, "error": "no image"})
                    ctype = mimetypes.guess_type(str(img))[0] or "image/jpeg"
                    return self._send(200, img.read_bytes(), ctype)
            except Exception as e:  # noqa: BLE001
                return self._json(500, {"ok": False, "error": str(e)})
        return self._json(404, {"ok": False, "error": "not found"})

    def do_POST(self):  # noqa: N802
        if not self._host_ok():
            return self._json(403, {"ok": False, "error": "forbidden host"})
        if not self._token_ok():
            return self._json(403, {"ok": False, "error": "нужен токен сессии"})
        path = urllib.parse.urlparse(self.path).path
        if path == "/api/profile/import":
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                n = 0
            if n <= 0 or n > ncfg.PROFILE_MAX_BYTES:
                return self._json(413, {"ok": False, "error": "пустой или слишком большой файл профиля"})
            raw = self.rfile.read(n)
            q = urllib.parse.parse_qs(urllib.parse.urlparse(self.path).query)
            mode = (q.get("mode") or ["merge"])[0]
            try:
                code, obj = api_profile_import(mode, raw)
            except Exception as e:  # noqa: BLE001
                code, obj = 500, {"ok": False, "error": str(e),
                                  "trace": traceback.format_exc()[-1500:]}
            return self._json(code, obj)
        payload = self._read_json()
        try:
            if path == "/api/binds":
                code, obj = api_save_binds(payload)
            elif path == "/api/appearance":
                code, obj = api_save_appearance(payload)
            elif path == "/api/reset":
                code, obj = api_reset(payload)
            elif path == "/api/custom/import_url":
                code, obj = api_import_custom_url(payload)
            elif path == "/api/custom/save":
                code, obj = api_save_custom(payload)
            elif path == "/api/custom/delete":
                code, obj = api_delete_custom(payload)
            elif path == "/api/overlay":
                code, obj = api_overlay(payload)
            elif path == "/api/studio":
                code, obj = api_save_studio(payload)
            elif path == "/api/updater/save":
                code, obj = api_updater_save(payload)
            elif path == "/api/updater/backup":
                code, obj = api_backup_now(payload)
            elif path == "/api/updater/backup/delete":
                code, obj = api_backup_delete(payload)
            elif path == "/api/updater/backup_dir":
                code, obj = api_backup_dir(payload)
            elif path == "/api/updater/pick_dir":
                code, obj = api_backup_pick(payload)
            elif path == "/api/updater/check":
                code, obj = api_updater_check()
            elif path == "/api/updater/install":
                code, obj = start_install_job(self.server.server_port, payload)
            elif path == "/api/updater/rollback":
                code, obj = start_rollback_job(self.server.server_port, payload)
            elif path == "/api/quit":
                code, obj = 200, {"ok": True}
                self._json(code, obj)
                self.server._nade_stop = True
                return
            else:
                code, obj = 404, {"ok": False, "error": "not found"}
        except Exception as e:  # noqa: BLE001
            code, obj = 500, {"ok": False, "error": str(e), "trace": traceback.format_exc()[-1500:]}
        return self._json(code, obj)

    def _render_html(self) -> str:
        if TEMPLATE_PATH is None:
            return ("<!doctype html><meta charset=utf-8><h1>CS2 Nade Sheet Studio</h1>"
                    "<p>Не найден studio.html рядом с приложением.</p>")
        try:
            tpl = TEMPLATE_PATH.read_text(encoding="utf-8")
        except OSError as e:
            return f"<!doctype html><meta charset=utf-8><p>Ошибка чтения studio.html: {e}</p>"
        cfg = ncfg.load_config()
        dev = "" if ncfg.is_dev_machine() else "display:none"
        return (tpl.replace("{{TOKEN}}", self.token)
                   .replace("{{VERSION}}", ncfg.APP_VERSION)
                   .replace("{{DEV_DISPLAY}}", dev)
                   .replace("{{STUDIO_LANG}}", cfg["studio"]["lang"])
                   .replace("{{STUDIO_THEME}}", cfg["studio"]["theme"]))


class StudioHTTPServer(ThreadingHTTPServer):
    daemon_threads = True
    # На Windows SO_REUSEADDR (его ставит HTTPServer) позволяет второму процессу
    # занять тот же порт — отключаем, чтобы два экземпляра Studio не конфликтовали.
    if os.name == "nt":
        allow_reuse_address = False

    def handle_error(self, request, client_address):
        exc = sys.exc_info()[1]
        if isinstance(exc, (ConnectionResetError, BrokenPipeError, ConnectionAbortedError)):
            return
        log_error("studio-error.log", traceback.format_exc())


class OverlayWatch:
    """Studio выходит вместе с оверлеем, даже если запущена не лаунчером.

    Лаунчер передаёт свой `watch` (жив ли дочерний процесс), но после
    перезапуска обновлением или при `run.sh studio` Studio поднимается сама и
    про оверлей ничего не знает. Тогда она оставалась висеть после «Выгрузить
    оверлей», и оверлей можно было запустить заново. Здесь следим по IPC:
    как только оверлей, который был жив, пропал — закрываем Studio.

    Пока оверлея не было ни разу (Studio отдельно), не выходим. Даём несколько
    секунд на перезапуск оверлея, чтобы обновление не закрывало Studio зря.
    """

    def __init__(self, alive=None, clock=None, interval: float = 1.0,
                 grace: float = 8.0):
        self._alive = alive or (
            lambda: bool(ncfg.overlay_request({"cmd": "status"}, timeout=0.8).get("ok")))
        self._clock = clock or time.monotonic
        self.interval = float(interval)
        self.grace = float(grace)
        self.armed = False
        self.last = 0.0
        self.missing_since = 0.0

    def __call__(self) -> bool:
        now = self._clock()
        if now - self.last < self.interval:
            return True
        self.last = now
        if self._alive():
            self.armed = True
            self.missing_since = 0.0
            return True
        if not self.armed:
            return True
        if not self.missing_since:
            self.missing_since = now
            return True
        return (now - self.missing_since) < self.grace


def main(argv: list[str] | None = None, watch=None) -> int:
    """Запустить Studio. `watch` — функция, возвращающая False, когда пора выйти.

    Так запускается единый режим «Studio + оверлей»: когда оверлей выгружен,
    Studio тоже завершается и не остаётся в памяти. Если `watch` не передан,
    следим за оверлеем сами (см. `OverlayWatch`).
    """
    ap = argparse.ArgumentParser(description="CS2 Nade Sheet Studio — конструктор оверлея")
    ap.add_argument("--port", type=int, default=int(os.environ.get("NADE_SHEET_STUDIO_PORT") or 8765),
                    help="порт локального сервера (по умолчанию 8765)")
    ap.add_argument("--no-browser", action="store_true", help="не открывать браузер")
    ap.add_argument("--browser", action="store_true",
                    help="открыть браузер, даже если это выключено в настройках Studio")
    ap.add_argument("--headless", action="store_true", help="то же, что --no-browser")
    ap.add_argument("--token", default="", help="свой токен сессии (для тестов)")
    ap.add_argument("--print-token", action="store_true", help="напечатать токен и выйти")
    args = ap.parse_args(argv)
    # После обновления папка и .exe перезапускаются сами: метка хранит токен
    # и порт прошлой сессии, чтобы открытая вкладка просто перезагрузилась.
    restart = updater.take_restart_marker(ncfg.BASE_DIR)
    # Обновление могло поставить и прошлая версия (2.10.2 и раньше): метки
    # перезапуска она не оставляла, но сохранила свою ссылку сессии — берём
    # её токен и порт, чтобы открытая вкладка не просила новый.
    legacy_port, legacy_token = (0, "")
    if not restart:
        try:
            legacy_port, legacy_token = updater.previous_session_url(ncfg.BASE_DIR)
        except Exception:  # noqa: BLE001
            legacy_port, legacy_token = (0, "")
    token = (args.token or str(restart.get("token") or "") or legacy_token
             or secrets.token_urlsafe(24))
    if args.print_token:
        print(token)
        return 0
    Handler.token = token
    httpd = None
    last_err = None
    ports = [args.port] + [p for p in range(args.port + 1, args.port + 20) if p > 0]
    if restart.get("port"):
        ports = [int(restart["port"])] + [p for p in ports if p != int(restart["port"])]
    elif legacy_port:
        ports = [legacy_port] + [p for p in ports if p != legacy_port]
    for port in ports:
        try:
            httpd = StudioHTTPServer(("127.0.0.1", port), Handler)
            break
        except OSError as e:
            last_err = e
            if args.port == 0:
                break
    if httpd is None:
        msg = f"Не удалось занять порт: {last_err}"
        print(msg, file=sys.stderr)
        ncfg.show_fatal_error("CS2 Nade Sheet — Studio", msg)
        return 1
    httpd.daemon_threads = True
    httpd._nade_stop = False
    url = f"http://127.0.0.1:{httpd.server_port}/?token={token}"
    print(f"[studio] CS2 Nade Sheet Studio {ncfg.APP_VERSION} ({updater.platform_key()})", flush=True)
    print(f"STUDIO_URL={url}", flush=True)
    print(f"[studio] токен сессии: {token}", flush=True)
    # У .exe/pythonw нет консоли: если браузер не открылся, ссылку можно взять здесь.
    link_path = None
    combined = os.environ.get("NADE_SHEET_COMBINED") == "1"
    if os.name == "nt" or getattr(sys, "frozen", False) or combined:
        try:
            link_path = ncfg.DATA_DIR / "studio-url.txt"
            link_path.parent.mkdir(parents=True, exist_ok=True)
            link_path.write_text(url + "\n", encoding="utf-8")
        except OSError:
            link_path = None
    open_browser = True
    try:
        open_browser = bool(ncfg.load_config()["studio"].get("open_browser", True))
    except Exception:  # noqa: BLE001
        pass
    if args.browser:
        open_browser = True
    if restart or legacy_token:
        # Это перезапуск после обновления: вкладка уже открыта и перезагрузится
        # сама, второй браузер не нужен.
        open_browser = False
    if open_browser and not (args.no_browser or args.headless):
        def _open():
            time.sleep(0.35)
            # На Windows webbrowser иногда выбирает консольный браузер или падает
            # молча — сначала пробуем штатный ShellExecute.
            try:
                if os.name == "nt":
                    os.startfile(url)  # type: ignore[attr-defined]
                    return
            except Exception:  # noqa: BLE001
                pass
            for cmd in (["xdg-open", url], ["gio", "open", url], ["sensible-browser", url]):
                try:
                    if subprocess.Popen(cmd, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL).pid:
                        return
                except Exception:  # noqa: BLE001
                    continue
            try:
                webbrowser.open(url)
            except Exception:  # noqa: BLE001
                pass
        threading.Thread(target=_open, daemon=True).start()

    def _sig(*_a):
        httpd._nade_stop = True
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _sig)
        except Exception:  # noqa: BLE001
            pass

    server_thread = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.25},
                                     daemon=True, name="nade-studio-http")
    server_thread.start()
    if os.environ.get("NADE_SHEET_NO_AUTOCHECK") != "1":
        threading.Thread(target=_update_watch_loop, daemon=True,
                         name="nade-update-watch").start()

    try:
        # Прошлый запуск заменил папку — отмечаем обновление применённым.
        updater.finalize_update_state(ncfg.BASE_DIR)
    except Exception:  # noqa: BLE001
        pass

    def _cleanup():
        try:
            updater.cleanup_update_leftovers(ncfg.BASE_DIR, _backup_dir_cfg())
        except Exception:  # noqa: BLE001
            pass
    if not restart:
        threading.Thread(target=_cleanup, daemon=True, name="nade-update-cleanup").start()
    overlay_watch = watch if watch is not None else OverlayWatch()
    try:
        while server_thread.is_alive():
            if getattr(httpd, "_nade_stop", False):
                break
            try:
                if not overlay_watch():
                    break
            except Exception:  # noqa: BLE001
                pass
            if JOB.restart_requested or JOB.stop_requested:
                time.sleep(0.9)  # дать ответу polling дойти до браузера
                break
            time.sleep(0.2)
    except KeyboardInterrupt:
        pass
    httpd.shutdown()
    httpd.server_close()
    if link_path is not None:
        try:
            if link_path.read_text(encoding="utf-8").strip() == url:
                link_path.unlink()
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except SystemExit:
        raise
    except Exception:  # noqa: BLE001
        tb = traceback.format_exc()
        log_error("studio-error.log", tb)
        ncfg.show_fatal_error(
            "CS2 Nade Sheet — Studio не запустилась",
            "Подробности в файле studio-error.log рядом с приложением.\n\n"
            + tb.strip().splitlines()[-1][:300])
        raise
