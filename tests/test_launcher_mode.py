"""Проверка единого лаунчера: режимы запуска, команды и громкий отказ при сбое."""
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
os.environ.setdefault("NADE_SHEET_HOME", str(REPO))
os.environ.setdefault("NADE_SHEET_SKIP_SWAY", "1")
os.environ.setdefault("NADE_SHEET_NO_AUTOCHECK", "1")
sys.path.insert(0, str(REPO))

import nade_launcher as L  # noqa: E402

fails = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: " + str(extra)))
    if not cond:
        fails.append(name)


check("one exe -> combined", L.mode_for([], r"C:\Games\CS2NadeSheet.exe") == "combined")
check("--overlay", L.mode_for(["--overlay"]) == "overlay")
check("--studio-only", L.mode_for(["--studio-only"]) == "studio")
check("legacy studio exe", L.mode_for([], r"C:\Games\CS2NadeSheetStudio.exe") == "studio")
check("legacy overlay exe", L.mode_for([], "/tmp/CS2NadeSheetOVERLAY.exe") == "overlay")
check("case-insensitive", L.mode_for([], "/tmp/CS2NadeSheetOverlay.exe") == "overlay")
check("launcher imports app modules", callable(L.main))

# --- оверлей запускается флагом --overlay (в сборке — тот же exe) ---
_saved_frozen = getattr(sys, "frozen", False)
try:
    sys.frozen = True  # type: ignore[attr-defined]
    cmd = L.overlay_command()
finally:
    if _saved_frozen:
        sys.frozen = True  # type: ignore[attr-defined]
    else:
        del sys.frozen  # type: ignore[attr-defined]
check("frozen overlay command reuses exe with --overlay",
      cmd[0] == sys.executable and cmd[1:] == ["--overlay"], cmd)
check("source overlay command uses overlay script",
      any(str(x).endswith("overlay_win.py") or str(x).endswith("overlay.py") for x in L.overlay_command()),
      L.overlay_command())

# --- --version и --selftest отвечают до запуска окна ---
import io
import contextlib

buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    code = L.main(["--version"])
check("--version exits 0", code == 0 and buf.getvalue().strip(), (code, buf.getvalue()))
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    code = L.main(["--selftest"])
check("--selftest checks data and modules", code == 0 and "selftest ok" in buf.getvalue(), (code, buf.getvalue()))

# --- падение при импорте/запуске не должно быть «молчаливым»: лог + код 1
import tempfile
import types

_tmp = tempfile.TemporaryDirectory()
L._app_dir = lambda: Path(_tmp.name)
L._log_startup_error("Traceback: boom")
_log = (Path(_tmp.name) / "startup-error.log").read_text(encoding="utf-8")
check("launcher writes startup-error.log", "boom" in _log, _log)

# Подменяем ровно тот модуль, который лаунчер импортирует на этой платформе:
# настоящий оверлей в тесте трогать нельзя (он может быть запущен).
_overlay_mod = "overlay_win" if os.name == "nt" else "overlay"
_fake = types.ModuleType(_overlay_mod)


def _boom():
    raise RuntimeError("overlay boom")


_fake.main = _boom
sys.modules[_overlay_mod] = _fake
L.mode_for = lambda *_a, **_k: "overlay"
_shown: list[str] = []
L._message_box = lambda title, text: _shown.append(str(text))
check("launcher returns 1 on crash", L.main() == 1)
_log = (Path(_tmp.name) / "startup-error.log").read_text(encoding="utf-8")
check("launcher logs the crash", "overlay boom" in _log, _log)
check("launcher shows a message box", any("overlay boom" in t for t in _shown), _shown)

# --- второй запуск открывает уже работающую Studio, а не второй сервер ---
opened: list[str] = []
L._studio_url = lambda: "http://127.0.0.1:8765/?token=abc"
L._open_url = lambda u: opened.append(u)
check("second launch reuses running studio", L.run_combined([]) == 0 and opened
      and opened[0].startswith("http://127.0.0.1:"), opened)
_tmp.cleanup()

print()
print("RESULT:", "ALL PASS" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
