#!/usr/bin/env python3
"""Единая точка входа: Studio и оверлей одним запуском.

Пользователь нажимает один файл — Studio поднимает локальный сервер и
запускает оверлей дочерним процессом. Когда оверлей выгружен (кнопка в панели
«?»), Studio тоже завершается и не остаётся в памяти.

Служебные режимы (нужны самому приложению и тестам):
    --overlay       только оверлей
    --studio-only   только Studio (без оверлея)
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
import traceback
import urllib.request
from pathlib import Path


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


def mode_for(argv: list[str] | None = None, exe_path: str | None = None) -> str:
    """Режим запуска: combined (по умолчанию), overlay или studio."""
    args = list(sys.argv[1:] if argv is None else argv)
    if "--overlay" in args:
        return "overlay"
    if "--studio-only" in args:
        return "studio"
    stem = Path(exe_path or sys.executable).stem.lower()
    if stem.endswith("overlay"):
        return "overlay"
    if stem.endswith("studio"):
        return "studio"
    return "combined"


def _python() -> str:
    if getattr(sys, "frozen", False):
        return sys.executable
    import nade_config as ncfg
    return ncfg.python_executable()


def _flag(name: str, fallback: int = 0) -> int:
    return int(getattr(subprocess, name, fallback))


def _no_window_flags() -> int:
    if os.name != "nt":
        return 0
    return _flag("CREATE_NO_WINDOW") | _flag("CREATE_NEW_PROCESS_GROUP")


def overlay_command() -> list[str]:
    """Команда запуска оверлея для текущей платформы."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "--overlay"]
    script = "overlay_win.py" if os.name == "nt" else "overlay.py"
    return [_python(), str(_app_dir() / script)]


def spawn_overlay() -> subprocess.Popen | None:
    """Запустить оверлей дочерним процессом (без консоли на Windows)."""
    try:
        env = os.environ.copy()
        env["NADE_SHEET_COMBINED"] = "1"
        return subprocess.Popen(
            overlay_command(), cwd=str(_app_dir()), env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL if os.name == "nt" else None,
            stderr=subprocess.DEVNULL if os.name == "nt" else None,
            creationflags=_no_window_flags(),
        )
    except Exception:  # noqa: BLE001
        _log_startup_error("не удалось запустить оверлей:\n" + traceback.format_exc())
        return None


def _overlay_alive() -> bool:
    try:
        import nade_config as ncfg
        return bool(ncfg.overlay_request({"cmd": "status"}, timeout=0.6).get("ok"))
    except Exception:  # noqa: BLE001
        return False


def _studio_url() -> str:
    """URL работающей Studio, если она уже запущена."""
    try:
        import nade_config as ncfg
        p = ncfg.DATA_DIR / "studio-url.txt"
        url = p.read_text(encoding="utf-8").splitlines()[0].strip() if p.is_file() else ""
        if not url.startswith("http://127.0.0.1:"):
            return ""
        port = url.split("127.0.0.1:", 1)[1].split("/", 1)[0]
        if not port.isdigit():
            return ""
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/api/ping", timeout=0.6) as r:
            return url if r.status == 200 else ""
    except Exception:  # noqa: BLE001
        return ""


def _open_url(url: str) -> None:
    if not url:
        return
    try:
        if os.name == "nt":
            os.startfile(url)  # type: ignore[attr-defined]
            return
    except Exception:  # noqa: BLE001
        pass
    try:
        subprocess.Popen(["xdg-open", url], stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL)
    except Exception:  # noqa: BLE001
        pass


def _wait_overlay_ready(proc: subprocess.Popen | None, seconds: float = 20.0) -> None:
    """Дождаться IPC оверлея — чтобы Studio открылась уже с живой панелью."""
    end = time.time() + seconds
    while time.time() < end:
        if proc is not None and proc.poll() is not None:
            return
        if _overlay_alive():
            return
        time.sleep(0.25)


def run_combined(argv: list[str]) -> int:
    import nade_sheet_app
    import nade_config as ncfg

    # Уже запущено: второй экземпляр просто открывает Студию в браузере.
    url = _studio_url()
    if url:
        _open_url(url)
        return 0

    proc: subprocess.Popen | None = None
    if not _overlay_alive():
        proc = spawn_overlay()
    if proc is not None:
        _wait_overlay_ready(proc)
        if proc.poll() is not None:
            # Оверлей не поднялся (нет сеанса, конфликт сокета): не закрываем
            # Студию молча, даём прочитать причину в журнале.
            _log_startup_error("оверлей завершился при запуске, код " + str(proc.returncode))
            proc = None

    def watch() -> bool:
        if proc is not None:
            return proc.poll() is None
        # Оверлей запущен не нами — проверяем его по IPC раз в 2 секунды.
        now = time.monotonic()
        if now - watch.last < 2.0:  # type: ignore[attr-defined]
            return True
        watch.last = now  # type: ignore[attr-defined]
        return _overlay_alive()
    watch.last = 0.0  # type: ignore[attr-defined]

    if proc is None and not _overlay_alive():
        # Оверлея нет — Студия работает сама; выходить вместе не с чем.
        watch = None  # type: ignore[assignment]

    env_backup = os.environ.get("NADE_SHEET_COMBINED")
    os.environ["NADE_SHEET_COMBINED"] = "1"
    try:
        code = int(nade_sheet_app.main(argv, watch=watch) or 0)
    finally:
        if env_backup is None:
            os.environ.pop("NADE_SHEET_COMBINED", None)
        else:
            os.environ["NADE_SHEET_COMBINED"] = env_backup
        # Studio закрылась раньше оверлея — гасим и его, иначе он останется
        # висеть без управления.
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                proc.wait(timeout=6)
            except Exception:  # noqa: BLE001
                try:
                    proc.kill()
                except Exception:  # noqa: BLE001
                    pass
        # Файл с URL больше не нужен: Studio остановлена.
        try:
            p = ncfg.DATA_DIR / "studio-url.txt"
            if p.is_file():
                p.unlink()
        except Exception:  # noqa: BLE001
            pass
    return code


def _selftest() -> int:
    """Быстрая проверка сборки: модули импортируются, база и радары на месте."""
    import json
    import nade_config as ncfg
    import nade_sheet_app  # noqa: F401
    import updater  # noqa: F401
    radars = 0
    try:
        idx = ncfg.DATA_DIR / "radars" / "index.json"
        radars = len(json.loads(idx.read_text(encoding="utf-8")).get("maps") or {})
    except Exception:  # noqa: BLE001
        radars = 0
    lineups = ncfg.DATA_DIR / "lineups.json"
    if not lineups.is_file() or lineups.stat().st_size < 1000:
        print("selftest failed: нет базы раскидок")
        return 1
    if os.name == "nt":
        import overlay_win  # noqa: F401
    else:
        # GTK-оверлею нужны GTK3 + GtkLayerShell; на сервере без Sway их может
        # не быть — это не ошибка установки, поэтому только предупреждение.
        try:
            import overlay  # noqa: F401
        except Exception as e:  # noqa: BLE001
            if not (_app_dir() / "overlay.py").is_file():
                print("selftest failed: нет overlay.py")
                return 1
            print(f"selftest warning: GTK-оверлей недоступен: {str(e)[:120]}")
    print(f"selftest ok version={ncfg.APP_VERSION} radars={radars}")
    return 0


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    if "--version" in args:
        import nade_config as ncfg
        print(f"CS2 Nade Sheet {ncfg.APP_VERSION}")
        return 0
    if "--selftest" in args:
        return _selftest()
    mode = mode_for(args)
    try:
        if mode == "overlay":
            if os.name == "nt":
                import overlay_win
                return int(overlay_win.main() or 0)
            import overlay
            return int(overlay.main() or 0)
        if mode == "combined":
            passthrough = [a for a in args if a not in ("--overlay", "--studio-only")]
            return run_combined(passthrough)
        import nade_sheet_app
        return int(nade_sheet_app.main(args) or 0)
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
