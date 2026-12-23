"""Бинды на кнопки мыши: разбор, Sway-конфиг, подписи и валидация."""
import os
import sys
import tempfile
from pathlib import Path

try:
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:  # noqa: BLE001
    pass

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO))
TMP = Path(tempfile.mkdtemp(prefix="nade-mouse-"))
os.environ["NADE_SHEET_HOME"] = str(REPO)
os.environ["NADE_SHEET_DATA_DIR"] = str(TMP / "data")
os.environ["NADE_SHEET_CONFIG"] = str(TMP / "data" / "config.json")
os.environ["NADE_SHEET_SKIP_SWAY"] = "1"
os.environ["XDG_CONFIG_HOME"] = str(TMP / "xdg")
os.environ["XDG_RUNTIME_DIR"] = str(TMP / "run")
(TMP / "data").mkdir(parents=True, exist_ok=True)

import nade_config as ncfg  # noqa: E402

fails = []


def check(name, cond, extra=""):
    if cond:
        print("PASS", name)
    else:
        print("FAIL", name, extra)
        fails.append(name)


# ---------- 1. разбор названий кнопок мыши ----------
cases = {
    "MouseLeft": "MouseLeft", "lmb": "MouseLeft", "mouse1": "MouseLeft",
    "button1": "MouseLeft", "MouseMiddle": "MouseMiddle", "mmb": "MouseMiddle",
    "MouseRight": "MouseRight", "rmb": "MouseRight", "button3": "MouseRight",
    "Mouse4": "Mouse4", "mouse4": "Mouse4", "button8": "Mouse4", "xbutton1": "Mouse4",
    "Mouse5": "Mouse5", "button9": "Mouse5", "xbutton2": "Mouse5",
    "WheelUp": "WheelUp", "button4": "WheelUp", "scrollUp": "WheelUp",
    "WheelDown": "WheelDown", "button5": "WheelDown",
}
bad = {k: ncfg.normalize_binding(k) for k, v in cases.items() if ncfg.normalize_binding(k) != v}
check("mouse aliases normalize to canonical names", not bad, str(bad))
check("Super+Mouse4 -> Super+Mouse4", ncfg.normalize_binding("super+mouse4") == "Super+Mouse4")
check("Ctrl+shift+mouse5 -> Ctrl+Shift+Mouse5",
      ncfg.normalize_binding("ctrl+shift+mouse5") == "Ctrl+Shift+Mouse5")
check("keyboard bindings untouched", ncfg.normalize_binding("mod4+shift+f1") == "Super+Shift+F1")
check("mouse_button() extracts token", ncfg.mouse_button("Super+WheelUp") == "WheelUp"
      and ncfg.mouse_button("Super+F1") is None)
check("is_mouse_binding()", ncfg.is_mouse_binding("Mouse4") and not ncfg.is_mouse_binding("F1"))
check("binding_mods()", ncfg.binding_mods("ctrl+Super+Mouse4")[:1] == ["Super"]
      and set(ncfg.binding_mods("ctrl+Super+Mouse4")) == {"Super", "Ctrl"}, str(ncfg.binding_mods("ctrl+Super+Mouse4")))

# ---------- 2. Sway: имена кнопок и запрет «голых» кнопок ----------
sway = {
    "MouseLeft": "button1", "MouseMiddle": "button2", "MouseRight": "button3",
    "WheelUp": "button4", "WheelDown": "button5", "Mouse4": "button8", "Mouse5": "button9",
}
bad = {k: ncfg.sway_binding(k) for k, v in sway.items() if ncfg.sway_binding(k) != v}
check("sway_binding maps mouse tokens", not bad, str(bad))
check("sway_binding keeps modifiers", ncfg.sway_binding("Super+Mouse4") == "Mod4+button8")
check("sway_binding keyboard unchanged", ncfg.sway_binding("Super+Shift+F1") == "Mod4+Shift+F1")

cfg = ncfg.normalize_config({"keybinds": {"toggle": "Super+Mouse4", "next_map": "Mouse4",
                                          "toggle_help": "Ctrl+WheelUp"}})
conf = ncfg.render_sway_conf(cfg, run_script="/x/run.sh")
check("sway conf: Super+Mouse4 -> Mod4+button8", "bindsym Mod4+button8 exec /x/run.sh toggle" in conf)
check("sway conf: Ctrl+WheelUp -> Control+button4", "bindsym Control+button4 exec /x/run.sh toggle-help" in conf)
check("sway conf: plain Mouse4 is not bound (game keeps the button)",
      "button8 exec /x/run.sh next-map" not in conf, conf)
check("sway conf: plain mouse button explained in comment",
      "кнопка мыши без модификатора" in conf)
check("sway conf: keyboard bind still uses --to-code",
      "bindsym --to-code Mod4+F3 exec /x/run.sh prev-map" in conf)
check("sway conf: mouse binds have no --to-code",
      all("--to-code" not in ln for ln in conf.splitlines() if "button" in ln and ln.startswith("bindsym")),
      conf)

# ---------- 3. подписи для оверлея ----------
check("short_binding labels", ncfg.short_binding("Super+Mouse4") == "M4"
      and ncfg.short_binding("Ctrl+WheelDown") == "Ctrl+Колесо↓"
      and ncfg.short_binding("Super+lmb") == "ЛКМ"
      and ncfg.short_binding("Super+F1") == "F1",
      str((ncfg.short_binding("Super+Mouse4"), ncfg.short_binding("Ctrl+WheelDown"),
           ncfg.short_binding("Super+lmb"))))

# ---------- 4. валидация: дубли и формат ----------
ok, errs = ncfg.validate_keybinds({"toggle": "Mouse4", "next_map": "mouse4"})
check("duplicate mouse bind detected", any("дважды" in e for e in errs), str(errs))
check("duplicate keeps canonical name", ok["toggle"] == "Mouse4" and ok["next_map"] == "Mouse4")
ok2, errs2 = ncfg.validate_keybinds({"toggle": "Mouse99"})
check("unknown mouse key falls back with error",
      errs2 and ok2["toggle"] == ncfg.ACTION_BY_ID["toggle"]["default"], str(errs2))
ok3, errs3 = ncfg.validate_keybinds({"toggle": "Super+Mouse4", "next_map": "Ctrl+Mouse5",
                                     "next_page": "WheelUp"})
check("valid mouse binds accepted", not errs3, str(errs3))

# ---------- 4b. конфиг переживает сохранение и чтение ----------
ncfg.save_config({"keybinds": {"toggle": "Mouse4", "toggle_help": "Super+lmb"}})
again = ncfg.load_config()
check("mouse bind survives save/load",
      again["keybinds"]["toggle"] == "Mouse4"
      and again["keybinds"]["toggle_help"] == "Super+MouseLeft", str(again["keybinds"]))

# ---------- 5. конфликты Sway с кнопкой мыши ----------
if os.name != "nt":
    sway_dir = TMP / "xdg" / "sway"
    sway_dir.mkdir(parents=True, exist_ok=True)
    (sway_dir / "config").write_text("bindsym $mod+button8 exec foo\n", encoding="utf-8")
    os.environ.pop("NADE_SHEET_SKIP_SWAY", None)
    conf2 = ncfg.sway_conflicts({"toggle": "Super+Mouse4"})
    check("sway_conflicts sees Mod4+button8 as Super+Mouse4",
          any(c["action"] == "toggle" for c in conf2), str(conf2))
else:
    print("SKIP sway_conflicts on Windows")

print()
print("RESULT:", "ALL PASS" if not fails else f"FAILED: {fails}")
sys.exit(1 if fails else 0)
