"""Проверка единого Windows-лаунчера: режим по имени .exe и импорт модулей."""
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
os.environ.setdefault("NADE_SHEET_HOME", str(REPO))
os.environ.setdefault("NADE_SHEET_SKIP_SWAY", "1")
sys.path.insert(0, str(REPO))

import nade_launcher as L  # noqa: E402

fails = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: " + str(extra)))
    if not cond:
        fails.append(name)


check("studio exe", L.mode_for(r"C:\Games\CS2NadeSheetStudio.exe") == "studio")
check("overlay exe", L.mode_for(r"C:\Games\CS2NadeSheetOverlay.exe") == "overlay")
check("default exe -> studio", L.mode_for(r"C:\Games\CS2NadeSheet.exe") == "studio")
check("case-insensitive", L.mode_for("/tmp/CS2NadeSheetOVERLAY.exe") == "overlay")
check("launcher imports app modules", callable(L.main))

# --- падение при импорте/запуске не должно быть «молчаливым»: лог + код 1
import tempfile
import types

_tmp = tempfile.TemporaryDirectory()
L._app_dir = lambda: Path(_tmp.name)
L._log_startup_error("Traceback: boom")
_log = (Path(_tmp.name) / "startup-error.log").read_text(encoding="utf-8")
check("launcher writes startup-error.log", "boom" in _log, _log)

_fake = types.ModuleType("overlay_win")


def _boom():
    raise RuntimeError("overlay boom")


_fake.main = _boom
sys.modules["overlay_win"] = _fake
L.mode_for = lambda *_a: "overlay"
_shown: list[str] = []
L._message_box = lambda title, text: _shown.append(str(text))
check("launcher returns 1 on crash", L.main() == 1)
_log = (Path(_tmp.name) / "startup-error.log").read_text(encoding="utf-8")
check("launcher logs the crash", "overlay boom" in _log, _log)
check("launcher shows a message box", any("overlay boom" in t for t in _shown), _shown)
_tmp.cleanup()

print()
print("RESULT:", "ALL PASS" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
