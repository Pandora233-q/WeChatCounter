"""Drive the real app with a physical mouse click (no direct _command calls)."""
import ctypes
import pathlib
import sys
import time
import tkinter as tk

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import app as appmod
import winutil
import widgets

u32 = ctypes.windll.user32


def walk(w):
    yield w
    for c in w.winfo_children():
        yield from walk(c)


def click(x, y):
    u32.SetCursorPos(int(x), int(y))
    time.sleep(0.15)
    u32.mouse_event(0x0002, 0, 0, 0, 0)  # left down
    time.sleep(0.05)
    u32.mouse_event(0x0004, 0, 0, 0, 0)  # left up


def find_button(root, needle):
    for w in walk(root):
        if isinstance(w, widgets.RoundedButton) and needle in w._text:
            return w
    return None


def center(w):
    return (w.winfo_rootx() + w.winfo_width() // 2,
            w.winfo_rooty() + w.winfo_height() // 2)


def main():
    root = tk.Tk()
    a = appmod.App(root)
    a.settings.max_frames = 3
    state = {"phase": 0}

    def step():
        if state["phase"] == 0:
            btn = find_button(root, "开始自动计数")
            if btn is None:
                print("START BUTTON NOT FOUND", flush=True)
                root.destroy()
                return
            root.lift()
            root.focus_force()
            root.update()
            print("start button at", center(btn), flush=True)
            click(*center(btn))
            state["phase"] = 1
            root.after(1800, step)
            return
        if state["phase"] == 1:
            dlg = [w for w in root.winfo_children()
                   if isinstance(w, widgets.ConfirmDialog)]
            if dlg:
                d = dlg[0]
                print("dialog mapped", d.winfo_ismapped(),
                      "viewable", d.winfo_viewable(),
                      "state", d.state(),
                      "alpha", d.attributes("-alpha"),
                      "geom", d.geometry(),
                      "grab", root.grab_current(),
                      "topmost", d.attributes("-topmost"), flush=True)
            print("dialog after physical click:", bool(dlg),
                  dlg[0].geometry() if dlg else None, flush=True)
            winutil.capture_rect(0, 0, 1920, 1080).save(r"D:\Vibe\_phys1.png")
            if dlg and dlg[0].winfo_viewable():
                ok = find_button(dlg[0], "开始统计")
                if ok is not None:
                    print("ok at", center(ok), flush=True)
                    click(*center(ok))
            state["phase"] = 2
            root.after(2500, step)
            return
        # phase 2: did it start?
        print("running", a._running, "hud", a.hud is not None,
              "root state", root.state(), flush=True)
        winutil.capture_rect(0, 0, 1920, 1080).save(r"D:\Vibe\_phys2.png")
        if a._running:
            a._stop_run()
            root.after(1200, root.destroy)
        else:
            root.destroy()

    root.after(900, step)
    root.mainloop()


if __name__ == "__main__":
    main()
