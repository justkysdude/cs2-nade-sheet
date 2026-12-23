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
check("helper waits for our pid",
      "GetProcessById(4242).WaitForExit(" in text and 'tasklist /FI "PID eq 4242"' not in text,
      text[:400])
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

# ------------------- замена папки (Windows-обновление 2.10.3+) -------------------
# Старая папка не копируется поверх работающей установки, а меняется местами
# с новой: помощник лежит в %TEMP%, окно консоли скрыто, ожидание — по PID.
saved_tmp = tempfile.tempdir
tempfile.tempdir = str(tmp / "tempdir")
(tmp / "tempdir").mkdir(exist_ok=True)
updater._IS_WIN = True
try:
    newdir = tmp / ".nade-sheet-update-CS2NadeSheet-20260101-000000"
    newdir.mkdir()
    (newdir / "CS2NadeSheet.exe").write_bytes(b"exe")
    backup_dest = tmp / "Мои копии" / "CS2NadeSheet.backup-2.10.2-20260101-000000-before-update"
    swap, swap_env = updater._write_swap_helper(target, newdir, backup_dest,
                                               "CS2NadeSheet.exe", wait_pid=9836)
    swap_text = swap.read_bytes().decode("ascii")
    swap_nobackup, nb_env = updater._write_swap_helper(target, newdir, None, "CS2NadeSheet.exe")
    nb_text = swap_nobackup.read_bytes().decode("ascii")
finally:
    tempfile.tempdir = saved_tmp
    updater._IS_WIN = saved_win

check("swap helper lives in the temp folder",
      swap.resolve().parent.name == "tempdir" and swap.suffix == ".cmd", swap)
check("swap helper waits for our pid via powershell",
      "GetProcessById(9836).WaitForExit(" in swap_text, swap_text[:900])
check("swap helper waits for the exe image name",
      'tasklist /FI "IMAGENAME eq CS2NadeSheet.exe" /NH' in swap_text, swap_text[:900])
check("swap helper moves the old folder away",
      'move "%TARGET%" "%BACKUP%"' in swap_text, swap_text)
check("swap helper moves the new folder into place",
      'move "%NEW%" "%TARGET%"' in swap_text, swap_text)
check("swap helper creates the backup parent, not the backup itself",
      'md "%BACKUPPARENT%"' in swap_text and 'md "%BACKUP%"' not in swap_text, swap_text)
check("swap helper restores the old folder if the move fails",
      ":restore" in swap_text and 'if exist "%BACKUP%" move "%BACKUP%" "%TARGET%"' in swap_text, swap_text)
check("swap helper restarts the new exe with its folder",
      'start "" /D "%TARGET%" "%TARGET%\\CS2NadeSheet.exe"' in swap_text, swap_text[-500:])
check("swap helper re-checks the new version after restart",
      "did not start, restoring" in swap_text, swap_text[-700:])
check("swap helper waits with ping (timeout needs a console)",
      "ping -n" in swap_text and "timeout /t" not in swap_text, swap_text)
check("swap helper deletes itself", '(goto) 2>nul & del "%~f0"' in swap_text, swap_text[-80:])
check("swap helper passes paths through env (ASCII batch)",
      "Мои копии" in swap_env.get("NS_BACKUP", "")
      and "CS2NadeSheet.backup-2.10.2-20260101-000000-before-update" in swap_env.get("NS_BACKUP", "")
      and swap_env.get("NS_TARGET") == str(target.resolve())
      and swap_env.get("NS_NEW") == str(newdir.resolve()), swap_env)
check("swap helper keeps the batch plain ASCII",
      all(ord(ch) < 128 for ch in swap_text) and 'set "TARGET=%NS_TARGET%"' in swap_text,
      swap_text[:400])
check("swap helper writes CRLF", "\r\n" in swap_text, repr(swap_text[:80]))
check("swap helper without a backup stashes the old folder",
      'set "BACKUP="' in nb_text and 'move "%TARGET%" "%SAVED%"' in nb_text, nb_text)
check("swap helper without a backup has no backup env",
      "NS_BACKUP" not in nb_env, nb_env)

# --- спрятанная консоль: CREATE_NO_WINDOW вместо DETACHED_PROCESS ---
_flags: dict = {}
_saved_name = updater.os.name
_saved_popen = updater.subprocess.Popen


class _FakePopen:
    def __init__(self, cmd, **kw):
        _flags.update(kw)
        _flags["cmd"] = list(cmd)


updater.os.name = "nt"
updater.subprocess.Popen = _FakePopen
try:
    updater._spawn_detached(["cmd.exe", "/c", "helper.cmd"])
finally:
    updater.os.name = _saved_name
    updater.subprocess.Popen = _saved_popen
check("helper runs without a visible console",
      bool(_flags.get("creationflags", 0) & 0x08000000)
      and not (_flags.get("creationflags", 0) & 0x00000008), _flags)
check("helper is detached from input/output",
      _flags.get("stdin") is not None and _flags.get("stdout") is not None, _flags)

print()
print("RESULT:", "ALL PASS" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
