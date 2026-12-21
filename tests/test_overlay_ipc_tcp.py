import os, sys, tempfile, time, shutil
from pathlib import Path
tmp = Path(tempfile.mkdtemp(prefix="nade-ipc-test-"))
os.environ["XDG_RUNTIME_DIR"] = str(tmp)
os.environ["NADE_SHEET_IPC"] = "tcp"
REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("NADE_SHEET_HOME", REPO)
sys.path.insert(0, REPO)
import nade_config as ncfg
import overlay_win as ow

fails = []
def check(name, cond, extra=""):
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else " :: " + str(extra)))
    if not cond: fails.append(name)

ov = ow.WinOverlay.__new__(ow.WinOverlay)
class FakeRoot:
    def after(self, ms, fn): fn()
ov.root = FakeRoot()
ov._ipc = None
ov.handle_command = lambda req: {"ok": True, "echo": req}
ov._start_ipc()
try:
    p = ncfg.overlay_socket_path()
    check("port file is .port", p.name == "cs2-nade-sheet.port", str(p))
    check("port file exists", p.exists(), str(p))
    for _ in range(40):
        if p.exists() and p.read_text().strip():
            break
        time.sleep(0.05)
    port = int(p.read_text().strip())
    check("port is int in range", 1 <= port <= 65535, port)
    resp = ncfg.overlay_request({"cmd": "status"}, timeout=2.0)
    check("overlay_request over TCP works", resp == {"ok": True, "echo": {"cmd": "status"}}, resp)
    resp2 = ncfg.overlay_request({"cmd": "hello"}, timeout=2.0)
    check("second request works", resp2.get("ok") and resp2["echo"]["cmd"] == "hello", resp2)
finally:
    srv = ov._ipc
    ov._ipc = None
    try: srv.close()
    except Exception: pass
    for t in [x for x in __import__("threading").enumerate() if x.name == "nade-win-ipc"]:
        t.join(timeout=2)
    shutil.rmtree(tmp, ignore_errors=True)
print("RESULT:", "ALL PASS" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
