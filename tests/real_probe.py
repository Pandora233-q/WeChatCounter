"""Probe the matcher on a saved screenshot.

Example:
    python tests/real_probe.py --shot shot.png --rect 424,118,556,424

The screenshot can be taken with any tool (Win+Shift+S, the preview canvas,
etc.).  Avatars default to tests/fixtures/self.png and other.png.
"""
from __future__ import annotations

import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cv2
import numpy as np
from PIL import Image

from detect import AvatarMatcher, detect_both, draw_detections

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FIX = os.path.join(ROOT, "tests", "fixtures")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--shot", required=True, help="screenshot path")
    ap.add_argument("--rect", default="0,0,0,0",
                    help="x,y,w,h in the screenshot; 0,0,0,0 = whole image")
    ap.add_argument("--threshold", type=float, default=0.70)
    args = ap.parse_args()

    img = Image.open(args.shot).convert("RGB")
    x, y, w, h = (int(v) for v in args.rect.split(","))
    if w <= 0 or h <= 0:
        x = y = 0
        w, h = img.size
    pane = np.asarray(img.crop((x, y, x + w, y + h)))[:, :, ::-1].copy()
    matchers = [
        AvatarMatcher(os.path.join(FIX, "other.png"), "other",
                      threshold=args.threshold, side=None),
        AvatarMatcher(os.path.join(FIX, "self.png"), "self",
                      threshold=args.threshold, side=None),
    ]
    t0 = time.perf_counter()
    dets = detect_both(pane, matchers)
    dt = (time.perf_counter() - t0) * 1000
    print(f"region {w}x{h}, {dt:.1f} ms")
    for label, items in dets.items():
        print(label, [(d.x, d.y, d.w, d.h, round(d.score, 3)) for d in items])
    vis = draw_detections(pane, dets)
    out = os.path.join(ROOT, "tests", "_probe.png")
    cv2.imwrite(out, vis)
    Image.fromarray(vis[:, :, ::-1]).save(out.replace(".png", "_big.png"))
    print("saved", out)


if __name__ == "__main__":
    main()
