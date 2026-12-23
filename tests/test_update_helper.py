"""Проверка помощника обновления .exe-сборки: ожидание выхода, замена файлов, перезапуск."""
import os
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))

import updater  # noqa: E402

fails = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: " + str(extra)))
    if not cond:
        fails.append(name)


tmp = Path(tempfile.mkdtemp(prefix="nade-helper-test-"))
target = tmp / "CS2NadeSheet"
target.mkdir()
stage = target / "data" / "updater" / "stage-20260101-000000"
stage.mkdir(parents=True)
(stage / "VERSION").write_text("2.7.0\n", encoding="utf-8")

if not updater._IS_WIN:
    try:
        updater._write_apply_helper(target, stage, "CS2NadeSheet.exe")
        check("helper refused outside Windows", False, "ожидалась ошибка")
    except RuntimeError as e:
        check("helper refused outside Windows", "Windows" in str(e), e)

saved_win = updater._IS_WIN
updater._IS_WIN = True
try:
    helper = updater._write_apply_helper(target, stage, "CS2NadeSheet.exe", wait_pid=4242)
    text = helper.read_bytes().decode("ascii")
finally:
    updater._IS_WIN = saved_win

check("helper is a cmd file", helper.suffix == ".cmd" and helper.parent.name == "updater", helper)
check("helper waits for our pid", 'tasklist /FI "PID eq 4242"' in text, text[:400])
check("helper waits for leftover exe image", 'IMAGENAME eq CS2NadeSheet.exe' in text, text[:400])
check("helper copies staged files over target",
      'robocopy "%STAGE%" "%TARGET%" /E /IS /IT' in text, text[-600:])
check("helper removes legacy exe names",
      'CS2NadeSheetStudio.exe' in text and 'CS2NadeSheetOverlay.exe' in text, text[-600:])
check("helper restarts the new exe", 'start "" "%TARGET%\\CS2NadeSheet.exe"' in text, text[-300:])
check("helper deletes itself", '(goto) 2>nul & del "%~f0"' in text, text[-100:])
check("helper writes a log", 'apply.log' in text, text[:400])
check("helper uses CRLF", "\r\n" in text, repr(text[:80]))

# --- откат .exe-сборки: копирует копию поверх установки и не удаляет её ---
backup = target / "data" / "updater" / "backups" / "20260101-000000"
backup.mkdir(parents=True)
(backup / "VERSION").write_text("2.6.1\n", encoding="utf-8")
(target / "VERSION").write_text("2.7.0\n", encoding="utf-8")
_spawned: list[list[str]] = []
_saved_spawn = updater._spawn_detached
updater._spawn_detached = lambda cmd: _spawned.append(list(cmd))
updater._IS_WIN = True
try:
    res = updater.perform_rollback_deferred(backup, target, "CS2NadeSheet.exe", wait_pid=777)
finally:
    updater._IS_WIN = saved_win
    updater._spawn_detached = _saved_spawn
rollback_cmd = Path(res.get("helper", ""))
rb_text = rollback_cmd.read_bytes().decode("ascii") if rollback_cmd.is_file() else ""
check("deferred rollback is pending", bool(res.get("ok") and res.get("pending")), res)
check("deferred rollback reports versions", res.get("fromVersion") == "2.7.0"
      and res.get("toVersion") == "2.6.1", res)
check("deferred rollback starts helper", bool(_spawned and _spawned[0][:2] == ["cmd.exe", "/c"]), _spawned)
check("rollback helper keeps the backup", 'rd /s /q "%STAGE%"' not in rb_text, rb_text[-400:])
check("rollback helper still copies and restarts",
      'robocopy "%STAGE%" "%TARGET%"' in rb_text and 'start "" "%TARGET%\\CS2NadeSheet.exe"' in rb_text,
      rb_text[-400:])
check("rollback recorded in update state", res.get("state", {}).get("rollback") is True, res.get("state"))

print()
print("RESULT:", "ALL PASS" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
