"""Floating always-on-top status panel shown while the scan runs."""
from __future__ import annotations

import tkinter as tk
from typing import Callable

import winutil
from widgets import (DARK, F, GREEN, ORANGE, RoundedButton)

W, H = 528, 98


class HUD:
    def __init__(self, root: tk.Misc, region: tuple[int, int, int, int],
                 on_stop: Callable[[], None]):
        self.root = root
        self._on_stop = on_stop
        self._after_pulse = None
        self._after_update = None
        self._pending = None
        self._pulse_on = True
        self._closed = False

        win = tk.Toplevel(root)
        self.win = win
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        try:
            win.attributes("-alpha", 0.97)
        except tk.TclError:
            pass
        win.configure(bg=GREEN)
        outer = tk.Frame(win, bg=DARK)
        outer.pack(fill="both", expand=True, padx=1, pady=1)
        body = tk.Frame(outer, bg=DARK, padx=16, pady=11)
        body.pack(fill="both", expand=True)
        body.columnconfigure(0, weight=1)

        head = tk.Frame(body, bg=DARK)
        head.grid(row=0, column=0, sticky="ew")
        self._dot = tk.Canvas(head, width=12, height=12, bg=DARK,
                              highlightthickness=0)
        self._dot.pack(side="left", pady=(1, 0))
        self._dot_id = self._dot.create_oval(2, 2, 10, 10, fill=GREEN, outline="")
        tk.Label(head, text="正在自动计数", font=F(12, True), fg="#FFFFFF",
                 bg=DARK).pack(side="left", padx=(8, 0))
        self._status_head = tk.Label(head, text="ESC 停止", font=F(8),
                                     fg="#7D8797", bg=DARK)
        self._status_head.pack(side="left", padx=(12, 0))

        counts = tk.Frame(head, bg=DARK)
        counts.pack(side="right")
        self._other = self._count_chip(counts, ORANGE, "对方")
        self._self = self._count_chip(counts, GREEN, "我")

        self._status = tk.Label(body, text="正在准备…", font=F(9), fg="#A7B3C6",
                                bg=DARK, anchor="w")
        self._status.grid(row=1, column=0, sticky="ew", pady=(6, 0))

        self._btn = RoundedButton(body, "停止", command=self._stop, kind="danger",
                                  width=68, height=30, radius=8, font_size=9,
                                  bg=DARK)
        self._btn.grid(row=0, column=1, rowspan=2, sticky="e", padx=(14, 0))

        self._place(region)
        self._pulse()
        self.win.deiconify()
        self.win.attributes("-topmost", True)

    def _count_chip(self, parent, color, name):
        f = tk.Frame(parent, bg=DARK)
        f.pack(side="right", padx=(16, 0))
        tk.Label(f, text=name, font=F(9), fg="#A7B3C6", bg=DARK).pack(side="left")
        label = tk.Label(f, text="0", font=F(15, True), fg=color, bg=DARK)
        label.pack(side="left", padx=(6, 0))
        return label

    def _place(self, region):
        vx, vy, vw, vh = winutil.virtual_rect()
        rx, ry, rw, rh = region
        margin = 16
        cands = [
            (vw - W - margin, margin),
            (margin, margin),
            (vw - W - margin, vh - H - 56),
            (margin, vh - H - 56),
        ]

        def overlap(box):
            x, y = box
            ox = max(0, min(x + W, rx + rw) - max(x, rx))
            oy = max(0, min(y + H, ry + rh) - max(y, ry))
            return ox * oy

        x, y = min(cands, key=overlap)
        x = max(0, min(x, vw - W))
        y = max(0, min(y, vh - H))
        self.win.geometry(f"{W}x{H}{vx + x:+d}{vy + y:+d}")

    def _pulse(self):
        if self._closed:
            return
        self._pulse_on = not self._pulse_on
        color = GREEN if self._pulse_on else "#0B8A47"
        try:
            self._dot.itemconfigure(self._dot_id, fill=color)
            self._after_pulse = self.root.after(520, self._pulse)
        except tk.TclError:
            pass

    def update(self, stats: dict):
        if self._closed:
            return
        self._pending = stats
        if self._after_update is None:
            self._after_update = self.root.after(120, self._flush)

    def _flush(self):
        self._after_update = None
        if self._closed or not self._pending:
            return
        s = self._pending
        self._self.configure(text=str(s.get("self", 0)))
        self._other.configure(text=str(s.get("other", 0)))
        self._status.configure(
            text=f"已扫描 {s.get('frame', 0)} 帧  ·  向上滚动 {s.get('scroll', 0)} px"
                 f"  ·  用时 {s.get('elapsed', 0):.0f} 秒  ·  按 ESC 可随时停止")

    def status(self, text: str):
        if not self._closed:
            self._status.configure(text=text)

    def stopping(self):
        if self._closed:
            return
        try:
            self._status_head.configure(text="正在停止…")
            self._status.configure(text="正在整理已识别的消息…")
            self._btn.set_enabled(False)
        except tk.TclError:
            pass

    def _stop(self):
        if self._closed:
            return
        self.stopping()
        self._on_stop()

    def close(self):
        self._closed = True
        for after in (self._after_pulse, self._after_update):
            if after:
                try:
                    self.root.after_cancel(after)
                except tk.TclError:
                    pass
        try:
            self.win.destroy()
        except tk.TclError:
            pass
