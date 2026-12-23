"""Studio закрывается вместе с оверлеем, даже если запущена не лаунчером.

Раньше «Выгрузить оверлей» закрывал Studio только в едином режиме (лаунчер
следил за дочерним процессом). После перезапуска обновлением или при
`run.sh studio` Studio оставалась висеть, и оверлей можно было запустить
заново. Теперь Studio сама следит за оверлеем по IPC.
"""
import os
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
os.environ.setdefault("NADE_SHEET_HOME", str(REPO))
os.environ.setdefault("NADE_SHEET_SKIP_SWAY", "1")
os.environ.setdefault("NADE_SHEET_NO_AUTOCHECK", "1")
sys.path.insert(0, str(REPO))

import nade_sheet_app as app  # noqa: E402

fails = []


def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: " + str(extra)))
    if not cond:
        fails.append(name)


class Clock:
    def __init__(self, t=100.0):
        self.t = float(t)

    def __call__(self):
        return self.t

    def tick(self, dt=1.0):
        self.t += dt


def make(clock, alive, **kw):
    return app.OverlayWatch(alive=lambda: alive["v"], clock=clock, **kw)


# --- Studio запущена отдельно, оверлея не было: не выходим
clock = Clock()
alive = {"v": False}
watch = make(clock, alive)
for _ in range(12):
    clock.tick()
    if not watch():
        break
check("Studio без оверлея продолжает работать", watch() is True and not watch.armed,
      str((watch.armed, watch.missing_since)))

# --- оверлей был жив, потом выгружен: выходим после небольшой паузы
clock = Clock()
alive = {"v": True}
watch = make(clock, alive, interval=1.0, grace=4.0)
check("живой оверлей замечен", watch() is True and watch.armed)
alive["v"] = False
clock.tick()
check("пропажа оверлея не закрывает Studio сразу", watch() is True)
clock.tick()
check("первая секунда после пропажи — ещё ждём", watch() is True)
clock.tick(2.0)
check("в пределах паузы Studio ещё жива", watch() is True)
clock.tick(1.5)
check("после паузы Studio закрывается", watch() is False,
      str((clock.t, watch.missing_since, watch.grace)))

# --- оверлей перезапустился (обновление): Studio не закрываем
clock = Clock()
alive = {"v": True}
watch = make(clock, alive, interval=1.0, grace=4.0)
watch()
alive["v"] = False
clock.tick()
check("оверлей пропал", watch() is True)
clock.tick()
check("ждём перезапуска", watch() is True)
alive["v"] = True
clock.tick()
check("оверлей вернулся — Studio остаётся", watch() is True)
alive["v"] = False
clock.tick()
check("пауза после возврата снова полная", watch() is True)

# --- проверка по IPC не чаще, чем раз в interval
clock = Clock()
calls = {"n": 0}


def alive_counted():
    calls["n"] += 1
    return True


watch = app.OverlayWatch(alive=alive_counted, clock=clock, interval=1.0)
watch()
for _ in range(4):
    clock.tick(0.2)
    watch()
check("оверлей опрашивается не каждый тик", calls["n"] == 1, str(calls["n"]))
clock.tick(1.0)
watch()
check("через интервал опрос повторяется", calls["n"] == 2, str(calls["n"]))

# --- «Выгрузить оверлей» из Студии закрывает Студию сразу, без ожидания
_orig_req, _orig_state = app.ncfg.overlay_request, app.api_state
app.ncfg.overlay_request = lambda req, timeout=2.0: {"ok": True, "visible": True}
app.api_state = lambda: {"ok": True}
app.JOB.stop_requested = False
try:
    code, resp = app.api_overlay({"cmd": "quit", "arg": "ask"})
finally:
    app.ncfg.overlay_request, app.api_state = _orig_req, _orig_state
check("quit из Студии просит закрыть её", code == 200 and app.JOB.stop_requested is True,
      str((code, app.JOB.stop_requested)))
app.JOB.stop_requested = False
app.ncfg.overlay_request = lambda req, timeout=2.0: {"ok": False}
try:
    code, resp = app.api_overlay({"cmd": "status"})
finally:
    app.ncfg.overlay_request = _orig_req
check("status не закрывает Студию", app.JOB.stop_requested is False)

# --- лаунчер передаёт свой watch, он важнее встроенного
import inspect

src = inspect.getsource(app.main)
check("в main используется OverlayWatch по умолчанию",
      "OverlayWatch()" in src and "watch if watch is not None" in src, src[:200])

print()
print("RESULT:", "ALL PASS" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
