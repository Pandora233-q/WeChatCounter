"""Donut chart and shareable result card, rendered with Pillow."""
from __future__ import annotations

import math
import os
import time

from PIL import Image, ImageDraw, ImageFont

SELF = "#07C160"
OTHER = "#F2994A"
INK = "#1D2129"
MUTED = "#86909C"
TRACK = "#EDF1F5"
PAGE = "#F5F7F9"
WHITE = "#FFFFFF"

BOLD_FONT = "C:/Windows/Fonts/msyhbd.ttc"
FONT = "C:/Windows/Fonts/msyh.ttc"


def font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont:
    path = BOLD_FONT if bold else FONT
    try:
        return ImageFont.truetype(path, size)
    except OSError:
        return ImageFont.load_default()


def _text(draw, xy, s, f, fill, anchor="la"):
    draw.text(xy, s, font=f, fill=fill, anchor=anchor)


def _arc_points(cx, cy, r, angle):
    a = math.radians(angle)
    return cx + r * math.cos(a), cy + r * math.sin(a)


def donut_image(self_n: int, other_n: int, size: int = 260,
                bg: str = WHITE, show_total: bool = True) -> Image.Image:
    """Rounded donut. Returns an RGB image of ``size`` x ``size``."""
    im = Image.new("RGB", (size, size), bg)
    d = ImageDraw.Draw(im)
    pad = size * 0.085
    ring = max(10, int(size * 0.135))
    bbox = (pad, pad, size - pad, size - pad)
    d.arc(bbox, 0, 360, fill=TRACK, width=ring)
    total = max(0, self_n) + max(0, other_n)
    if total:
        cx = cy = size / 2.0
        r = (size - 2 * pad) / 2.0
        start = -90.0
        gap = 2.0
        for value, color in ((max(0, self_n), SELF), (max(0, other_n), OTHER)):
            if value <= 0:
                continue
            extent = 360.0 * value / total
            a0 = start + gap / 2
            a1 = start + extent - gap / 2
            if a1 <= a0:
                a0, a1 = start, start + extent
            d.arc(bbox, a0, a1, fill=color, width=ring)
            for ang in (a0, a1):
                ex, ey = _arc_points(cx, cy, r, ang)
                d.ellipse((ex - ring / 2, ey - ring / 2,
                           ex + ring / 2, ey + ring / 2), fill=color)
            start += extent
    if show_total:
        _text(d, (size / 2, size / 2 - size * 0.045), str(total),
              font(int(size * 0.21), True), INK, "mm")
        _text(d, (size / 2, size / 2 + size * 0.105), "条消息",
              font(int(size * 0.055)), MUTED, "mm")
    return im


def _pill(d, box, radius, fill):
    d.rounded_rectangle(box, radius=radius, fill=fill)


def result_card(self_n: int, other_n: int, self_name: str, other_name: str,
                subtitle: str = "", meta: str = "") -> Image.Image:
    """A 1200x720 shareable card."""
    W, H = 1200, 720
    im = Image.new("RGB", (W, H), PAGE)
    d = ImageDraw.Draw(im)
    d.rounded_rectangle((36, 36, W - 36, H - 36), radius=30, fill=WHITE)

    # header
    d.rounded_rectangle((80, 76, 136, 132), radius=17, fill=SELF)
    _text(d, (108, 104), "聊", font(30, True), WHITE, "mm")
    _text(d, (156, 86), "微信聊天计数器", font(30, True), INK)
    _text(d, (156, 124), "按头像识别 · 本地离线统计", font(15), MUTED)
    stamp = time.strftime("%Y-%m-%d %H:%M")
    _text(d, (W - 80, 92), stamp, font(15), MUTED, "ra")
    if subtitle:
        _text(d, (W - 80, 120), subtitle[:28], font(15), MUTED, "ra")

    # donut
    size = 390
    donut = donut_image(max(0, self_n), max(0, other_n), size, WHITE)
    im.paste(donut, (76, 210))
    total = max(0, self_n) + max(0, other_n)
    if total:
        ratio = self_n / other_n if other_n else None
        if ratio is None:
            ratio_s = "对方 0 条"
        else:
            ratio_s = f"我 : 对方 = {ratio:.2f} : 1"
        _text(d, (271, 618), ratio_s, font(23, True), INK, "mm")
    else:
        _text(d, (271, 618), "还没有统计到消息", font(20, True), MUTED, "mm")

    # right column
    x = 570
    rows = ((self_name, self_n, SELF, "我"), (other_name, other_n, OTHER, "对方"))
    y = 214
    for (name, value, color, tag) in rows:
        d.ellipse((x, y + 12, x + 14, y + 26), fill=color)
        shown = tag if not name or name == tag else f"{tag} · {name[:10]}"
        _text(d, (x + 26, y), shown, font(18), MUTED)
        _text(d, (x, y + 26), f"{value}", font(78, True), color)
        pct = (value / total * 100) if total else 0.0
        _text(d, (x + 150, y + 78), f"条   {pct:.1f}%", font(20), INK)
        y += 158

    # insight
    if total:
        diff = self_n - other_n
        if diff == 0:
            insight = "势均力敌，一来一回刚刚好"
        elif diff > 0:
            insight = f"你比对方多发了 {diff} 条消息"
        else:
            insight = f"对方比你多发了 {-diff} 条消息"
        _pill(d, (x, 552, x + 540, 606), 27, "#F2FBF6")
        _text(d, (x + 24, 579), insight, font(20, True), "#0B8A47", "lm")

    # footer
    d.line((80, 636, W - 80, 636), fill="#EEF1F4", width=1)
    _text(d, (80, 660), meta or "统计口径：每条消息左侧或右侧的头像出现一次计一条",
          font(14), MUTED)
    _text(d, (W - 80, 660), "WeChat Avatar Counter", font(14), MUTED, "ra")
    return im


def save_result_card(path: str, **kwargs) -> str:
    im = result_card(**kwargs)
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    im.save(path, "PNG")
    return path
