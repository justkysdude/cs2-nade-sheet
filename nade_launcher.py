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
import traceback
from pathlib import Path


def mode_for(exe_path: str | None = None) -> str:
    """Режим запуска по имени .exe: «overlay» или «studio»."""
    stem = Path(exe_path or sys.executable).stem.lower()
    return "overlay" if "overlay" in stem else "studio"


def _app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def _log_startup_error(text: str) -> None:
    """Пишем ошибку рядом с .exe: у windowed-сборки нет консоли."""
    try:
        p = _app_dir() / "startup-error.log"
        with p.open("a", encoding="utf-8") as fh:
            fh.write(text.rstrip() + "\n\n")
    except Exception:  # noqa: BLE001
        pass


def _message_box(title: str, text: str) -> None:
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(None, str(text)[:4000], str(title)[:120], 0x10)
    except Exception:  # noqa: BLE001
        pass


def main() -> int:
    try:
        if mode_for() == "overlay":
            import overlay_win
            return int(overlay_win.main() or 0)
        import nade_sheet_app
        return int(nade_sheet_app.main() or 0)
    except Exception:  # noqa: BLE001
        tb = traceback.format_exc()
        _log_startup_error(tb)
        last = tb.strip().splitlines()[-1][:300] if tb.strip() else "неизвестная ошибка"
        _message_box(
            "CS2 Nade Sheet — ошибка запуска",
            last + "\n\nПодробности в файле startup-error.log рядом с приложением.",
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
