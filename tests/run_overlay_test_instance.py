import os
import sys
from pathlib import Path

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.environ.setdefault("NADE_SHEET_HOME", REPO)
import overlay  # noqa: E402

sock = os.environ.get("NADE_TEST_SOCK")
if sock:
    overlay.SOCK_PATH = sock
state = os.environ.get("NADE_TEST_STATE")
if state:
    overlay.STATE_PATH = state
ov = overlay.NadeOverlay(hidden=True, images=False)
raise SystemExit(ov.run())
