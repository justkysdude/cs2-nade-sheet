"""«Выгрузить оверлей» закрывает Studio и на Linux, даже без лаунчера.

Раньше Studio, запущенная напрямую (`nade_sheet_app.py --no-browser`, `run.sh
studio`, перезапуск после обновления), жила своей жизнью: оверлей выгружался,
а сайт оставался висеть — и оверлей можно было поднять заново, хотя панели уже
нет. Теперь Studio сама следит за оверлеем по IPC и завершается вместе с ним.

Тест поднимает настоящую Studio в изолированном XDG_RUNTIME_DIR и подменяет
оверлей Unix-сокетом, который отвечает на `status`. Живые процессы пользователя
не затрагиваются.
"""
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
fails = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: " + str(extra)))
    if not cond:
        fails.append(name)


def skip(reason):
    print("SKIP:", reason)
    print("RESULT: SKIPPED")
    sys.exit(0)


if os.name == "nt":
    skip("Linux-only: проверяет Unix-сокет оверлея")

tmp = Path(tempfile.mkdtemp(prefix="nade-studio-watch-"))
data = tmp / "data"
data.mkdir()
shutil.copy(REPO / "data" / "lineups.json", data / "lineups.json")
rt = tmp / "run"
rt.mkdir()
sock_path = rt / "cs2-nade-sheet.sock"
procs = []


class FakeOverlay(threading.Thread):
    """Отвечает как оверлей: `{"ok": true}` на любой запрос."""

    def __init__(self):
        super().__init__(daemon=True)
        self.srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        self.srv.bind(str(sock_path))
        self.srv.listen(8)
        self.srv.settimeout(0.3)
        self.stopped = False
        self.requests = 0

    def run(self):
        while not self.stopped:
            try:
                conn, _ = self.srv.accept()
            except socket.timeout:
                continue
            except OSError:
                break
            try:
                conn.settimeout(0.5)
                try:
                    conn.recv(65536)
                except OSError:
                    pass
                self.requests += 1
                conn.sendall(b'{"ok": true, "running": true}\n')
            except OSError:
                pass
            finally:
                try:
                    conn.close()
                except OSError:
                    pass

    def stop(self):
        self.stopped = True
        try:
            self.srv.close()
        except OSError:
            pass
        try:
            sock_path.unlink()
        except OSError:
            pass


def studio_env():
    env = dict(os.environ)
    env.update({
        "NADE_SHEET_HOME": str(REPO),
        "NADE_SHEET_DATA_DIR": str(data),
        "NADE_SHEET_DATA": str(data / "lineups.json"),
        "NADE_SHEET_CONFIG": str(data / "config.json"),
        "NADE_SHEET_FAV": str(data / "favorites.json"),
        "NADE_SHEET_CUSTOM": str(data / "custom_lineups.json"),
        "NADE_SHEET_IMG": str(data / "img"),
        "XDG_RUNTIME_DIR": str(rt),
        "NADE_SHEET_SKIP_SWAY": "1",
        "NADE_SHEET_NO_AUTOCHECK": "1",
        "NADE_SHEET_COMBINED": "",
        "PYTHONUNBUFFERED": "1",
    })
    return env


def start_studio():
    p = subprocess.Popen(
        [sys.executable, str(REPO / "nade_sheet_app.py"), "--no-browser",
         "--port", "0", "--token", "test-token"],
        cwd=str(REPO), env=studio_env(), stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT, text=True)
    procs.append(p)
    return p


def wait_url(p, timeout=25.0):
    """Дождаться строки STUDIO_URL и вернуть порт."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        line = p.stdout.readline()
        if not line:
            if p.poll() is not None:
                return None
            time.sleep(0.05)
            continue
        if "STUDIO_URL=" in line:
            url = line.strip().split("STUDIO_URL=", 1)[1]
            try:
                return int(url.split(":", 2)[2].split("/", 1)[0])
            except (IndexError, ValueError):
                return None
    return None


def alive(p):
    return p.poll() is None


# --- 1. Оверлей был жив, потом его выгрузили: Studio должна закрыться
fake = FakeOverlay()
fake.start()
p = start_studio()
port = wait_url(p)
check("Studio запустилась", port is not None and alive(p), f"port={port}")
# Дать сторожу увидеть живой оверлей (первый опрос — сразу при старте).
time.sleep(2.5)
check("Studio работает, пока оверлей жив", alive(p))
check("Studio опрашивала оверлей", fake.requests >= 1, str(fake.requests))

fake.stop()
t0 = time.time()
exited = False
while time.time() - t0 < 25.0:
    if not alive(p):
        exited = True
        break
    time.sleep(0.25)
took = time.time() - t0
check("после выгрузки оверлея Studio завершилась", exited,
      f"alive after {took:.1f}s, rc={p.poll()}")
if exited:
    try:
        rc = p.wait(timeout=5)
    except subprocess.TimeoutExpired:
        rc = None
    check("Studio вышла без ошибки", rc == 0, str(rc))
    check("Studio закрылась быстро (без зависания)", took < 15.0, f"{took:.1f}s")

# --- 2. Studio без оверлея (отдельный запуск) не должна закрываться сама
p2 = start_studio()
port2 = wait_url(p2)
check("Studio без оверлея запустилась", port2 is not None and alive(p2), f"port={port2}")
time.sleep(8.0)
check("Studio без оверлея продолжает работать", alive(p2), f"rc={p2.poll()}")

print()
print("RESULT:", "ALL PASS" if not fails else f"FAILED: {fails}")
for pr in procs:
    if pr.poll() is None:
        try:
            pr.terminate()
            pr.wait(timeout=5)
        except Exception:  # noqa: BLE001
            try:
                pr.kill()
            except Exception:  # noqa: BLE001
                pass
shutil.rmtree(tmp, ignore_errors=True)
sys.exit(1 if fails else 0)
