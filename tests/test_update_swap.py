"""Замена папки при обновлении Windows-сборки: новая папка с настройками, бэкап, метка перезапуска.

Проверяем то, что видит пользователь: после обновления рядом лежит целая
прошлая версия (или её нет, если бэкап выключен), настройки/избранное/свои
раскидки на месте, открытая вкладка Studio перезагружается сама.
"""
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

import updater  # noqa: E402

fails = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: " + str(extra)))
    if not cond:
        fails.append(name)


tmp = Path(tempfile.mkdtemp(prefix="nade-swap-test-"))

# ------------------------------------------------------------ установка
target = tmp / "app" / "CS2NadeSheet"
(target / "data" / "img").mkdir(parents=True)
(target / "data" / "updater").mkdir()
(target / "VERSION").write_text("2.10.2\n", encoding="utf-8")
(target / "nade_sheet_app.py").write_text("# old app\n", encoding="utf-8")
(target / "data" / "config.json").write_text('{"studio": {"lang": "en", "thumb": 432}}\n', encoding="utf-8")
(target / "data" / "favorites.json").write_text('["nade_1"]\n', encoding="utf-8")
(target / "data" / "custom_lineups.json").write_text('{"lineups": [{"id": "c1"}]}\n', encoding="utf-8")
(target / "data" / "update_state.json").write_text('{"toVersion": "2.10.2"}\n', encoding="utf-8")
(target / "data" / "img" / "custom_abc.jpg").write_bytes(b"my-photo")
(target / "data" / "img" / "community_dead.jpg").write_bytes(b"x" * 16)
(target / "data" / "studio-url.txt").write_text("http://127.0.0.1:8765/?token=old\n", encoding="utf-8")
(target / "data" / "updater" / "apply.log").write_text("old\n", encoding="utf-8")
(target / "nade-sheet-update.log").write_text("old\n", encoding="utf-8")

stage = tmp / "stage"
(stage / "data" / "img").mkdir(parents=True)
(stage / "VERSION").write_text("2.10.3\n", encoding="utf-8")
(stage / "nade_sheet_app.py").write_text("# new app\n", encoding="utf-8")
(stage / "data" / "lineups.json").write_text('{"lineups": [{"id": "new"}]}\n', encoding="utf-8")
(stage / "data" / "img" / "community_dead.jpg").write_bytes(b"y" * 16)

new_dir = updater.prepare_swap_dir(stage, target)
check("new folder sits next to the old one",
      new_dir.parent == target.parent and new_dir.name.startswith(".nade-sheet-update-"), new_dir)
check("new folder has the new version",
      (new_dir / "VERSION").read_text(encoding="utf-8").strip() == "2.10.3", "")
check("new folder has the new database",
      (new_dir / "data" / "lineups.json").read_text(encoding="utf-8") == '{"lineups": [{"id": "new"}]}\n', "")
check("new folder refreshes the base images",
      (new_dir / "data" / "img" / "community_dead.jpg").read_bytes() == b"y" * 16, "")
check("new folder keeps user settings",
      "en" in (new_dir / "data" / "config.json").read_text(encoding="utf-8")
      and (new_dir / "data" / "favorites.json").read_text(encoding="utf-8").strip() == '["nade_1"]'
      and (new_dir / "data" / "custom_lineups.json").read_text(encoding="utf-8").strip()
      == '{"lineups": [{"id": "c1"}]}', "")
check("new folder keeps custom photos",
      (new_dir / "data" / "img" / "custom_abc.jpg").read_bytes() == b"my-photo", "")
check("new folder keeps the update state",
      (new_dir / "data" / "update_state.json").is_file(), "")
check("new folder does not drag the updater folder",
      not (new_dir / "data" / "updater").exists(), "")
check("new folder does not drag the old session link",
      not (new_dir / "data" / "studio-url.txt").exists(), "")
check("new folder does not drag old logs",
      not (new_dir / "nade-sheet-update.log").exists(), "")

# ------------------------------------------------------------ папка копии
near = updater._backup_path_for(target, None)
check("backup next to the app has version and stamp",
      near.parent == target.parent
      and near.name.startswith("CS2NadeSheet.backup-2.10.2-")
      and near.name.endswith("-before-update"), near.name)
custom_root = tmp / "Мои копии"
far = updater._backup_path_for(target, custom_root)
check("backup goes to the chosen folder", far.parent == custom_root.resolve(), far)
far.mkdir()
far2 = updater._backup_path_for(target, custom_root)
check("second backup in the same second gets its own name", far2 != far, (far, far2))

# ------------------------------------------------------------ метка перезапуска
marker = updater.write_restart_marker(target, "tok-123", 8791)
check("restart marker written", marker is not None and marker.is_file(), marker)
info = updater.read_restart_marker(target)
check("restart marker keeps token and port", info.get("token") == "tok-123" and info.get("port") == 8791, info)
taken = updater.take_restart_marker(target)
check("restart marker is one-shot", taken.get("port") == 8791 and not marker.exists(), taken)
check("missing marker is empty", updater.read_restart_marker(target) == {})
updater.write_restart_marker(target, "tok-old", 8791)
raw = json.loads(marker.read_text(encoding="utf-8"))
raw["createdAt"] = time.time() - 3600
marker.write_text(json.dumps(raw), encoding="utf-8")
check("stale marker is ignored", updater.read_restart_marker(target) == {}, raw)
marker.write_text(json.dumps({"token": "", "port": 8791}), encoding="utf-8")
check("marker without a token is ignored", updater.read_restart_marker(target) == {})
marker.unlink()

# ------------------------------------------------------- применённое обновление
updater.write_update_state(new_dir, {"pending": True, "toVersion": "2.10.3", "fromVersion": "2.10.2"})
done = updater.finalize_update_state(new_dir)
check("pending update is marked applied", done.get("pending") is False and bool(done.get("appliedAt")), done)
other = tmp / "other"
(other / "data").mkdir(parents=True)
(other / "VERSION").write_text("2.9.0\n", encoding="utf-8")
updater.write_update_state(other, {"pending": True, "toVersion": "2.10.3"})
check("pending update for another version stays",
      updater.finalize_update_state(other).get("pending") is True, "")

# ------------------------------------------------------------ уборка мусора
old_upd = target.parent / ".nade-sheet-update-CS2NadeSheet-20200101-000000"
old_old = target.parent / ".nade-sheet-old-CS2NadeSheet-20200101-000000"
fresh = target.parent / ".nade-sheet-update-CS2NadeSheet-fresh"
for p in (old_upd, old_old, fresh):
    p.mkdir()
stamp = time.time() - 7200
for p in (old_upd, old_old):
    os.utime(p, (stamp, stamp))
removed = updater.cleanup_update_leftovers(target)
check("cleanup removes old update leftovers",
      str(old_upd.resolve()) in removed and str(old_old.resolve()) in removed, removed)
check("cleanup leaves a fresh update folder", fresh.is_dir(), "")
check("cleanup explains what it removed", all(isinstance(x, str) for x in removed), removed)

# ------------------------------------------- переход с 2.10.2 (без метки)
# Прошлая версия метку не писала, но оставила ссылку сессии. Новая Studio
# должна подняться на том же порту и с тем же токеном — вкладка перезагрузится.
legacy = tmp / "legacy"
(legacy / "data").mkdir(parents=True)
(legacy / "VERSION").write_text("2.10.3\n", encoding="utf-8")


def legacy_state(**kw):
    info = {"updatedAt": time.strftime("%Y-%m-%dT%H:%M:%S"),
            "toVersion": "2.10.3"}
    info.update(kw)
    updater.write_update_state(legacy, info)
    (legacy / "data" / "studio-url.txt").write_text(
        "http://127.0.0.1:8807/?token=old-token\n", encoding="utf-8")


legacy_state()
check("old update gives back its port and token",
      updater.previous_session_url(legacy) == (8807, "old-token"),
      updater.previous_session_url(legacy))
updater.finalize_update_state(legacy)
check("applied update is not treated as fresh",
      updater.read_update_state(legacy).get("appliedAt")
      and updater.previous_session_url(legacy) == (0, ""),
      updater.read_update_state(legacy))
legacy_state(updatedAt=time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(time.time() - 7200)))
check("old update from two hours ago does not hijack the port",
      updater.previous_session_url(legacy) == (0, ""), "")
legacy_state(toVersion="2.10.2")
check("old update for another version is ignored",
      updater.previous_session_url(legacy) == (0, ""), "")
legacy_state()
(legacy / "data" / "studio-url.txt").write_text("http://example.com:8807/?token=x\n", encoding="utf-8")
check("foreign link is ignored", updater.previous_session_url(legacy) == (0, ""), "")
legacy_state()
(legacy / "data" / "studio-url.txt").write_text("http://127.0.0.1:8807/\n", encoding="utf-8")
check("link without a token is ignored", updater.previous_session_url(legacy) == (0, ""), "")

# Живой запуск: Studio сама поднимается на порту прошлой версии.
legacy_state()
(legacy / "data" / "lineups.json").write_text('{"lineups": []}\n', encoding="utf-8")
env = dict(os.environ, NADE_SHEET_HOME=str(legacy), NADE_SHEET_DATA_DIR=str(legacy / "data"),
           NADE_SHEET_DATA=str(legacy / "data" / "lineups.json"),
           NADE_SHEET_CONFIG=str(legacy / "data" / "config.json"),
           NADE_SHEET_FAV=str(legacy / "data" / "favorites.json"),
           NADE_SHEET_CUSTOM=str(legacy / "data" / "custom_lineups.json"),
           NADE_SHEET_IMG=str(legacy / "data" / "img"),
           NADE_SHEET_SKIP_SWAY="1", NADE_SHEET_DEV="0",
           NADE_SHEET_NO_AUTOCHECK="1", NADE_SHEET_NO_DIALOG="1",
           TEMP=str(tmp), TMP=str(tmp))
env.pop("XDG_RUNTIME_DIR", None)
proc = subprocess.Popen([sys.executable, str(REPO / "nade_sheet_app.py"), "--headless",
                         "--port", "8807"], cwd=str(REPO), env=env,
                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
url_line = ""
state_after = {}
deadline = time.time() + 20
try:
    while time.time() < deadline:
        line = proc.stdout.readline()
        if not line:
            break
        if line.startswith("STUDIO_URL="):
            url_line = line.strip().split("=", 1)[1]
            break
    deadline = time.time() + 10
    while time.time() < deadline:
        state_after = updater.read_update_state(legacy)
        if state_after.get("appliedAt"):
            break
        time.sleep(0.2)
finally:
    proc.terminate()
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        proc.kill()
check("updated app reuses the old port and token",
      url_line == "http://127.0.0.1:8807/?token=old-token", url_line)
check("updated app marks the update applied",
      bool(state_after.get("appliedAt")), state_after)

print()
print("RESULT:", "ALL PASS" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
