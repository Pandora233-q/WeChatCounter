"""Offline tests: render a tall chat, scroll through it, check the count.

No screen interaction; this exercises the real matcher, motion estimator and
count state on synthetic frames.
"""
from __future__ import annotations

import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np
from PIL import Image, ImageDraw, ImageFont

import motion
from detect import AvatarMatcher, Detection, detect_both
from engine import CountState

HERE = os.path.dirname(os.path.abspath(__file__))
SELF = os.path.join(HERE, "fixtures", "self.png")
OTHER = os.path.join(HERE, "fixtures", "other.png")

FONT = "C:/Windows/Fonts/msyh.ttc"
VIEW_W, VIEW_H = 560, 420
ROW_STEP = 74
DOC_W = VIEW_W


def rounded(draw, box, radius, fill, outline=None):
    draw.rounded_rectangle(box, radius=radius, fill=fill, outline=outline)


def render_document() -> tuple[Image.Image, list[str]]:
    rng = random.Random(7)
    self_im = Image.open(SELF).convert("RGB").resize((42, 42), Image.LANCZOS)
    other_im = Image.open(OTHER).convert("RGB").resize((46, 46), Image.LANCZOS)
    rows: list[tuple[str, str]] = []
    picks = ["other", "other", "self", "other", "self", "self", "other", "self",
             "other", "other", "self", "other", "self", "other", "self", "self",
             "other", "self", "other", "self", "other", "other", "self"]
    snippets = ["中午吃什么？", "随便，你定", "那去楼下那家", "好呀好呀",
                "我大概十分钟后到", "先帮我占个位置", "收到收到", "今天好热",
                "下午有雨记得带伞", "知道啦", "你昨晚发我的链接在哪",
                "我再翻一下", "找到了", "这个真不错", "下次一起去",
                "好啊", "我先把文件整理一下", "不急", "慢慢来", "那我先忙了"]
    for i in range(23):
        label = picks[i]
        text = snippets[i % len(snippets)]
        rows.append((label, text))
    height = 40 + len(rows) * ROW_STEP + 80
    doc = Image.new("RGB", (DOC_W, height), (245, 245, 245))
    draw = ImageDraw.Draw(doc)
    font = ImageFont.truetype(FONT, 15)
    for i, (label, text) in enumerate(rows):
        y = 40 + i * ROW_STEP
        if label == "other":
            av = other_im
            doc.paste(av, (10, y + 6))
            bx0 = 10 + av.width + 10
            box = (bx0, y, bx0 + 330, y + 50)
            rounded(draw, box, 10, (255, 255, 255))
            draw.text((bx0 + 16, y + 15), text, font=font, fill=(30, 30, 30))
        else:
            av = self_im
            doc.paste(av, (DOC_W - 10 - av.width, y + 6))
            bx1 = DOC_W - 10 - av.width - 10
            box = (bx1 - 300, y, bx1, y + 50)
            rounded(draw, box, 10, (149, 236, 105))
            draw.text((box[0] + 16, y + 15), text, font=font, fill=(25, 35, 20))
    return doc, [r[0] for r in rows]


def main() -> int:
    doc, truth = render_document()
    offsets = list(range(doc.height - VIEW_H, 0, -110)) + [0]
    print(f"document {doc.size}, {len(truth)} messages, {len(offsets)} frames "
          f"(self={truth.count('self')}, other={truth.count('other')})")
    matchers = [
        AvatarMatcher(OTHER, "other", threshold=0.78, side="left"),
        AvatarMatcher(SELF, "self", threshold=0.78, side="right"),
    ]
    state = CountState()
    prev = None
    prev_dets = {"self": [], "other": []}
    errors = 0
    for idx, offset in enumerate(offsets):
        frame = doc.crop((0, offset, VIEW_W, offset + VIEW_H))
        arr = np.asarray(frame)[:, :, ::-1].copy()
        dets = detect_both(arr, matchers)
        delta = 0
        if prev is not None:
            delta, score = motion.estimate_shift(prev, frame, "up", max_shift=300)
            if delta is None:
                print("  frame", idx, "no shift")
                delta = 110
                errors += 1
            elif abs(delta - 110) > 2:
                print("  frame", idx, "shift", delta, "score", round(score, 3))
        state.ingest(idx, idx * 110.0, float(delta), dets,
                     idx * 0.5)
        counts = state.counts()
        if idx in (0, 3, len(offsets) // 2, len(offsets) - 1):
            print(f"  frame {idx:02d} offset {offset:4d} shift {delta:3d} "
                  f"self {counts['self']} other {counts['other']}")
        prev = frame
        prev_dets = dets
    counts = state.counts()
    print("result:", counts, "truth:", {"self": truth.count("self"),
                                        "other": truth.count("other")})
    ok = (counts["self"] == truth.count("self")
          and counts["other"] == truth.count("other"))
    print("PASS" if ok else "FAIL")

    # --- pinned avatar & duplicate protection ---------------------------------
    st = CountState()
    for f in range(6):
        dets = {
            "self": [Detection("self", 10, 20, 30, 30, 0.99)],       # fixed UI icon
            "other": [Detection("other", 100, 100 + f * 50, 35, 35, 0.99)],  # moves
        }
        st.ingest(f, f * 50.0, 50.0, dets)
    print("pinned test:", st.counts(), "pinned_removed:", st.pinned_removed)
    pinned_ok = st.counts() == {"self": 0, "other": 1, "total": 1}
    print("PASS" if pinned_ok else "FAIL")
    return 0 if (ok and pinned_ok and errors == 0) else 1


if __name__ == "__main__":
    raise SystemExit(main())
