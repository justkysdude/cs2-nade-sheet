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

print()
print("RESULT:", "ALL PASS" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
