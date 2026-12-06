"""Live smoke test against a real WeChat window on this machine.

This scrolls the real chat and changes its position, so only use it when you
are ready for that.  It runs a short (12-step) real scroll and prints the
counts.  Example:

    python tests/live_smoke.py --region 305,201,580,490 --window Weixin

The region is the message pane in absolute screen coordinates; use the app's
"框选区域" once and read the numbers from the UI, then pass them here.
"""
import argparse
import pathlib
import sys
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import ctypes
import ctypes.wintypes as wt

from config import Settings
import app as appmod
import winutil


def find_window(title: str) -> int:
    hits = []

    @ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)
    def cb(hwnd, _lparam):
        if title in winutil.window_title(hwnd) and ctypes.windll.user32.IsWindowVisible(hwnd):
            hits.append(hwnd)
        return True

    winutil.user32.EnumWindows(cb, 0)
    return hits[0] if hits else 0


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--region", required=True, help="x,y,w,h (message pane)")
    ap.add_argument("--window", default="Weixin", help="window title substring")
    args = ap.parse_args()
    region = tuple(int(v) for v in args.region.split(","))
    if len(region) != 4:
        raise SystemExit("--region must be x,y,w,h")

    hwnd = find_window(args.window)
    if not hwnd:
        raise SystemExit(f"window not found: {args.window}")

    s = Settings.load()
    s.set_region(region)
    s.import_avatar(str(ROOT / "tests" / "fixtures" / "other.png"), "other")
    s.import_avatar(str(ROOT / "tests" / "fixtures" / "self.png"), "self")
    s.other_name = "对方"
    s.self_name = "我"
    s.max_frames = 12
    s.save()

    appmod.ConfirmDialog.ask = classmethod(lambda cls, *a, **k: True)
    winutil.force_foreground(hwnd)
    time.sleep(0.8)

    root = appmod.tk.Tk()
    application = appmod.App(root)

    def begin():
        application._start()

    def watch():
        r = application.result
        if r is not None:
            print("RESULT", r.self_count, r.other_count, "messages", len(r.messages),
                  "frames", r.frames, "reason", r.stopped, "warn", r.warning,
                  flush=True)
            print("SCROLL", r.scroll_px, "ELAPSED", round(r.elapsed, 1), flush=True)
            root.after(400, root.destroy)
            return
        root.after(500, watch)

    root.after(1500, begin)
    root.after(2500, watch)
    root.mainloop()


if __name__ == "__main__":
    main()
