"""Настройки бэкапа перед обновлением: вкл/выкл, куда класть, что скажет API.

Проверяем то, что пользователь видит в Studio: переключатель «Бэкап: вкл/выкл»
рядом с кнопкой установки и выбор места — рядом с приложением, своя папка или
спрашивать каждый раз.
"""
import json
import os
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
tmp = Path(tempfile.mkdtemp(prefix="nade-upd-settings-"))
(tmp / "data").mkdir()
os.environ.update({
    "NADE_SHEET_HOME": str(REPO),
    "NADE_SHEET_DATA_DIR": str(tmp / "data"),
    "NADE_SHEET_DATA": str(tmp / "data" / "lineups.json"),
    "NADE_SHEET_CONFIG": str(tmp / "data" / "config.json"),
    "NADE_SHEET_FAV": str(tmp / "data" / "favorites.json"),
    "NADE_SHEET_CUSTOM": str(tmp / "data" / "custom_lineups.json"),
    "NADE_SHEET_IMG": str(tmp / "data" / "img"),
    "NADE_SHEET_SKIP_SWAY": "1",
    "NADE_SHEET_DEV": "0",
    "NADE_SHEET_NO_AUTOCHECK": "1",
    "TEMP": str(tmp), "TMP": str(tmp),
})
sys.path.insert(0, str(REPO))

import nade_config as ncfg  # noqa: E402
import nade_sheet_app as app  # noqa: E402

fails = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: " + str(extra)))
    if not cond:
        fails.append(name)


def set_studio(**kw):
    cfg = ncfg.load_config()
    cfg["studio"].update(kw)
    ncfg.save_config(cfg)


set_studio(update_backup=True, update_backup_mode="nearby", backup_dir="")
check("backup on, nearby by default", app._backup_plan({}) == (True, "", {}), app._backup_plan({}))

set_studio(update_backup=False)
check("backup switch off means no copy", app._backup_plan({}) == (False, "", {}), app._backup_plan({}))

set_studio(update_backup=True, update_backup_mode="ask")
chosen = str(tmp / "Мои копии")
check("ask mode uses the picked folder",
      app._backup_plan({"backup_dir": chosen}) == (True, chosen, {}),
      app._backup_plan({"backup_dir": chosen}))
check("ask mode without a folder saves next to the app",
      app._backup_plan({}) == (True, "", {}), app._backup_plan({}))

set_studio(update_backup_mode="custom", backup_dir=chosen)
check("custom mode uses the saved folder",
      app._backup_plan({}) == (True, chosen, {}), app._backup_plan({}))
set_studio(update_backup_mode="custom", backup_dir="")
check("custom mode without a folder falls back next to the app",
      app._backup_plan({}) == (True, "", {}), app._backup_plan({}))

# ------------------------------------------------ API настроек и состояние
code, res = app.api_updater_save({"update_backup": False})
st = res.get("state", {})
check("save turns the backup off", code == 200 and st.get("backupSettings", {}).get("enabled") is False, res)
check("config on disk remembers it",
      json.loads((tmp / "data" / "config.json").read_text(encoding="utf-8"))["studio"]["update_backup"] is False, "")

code, res = app.api_updater_save({"update_backup": True, "update_backup_mode": "custom"})
check("save turns it back on with a mode",
      res.get("state", {}).get("backupSettings", {}).get("enabled") is True
      and res.get("state", {}).get("backupSettings", {}).get("mode") == "custom", res)
check("state lists the backup settings",
      {"enabled", "mode", "dir"} <= set(res.get("state", {}).get("backupSettings", {})), res.get("state"))

code, res = app.api_updater_save({"update_backup_mode": "zzz"})
check("unknown mode is not saved",
      res.get("state", {}).get("backupSettings", {}).get("mode") == "nearby", res)

print()
print("RESULT:", "ALL PASS" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
