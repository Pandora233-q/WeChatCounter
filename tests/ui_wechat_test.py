"""End-to-end UI test against the real WeChat window (short, restores chat).

Drives the real dialog, the real engine and the real HUD for a few frames.
Afterwards the chat is scrolled back to the bottom and config is restored.
"""
import pathlib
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


def walk(w):
    yield w
    for c in w.winfo_children():
        yield from walk(c)


def main():
    backup = CFG.read_bytes()
    s = Settings.load()
    s.max_frames = 8
    s.save()

    root = tk.Tk()
    a = appmod.App(root)
    t0 = time.time()

    def enter():
        print("start enter", flush=True)
        a._start()
        print("start exit", round(time.time() - t0, 2), flush=True)

    def press():
        for w in root.winfo_children():
            if isinstance(w, widgets.ConfirmDialog):
                btns = [c for c in walk(w) if isinstance(c, widgets.RoundedButton)]
                winutil.capture_rect(0, 0, 1920, 1080).save(r"D:\Vibe\_ui_dialog.png")
                print("dialog at", w.geometry(), flush=True)
                for c in btns:
                    if "开始统计" in c._text:
                        c._command()
        root.after(300, state)

    def state():
        eng = a.engine
        c = eng.state.counts() if eng is not None else {}
        print("STATE", round(time.time() - t0, 1), "running", a._running,
              "frames", getattr(eng, "_frames", "-"),
              "scroll", getattr(eng, "_scroll", "-"),
              "self", c.get("self", "-"), "other", c.get("other", "-"),
              flush=True)
        root.after(900, state)

    def shot():
        winutil.capture_rect(0, 0, 1920, 1080).save(r"D:\Vibe\_ui_running.png")

    root.after(900, enter)
    root.after(2000, press)
    root.after(4500, shot)
    root.after(16000, lambda: (a._stop_run(), root.after(2500, root.destroy)))
    root.mainloop()

    CFG.write_bytes(backup)
    winutil.force_foreground(winutil.find_wechat_window())
    time.sleep(0.3)
    winutil.send_wheel(-120, 589, 379, gap=0.008)
    time.sleep(0.5)
    print("result", a.result, flush=True)


if __name__ == "__main__":
    main()
