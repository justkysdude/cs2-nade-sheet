#!/usr/bin/env python3
"""Единая точка входа Windows-сборки: Studio или оверлей.

PyInstaller собирает один onedir-пакет, а рядом кладутся три имени .exe:
    CS2NadeSheet.exe          — Studio (по умолчанию)
    CS2NadeSheetStudio.exe    — Studio
    CS2NadeSheetOverlay.exe   — оверлей

Так оба приложения делят один runtime и запускаются за 1–2 секунды, без
распаковки onefile-архива во временную папку (это и было главной причиной
долгого/нестабильного первого запуска на Windows).
"""
from __future__ import annotations

import sys
from pathlib import Path


def mode_for(exe_path: str | None = None) -> str:
    """Режим запуска по имени .exe: «overlay» или «studio»."""
    stem = Path(exe_path or sys.executable).stem.lower()
    return "overlay" if "overlay" in stem else "studio"


def main() -> int:
    if mode_for() == "overlay":
        import overlay_win
        return int(overlay_win.main() or 0)
    import nade_sheet_app
    return int(nade_sheet_app.main() or 0)


if __name__ == "__main__":
    raise SystemExit(main())
