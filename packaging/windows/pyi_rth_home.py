# Runtime-hook PyInstaller: пользовательские данные и база лежат рядом с .exe,
# а не во временной папке _MEIPASS.
import os
import sys

if getattr(sys, "frozen", False):
    os.environ.setdefault("NADE_SHEET_HOME", os.path.dirname(os.path.abspath(sys.executable)))
