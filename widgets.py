"""Small Tk widgets and the visual language of the app."""
from __future__ import annotations

import tkinter as tk
from typing import Callable

from PIL import Image, ImageDraw, ImageOps, ImageTk

GREEN = "#07C160"
GREEN_DARK = "#06AD56"
GREEN_SOFT = "#E8F8EF"
ORANGE = "#F2994A"
ORANGE_SOFT = "#FFF4EA"
INK = "#1D2129"
MUTED = "#86909C"
LINE = "#E5E6EB"
PAGE = "#F5F7F9"
CARD = "#FFFFFF"
SOFT = "#F2F3F5"
RED = "#F53F3F"
DARK = "#1D2129"

FONT_FAMILY = "Microsoft YaHei UI"
FONT_FALLBACK = "Microsoft YaHei"


def F(size: int, bold: bool = False) -> tuple:
    return (FONT_FAMILY, size, "bold") if bold else (FONT_FAMILY, size)


def round_rect_points(x0, y0, x1, y1, r):
    r = max(1, min(r, (x1 - x0) // 2, (y1 - y0) // 2))
    return [
        x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r,
        x1, y1 - r, x1, y1, x1 - r, y1, x0 + r, y1,
        x0, y1, x0, y1 - r, x0, y0 + r, x0, y0,
    ]


def draw_round_rect(canvas: tk.Canvas, x0, y0, x1, y1, r, **kwargs):
    return canvas.create_polygon(round_rect_points(x0, y0, x1, y1, r),
                                 smooth=True, **kwargs)


class RoundedButton(tk.Canvas):
    """A flat, rounded button with hover/press/disabled states."""

    KINDS = {
        "primary": (GREEN, GREEN_DARK, "#FFFFFF", "#A9E6C6"),
        "secondary": (SOFT, "#E8EAED", INK, "#F7F8FA"),
        "ghost": (None, SOFT, "#4E5969", "#F7F8FA"),
        "danger": (RED, "#D9363E", "#FFFFFF", "#F7C6C6"),
        "dark": (DARK, "#333A45", "#FFFFFF", "#4E5969"),
        "lightgreen": (GREEN_SOFT, "#D8F3E3", "#0B8A47", "#F1FBF6"),
    }

    def __init__(self, master, text: str, command: Callable | None = None,
                 kind: str = "primary", width: int = 160, height: int = 40,
                 radius: int = 10, font_size: int = 11, bold: bool = True,
                 bg: str | None = None, padx: int = 14):
        parent_bg = bg or master.cget("bg")
        super().__init__(master, width=width, height=height, bg=parent_bg,
                         highlightthickness=0, bd=0, cursor="hand2")
        self._text = text
        self._command = command
        self._kind = kind
        self._bw = width
        self._bh = height
        self._r = radius
        self._font = F(font_size, bold)
        self._font_size = font_size
        self._padx = padx
        self._enabled = True
        self._hover = False
        self._pressed = False
        self._auto_width = width is None
        self._draw()
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)

    # ------------------------------------------------------------------ state
    def _palette(self):
        base, hover, fg, disabled = self.KINDS[self._kind]
        return base, hover, fg, disabled

    def _draw(self):
        self.delete("all")
        base, hover, fg, disabled = self._palette()
        if not self._enabled:
            fill = disabled
            fg = "#FFFFFF" if self._kind in ("primary", "danger", "dark") else "#A9AEB8"
        elif self._pressed:
            fill = hover
        elif self._hover:
            fill = hover
        else:
            fill = base
        if fill is None:
            fill = self.cget("bg")
        draw_round_rect(self, 1, 1, self._bw - 1, self._bh - 1, self._r,
                        fill=fill, outline="")
        self.create_text(self._bw / 2, self._bh / 2, text=self._text,
                         font=self._font, fill=fg)

    def _on_enter(self, _e):
        if not self._enabled:
            return
        self._hover = True
        self._draw()

    def _on_leave(self, _e):
        self._hover = False
        self._pressed = False
        self._draw()

    def _on_press(self, _e):
        if not self._enabled:
            return
        self._pressed = True
        self._draw()

    def _on_release(self, _e):
        if not self._enabled:
            return
        was = self._pressed
        self._pressed = False
        self._draw()
        if was and self._command:
            self._command()

    # ------------------------------------------------------------------ api
    def set_enabled(self, enabled: bool):
        self._enabled = bool(enabled)
        self.configure(cursor="hand2" if enabled else "arrow")
        self._draw()

    def set_text(self, text: str):
        self._text = text
        self._draw()

    def resize(self, width: int):
        self._bw = width
        self.configure(width=width)
        self._draw()


class AvatarTile(tk.Canvas):
    """Rounded avatar preview with an empty state; click to act."""

    def __init__(self, master, size: int = 88, radius: int = 18,
                 command: Callable | None = None, placeholder: str = "＋"):
        super().__init__(master, width=size, height=size,
                         bg=master.cget("bg"), highlightthickness=0, bd=0,
                         cursor="hand2")
        self._size = size
        self._radius = radius
        self._command = command
        self._placeholder = placeholder
        self._photo = None
        self._hover = False
        self._draw()
        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonRelease-1>", lambda _e: command and command())

    def _on_enter(self, _e):
        self._hover = True
        self._draw()

    def _on_leave(self, _e):
        self._hover = False
        self._draw()

    def set_image(self, path: str | None):
        if path:
            try:
                self._photo = avatar_photo(path, self._size, self._radius)
            except OSError:
                self._photo = None
        else:
            self._photo = None
        self._draw()

    def _draw(self):
        self.delete("all")
        s, r = self._size, self._radius
        if self._photo is not None:
            self.create_image(0, 0, image=self._photo, anchor="nw")
        else:
            draw_round_rect(self, 1, 1, s - 1, s - 1, r, fill="#F7F8FA",
                            outline=LINE, width=1)
            self.create_text(s / 2, s / 2 - 6, text=self._placeholder,
                             font=F(22), fill="#C9CDD4")
            self.create_text(s / 2, s / 2 + 22, text="头像", font=F(9),
                             fill="#C9CDD4")
        if self._hover:
            draw_round_rect(self, 0.5, 0.5, s - 0.5, s - 0.5, r + 1,
                            outline=GREEN, width=2)


def avatar_photo(path: str, size: int = 88, radius: int = 18) -> ImageTk.PhotoImage:
    im = Image.open(path)
    im = ImageOps.exif_transpose(im).convert("RGB")
    im = ImageOps.fit(im, (size, size), Image.LANCZOS)
    mask = Image.new("L", (size, size), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, size - 1, size - 1),
                                           radius=radius, fill=255)
    out = Image.new("RGB", (size, size), CARD)
    out.paste(im, (0, 0), mask)
    return ImageTk.PhotoImage(out)


def card(master, **kwargs) -> tk.Frame:
    f = tk.Frame(master, bg=CARD, highlightbackground=LINE,
                 highlightcolor=LINE, highlightthickness=1, bd=0, **kwargs)
    return f


def label(master, text: str, size: int = 10, bold: bool = False,
          fg: str = INK, bg: str | None = None, **kwargs) -> tk.Label:
    return tk.Label(master, text=text, font=F(size, bold), fg=fg,
                    bg=bg or master.cget("bg"), **kwargs)


class Toast:
    """Transient message near the bottom of the screen."""

    def __init__(self, root: tk.Misc):
        self._root = root
        self._win: tk.Toplevel | None = None
        self._after = None

    def show(self, text: str, ms: int = 2200, fg: str = "#FFFFFF",
             bg: str = "#1D2129"):
        self.close()
        win = tk.Toplevel(self._root)
        win.overrideredirect(True)
        win.attributes("-topmost", True)
        try:
            win.attributes("-alpha", 0.94)
        except tk.TclError:
            pass
        frame = tk.Frame(win, bg=bg)
        frame.pack(fill="both", expand=True)
        tk.Label(frame, text=text, font=F(10), fg=fg, bg=bg,
                 padx=18, pady=10).pack()
        win.update_idletasks()
        w = max(220, win.winfo_reqwidth())
        h = win.winfo_reqheight()
        sw = self._root.winfo_screenwidth()
        sh = self._root.winfo_screenheight()
        win.geometry(f"{w}x{h}{(sw - w) // 2:+d}{sh - 140:+d}")
        win.attributes("-topmost", True)
        self._win = win
        self._after = self._root.after(ms, self.close)

    def close(self):
        if self._after:
            try:
                self._root.after_cancel(self._after)
            except tk.TclError:
                pass
            self._after = None
        if self._win is not None:
            try:
                self._win.destroy()
            except tk.TclError:
                pass
            self._win = None


def center_over(win: tk.Toplevel, parent: tk.Misc, w: int, h: int):
    parent.update_idletasks()
    x = parent.winfo_rootx() + (parent.winfo_width() - w) // 2
    y = parent.winfo_rooty() + (parent.winfo_height() - h) // 2
    x = max(20, min(x, win.winfo_screenwidth() - w - 20))
    y = max(20, min(y, win.winfo_screenheight() - h - 60))
    win.geometry(f"{w}x{h}{x:+d}{y:+d}")


class ConfirmDialog(tk.Toplevel):
    def __init__(self, parent: tk.Misc, title: str, message: str,
                 ok_text: str = "确定", cancel_text: str = "取消",
                 icon: str = "?"):
        super().__init__(parent)
        self.result = False
        self.overrideredirect(True)
        self.configure(bg=LINE)
        self.attributes("-topmost", True)
        self.transient(parent)
        outer = tk.Frame(self, bg=CARD)
        outer.pack(fill="both", expand=True, padx=1, pady=1)
        body = tk.Frame(outer, bg=CARD, padx=24, pady=20)
        body.pack(fill="both", expand=True)
        head = tk.Frame(body, bg=CARD)
        head.pack(fill="x")
        tk.Label(head, text=icon, font=F(15, True), fg=GREEN, bg=CARD).pack(side="left")
        tk.Label(head, text=title, font=F(14, True), fg=INK, bg=CARD).pack(
            side="left", padx=10)
        tk.Label(body, text=message, font=F(10), fg="#4E5969", bg=CARD,
                 justify="left", wraplength=380, anchor="w").pack(
            fill="x", pady=(14, 18))
        row = tk.Frame(body, bg=CARD)
        row.pack(fill="x")
        RoundedButton(row, ok_text, command=self._ok, kind="primary",
                      width=112, height=38, bg=CARD).pack(side="right")
        RoundedButton(row, cancel_text, command=self._cancel, kind="secondary",
                      width=92, height=38, bg=CARD).pack(side="right", padx=10)

        self.bind("<Escape>", lambda _e: self._cancel())
        self.bind("<Return>", lambda _e: self._ok())
        self.protocol("WM_DELETE_WINDOW", self._cancel)
        self.update_idletasks()
        w = max(420, self.winfo_reqwidth())
        h = self.winfo_reqheight()
        center_over(self, parent, w, h)
        # An overrideredirect Toplevel is not guaranteed to be mapped yet on
        # Windows. Map it explicitly before grabbing; otherwise the dialog can
        # stay invisible while still holding the grab, which looks like a
        # frozen main window.
        self.deiconify()
        self.lift()
        try:
            self.wait_visibility()
        except tk.TclError:
            pass
        self.attributes("-topmost", True)
        self.grab_set()
        self.focus_force()

    def _ok(self):
        self.result = True
        self.destroy()

    def _cancel(self):
        self.result = False
        self.destroy()

    @classmethod
    def ask(cls, parent, title, message, ok_text="确定", cancel_text="取消",
            icon="?") -> bool:
        dlg = cls(parent, title, message, ok_text, cancel_text, icon)
        parent.wait_window(dlg)
        return dlg.result
