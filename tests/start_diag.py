"""Full UI + real engine diagnostic against a fake chat window.

Backs up and restores config/avatars, runs a short real scan of the fake chat:
this exercises the exact same code path the user hits (dialog -> withdraw ->
HUD -> worker -> stats -> finish), without touching WeChat.
"""
import pathlib
import shutil
import sys
import time
import tkinter as tk

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import app as appmod
import widgets
import winutil
from config import Settings, data_dir

CFG = pathlib.Path(data_dir()) / "config.json"
AV = pathlib.Path(data_dir()) / "avatars"


def walk(w):
    yield w
    for c in w.winfo_children():
        yield from walk(c)


def main():
    backup_cfg = CFG.read_bytes()
    backup_av = {p.name: p.read_bytes() for p in AV.glob("*.png")}

    s = Settings.load()
    s.set_region((258, 218, 620, 480))
    s.import_avatar(str(ROOT / "tests" / "fixtures" / "harness_other.png"), "other")
    s.import_avatar(str(ROOT / "tests" / "fixtures" / "harness_self.png"), "self")
    s.max_frames = 40
    s.save()

    root = tk.Tk()
    a = appmod.App(root)
    t0 = time.time()
    print("app up", flush=True)

    def enter():
        print("start enter", flush=True)
        a._start()
        print("start exit", time.time() - t0, flush=True)

    def press():
        for w in root.winfo_children():
            if isinstance(w, widgets.ConfirmDialog):
                btns = [c for c in walk(w) if isinstance(c, widgets.RoundedButton)]
                print("DIALOG", w.geometry(), w.winfo_viewable(), flush=True)
                winutil.capture_rect(0, 0, 1920, 1080).save(r"D:\Vibe\_diag_dialog.png")
                for c in btns:
                    if "开始统计" in c._text:
                        c._command()
                        print("pressed ok", flush=True)
        root.after(400, state)

    def state():
        eng = a.engine
        print("STATE", round(time.time() - t0, 1), "running", a._running,
              "hud", a.hud is not None, "root", root.state(),
              "frames", getattr(eng, "_frames", "-"),
              "scroll", getattr(eng, "_scroll", "-"),
              "status", (a.hud._status.cget("text") if a.hud else "-"),
              flush=True)
        root.after(1000, state)

    def shot():
        winutil.capture_rect(0, 0, 1920, 1080).save(r"D:\Vibe\_diag_run.png")
        print("shot saved", flush=True)

    def finish():
        if a.engine:
            a._stop_run()
        root.after(1500, root.destroy)

    root.after(900, enter)
    root.after(1800, press)
    root.after(5000, shot)
    root.after(12000, shot)
    root.after(15000, finish)
    root.mainloop()

    CFG.write_bytes(backup_cfg)
    for name, data in backup_av.items():
        (AV / name).write_bytes(data)
    print("restored; result", a.result, flush=True)


if __name__ == "__main__":
    main()
