"""微信聊天计数器 — a small local desktop tool.

Place the WeChat window, frame the message area, import both avatars, and the
app scrolls the chat by itself while counting how many times each avatar
appears. It never reads message text and never talks to the network.
"""
from __future__ import annotations

import csv
import logging
import os
import queue
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

import numpy as np
from PIL import Image, ImageDraw, ImageOps, ImageTk

import chart
import config
import selector
import winutil
from detect import AvatarMatcher, detect_both
from engine import RunResult, ScrollCounter
from hud import HUD
from widgets import (CARD, DARK, F, GREEN, GREEN_DARK, GREEN_SOFT, INK, LINE,
                     MUTED, ORANGE, ORANGE_SOFT, PAGE, RED, SOFT, AvatarTile,
                     ConfirmDialog, RoundedButton, Toast, card, center_over,
                     draw_round_rect, label)

APP_TITLE = "微信聊天计数器"
VERSION = "1.0.2"
LOG = logging.getLogger("wechat-counter")


def setup_logging():
    """File log next to the config; safe to call more than once."""
    if LOG.handlers:
        return
    try:
        handler = logging.FileHandler(
            os.path.join(config.data_dir(), "app.log"), encoding="utf-8")
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)s %(message)s"))
        LOG.setLevel(logging.INFO)
        LOG.addHandler(handler)
    except OSError:
        pass

STOP_TEXT = {
    "top": "已到聊天记录开头",
    "user": "手动停止",
    "limit": "达到上限",
    "error": "出现错误",
}


class App:
    def __init__(self, root: tk.Tk):
        setup_logging()
        self.root = root
        self.settings = config.Settings.load()
        self.queue: queue.Queue = queue.Queue()
        self.engine: ScrollCounter | None = None
        self.hud: HUD | None = None
        self.result: RunResult | None = None
        self._running = False
        self._target_title = ""
        self._target_hwnd = 0
        self._region_crop: Image.Image | None = None
        self._preview_scene: Image.Image | None = None
        self._preview_dets: dict | None = None
        self._last_preview_good = False
        self._preview_photo = None
        self._thumb_photo = None
        self._donut_photo = None
        self._logo_photo = None
        self.toast = Toast(root)
        self._preview_after = None
        self._configure_window()
        self._build()
        self._load_state()
        self._bind()
        self.root.after(80, self._poll_queue)

    # ------------------------------------------------------------------ window
    def _configure_window(self):
        self.root.title(APP_TITLE)
        self.root.configure(bg=PAGE)
        w, h = 980, 810
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        x = max(20, (sw - w) // 2)
        y = max(20, (sh - h) // 2 - 10)
        self.root.geometry(f"{w}x{h}{x:+d}{y:+d}")
        self.root.minsize(920, 740)
        try:
            self.root.iconphoto(True, self._app_icon())
        except tk.TclError:
            pass

    def _app_icon(self):
        im = Image.new("RGB", (64, 64), (7, 193, 96))
        d = ImageDraw.Draw(im)
        d.rounded_rectangle((2, 2, 61, 61), radius=16, fill=(7, 193, 96))
        d.arc((17, 17, 47, 47), 120, 390, fill=(255, 255, 255), width=6)
        d.ellipse((29, 29, 35, 35), fill=(255, 255, 255))
        self._logo_photo = ImageTk.PhotoImage(im)
        return self._logo_photo

    def _bind(self):
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        self.root.bind("<F5>", lambda _e: self._test_preview())
        self.root.bind("<Control-Return>", lambda _e: self._start())

    # ------------------------------------------------------------------- build
    def _build(self):
        self._build_header()
        footer = tk.Frame(self.root, bg=PAGE)
        footer.pack(side="bottom", fill="x", padx=22, pady=(0, 10))
        self._build_footer(footer)
        body = tk.Frame(self.root, bg=PAGE)
        body.pack(fill="both", expand=True, padx=22, pady=(4, 8))
        body.columnconfigure(0, minsize=400)
        body.columnconfigure(1, weight=1)
        body.rowconfigure(0, weight=1)
        left = tk.Frame(body, bg=PAGE, width=400)
        left.grid(row=0, column=0, sticky="nsew")
        right = tk.Frame(body, bg=PAGE)
        right.grid(row=0, column=1, sticky="nsew", padx=(16, 0))
        self._build_left(left)
        self._build_right(right)

    def _build_header(self):
        header = tk.Frame(self.root, bg=PAGE)
        header.pack(fill="x", padx=22, pady=(14, 2))
        logo = tk.Canvas(header, width=46, height=46, bg=PAGE,
                         highlightthickness=0)
        logo.pack(side="left", pady=2)
        draw_round_rect(logo, 1, 1, 45, 45, 13, fill=GREEN, outline="")
        logo.create_arc(13, 13, 34, 34, start=110, extent=280, style="arc",
                        outline="#FFFFFF", width=4)
        logo.create_oval(21, 21, 26, 26, fill="#FFFFFF", outline="")
        titles = tk.Frame(header, bg=PAGE)
        titles.pack(side="left", padx=(12, 0), pady=1)
        label(titles, APP_TITLE, 21, True).pack(anchor="w")
        label(titles, "导入双方头像 · 自动滚动 · 数清每一条消息", 9,
              fg=MUTED).pack(anchor="w", pady=(2, 0))
        acts = tk.Frame(header, bg=PAGE)
        acts.pack(side="right")
        self.help_btn = RoundedButton(acts, "使用说明", command=self._show_help,
                                      kind="ghost", width=88, height=32,
                                      font_size=9, bold=False, bg=PAGE)
        self.help_btn.pack(side="right", padx=(8, 0))
        RoundedButton(acts, "高级设置", command=self._show_advanced,
                      kind="ghost", width=88, height=32, font_size=9,
                      bold=False, bg=PAGE).pack(side="right")
        line = tk.Frame(self.root, bg=LINE, height=1)
        line.pack(fill="x", padx=22, pady=(12, 0))

    def _build_left(self, parent):
        self._build_region_card(parent)
        self._build_avatar_card(parent)
        self._build_start_card(parent)

    # ------------------------------------------------------------- card 1
    def _build_region_card(self, parent):
        c = card(parent)
        c.pack(fill="x", pady=(0, 12))
        inner = tk.Frame(c, bg=CARD)
        inner.pack(fill="both", expand=True, padx=18, pady=12)
        self._section(inner, 1, "定位微信消息区", "只框聊天记录，不要含输入框")
        row = tk.Frame(inner, bg=CARD)
        row.pack(fill="x", pady=(12, 0))
        left = tk.Frame(row, bg=CARD)
        left.pack(side="left", fill="both", expand=True)
        status_row = tk.Frame(left, bg=CARD)
        status_row.pack(fill="x")
        self.region_dot = tk.Canvas(status_row, width=8, height=8, bg=CARD,
                                    highlightthickness=0)
        self.region_dot.pack(side="left", pady=(4, 0))
        self.region_dot_id = self.region_dot.create_oval(0, 0, 8, 8,
                                                         fill="#C9CDD4",
                                                         outline="")
        self.region_label = label(status_row, "尚未框选区域", 10, True)
        self.region_label.pack(side="left", padx=(7, 0))
        self.region_meta = label(left, "把微信窗口放好后，点下方按钮框选。", 8,
                                 fg=MUTED)
        self.region_meta.pack(anchor="w", pady=(4, 0))
        btns = tk.Frame(left, bg=CARD)
        btns.pack(fill="x", pady=(9, 0))
        RoundedButton(btns, "框选区域", command=self._choose_region,
                      kind="primary", width=104, height=32, font_size=9,
                      bg=CARD).pack(side="left")
        RoundedButton(btns, "测试识别", command=self._test_preview,
                      kind="secondary", width=92, height=32, font_size=9,
                      bold=False, bg=CARD).pack(side="left", padx=(8, 0))
        thumb_wrap = tk.Frame(row, bg=CARD, width=136, height=96)
        thumb_wrap.pack(side="right", padx=(12, 0))
        thumb_wrap.pack_propagate(False)
        self.thumb_canvas = tk.Canvas(thumb_wrap, width=136, height=96,
                                      bg="#F7F8FA", highlightthickness=1,
                                      highlightbackground=LINE, bd=0,
                                      cursor="hand2")
        self.thumb_canvas.pack(fill="both", expand=True)
        self.thumb_canvas.bind("<ButtonRelease-1>",
                               lambda _e: self._test_preview())
        self._draw_thumb_placeholder()

    def _draw_thumb_placeholder(self):
        cv = self.thumb_canvas
        cv.delete("all")
        cv.create_rectangle(0, 0, 136, 96, fill="#F7F8FA", outline="")
        if self.settings.region_tuple is not None:
            cv.create_rectangle(10, 10, 126, 86, outline="#9BE0BC",
                                width=1, dash=(3, 2))
            cv.create_text(68, 40, text="区域已保存", font=F(9, True),
                           fill="#0B8A47")
            cv.create_text(68, 60, text="点「测试识别」查看", font=F(8),
                           fill="#A9AEB8")
        else:
            cv.create_text(68, 40, text="＋", font=F(18), fill="#C9CDD4")
            cv.create_text(68, 63, text="区域预览", font=F(8), fill="#A9AEB8")

    # ------------------------------------------------------------- card 2
    def _build_avatar_card(self, parent):
        c = card(parent)
        c.pack(fill="x", pady=(0, 12))
        inner = tk.Frame(c, bg=CARD)
        inner.pack(fill="both", expand=True, padx=18, pady=12)
        self._section(inner, 2, "设置双方头像", "导入微信头像原图，识别更稳")
        row = tk.Frame(inner, bg=CARD)
        row.pack(fill="x", pady=(12, 0))
        self.other_group, self.other_tile, self.other_entry = self._avatar_group(
            row, "other", "对方", ORANGE)
        self.other_group.pack(side="left")
        self.self_group, self.self_tile, self.self_entry = self._avatar_group(
            row, "self", "我", GREEN)
        self.self_group.pack(side="left", padx=(12, 0))

    def _avatar_group(self, parent, who: str, tag: str, color: str):
        group = tk.Frame(parent, bg=CARD, width=172, height=80)
        group.pack_propagate(False)
        tile = AvatarTile(group, size=64, radius=14,
                          command=lambda: self._import_avatar(who),
                          placeholder="＋")
        tile.pack(side="left", anchor="n")
        col = tk.Frame(group, bg=CARD)
        col.pack(side="left", fill="both", expand=True, padx=(8, 0))
        head = tk.Frame(col, bg=CARD)
        head.pack(fill="x")
        tk.Label(head, text=tag, font=F(9, True), fg=color, bg=CARD).pack(
            side="left")
        var = tk.StringVar(value=(self.settings.other_name if who == "other"
                                  else self.settings.self_name))
        entry = tk.Entry(col, textvariable=var, font=F(9), fg=INK, bg=SOFT,
                         relief="flat", insertbackground=INK, width=9,
                         highlightthickness=1, highlightbackground=LINE,
                         highlightcolor=GREEN)
        entry.pack(fill="x", pady=(4, 0), ipady=3)
        entry.bind("<FocusOut>", lambda _e: self.settings.save())
        entry.bind("<Return>", lambda _e: self.settings.save())
        btns = tk.Frame(col, bg=CARD)
        btns.pack(fill="x", pady=(4, 0))
        RoundedButton(btns, "导入", command=lambda: self._import_avatar(who),
                      kind="ghost", width=46, height=23, font_size=8,
                      bold=False, bg=CARD, padx=4).pack(side="left")
        RoundedButton(btns, "截取", command=lambda: self._capture_avatar(who),
                      kind="ghost", width=46, height=23, font_size=8,
                      bold=False, bg=CARD, padx=4).pack(side="left", padx=(4, 0))
        if who == "other":
            self.other_name_var = var
        else:
            self.self_name_var = var
        var.trace_add("write", lambda *_a, w=who: self._on_name_changed(w))
        return group, tile, entry

    # ------------------------------------------------------------- card 3
    def _build_start_card(self, parent):
        c = card(parent)
        c.pack(fill="x", pady=(0, 12))
        inner = tk.Frame(c, bg=CARD)
        inner.pack(fill="both", expand=True, padx=18, pady=12)
        self._section(inner, 3, "开始统计", "全自动滚动，直到聊天记录开头")
        notice = tk.Frame(inner, bg=GREEN_SOFT)
        notice.pack(fill="x", pady=(12, 10))
        tk.Label(notice, text="!", font=F(9, True), fg=GREEN_DARK,
                 bg=GREEN_SOFT, width=3).pack(side="left", padx=(4, 0))
        tk.Label(notice, text="请先把微信滑到最新消息，并让微信窗口保持最前面",
                 font=F(8), fg="#0B8A47", bg=GREEN_SOFT, anchor="w").pack(
            side="left", fill="x", expand=True, pady=6)
        self.start_btn = RoundedButton(inner, "开始自动计数  →",
                                       command=self._start, kind="primary",
                                       width=364, height=44, radius=12,
                                       font_size=12, bg=CARD)
        self.start_btn.pack(fill="x")
        foot = tk.Frame(inner, bg=CARD)
        foot.pack(fill="x", pady=(9, 0))
        self.start_hint = tk.Label(foot, text="设置好区域和头像后即可开始",
                                   font=F(8), fg=MUTED, bg=CARD)
        self.start_hint.pack(side="left")
        tk.Label(foot, text="Ctrl+Enter", font=F(7), fg="#C9CDD4",
                 bg=CARD).pack(side="right")

    # --------------------------------------------------------------- right side
    def _build_right(self, parent):
        c = card(parent)
        c.pack(fill="both", expand=True)
        self.right_inner = tk.Frame(c, bg=CARD)
        self.right_inner.pack(fill="both", expand=True, padx=20, pady=16)
        head = tk.Frame(self.right_inner, bg=CARD)
        head.pack(fill="x")
        label(head, "识别与统计", 13, True).pack(side="left")
        self.view_badge = tk.Label(head, text="准备中", font=F(8, True),
                                   fg=GREEN_DARK, bg=GREEN_SOFT, padx=9,
                                   pady=2)
        self.view_badge.pack(side="right")
        self.views = tk.Frame(self.right_inner, bg=CARD)
        self.views.pack(fill="both", expand=True, pady=(10, 0))
        self._build_setup_view()
        self._build_results_view()
        self._show_setup()

    def _build_setup_view(self):
        v = tk.Frame(self.views, bg=CARD)
        self.setup_view = v
        cap = tk.Frame(v, bg=CARD)
        cap.pack(fill="x")
        self.preview_caption = tk.Label(cap, text="当前画面识别预览",
                                        font=F(9), fg="#4E5969", bg=CARD)
        self.preview_caption.pack(side="left")
        self.preview_badge = tk.Label(cap, text="未识别", font=F(8, True),
                                      fg="#A9AEB8", bg=SOFT, padx=8, pady=1)
        self.preview_badge.pack(side="right")
        self.preview_canvas = tk.Canvas(v, height=250, bg="#F7F8FA",
                                        highlightthickness=1,
                                        highlightbackground=LINE, bd=0)
        self.preview_canvas.pack(fill="x", pady=(8, 0))
        self.preview_canvas.bind("<Configure>", self._on_preview_resize)
        self._render_preview()

        checks = tk.Frame(v, bg=CARD)
        checks.pack(fill="x", pady=(14, 0))
        self.check_labels = {}
        for key, text in (
                ("chat", "微信聊天滑到最新消息"),
                ("region", "框选消息区域（不含输入框）"),
                ("avatars", "设置对方和自己的头像"),
        ):
            row = tk.Frame(checks, bg=CARD)
            row.pack(fill="x", pady=2)
            mark = tk.Label(row, text="○", font=F(10, True), fg="#C9CDD4",
                            bg=CARD, width=2)
            mark.pack(side="left")
            tk.Label(row, text=text, font=F(9), fg="#4E5969", bg=CARD,
                     anchor="w").pack(side="left")
            self.check_labels[key] = mark

        tips = tk.Frame(v, bg="#F7F8FA")
        tips.pack(fill="x", pady=(14, 0))
        tk.Label(tips, text="统计时程序会自动滚动聊天并识别头像。\n"
                            "开始后请不要移动鼠标；按 ESC 或悬浮窗的“停止”可随时结束。",
                 font=F(8), fg=MUTED, bg="#F7F8FA", justify="left",
                 anchor="w").pack(fill="x", padx=12, pady=9)

    def _build_results_view(self):
        v = tk.Frame(self.views, bg=CARD)
        self.results_view = v
        self.result_empty = tk.Frame(v, bg=CARD)
        self.result_empty.pack(fill="both", expand=True)
        empty_box = tk.Frame(self.result_empty, bg=CARD)
        empty_box.place(relx=0.5, rely=0.36, anchor="center")
        cv = tk.Canvas(empty_box, width=160, height=120, bg=CARD,
                       highlightthickness=0)
        cv.pack()
        cv.create_oval(30, 12, 130, 112, outline="#EEF1F4", width=18)
        cv.create_arc(30, 12, 130, 112, start=90, extent=120, style="arc",
                      outline=GREEN, width=18)
        cv.create_arc(30, 12, 130, 112, start=215, extent=60, style="arc",
                      outline=ORANGE, width=18)
        cv.create_text(80, 56, text="?", font=F(22, True), fill="#C9CDD4")
        tk.Label(empty_box, text="还没有统计数据", font=F(12, True), fg=INK,
                 bg=CARD).pack(pady=(10, 2))
        tk.Label(empty_box, text="完成左侧三步后，点“开始自动计数”",
                 font=F(9), fg=MUTED, bg=CARD).pack()

        self.result_body = tk.Frame(v, bg=CARD)
        top = tk.Frame(self.result_body, bg=CARD)
        top.pack(fill="x")
        self.donut_canvas = tk.Canvas(top, width=230, height=230, bg=CARD,
                                      highlightthickness=0)
        self.donut_canvas.pack(side="left")
        stats = tk.Frame(top, bg=CARD)
        stats.pack(side="left", fill="both", expand=True, padx=(16, 0))
        self.stat_widgets = {}
        for who, name, color in (("self", self.settings.self_name, GREEN),
                                 ("other", self.settings.other_name, ORANGE)):
            box = tk.Frame(stats, bg=CARD)
            box.pack(fill="x", pady=(6, 0))
            head = tk.Frame(box, bg=CARD)
            head.pack(fill="x")
            tk.Canvas(head, width=8, height=8, bg=CARD, highlightthickness=0).pack(
                side="left", pady=(6, 0))
            dot = head.winfo_children()[-1]
            dot.create_oval(0, 0, 8, 8, fill=color, outline="")
            name_lbl = tk.Label(head, text=name, font=F(10, True), fg="#4E5969",
                                bg=CARD)
            name_lbl.pack(side="left", padx=(7, 0))
            line = tk.Frame(box, bg=CARD)
            line.pack(fill="x")
            num = tk.Label(line, text="0", font=F(34, True), fg=color, bg=CARD)
            num.pack(side="left")
            tk.Label(line, text="条", font=F(9), fg=MUTED, bg=CARD).pack(
                side="left", padx=(2, 0), pady=(14, 0))
            pct = tk.Label(line, text="0.0%", font=F(11, True), fg=INK, bg=CARD)
            pct.pack(side="right", pady=(18, 0))
            self.stat_widgets[who] = {"name": name_lbl, "num": num, "pct": pct}

        self.ratio_label = tk.Label(self.result_body, text="", font=F(15, True),
                                    fg=INK, bg=GREEN_SOFT, anchor="w",
                                    padx=14, pady=8)
        self.ratio_label.pack(fill="x", pady=(14, 0))
        self.insight_label = tk.Label(self.result_body, text="", font=F(9),
                                      fg="#4E5969", bg=CARD, anchor="w")
        self.insight_label.pack(fill="x", pady=(8, 0))
        self.warn_label = tk.Label(self.result_body, text="", font=F(8),
                                   fg="#B25E00", bg=ORANGE_SOFT, anchor="w",
                                   padx=10, pady=5, justify="left",
                                   wraplength=440)
        self.meta_label = tk.Label(self.result_body, text="", font=F(8),
                                   fg="#A9AEB8", bg=CARD, anchor="w",
                                   justify="left", wraplength=440)
        self.meta_label.pack(fill="x", pady=(10, 0))
        acts = tk.Frame(self.result_body, bg=CARD)
        acts.pack(fill="x", pady=(14, 0))
        RoundedButton(acts, "保存结果卡", command=self._save_card,
                      kind="primary", width=112, height=34, font_size=9,
                      bg=CARD).pack(side="left")
        RoundedButton(acts, "导出 CSV", command=self._export_csv,
                      kind="secondary", width=96, height=34, font_size=9,
                      bold=False, bg=CARD).pack(side="left", padx=(8, 0))
        RoundedButton(acts, "返回设置", command=self._show_setup,
                      kind="ghost", width=88, height=34, font_size=9,
                      bold=False, bg=CARD).pack(side="right")

    # -------------------------------------------------------------- footer
    def _build_footer(self, parent):
        tk.Frame(parent, bg=LINE, height=1).pack(fill="x", pady=(0, 7))
        row = tk.Frame(parent, bg=PAGE)
        row.pack(fill="x")
        self.status_dot = tk.Canvas(row, width=8, height=8, bg=PAGE,
                                    highlightthickness=0)
        self.status_dot.pack(side="left", pady=(3, 0))
        self.status_dot_id = self.status_dot.create_oval(0, 0, 8, 8,
                                                         fill="#C9CDD4",
                                                         outline="")
        self.status_label = tk.Label(row, text="准备就绪", font=F(9), fg=MUTED,
                                     bg=PAGE, anchor="w")
        self.status_label.pack(side="left", padx=(7, 0))
        label(row, f"v{VERSION} · 本地运行 · 不联网", 8, fg="#A9AEB8").pack(
            side="right")

    # --------------------------------------------------------------- helpers
    def _section(self, parent, num: int, title: str, sub: str):
        head = tk.Frame(parent, bg=CARD)
        head.pack(fill="x")
        badge = tk.Canvas(head, width=24, height=24, bg=CARD,
                          highlightthickness=0)
        badge.pack(side="left")
        draw_round_rect(badge, 0, 0, 23, 23, 8, fill=GREEN_SOFT, outline="")
        badge.create_text(12, 12, text=str(num), font=F(10, True),
                          fill=GREEN_DARK)
        box = tk.Frame(head, bg=CARD)
        box.pack(side="left", padx=(8, 0))
        label(box, title, 12, True).pack(anchor="w")
        label(box, sub, 8, fg=MUTED).pack(anchor="w")
        return head

    def _set_status(self, text: str, tone: str = "muted"):
        colors = {"muted": "#C9CDD4", "ok": GREEN, "warn": ORANGE,
                  "error": RED, "busy": GREEN}
        fgs = {"muted": MUTED, "ok": "#0B8A47", "warn": "#B25E00",
               "error": RED, "busy": "#0B8A47"}
        self.status_dot.itemconfigure(self.status_dot_id,
                                      fill=colors.get(tone, "#C9CDD4"))
        self.status_label.configure(text=text, fg=fgs.get(tone, MUTED))

    def _refresh_ready(self):
        has_region = self.settings.region_tuple is not None
        has_avatars = bool(self.settings.other_avatar and self.settings.self_avatar)
        self.start_btn.set_enabled(has_region and has_avatars)
        if not has_region:
            self.start_hint.configure(text="请先框选微信消息区域")
        elif not has_avatars:
            self.start_hint.configure(text="还差一个头像，导入或截取即可")
        else:
            self.start_hint.configure(text="准备就绪，可以开始自动计数")

    def _update_checks(self):
        has_region = self.settings.region_tuple is not None
        has_avatars = bool(self.settings.other_avatar and self.settings.self_avatar)
        for key, on in (("chat", True), ("region", has_region),
                        ("avatars", has_avatars)):
            mark = self.check_labels[key]
            mark.configure(text="✓" if on else "○",
                           fg=GREEN if on else "#C9CDD4")

    # ---------------------------------------------------------------- load state
    def _load_state(self):
        self.other_tile.set_image(self.settings.other_avatar or None)
        self.self_tile.set_image(self.settings.self_avatar or None)
        self._refresh_names()
        self._update_region_ui()
        self._update_checks()
        self._refresh_ready()

    def _refresh_names(self):
        if hasattr(self, "stat_widgets"):
            self.stat_widgets["self"]["name"].configure(
                text=self.settings.self_name or "我")
            self.stat_widgets["other"]["name"].configure(
                text=self.settings.other_name or "对方")

    def _update_region_ui(self):
        rect = self.settings.region_tuple
        if rect:
            self.region_dot.itemconfigure(self.region_dot_id, fill=GREEN)
            hwnd, title = winutil.window_at_point_excluding_pid(
                rect[0] + rect[2] // 2, rect[1] + rect[3] // 2)
            # Prefer the real WeChat window when the frame sits fully inside it;
            # another window (browser/editor) may cover the center right now.
            wechat = winutil.find_wechat_window()
            if wechat:
                wr = winutil.window_rect(wechat)
                if wr and winutil.rect_inside(wr, rect):
                    hwnd, title = wechat, winutil.window_title(wechat)
            if title:
                self._target_title = title
            if hwnd:
                self._target_hwnd = hwnd
            self.region_label.configure(text="区域已锁定")
            sub = f"{rect[2]} × {rect[3]} px"
            if title:
                sub += f"  ·  {title[:26]}"
            self.region_meta.configure(text=sub)
            self.region_meta.configure(fg="#4E5969")
        else:
            self.region_dot.itemconfigure(self.region_dot_id, fill="#C9CDD4")
            self.region_label.configure(text="尚未框选区域")
            self.region_meta.configure(
                text="把微信窗口放好后，点下方按钮框选。", fg=MUTED)

    # -------------------------------------------------------------- preview
    def _on_preview_resize(self, _event):
        if self._preview_after:
            self.root.after_cancel(self._preview_after)
        self._preview_after = self.root.after(120, self._render_preview)

    def _render_preview(self):
        self._preview_after = None
        cw = self.preview_canvas.winfo_width()
        ch = self.preview_canvas.winfo_height()
        if cw < 60:
            cw = 480
        if ch < 60:
            ch = 250
        scene = self._preview_scene
        if scene is None:
            im = self._placeholder_image(cw, ch)
        else:
            im = self._compose_preview(scene, self._preview_dets or {}, cw, ch)
        self._preview_photo = ImageTk.PhotoImage(im)
        self.preview_canvas.delete("all")
        self.preview_canvas.create_image(cw // 2, ch // 2,
                                         image=self._preview_photo,
                                         anchor="center")

    def _placeholder_image(self, w: int, h: int) -> Image.Image:
        im = Image.new("RGB", (max(100, w), max(100, h)), "#F7F8FA")
        d = ImageDraw.Draw(im)
        w, h = im.size
        d.rounded_rectangle((12, 12, w - 12, h - 12), radius=14,
                            outline="#DFE3E8", width=1)
        cx, cy = w // 2, h // 2 - 18
        d.ellipse((cx - 38, cy - 38, cx + 38, cy + 38), outline="#E9ECF0",
                  width=13)
        d.arc((cx - 38, cy - 38, cx + 38, cy + 38), 90, 220,
              fill=GREEN, width=13)
        d.arc((cx - 38, cy - 38, cx + 38, cy + 38), 230, 320,
              fill=ORANGE, width=13)
        if self.settings.region_tuple is not None:
            hint = "点「测试识别」查看当前区域的识别效果"
            sub = "区域已保存；微信移动后请重新框选"
        else:
            hint = "框选微信聊天区域后，这里显示识别预览"
            sub = "提示：先滑到最新消息，再开始统计"
        d.text((cx, cy + 64), hint, font=chart.font(12), fill="#86909C",
               anchor="mm")
        d.text((cx, cy + 86), sub, font=chart.font(10), fill="#B4B9C2",
               anchor="mm")
        return im

    def _compose_preview(self, scene: Image.Image, dets: dict,
                         cw: int, ch: int) -> Image.Image:
        canvas = Image.new("RGB", (cw, ch), "#F7F8FA")
        draw = ImageDraw.Draw(canvas)
        max_w, max_h = cw - 16, ch - 16
        im = ImageOps.contain(scene, (max_w, max_h), Image.LANCZOS)
        ox, oy = (cw - im.width) // 2, (ch - im.height) // 2
        canvas.paste(im, (ox, oy))
        draw.rectangle((ox, oy, ox + im.width - 1, oy + im.height - 1),
                       outline="#DFE3E8")
        sx = im.width / max(1, scene.width)
        sy = im.height / max(1, scene.height)
        for who, color, tag in (("other", ORANGE, "对方"),
                                ("self", GREEN, "我")):
            for d in dets.get(who, []):
                x0 = ox + int(d.x * sx)
                y0 = oy + int(d.y * sy)
                x1 = ox + int((d.x + d.w) * sx)
                y1 = oy + int((d.y + d.h) * sy)
                draw.rounded_rectangle((x0, y0, x1, y1), radius=4,
                                       outline=color, width=2)
                tw = 8 + len(tag) * 12
                ty = y0 - 19 if y0 - 19 > oy else y1 + 2
                draw.rounded_rectangle((x0, ty, x0 + tw, ty + 17), radius=5,
                                       fill=color)
                draw.text((x0 + 5, ty + 9), tag, font=chart.font(10, True),
                          fill="#FFFFFF", anchor="lm")
        return canvas

    def _draw_thumb(self):
        cv = self.thumb_canvas
        if self._region_crop is None:
            self._draw_thumb_placeholder()
            return
        im = ImageOps.fit(self._region_crop, (136, 96), Image.LANCZOS)
        cv.delete("all")
        self._thumb_photo = ImageTk.PhotoImage(im)
        cv.create_image(68, 48, image=self._thumb_photo, anchor="center")
        cv.create_rectangle(0, 0, 135, 95, outline=GREEN, width=1)

    def _detect(self, image: Image.Image) -> dict:
        matchers = self._matchers()
        frame = np.asarray(image.convert("RGB"))[:, :, ::-1].copy()
        return detect_both(frame, matchers)

    def _matchers(self) -> list[AvatarMatcher]:
        ms = []
        if self.settings.other_avatar:
            ms.append(AvatarMatcher(self.settings.other_avatar, "other",
                                    threshold=self.settings.threshold,
                                    side=self.settings.side_for("other")))
        if self.settings.self_avatar:
            ms.append(AvatarMatcher(self.settings.self_avatar, "self",
                                    threshold=self.settings.threshold,
                                    side=self.settings.side_for("self")))
        return ms

    def _set_preview_scene(self, scene: Image.Image, detect: bool = True):
        self._preview_scene = scene
        self._preview_dets = None
        self._show_setup()
        if detect and self.settings.other_avatar and self.settings.self_avatar:
            self.preview_badge.configure(text="识别中…", fg="#4E5969",
                                         bg=SOFT)
            self.root.update_idletasks()
            try:
                self._preview_dets = self._detect(scene)
                self._last_preview_good = True
            except Exception as exc:  # noqa: BLE001
                self._preview_dets = None
                self.preview_badge.configure(text="识别失败", fg="#B25E00",
                                             bg=ORANGE_SOFT)
                self.toast.show(f"识别失败：{exc}")
            self._update_preview_badge()
        else:
            self.preview_badge.configure(text="未识别", fg="#A9AEB8", bg=SOFT)
        self._render_preview()

    def _update_preview_badge(self):
        if not self._preview_dets:
            self.preview_badge.configure(text="未检测到头像", fg="#A9AEB8",
                                         bg=SOFT)
            return
        n_self = len(self._preview_dets.get("self", []))
        n_other = len(self._preview_dets.get("other", []))
        self.preview_badge.configure(
            text=f"本屏  对方 {n_other} · 我 {n_self}", fg=GREEN_DARK,
            bg=GREEN_SOFT)

    # --------------------------------------------------------------- actions
    def _choose_region(self):
        if self._running:
            return
        self._set_status("正在截取屏幕…", "busy")
        try:
            sel = selector.RegionSelector(self.root, "region", min_size=80)
            rect = sel.select()
        except Exception as exc:  # noqa: BLE001
            self._set_status("框选失败", "error")
            self.toast.show(f"框选失败：{exc}")
            return
        if not rect:
            self._set_status("已取消框选", "muted")
            return
        self.settings.set_region(rect)
        self.settings.save()
        self._region_crop = sel.crop
        self._update_region_ui()
        self._draw_thumb()
        self._update_checks()
        self._refresh_ready()
        self._set_status("区域已保存", "ok")
        if sel.crop is not None:
            self._set_preview_scene(sel.crop, detect=True)
            self._set_status("区域已保存 · 已识别当前画面", "ok")

    def _test_preview(self):
        if self._running:
            return
        rect = self.settings.region_tuple
        if not rect:
            self.toast.show("请先框选微信消息区域")
            return
        if not (self.settings.other_avatar and self.settings.self_avatar):
            self.toast.show("请先设置对方和自己的头像")
            return
        self._set_status("正在隐藏窗口并截取当前画面…", "busy")
        self.root.update_idletasks()
        self.root.withdraw()
        time.sleep(0.28)
        try:
            scene = winutil.capture_region(rect)
        except Exception as exc:  # noqa: BLE001
            self.root.deiconify()
            self._set_status("截取失败", "error")
            self.toast.show(f"截取失败：{exc}")
            return
        self.root.deiconify()
        self.root.lift()
        self.root.focus_force()
        self._region_crop = scene
        self._draw_thumb()
        self._set_preview_scene(scene, detect=True)
        if self._last_preview_good:
            self._set_status("识别完成，可对照红绿框检查", "ok")
        else:
            self._set_status("识别完成，未找到头像", "warn")

    def _import_avatar(self, who: str):
        if self._running:
            return
        path = filedialog.askopenfilename(
            parent=self.root, title="选择头像图片",
            filetypes=[("图片", "*.png *.jpg *.jpeg *.bmp *.webp"),
                       ("所有文件", "*.*")])
        if not path:
            return
        try:
            self.settings.import_avatar(path, who)
        except Exception as exc:  # noqa: BLE001
            self.toast.show(f"导入失败：{exc}")
            return
        self.settings.save()
        self._after_avatar_change(who)

    def _capture_avatar(self, who: str):
        if self._running:
            return
        try:
            sel = selector.RegionSelector(self.root, "avatar", min_size=16)
            rect = sel.select()
        except Exception as exc:  # noqa: BLE001
            self.toast.show(f"截取失败：{exc}")
            return
        if not rect or sel.crop is None:
            return
        try:
            self.settings.save_avatar_image(sel.crop, who)
        except Exception as exc:  # noqa: BLE001
            self.toast.show(f"保存头像失败：{exc}")
            return
        self.settings.save()
        self._after_avatar_change(who)

    def _after_avatar_change(self, who: str):
        tile = self.other_tile if who == "other" else self.self_tile
        tile.set_image(self.settings.avatar_path(who))
        self._update_checks()
        self._refresh_ready()
        self._set_status("头像已更新", "ok")
        if self._region_crop is not None:
            self._set_preview_scene(self._region_crop, detect=True)
        else:
            self.toast.show("头像已保存，框选区域后即可预览识别")

    def _on_name_changed(self, who: str):
        name = (self.other_name_var.get() if who == "other"
                else self.self_name_var.get()).strip()
        if not name:
            name = "对方" if who == "other" else "我"
        if who == "other":
            self.settings.other_name = name
        else:
            self.settings.self_name = name
        self._refresh_names()
        if self.result is not None:
            self._render_result(self.result)

    # ------------------------------------------------------------------- run
    def _start(self):
        if self._running or getattr(self, "_starting", False):
            return
        self._starting = True
        try:
            self._start_impl()
        except Exception as exc:  # noqa: BLE001
            LOG.exception("start failed")
            try:
                self.root.deiconify()
                self.root.lift()
            except tk.TclError:
                pass
            self._running = False
            self.engine = None
            messagebox.showerror(
                "无法开始统计",
                f"启动统计时出错：\n\n{exc}\n\n"
                "如果反复出现，请把 C:\\Users\\<你>\\AppData\\Roaming\\"
                "WeChatAvatarCounter\\app.log 发给开发者。")
        finally:
            self._starting = False

    def _start_impl(self):
        if self._running:
            return
        rect = self.settings.region_tuple
        if not rect:
            self.toast.show("请先框选微信消息区域")
            return
        if not (self.settings.other_avatar and self.settings.self_avatar):
            self.toast.show("请先设置对方和自己的头像")
            return
        try:
            matchers = self._matchers()
        except Exception as exc:  # noqa: BLE001
            self.toast.show(f"头像不可用：{exc}")
            return
        area = rect[2] * rect[3]
        sw = self.root.winfo_screenwidth() * self.root.winfo_screenheight()
        extra = ""
        if area > sw * 0.85:
            extra = "\n\n注意：框选区域接近全屏，悬浮计数器可能挡住部分内容。"
        cx = rect[0] + rect[2] // 2
        cy = rect[1] + rect[3] // 2
        target = winutil.find_wechat_window() or self._target_hwnd
        if not target:
            self.toast.show("没有找到微信窗口：请先打开微信并停在要统计的聊天")
            return
        under_hwnd, under = winutil.window_at_point_excluding_pid(cx, cy)
        LOG.info("start region=%s target=%s under=%s title=%s",
                 rect, target, under_hwnd, under)
        if target:
            wr = winutil.window_rect(target)
            if wr and not winutil.rect_inside(wr, rect, 2):
                extra += ("\n\n注意：框选区域有一部分不在微信窗口内，"
                          "可能统计不到那部分消息。")
        if under_hwnd and target and under_hwnd != target:
            extra += (f"\n\n注意：区域中心现在最前面的是「{under[:24]}」，"
                      "不是微信。开始后程序会先把微信窗口置前；"
                      "如果仍被挡住，会直接报错并停止。")
        msg = ("开始前请确认：\n\n"
               "1. 微信已打开目标聊天窗口\n"
               "2. 聊天已经滑到最新一条消息（最底部）\n"
               "3. 微信窗口在框选区域内，并且没有被其他窗口挡住\n\n"
               "点击开始后，程序会自动向上滚动并识别头像。"
               "期间请勿移动鼠标或操作键盘；按 ESC 或悬浮窗的“停止”可随时结束。"
               + extra)
        if not ConfirmDialog.ask(self.root, "开始自动计数", msg,
                                 ok_text="开始统计", cancel_text="再等等",
                                 icon="▶"):
            return
        self.settings.save()
        self.result = None
        counter = ScrollCounter(
            rect, matchers, step_ratio=self.settings.step_ratio,
            max_frames=self.settings.max_frames, target_hwnd=target,
            on_status=lambda text: self.queue.put(("status", text)),
            on_stats=lambda stats: self.queue.put(("stats", stats)))
        self.engine = counter
        self._running = True
        self.root.withdraw()
        self.root.update_idletasks()
        try:
            self.hud = HUD(self.root, rect, on_stop=self._stop_run)
        except Exception as exc:  # noqa: BLE001
            self.root.deiconify()
            self._running = False
            self.engine = None
            self.toast.show(f"无法显示悬浮窗：{exc}")
            return
        self._set_status("正在统计…", "busy")
        threading.Thread(target=self._run_engine, args=(counter,),
                         daemon=True).start()
        try:
            self.toast.show("开始统计：主窗口已隐藏，右上角悬浮窗显示进度（ESC 停止）",
                            3200)
        except tk.TclError:
            pass

    def _run_engine(self, counter: ScrollCounter):
        try:
            result = counter.run()
        except Exception as exc:  # noqa: BLE001
            LOG.exception("engine crashed")
            result = RunResult(0, 0, [], 0, 0, 0.0, "error",
                               window_title="", warning=str(exc))
        self.queue.put(("done", result))

    def _stop_run(self):
        if self.engine is not None:
            self.engine.stop()

    def _poll_queue(self):
        try:
            while True:
                kind, payload = self.queue.get_nowait()
                if kind == "stats" and self.hud is not None:
                    self.hud.update(payload)
                elif kind == "status" and self.hud is not None:
                    self.hud.status(payload)
                elif kind == "done":
                    self._finish_run(payload)
        except queue.Empty:
            pass
        except Exception:  # never let the poll loop die and freeze the UI
            import traceback
            traceback.print_exc()
        finally:
            try:
                self.root.after(80, self._poll_queue)
            except tk.TclError:
                pass

    def _finish_run(self, result: RunResult):
        self._running = False
        self.engine = None
        if self.hud is not None:
            self.hud.close()
            self.hud = None
        try:
            self.root.deiconify()
            self.root.attributes("-topmost", True)
            self.root.lift()
            self.root.focus_force()
            self.root.after(350, lambda: self.root.attributes("-topmost", False))
        except tk.TclError:
            pass
        self.result = result
        self._render_result(result)
        self._show_results()
        if result.stopped == "error":
            self._set_status("统计中断：" + (result.warning or "未知错误"), "error")
            self.toast.show("统计中断：" + (result.warning or "未知错误"))
        elif result.stopped == "user":
            self._set_status("已手动停止，结果为已完成部分", "warn")
        else:
            self._set_status(f"统计完成 · 共 {result.self_count + result.other_count} 条",
                             "ok")
            self.toast.show("统计完成")

    # ---------------------------------------------------------------- results
    def _show_setup(self):
        self.view_badge.configure(text="识别预览", fg=GREEN_DARK, bg=GREEN_SOFT)
        if hasattr(self, "results_view"):
            self.results_view.pack_forget()
        self.setup_view.pack(fill="both", expand=True)
        self._render_preview()

    def _show_results(self):
        if self.result is None:
            self._show_setup()
            return
        self.view_badge.configure(text="统计结果", fg="#B25E00", bg=ORANGE_SOFT)
        self.setup_view.pack_forget()
        self.results_view.pack(fill="both", expand=True)

    def _render_result(self, result: RunResult):
        total = result.self_count + result.other_count
        self.result_empty.pack_forget()
        self.result_body.pack(fill="both", expand=True)
        for who, count in (("self", result.self_count),
                           ("other", result.other_count)):
            wg = self.stat_widgets[who]
            wg["num"].configure(text=str(count))
            pct = count / total * 100 if total else 0.0
            wg["pct"].configure(text=f"{pct:.1f}%")
        donut = chart.donut_image(result.self_count, result.other_count, 230,
                                  bg=CARD)
        self._donut_photo = ImageTk.PhotoImage(donut)
        self.donut_canvas.delete("all")
        self.donut_canvas.create_image(115, 115, image=self._donut_photo,
                                       anchor="center")
        if total:
            if result.other_count:
                ratio = result.self_count / result.other_count
                ratio_text = f"我 : 对方 = {ratio:.2f} : 1"
            else:
                ratio_text = "我 : 对方 = 对方 0 条"
        else:
            ratio_text = "没有统计到消息"
        self.ratio_label.configure(text=ratio_text)
        diff = result.self_count - result.other_count
        if total == 0:
            insight = "试着先点“测试识别”，确认红绿框能框住头像。"
        elif diff == 0:
            insight = "势均力敌，一来一回刚刚好。"
        elif diff > 0:
            insight = f"你比对方多发了 {diff} 条消息。"
        else:
            insight = f"对方比你多发了 {-diff} 条消息。"
        self.insight_label.configure(text=insight)
        meta = (f"扫描 {result.frames} 帧 · 滚动 {result.scroll_px} px · "
                f"用时 {result.elapsed:.0f} 秒 · "
                f"{STOP_TEXT.get(result.stopped, result.stopped)}")
        if result.window_title:
            meta = f"{result.window_title[:30]}  ·  " + meta
        self.meta_label.configure(text=meta)
        warn = result.warning
        if result.stopped != "top" and not warn:
            warn = {"user": "你提前停止了统计，结果只覆盖已经滚动过的部分。",
                    "limit": "到达扫描上限，结果可能不完整。",
                    "error": "统计过程中出现错误。",
                    }.get(result.stopped, "")
        if warn:
            self.warn_label.configure(text="⚠  " + warn)
            self.warn_label.pack(fill="x", pady=(10, 0), before=self.meta_label)
        else:
            self.warn_label.pack_forget()

    # ---------------------------------------------------------------- exports
    def _card_meta(self) -> str:
        r = self.result
        if not r:
            return ""
        bits = [f"扫描 {r.frames} 帧", f"用时 {r.elapsed:.0f} 秒"]
        if r.window_title:
            bits.insert(0, r.window_title[:24])
        if r.stopped != "top":
            bits.append(STOP_TEXT.get(r.stopped, r.stopped))
        return " · ".join(bits)

    def _save_card(self):
        if not self.result:
            self.toast.show("还没有统计结果")
            return
        path = filedialog.asksaveasfilename(
            parent=self.root, title="保存结果卡",
            initialdir=config.exports_dir(),
            initialfile=config.default_export_name("wechat_counts", "png"),
            defaultextension=".png",
            filetypes=[("PNG 图片", "*.png")])
        if not path:
            return
        try:
            chart.save_result_card(
                path, self_n=self.result.self_count,
                other_n=self.result.other_count,
                self_name=self.settings.self_name or "我",
                other_name=self.settings.other_name or "对方",
                subtitle=self.result.window_title[:28],
                meta=self._card_meta())
        except Exception as exc:  # noqa: BLE001
            self.toast.show(f"保存失败：{exc}")
            return
        self.settings.last_export_dir = os.path.dirname(path)
        self.settings.save()
        self.toast.show("结果卡已保存")

    def _export_csv(self):
        if not self.result:
            self.toast.show("还没有统计结果")
            return
        path = filedialog.asksaveasfilename(
            parent=self.root, title="导出消息明细",
            initialdir=config.exports_dir(),
            initialfile=config.default_export_name("wechat_messages", "csv"),
            defaultextension=".csv",
            filetypes=[("CSV 表格", "*.csv")])
        if not path:
            return
        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as fh:
                writer = csv.writer(fh)
                writer.writerow(["序号", "身份", "昵称", "内容坐标", "首次出现帧",
                                 "首次出现秒", "匹配分"])
                for i, m in enumerate(self.result.messages, 1):
                    writer.writerow([
                        i, "self" if m.label == "self" else "other",
                        self.settings.self_name if m.label == "self"
                        else self.settings.other_name,
                        round(m.content_y, 1), m.first_frame,
                        round(m.first_time, 2), round(m.score, 3),
                    ])
        except Exception as exc:  # noqa: BLE001
            self.toast.show(f"导出失败：{exc}")
            return
        self.settings.last_export_dir = os.path.dirname(path)
        self.settings.save()
        self.toast.show("CSV 已导出")

    # ----------------------------------------------------------------- dialogs
    def _show_help(self):
        HelpDialog(self.root)

    def _show_advanced(self):
        dlg = AdvancedDialog(self.root, self.settings)
        self.root.wait_window(dlg.win)
        if dlg.saved:
            self.settings.save()
            self.toast.show("高级设置已保存")
            if self._preview_scene is not None:
                self._set_preview_scene(self._preview_scene, detect=True)

    def _on_close(self):
        if self._running:
            if not ConfirmDialog.ask(self.root, "正在统计",
                                     "统计还没有结束。确定要停止并退出吗？",
                                     ok_text="停止并退出", cancel_text="继续统计",
                                     icon="!"):
                return
            self._stop_run()
        try:
            self.settings.save()
        except Exception:  # noqa: BLE001
            pass
        self.root.destroy()


# ---------------------------------------------------------------- dialogs


class HelpDialog(tk.Toplevel):
    def __init__(self, parent: tk.Misc):
        super().__init__(parent)
        self.overrideredirect(True)
        self.configure(bg=LINE)
        self.attributes("-topmost", True)
        outer = tk.Frame(self, bg=CARD)
        outer.pack(fill="both", expand=True, padx=1, pady=1)
        head = tk.Frame(outer, bg=CARD, padx=24, pady=16)
        head.pack(fill="x")
        tk.Label(head, text="使用说明", font=F(15, True), fg=INK,
                 bg=CARD).pack(side="left")
        close = tk.Label(head, text="✕", font=F(12), fg=MUTED, bg=CARD,
                         cursor="hand2")
        close.pack(side="right")
        close.bind("<Button-1>", lambda _e: self.destroy())
        tk.Frame(outer, bg=LINE, height=1).pack(fill="x")
        body = tk.Frame(outer, bg=CARD, padx=24, pady=16)
        body.pack(fill="both", expand=True)
        content = tk.Text(body, font=F(9), fg="#4E5969", bg=CARD, bd=0,
                          highlightthickness=0, wrap="word", width=58,
                          height=24, spacing1=2, spacing3=6,
                          cursor="arrow")
        content.pack(fill="both", expand=True)
        content.tag_configure("h", font=F(11, True), foreground=INK,
                              spacing1=10, spacing3=4)
        content.tag_configure("g", foreground=GREEN_DARK, font=F(9, True))
        content.insert("end", "四步开始统计\n", "h")
        content.insert("end",
                       "1. 把微信窗口放到屏幕上，打开要统计的聊天，滑到最新一条消息。\n"
                       "2. 点“框选区域”，只框住聊天记录区域（不要包含输入框和侧栏）。\n"
                       "3. 分别导入“对方”和“我”的头像。用微信头像原图效果最好，"
                       "也可以用“截取”直接从屏幕上框。\n"
                       "4. 点“测试识别”，确认预览里的红绿框能框住消息头像，"
                       "再点“开始自动计数”。\n\n")
        content.insert("end", "统计过程中\n", "h")
        content.insert("end",
                       "程序会把微信窗口置前，自动向上滚动，直到聊天记录开头。"
                       "顶部悬浮窗会实时显示双方条数；按 ESC 或点悬浮窗的“停止”"
                       "可随时结束。开始后请不要动鼠标，否则可能打断滚动。\n\n")
        content.insert("end", "计数口径\n", "h")
        content.insert("end",
                       "每出现一次头像就计一条消息，因此图片、视频、链接、合并转发"
                       "也会计入。微信不会在每条消息旁都显示头像（连续消息可能省略），"
                       "与微信自身的条数可能略有差异。群聊会统计所有出现该头像的消息，"
                       "建议只对单聊使用。\n\n")
        content.insert("end", "识别不准怎么办\n", "h")
        content.insert("end",
                       "· 重新导入更清晰的头像原图；\n"
                       "· 在“高级设置”里调低/调高匹配阈值；\n"
                       "· 确认区域只包含聊天记录，且聊天窗口没有被其他窗口遮挡；\n"
                       "· 用“测试识别”逐个检查误报和漏报，再开始。\n\n")
        content.insert("end", "隐私\n", "h")
        content.insert("end",
                       "所有截图和识别都在本机内存中完成，不联网、不上传；"
                       "程序只使用头像模板和屏幕像素，不读取聊天文字。")
        content.configure(state="disabled")
        foot = tk.Frame(outer, bg=CARD, padx=24, pady=12)
        foot.pack(fill="x")
        RoundedButton(foot, "知道了", command=self.destroy, kind="primary",
                      width=100, height=34, font_size=9, bg=CARD).pack(
            side="right")
        self.bind("<Escape>", lambda _e: self.destroy())
        self.update_idletasks()
        w, h = 620, 600
        center_over(self, parent, w, h)
        self.grab_set()
        self.focus_force()

    def destroy(self):
        try:
            self.grab_release()
        except tk.TclError:
            pass
        super().destroy()


class AdvancedDialog:
    def __init__(self, parent: tk.Misc, settings: config.Settings):
        self.saved = False
        self.win = tk.Toplevel(parent)
        self.win.title("高级设置")
        self.win.configure(bg=CARD)
        self.win.resizable(False, False)
        self.win.transient(parent)
        self.win.attributes("-topmost", True)
        self.settings = settings
        body = tk.Frame(self.win, bg=CARD, padx=24, pady=18)
        body.pack(fill="both", expand=True)
        tk.Label(body, text="高级设置", font=F(15, True), fg=INK, bg=CARD).pack(
            anchor="w")
        tk.Label(body, text="通常保持默认即可；识别不稳时再调整。", font=F(8),
                 fg=MUTED, bg=CARD).pack(anchor="w", pady=(2, 12))

        self.threshold = tk.DoubleVar(value=settings.threshold)
        self.step = tk.DoubleVar(value=settings.step_ratio)
        self.frames = tk.IntVar(value=settings.max_frames)
        self.other_side = tk.StringVar(
            value={"left": "靠左", "right": "靠右", "any": "不限"}.get(
                settings.other_side, "靠左"))
        self.self_side = tk.StringVar(
            value={"left": "靠左", "right": "靠右", "any": "不限"}.get(
                settings.self_side, "靠右"))

        self._slider(body, "匹配阈值", self.threshold, 0.55, 0.95, 0.01,
                     "越高越严格；误报多时调高，漏报多时调低。")
        self._slider(body, "每次滚动比例", self.step, 0.20, 0.60, 0.01,
                     "每次滚动的画面比例；越大越快，但相邻画面重叠越少。")
        self._slider(body, "最大扫描帧数", self.frames, 100, 3000, 10,
                     "到达上限会自动停止；1000 帧约可覆盖很长的聊天。")

        side_row = tk.Frame(body, bg=CARD)
        side_row.pack(fill="x", pady=(10, 0))
        tk.Label(side_row, text="头像位置", font=F(9, True), fg="#4E5969",
                 bg=CARD).pack(side="left")
        tk.Label(side_row, text="对方", font=F(8), fg=MUTED, bg=CARD).pack(
            side="left", padx=(12, 4))
        ttk.Combobox(side_row, textvariable=self.other_side, width=6,
                     values=["靠左", "靠右", "不限"], state="readonly").pack(
            side="left")
        tk.Label(side_row, text="我", font=F(8), fg=MUTED, bg=CARD).pack(
            side="left", padx=(10, 4))
        ttk.Combobox(side_row, textvariable=self.self_side, width=6,
                     values=["靠左", "靠右", "不限"], state="readonly").pack(
            side="left")
        tk.Label(body, text="默认对方在左、自己在右；改成“不限”会扫描整个宽度。",
                 font=F(7), fg="#A9AEB8", bg=CARD).pack(anchor="w", pady=(4, 12))

        acts = tk.Frame(body, bg=CARD)
        acts.pack(fill="x", pady=(8, 0))
        RoundedButton(acts, "恢复默认", command=self._reset, kind="ghost",
                      width=86, height=34, font_size=9, bold=False,
                      bg=CARD).pack(side="left")
        RoundedButton(acts, "取消", command=self.win.destroy, kind="secondary",
                      width=80, height=34, font_size=9, bold=False,
                      bg=CARD).pack(side="right")
        RoundedButton(acts, "保存", command=self._save, kind="primary",
                      width=92, height=34, font_size=9, bg=CARD).pack(
            side="right", padx=(8, 0))
        self.win.bind("<Escape>", lambda _e: self.win.destroy())
        self.win.update_idletasks()
        w = 480
        h = self.win.winfo_reqheight()
        center_over(self.win, parent, w, h)
        self.win.grab_set()
        self.win.focus_force()

    def _slider(self, parent, title, var, lo, hi, res, hint):
        box = tk.Frame(parent, bg=CARD)
        box.pack(fill="x", pady=(8, 0))
        head = tk.Frame(box, bg=CARD)
        head.pack(fill="x")
        tk.Label(head, text=title, font=F(9, True), fg="#4E5969",
                 bg=CARD).pack(side="left")
        value = tk.Label(head, text="", font=F(9, True), fg=GREEN_DARK,
                         bg=CARD)
        value.pack(side="right")

        def fmt(v):
            if isinstance(var, tk.IntVar):
                return str(int(float(v)))
            return f"{float(v):.2f}"

        value.configure(text=fmt(var.get() or lo))
        scale = tk.Scale(box, from_=lo, to=hi, resolution=res,
                         orient="horizontal", variable=var, showvalue=False,
                         bg=CARD, highlightthickness=0, troughcolor=SOFT,
                         sliderrelief="flat", bd=0, sliderlength=16,
                         activebackground=GREEN, fg=INK,
                         command=lambda v: value.configure(text=fmt(v)))
        scale.pack(fill="x", pady=(2, 0))
        tk.Label(box, text=hint, font=F(7), fg="#A9AEB8", bg=CARD,
                 anchor="w").pack(fill="x")

    def _reset(self):
        self.threshold.set(0.78)
        self.step.set(0.42)
        self.frames.set(900)
        self.other_side.set("靠左")
        self.self_side.set("靠右")

    def _save(self):
        self.settings.threshold = float(self.threshold.get())
        self.settings.step_ratio = float(self.step.get())
        self.settings.max_frames = int(self.frames.get())
        self.settings.other_side = {"靠左": "left", "靠右": "right",
                                    "不限": "any"}[self.other_side.get()]
        self.settings.self_side = {"靠左": "left", "靠右": "right",
                                   "不限": "any"}[self.self_side.get()]
        self.saved = True
        self.win.destroy()


def main():
    winutil.enable_dpi_awareness()
    setup_logging()
    root = tk.Tk()
    App(root)
    root.mainloop()


if __name__ == "__main__":
    main()
