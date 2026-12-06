"""Multi-scale avatar template matching.

The avatars shown in WeChat are small (roughly 24-90 px).  Matching is done on
a half-resolution grayscale frame for speed, then every surviving candidate is
re-scored at full resolution with a small local search over position and width.
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np
from PIL import Image, ImageOps

# Absolute on-screen avatar heights we try, in pixels.
AVATAR_SIZES: tuple[int, ...] = (16, 19, 22, 26, 30, 35, 40, 47, 55, 64, 75, 88, 104)


@dataclass
class Detection:
    label: str
    x: int
    y: int
    w: int
    h: int
    score: float

    @property
    def cx(self) -> float:
        return self.x + self.w / 2.0

    @property
    def cy(self) -> float:
        return self.y + self.h / 2.0

    @property
    def box(self) -> tuple[int, int, int, int]:
        return self.x, self.y, self.w, self.h

    def iou(self, other: "Detection") -> float:
        ax1, ay1, ax2, ay2 = self.x, self.y, self.x + self.w, self.y + self.h
        bx1, by1, bx2, by2 = other.x, other.y, other.x + other.w, other.y + other.h
        ix1, iy1 = max(ax1, bx1), max(ay1, by1)
        ix2, iy2 = min(ax2, bx2), min(ay2, by2)
        iw, ih = max(0, ix2 - ix1), max(0, iy2 - iy1)
        inter = iw * ih
        if inter <= 0:
            return 0.0
        union = self.w * self.h + other.w * other.h - inter
        return inter / float(union)


def load_avatar_bgr(path: str) -> np.ndarray:
    im = Image.open(path)
    im = ImageOps.exif_transpose(im)
    if im.mode in ("RGBA", "LA", "P"):
        im = im.convert("RGBA")
        bg = Image.new("RGBA", im.size, (255, 255, 255, 255))
        im = Image.alpha_composite(bg, im).convert("RGB")
    else:
        im = im.convert("RGB")
    s = min(im.size)
    left = (im.width - s) // 2
    top = (im.height - s) // 2
    im = im.crop((left, top, left + s, top + s))
    if im.width > 512:
        im = im.resize((512, 512), Image.LANCZOS)
    return cv2.cvtColor(np.asarray(im), cv2.COLOR_RGB2BGR)


def _nms(items: list[Detection], iou_threshold: float = 0.35,
         limit: int = 80) -> list[Detection]:
    items = sorted(items, key=lambda d: d.score, reverse=True)
    kept: list[Detection] = []
    for d in items:
        if all(d.iou(k) <= iou_threshold or
               abs(d.cx - k.cx) > max(d.w, k.w) * 0.55 or
               abs(d.cy - k.cy) > max(d.h, k.h) * 0.55 for k in kept):
            kept.append(d)
        if len(kept) >= limit:
            break
    return kept


class AvatarMatcher:
    """Builds a small image pyramid once, then matches each frame."""

    def __init__(self, path: str, label: str, threshold: float = 0.78,
                 side: str | None = None, sizes: tuple[int, ...] = AVATAR_SIZES):
        self.path = path
        self.label = label
        self.threshold = float(threshold)
        self.side = side  # "left" / "right" / None
        self.raw = load_avatar_bgr(path)
        h0, w0 = self.raw.shape[:2]
        if min(h0, w0) < 6:
            raise ValueError(f"头像图片太小：{path}")
        gray0 = cv2.cvtColor(self.raw, cv2.COLOR_BGR2GRAY)
        if float(gray0.std()) < 6.0:
            raise ValueError("头像图片几乎没有图案，请换一张更清楚的头像")
        aspect = w0 / float(h0)
        self.templates: list[tuple[int, int, np.ndarray]] = []
        for size in sizes:
            th = int(size)
            tw = max(6, int(round(th * aspect)))
            if th > 160 or tw > 160:
                continue
            interpolation = cv2.INTER_AREA if th < h0 else cv2.INTER_LINEAR
            tpl = cv2.resize(gray0, (tw, th), interpolation=interpolation)
            if tpl.std() < 4:
                continue
            self.templates.append((tw, th, tpl))
        if not self.templates:
            raise ValueError("无法为头像生成匹配模板")

    # ------------------------------------------------------------------ public
    def detect(self, frame_bgr: np.ndarray) -> list[Detection]:
        h, w = frame_bgr.shape[:2]
        if h < 24 or w < 24:
            return []
        gray = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2GRAY)
        half = cv2.resize(gray, (max(1, w // 2), max(1, h // 2)),
                          interpolation=cv2.INTER_AREA)
        hh, ww = half.shape[:2]
        coarse: list[Detection] = []
        coarse_threshold = max(0.42, self.threshold - 0.24)
        for tw, th, tpl in self.templates:
            th2 = max(6, int(round(th * 0.5)))
            tw2 = max(6, int(round(tw * 0.5)))
            if th2 >= hh or tw2 >= ww:
                continue
            tpl2 = cv2.resize(tpl, (tw2, th2), interpolation=cv2.INTER_AREA)
            res = cv2.matchTemplate(half, tpl2, cv2.TM_CCOEFF_NORMED)
            np.nan_to_num(res, copy=False, nan=0.0, posinf=0.0, neginf=0.0)
            ys, xs = np.where(res >= coarse_threshold)
            if xs.size == 0:
                continue
            scores = res[ys, xs]
            if xs.size > 60:
                idx = np.argpartition(scores, -60)[-60:]
                xs, ys, scores = xs[idx], ys[idx], scores[idx]
            for x, y, s in zip(xs, ys, scores):
                coarse.append(Detection(self.label, int(x) * 2, int(y) * 2,
                                        tw, th, float(s)))
        if not coarse:
            return []
        coarse = _nms(coarse, iou_threshold=0.3, limit=40)
        refined: list[Detection] = []
        for cand in coarse[:32]:
            best = self._refine(gray, cand)
            if best and best.score >= self.threshold:
                refined.append(best)
        refined = _nms(refined, iou_threshold=0.35, limit=60)
        if self.side in ("left", "right"):
            cutoff = w * (0.55 if self.side == "left" else 0.45)
            if self.side == "left":
                refined = [d for d in refined if d.cx <= cutoff]
            else:
                refined = [d for d in refined if d.cx >= cutoff]
        return refined

    # ----------------------------------------------------------------- private
    def _refine(self, gray: np.ndarray, cand: Detection) -> Detection | None:
        h, w = gray.shape[:2]
        pad = 10
        x0 = max(0, cand.x - pad)
        y0 = max(0, cand.y - pad)
        x1 = min(w, cand.x + cand.w + pad)
        y1 = min(h, cand.y + cand.h + pad)
        patch = gray[y0:y1, x0:x1]
        if patch.shape[0] < 12 or patch.shape[1] < 12:
            return None
        best: Detection | None = None
        base_tpl = None
        for tw, th, tpl in self.templates:
            if th == cand.h and tw == cand.w:
                base_tpl = tpl
                break
        if base_tpl is None:
            base_tpl = cv2.resize(gray[y0:min(h, y0 + cand.h), x0:min(w, x0 + cand.w)],
                                  (cand.w, cand.h))
        for width_scale in (0.94, 1.0, 1.06, 1.12):
            tw = max(8, int(round(cand.w * width_scale)))
            if tw > patch.shape[1] or cand.h > patch.shape[0]:
                continue
            tpl = cv2.resize(base_tpl, (tw, cand.h), interpolation=cv2.INTER_AREA)
            res = cv2.matchTemplate(patch, tpl, cv2.TM_CCOEFF_NORMED)
            np.nan_to_num(res, copy=False, nan=0.0, posinf=0.0, neginf=0.0)
            _, max_val, _, max_loc = cv2.minMaxLoc(res)
            if best is None or max_val > best.score:
                best = Detection(self.label, x0 + int(max_loc[0]),
                                 y0 + int(max_loc[1]), tw, cand.h, float(max_val))
        return best


def detect_both(frame_bgr: np.ndarray, matchers: list[AvatarMatcher],
                suppress_cross_label: bool = True) -> dict[str, list[Detection]]:
    out: dict[str, list[Detection]] = {}
    all_items: list[Detection] = []
    for m in matchers:
        dets = m.detect(frame_bgr)
        out[m.label] = dets
        all_items.extend(dets)
    if suppress_cross_label and len(matchers) > 1:
        # If two different templates claim the same pixels, keep the stronger one.
        drop: set[int] = set()
        for i, a in enumerate(all_items):
            for j, b in enumerate(all_items):
                if i >= j or a.label == b.label:
                    continue
                if a.iou(b) > 0.5:
                    drop.add(i if a.score < b.score else j)
        if drop:
            filtered = [d for k, d in enumerate(all_items) if k not in drop]
            out = {m.label: [] for m in matchers}
            for d in filtered:
                out[d.label].append(d)
    for key in out:
        out[key].sort(key=lambda d: d.y)
    return out


def draw_detections(frame_bgr: np.ndarray,
                    dets: dict[str, list[Detection]]) -> np.ndarray:
    canvas = frame_bgr.copy()
    colors = {"self": (94, 197, 34), "other": (60, 150, 255)}
    for label, items in dets.items():
        color = colors.get(label, (0, 215, 255))
        for d in items:
            cv2.rectangle(canvas, (d.x, d.y), (d.x + d.w, d.y + d.h), color, 2)
            cv2.putText(canvas, f"{d.score:.2f}", (d.x, max(12, d.y - 4)),
                        cv2.FONT_HERSHEY_SIMPLEX, 0.42, color, 1, cv2.LINE_AA)
    return canvas
