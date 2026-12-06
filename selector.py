"""Full-screen region picker (works on multi-monitor virtual desktops)."""
from __future__ import annotations

import time
import tkinter as tk

from PIL import ImageTk

import winutil
from widgets import F, GREEN, draw_round_rect

DIM = "#0B0F14"
ACCENT = GREEN


class RegionSelector:
    """Freeze the screen and let the user drag a rectangle.

    ``mode='avatar'`` forces a square selection (good for profile pictures).
    """

    def __init__(self, root: tk.Misc, mode: str = "region",
                 min_size: int = 24):
        self.root = root
        self.mode = mode
        self.min_size = min_size
        self.result: tuple[int, int, int, int] | None = None
        self.crop = None
        self._vx, self._vy, self._vw, self._vh = winutil.virtual_rect()
        self._start = None
        self._cur = None
        self._dragging = False
        self._win: tk.Toplevel | None = None
        self._canvas: tk.Canvas | None = None
        self._photo = None
        self._shot = None
        self._hint_items = []
        self._root_state = root.state()

    # ------------------------------------------------------------------ public
    def select(self) -> tuple[int, int, int, int] | None:
        self.root.withdraw()
        self.root.update()
        time.sleep(0.28)
        try:
            shot = winutil.capture_rect(self._vx, self._vy, self._vw, self._vh)
        except OSError:
            self._restore_root()
            raise
        self._shot = shot
        self._photo = ImageTk.PhotoImage(shot)
        self._build()
        try:
            self.root.wait_window(self._win)
        finally:
            self._restore_root()
        return self.result

    def _restore_root(self):
        try:
            self.root.deiconify()
            if self._root_state == "zoomed":
                self.root.state("zoomed")
            self.root.lift()
            self.root.focus_force()
        except tk.TclError:
            pass

    # ------------------------------------------------------------------- build
    def _build(self):
        win = tk.Toplevel(self.root)
        self._win = win
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        win.geometry(f"{self._vw}x{self._vh}{self._vx:+d}{self._vy:+d}")
        win.configure(bg="black", cursor="crosshair")
        cv = tk.Canvas(win, width=self._vw, height=self._vh, bd=0,
                       highlightthickness=0, cursor="crosshair")
        cv.pack(fill="both", expand=True)
        self._canvas = cv
        cv.create_image(0, 0, image=self._photo, anchor="nw")
        self._dims = []
        for _ in range(4):
            self._dims.append(cv.create_rectangle(0, 0, 0, 0, fill=DIM,
                                                  outline="", stipple="gray50"))
        self._sel = cv.create_rectangle(0, 0, 0, 0, outline=ACCENT, width=2,
                                        state="hidden")
        self._handles = [cv.create_rectangle(0, 0, 0, 0, fill=ACCENT,
                                             outline="white", width=1,
                                             state="hidden")
                         for _ in range(4)]
        self._tag_bg = draw_round_rect(cv, 0, 0, 0, 0, 6, fill="#111827",
                                       outline="", state="hidden")
        self._tag = cv.create_text(0, 0, text="", fill="white",
                                   font=F(11, True), anchor="nw",
                                   state="hidden")
        self._hint()
        cv.bind("<ButtonPress-1>", self._press)
        cv.bind("<B1-Motion>", self._motion)
        cv.bind("<ButtonRelease-1>", self._release)
        cv.bind("<ButtonPress-3>", lambda _e: self._cancel())
        win.bind("<Escape>", lambda _e: self._cancel())
        win.bind("<Return>", lambda _e: self._confirm())
        win.focus_force()
        win.grab_set()

    def _hint(self):
        cv = self._canvas
        w = 560 if self.mode == "region" else 460
        x = (self._vw - w) / 2
        y = 34
        items = [draw_round_rect(cv, x, y, x + w, y + 64, 14, fill="#0F172A",
                                 outline="#07C160", width=1)]
        if self.mode == "region":
            t1 = "拖动框选微信的聊天消息区域"
            t2 = "只框消息，不含输入框；Esc 取消，松开鼠标即完成"
        else:
            t1 = "框住要导入的头像"
            t2 = "松手后自动裁成正方形；Esc 取消"
        items.append(cv.create_text(self._vw / 2, y + 22, text=t1, fill="white",
                                    font=F(13, True)))
        items.append(cv.create_text(self._vw / 2, y + 46, text=t2, fill="#A7B3C6",
                                    font=F(9)))
        self._hint_items = items

    # ------------------------------------------------------------------ events
    def _clamp(self, x, y):
        x = max(self._vx, min(x, self._vx + self._vw - 1))
        y = max(self._vy, min(y, self._vy + self._vh - 1))
        return x, y

    def _press(self, e):
        self._start = self._clamp(e.x_root, e.y_root)
        self._cur = self._start
        self._dragging = True
        for item in self._hint_items:
            self._canvas.itemconfigure(item, state="hidden")
        self._update_box()

    def _motion(self, e):
        if not self._dragging:
            return
        self._cur = self._clamp(e.x_root, e.y_root)
        self._update_box()

    def _rect(self):
        if not self._start or not self._cur:
            return None
        x0, y0 = self._start
        x1, y1 = self._cur
        if self.mode == "avatar":
            side = max(abs(x1 - x0), abs(y1 - y0))
            side = max(side, self.min_size)
            x1 = x0 + (side if x1 >= x0 else -side)
            y1 = y0 + (side if y1 >= y0 else -side)
            x1, y1 = self._clamp(x1, y1)
            side = min(abs(x1 - x0), abs(y1 - y0))
            x1 = x0 + (side if x1 >= x0 else -side)
            y1 = y0 + (side if y1 >= y0 else -side)
        x, y = min(x0, x1), min(y0, y1)
        w, h = abs(x1 - x0), abs(y1 - y0)
        return x, y, w, h

    def _update_box(self):
        rect = self._rect()
        cv = self._canvas
        if not rect or rect[2] < 2 or rect[3] < 2:
            return
        x, y, w, h = rect
        lx, ly = x - self._vx, y - self._vy
        # dim everything outside the selection
        coords = [
            (0, 0, self._vw, ly),
            (0, ly + h, self._vw, self._vh),
            (0, ly, lx, ly + h),
            (lx + w, ly, self._vw, ly + h),
        ]
        for item, (a, b, c, d) in zip(self._dims, coords):
            cv.coords(item, a, b, c, d)
            cv.itemconfigure(item, state="normal")
        cv.coords(self._sel, lx, ly, lx + w, ly + h)
        cv.itemconfigure(self._sel, state="normal")
        for item, (cx, cy) in zip(
                self._handles,
                ((lx, ly), (lx + w, ly), (lx, ly + h), (lx + w, ly + h))):
            cv.coords(item, cx - 3, cy - 3, cx + 3, cy + 3)
            cv.itemconfigure(item, state="normal")
        text = f"{w} × {h}"
        if self.mode == "region" and w and h:
            text += " px"
        cv.itemconfigure(self._tag, text=text, state="normal")
        tw = 14 + len(text) * 7
        ty = ly + h + 8 if ly + h + 34 < self._vh else ly - 32
        tx = min(max(8, lx), self._vw - tw - 10)
        cv.coords(self._tag_bg, tx, ty, tx + tw, ty + 26)
        cv.itemconfigure(self._tag_bg, state="normal")
        cv.coords(self._tag, tx + 7, ty + 5)

    def _release(self, _e):
        self._dragging = False
        rect = self._rect()
        if not rect or rect[2] < self.min_size or rect[3] < self.min_size:
            self._reset_box()
            return
        self._confirm()

    def _reset_box(self):
        self._start = None
        self._cur = None
        for item in self._dims:
            self._canvas.itemconfigure(item, state="hidden")
        for item in [self._sel, self._tag_bg, self._tag, *self._handles]:
            self._canvas.itemconfigure(item, state="hidden")

    def _confirm(self):
        rect = self._rect()
        if not rect or rect[2] < self.min_size or rect[3] < self.min_size:
            return
        x, y, w, h = rect
        if self._shot is not None:
            self.crop = self._shot.crop((x - self._vx, y - self._vy,
                                         x - self._vx + w, y - self._vy + h))
        self.result = rect
        self._close()

    def _cancel(self):
        self.result = None
        self._close()

    def _close(self):
        try:
            self._win.grab_release()
        except tk.TclError:
            pass
        try:
            self._win.destroy()
        except tk.TclError:
            pass


def select_region(root: tk.Misc) -> tuple[int, int, int, int] | None:
    return RegionSelector(root, "region", min_size=80).select()


def select_avatar(root: tk.Misc) -> tuple[int, int, int, int] | None:
    return RegionSelector(root, "avatar", min_size=16).select()
