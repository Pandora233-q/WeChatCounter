"""End-to-end test harness: a fake chat window on screen.

It draws a scrollable conversation with the same avatar on the left / right of
every message, then runs the real ScrollCounter (real screen capture + real
mouse-wheel input + real template matching) against it.  Expected: 15 and 15.
Run:  python tests/harness.py
"""
from __future__ import annotations

import pathlib
import sys
import threading
import tkinter as tk

from PIL import Image, ImageDraw, ImageTk

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import engine
from detect import AvatarMatcher

W, H = 620, 540
VIEW_H = 470
ROW = 82
N_EACH = 15
COLORS = {"self": "#7C5CFC", "other": "#F2994A"}


def make_avatar(kind: str, path: pathlib.Path) -> None:
    im = Image.new("RGB", (96, 96), "#FFFFFF")
    d = ImageDraw.Draw(im)
    if kind == "other":
        d.ellipse((6, 6, 90, 90), fill=COLORS[kind])
        d.rectangle((30, 30, 66, 66), fill="#222222")
    else:
        d.rectangle((6, 6, 90, 90), fill=COLORS[kind])
        d.ellipse((30, 30, 66, 66), fill="#FFFFFF")
    im.save(path)


class Harness:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("微信计数 · 测试窗口")
        self.root.geometry(f"{W}x{H}+250+150")
        self.root.configure(bg="#F5F5F5")
        self.root.resizable(False, False)
        tk.Label(self.root, text="测试会话", bg="#F5F5F5", fg="#333333",
                 font=("Microsoft YaHei UI", 10, "bold"), anchor="w").pack(
            fill="x", padx=14, pady=(8, 4))
        self.canvas = tk.Canvas(self.root, width=W, height=VIEW_H, bg="#F5F5F5",
                                highlightthickness=0, bd=0)
        self.canvas.pack(fill="both", expand=True)
        self.other_photo = ImageTk.PhotoImage(
            Image.open(ROOT / "tests" / "fixtures" / "harness_other.png")
            .resize((32, 32), Image.LANCZOS))
        self.self_photo = ImageTk.PhotoImage(
            Image.open(ROOT / "tests" / "fixtures" / "harness_self.png")
            .resize((32, 32), Image.LANCZOS))
        self.messages = []
        for i in range(N_EACH):
            self.messages.append(("other", f"对方消息 {i + 1}"))
            self.messages.append(("self", f"我的消息 {i + 1}"))
        self.content_h = len(self.messages) * ROW + 30
        self.max_offset = max(0, self.content_h - VIEW_H)
        self.offset = self.max_offset
        self.canvas.bind_all("<MouseWheel>", self._on_wheel)
        self.draw()
        self.root.update()

    def _on_wheel(self, event):
        self.offset = max(0, min(self.max_offset,
                                 self.offset - int(event.delta / 120) * 110))
        self.draw()

    def draw(self):
        c = self.canvas
        c.delete("all")
        y = 12 - self.offset
        for idx, (kind, text) in enumerate(self.messages):
            top = y + idx * ROW
            if -ROW < top < VIEW_H + ROW:
                if kind == "other":
                    c.create_image(16, top, image=self.other_photo, anchor="nw")
                    cx0, cx1 = 58, W - 46
                else:
                    c.create_image(W - 48, top, image=self.self_photo, anchor="nw")
                    cx0, cx1 = 46, W - 58
                c.create_rectangle(cx0, top + 2, cx1, top + 46,
                                   fill="#FFFFFF", outline="#E8EAED")
                c.create_text(cx0 + 12, top + 24, text=text, anchor="w",
                              font=("Microsoft YaHei UI", 9), fill="#333333")
        c.create_text(W / 2, VIEW_H - 10, text="滚轮可手动滚动", fill="#BBBBBB",
                      font=("Microsoft YaHei UI", 7))

    def region(self):
        self.root.update_idletasks()
        return (self.canvas.winfo_rootx(), self.canvas.winfo_rooty(),
                self.canvas.winfo_width(), self.canvas.winfo_height())

    def run_engine(self):
        region = self.region()
        print("REGION", region, flush=True)
        cx = region[0] + region[2] // 2
        cy = region[1] + region[3] // 2
        mats = [AvatarMatcher(str(ROOT / "tests" / "fixtures" / "harness_other.png"),
                              "other", 0.80, "left"),
                AvatarMatcher(str(ROOT / "tests" / "fixtures" / "harness_self.png"),
                              "self", 0.80, "right")]
        counter = engine.ScrollCounter(
            region=region, matchers=mats, step_ratio=0.46,
            max_frames=60, max_seconds=90,
            on_stats=lambda s: None,
            on_status=lambda t: None)
        result = counter.run()
        print("RESULT", result.self_count, result.other_count,
              "messages", len(result.messages), "frames", result.frames,
              "scroll", result.scroll_px, "reason", result.stopped,
              "warn", result.warning, flush=True)
        self.root.after(100, self.root.destroy)


def main():
    fixtures = ROOT / "tests" / "fixtures"
    fixtures.mkdir(parents=True, exist_ok=True)
    make_avatar("other", fixtures / "harness_other.png")
    make_avatar("self", fixtures / "harness_self.png")
    h = Harness()
    h.root.lift()
    h.root.attributes("-topmost", True)
    h.root.update()

    def start():
        h.root.attributes("-topmost", False)
        threading.Thread(target=h.run_engine, daemon=True).start()

    h.root.after(900, start)
    h.root.mainloop()


if __name__ == "__main__":
    main()
