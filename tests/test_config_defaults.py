"""Проверка настроек по умолчанию: автообновление, Studio и флаг машины разработчика."""
import json
import os
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
tmp = Path(tempfile.mkdtemp(prefix="nade-config-test-"))
os.environ["NADE_SHEET_HOME"] = str(REPO)
os.environ["NADE_SHEET_CONFIG"] = str(tmp / "config.json")
os.environ["NADE_SHEET_DATA_DIR"] = str(tmp / "data")
os.environ["NADE_SHEET_DATA"] = str(tmp / "data" / "lineups.json")
os.environ["NADE_SHEET_SKIP_SWAY"] = "1"
os.environ.pop("NADE_SHEET_DEV", None)
sys.path.insert(0, str(REPO))

import nade_config as ncfg  # noqa: E402

fails = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: " + str(extra)))
    if not cond:
        fails.append(name)


cfg = ncfg.DEFAULT_CONFIG["updater"]
check("manifest url filled by default",
      cfg["manifest_url"] == "https://github.com/justkysdude/cs2-nade-sheet/releases/latest/download/update-manifest.json",
      cfg["manifest_url"])
check("public key filled by default", len(cfg["public_key"]) == 64, cfg["public_key"])
check("auto check on by default", cfg.get("auto_check") is True, cfg)
check("channel stable", cfg.get("channel") == "stable", cfg)

studio = ncfg.normalize_config({})["studio"]
check("studio defaults", studio.get("lang") == "ru" and studio.get("theme") == "dark"
      and studio.get("start_tab") == "binds" and studio.get("open_browser") is True, studio)

norm = ncfg.normalize_config({"updater": {"manifest_url": "", "public_key": "", "channel": ""}})["updater"]
check("empty updater values fall back to defaults",
      norm["manifest_url"] == ncfg.DEFAULT_MANIFEST_URL
      and norm["public_key"] == ncfg.DEFAULT_PUBLIC_KEY
      and norm["channel"] == "stable", norm)
norm = ncfg.normalize_config({"studio": {"lang": "en", "theme": "light", "start_tab": "settings",
                                        "open_browser": False}})["studio"]
check("studio values keep when valid", norm == {"lang": "en", "theme": "light", "start_tab": "settings",
                                                "open_browser": False, "backup_dir": "",
                                                "update_backup": True,
                                                "update_backup_mode": "nearby"}, norm)
norm = ncfg.normalize_config({"studio": {"lang": "de", "theme": "neon", "start_tab": "zzz"}})["studio"]
check("studio values normalized", norm["lang"] == "ru" and norm["theme"] == "dark"
      and norm["start_tab"] == "binds", norm)

# Бэкап перед обновлением: включён и рядом с приложением; режимы из списка.
check("update backup on by default",
      ncfg.normalize_config({})["studio"]["update_backup"] is True
      and ncfg.normalize_config({})["studio"]["update_backup_mode"] == "nearby",
      ncfg.normalize_config({})["studio"])
check("update backup mode custom/ask kept",
      ncfg.normalize_config({"studio": {"update_backup_mode": "ask"}})["studio"]["update_backup_mode"] == "ask"
      and ncfg.normalize_config({"studio": {"update_backup_mode": "custom"}})["studio"]["update_backup_mode"] == "custom")
check("unknown update backup mode falls back to nearby",
      ncfg.normalize_config({"studio": {"update_backup_mode": "zzz"}})["studio"]["update_backup_mode"] == "nearby")
check("update backup can be turned off",
      ncfg.normalize_config({"studio": {"update_backup": False}})["studio"]["update_backup"] is False)

# Ширина фото-подсказки: 432 px по умолчанию, старые конфиги (v1 с 296) мигрируют,
# а собственные значения пользователя остаются.
check("thumb_width 432 в умолчаниях", ncfg.DEFAULT_LAYOUT["thumb_width"] == 432,
      ncfg.DEFAULT_LAYOUT["thumb_width"])
check("thumb_width 432 у пустого конфига",
      ncfg.normalize_config({})["layout"]["thumb_width"] == 432)
check("старый конфиг v1 с 296 → 432",
      ncfg.normalize_config({"version": 1, "layout": {"thumb_width": 296}})["layout"]["thumb_width"] == 432)
check("своя ширина фото сохраняется",
      ncfg.normalize_config({"version": 1, "layout": {"thumb_width": 350}})["layout"]["thumb_width"] == 350)
check("в v2 значение 296 больше не переписывается",
      ncfg.normalize_config({"version": 2, "layout": {"thumb_width": 296}})["layout"]["thumb_width"] == 296)
check("normalize повышает версию конфига до 2", ncfg.normalize_config({})["version"] == 2)

# Высота фото-подсказки: 0 — авто по пропорциям кадра, иначе px с ограничением.
check("thumb_height 0 (авто) в умолчаниях", ncfg.DEFAULT_LAYOUT["thumb_height"] == 0,
      ncfg.DEFAULT_LAYOUT["thumb_height"])
check("thumb_height 0 у пустого конфига",
      ncfg.normalize_config({})["layout"]["thumb_height"] == 0)
check("своя высота фото сохраняется",
      ncfg.normalize_config({"layout": {"thumb_height": 260}})["layout"]["thumb_height"] == 260)
check("высота фото ограничена 0…1000",
      ncfg.normalize_config({"layout": {"thumb_height": 5000}})["layout"]["thumb_height"] == 1000
      and ncfg.normalize_config({"layout": {"thumb_height": -40}})["layout"]["thumb_height"] == 0)

os.environ["NADE_SHEET_DEV"] = "1"
check("dev machine forced on", ncfg.is_dev_machine() is True)
os.environ["NADE_SHEET_DEV"] = "0"
check("dev machine forced off", ncfg.is_dev_machine() is False)
os.environ.pop("NADE_SHEET_DEV", None)
check("dev machine by home dir", ncfg.is_dev_machine() is (os.name != "nt" and Path.home().name == "pisya_popa123"),
      Path.home())

# конфиг на диске после сохранения тоже содержит дефолты
saved = ncfg.save_config({})
on_disk = json.loads((tmp / "config.json").read_text(encoding="utf-8"))
check("saved config keeps defaults", on_disk["updater"]["manifest_url"] == ncfg.DEFAULT_MANIFEST_URL
      and on_disk["studio"]["lang"] == "ru", on_disk["updater"])

# --- оверлей открывает Студию: в .exe-сборке это тот же exe без --overlay ---
_launched: list[list[str]] = []
_real_popen = ncfg.subprocess.Popen
ncfg.subprocess.Popen = lambda cmd, **kw: _launched.append(list(cmd))
ncfg.studio_running_url = lambda: ""
_had = hasattr(sys, "frozen")
_old = getattr(sys, "frozen", None)
sys.frozen = True
try:
    ok, target = ncfg.open_studio()
finally:
    if _had:
        sys.frozen = _old
    else:
        del sys.frozen
    ncfg.subprocess.Popen = _real_popen
check("open_studio in frozen build launches the single exe",
      bool(ok and _launched and _launched[0] == [target] and "--overlay" not in _launched[0]),
      (_launched, target))


# ----------------------------------- «только карточки», размер, прицел, видео
cfg = ncfg.normalize_config({})
check("focus_mode по умолчанию выключен", cfg["layout"]["focus_mode"] is False)
check("panel_height по умолчанию авто", cfg["layout"]["panel_height"] == 0)
check("hide_video_cards по умолчанию выключен", cfg["layout"]["hide_video_cards"] is False)
check("hide_setpos по умолчанию выключен", cfg["layout"]["hide_setpos"] is False)
check("hide_setpos читается из конфига",
      ncfg.normalize_config({"layout": {"hide_setpos": True}})["layout"]["hide_setpos"] is True)
cfg = ncfg.normalize_config({"layout": {"panel_width": 300, "panel_height": 5000,
                                        "focus_mode": 1}})
check("panel_width держит минимум 420", cfg["layout"]["panel_width"] == 420,
      cfg["layout"]["panel_width"])
check("panel_height ограничивается 2400", cfg["layout"]["panel_height"] == 2400,
      cfg["layout"]["panel_height"])
check("focus_mode читается из конфига", cfg["layout"]["focus_mode"] is True)

binds = ncfg.DEFAULT_BINDS
check("toggle_focus есть и по умолчанию Super+Shift+F10",
      binds.get("toggle_focus") == "Super+Shift+F10", binds.get("toggle_focus"))
check("toggle_setpos есть и по умолчанию Super+Shift+F8",
      binds.get("toggle_setpos") == "Super+Shift+F8", binds.get("toggle_setpos"))
check("copy_setpos есть и по умолчанию Super+Shift+C",
      binds.get("copy_setpos") == "Super+Shift+C", binds.get("copy_setpos"))
# Строка setpos видна на карточках с фото и у своих раскидок; без фото и без
# своей заметки при «setpos: выкл» карточка не показывается.
check("lineup_console отдаёт setpos",
      ncfg.lineup_console({"console": " setpos 1 2 3;setang 4 5 6 "})
      == "setpos 1 2 3;setang 4 5 6")
check("lineup_console пуст без setpos",
      ncfg.lineup_console({"console": " nothing "}) == ""
      and ncfg.lineup_console(None) == "")
_plain = {"console": "setpos 1 2 3;setang 4 5 6"}
check("setpos-только: без фото — скрываем",
      ncfg.lineup_is_setpos_only(_plain, False) is True)
check("setpos-только: с фото — оставляем",
      ncfg.lineup_is_setpos_only(_plain, True) is False)
check("setpos-только: свою раскидку оставляем",
      ncfg.lineup_is_setpos_only(dict(_plain, custom=True), False) is False)
check("все бинды по умолчанию уникальны",
      len(set(binds.values())) == len(binds),
      [b for b in binds.values() if list(binds.values()).count(b) > 1])

# Прицел на кадрах csnades (317×540) стоит в (133, 269) у всех — лупа «куда
# целиться» стоит ровно в центре кадра.
check("AIM_POINT — центр прицела stand-кадра",
      abs(ncfg.AIM_POINT[0] - 133.0 / 317.0) < 1e-9
      and abs(ncfg.AIM_POINT[1] - 269.0 / 540.0) < 1e-9, ncfg.AIM_POINT)
bx, by, bw, bh = ncfg.aim_zoom_box((317, 540))
check("aim_zoom_box внутри кадра", bx >= 0 and by >= 0 and bw > 0
      and bx + bw <= 317 and by + bh <= 540, (bx, by, bw, bh))
check("aim_zoom_box по центру прицела",
      abs(bx + bw / 2 - ncfg.AIM_POINT[0] * 317) < 1e-6
      and abs(by + bh / 2 - ncfg.AIM_POINT[1] * 540) < 1e-6, (bx, by, bw, bh))

raw = json.loads((REPO / "data" / "lineups.json").read_text(encoding="utf-8"))
lineups = raw.get("lineups") or []
_real_img = ncfg.IMG_DIR
ncfg.IMG_DIR = REPO / "data" / "img"
vid = [r for r in lineups if ncfg.lineup_is_video_preview(r)]
check("карточки «только видео» находятся (community без пары кадров)",
      len(vid) > 0, len(vid))
check("фильтр видео не трогает раскидки с парой кадров",
      all(not ncfg.lineup_is_video_preview(r) for r in lineups if ncfg.lineup_frames(r["id"])),
      [r["id"] for r in lineups if ncfg.lineup_frames(r["id"])
       and ncfg.lineup_is_video_preview(r)][:5])
check("фильтр видео — только community",
      all(r.get("community") for r in vid), [r["id"] for r in vid if not r.get("community")][:5])
ncfg.IMG_DIR = _real_img

print()
print("RESULT:", "ALL PASS" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
