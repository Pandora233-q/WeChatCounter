"""Vertical motion estimation between two screenshots of the same scroll pane."""
from __future__ import annotations

import numpy as np
from PIL import Image


def _gray(img: Image.Image) -> np.ndarray:
    return np.asarray(img.convert("L"))


def estimate_shift(prev: Image.Image, cur: Image.Image,
                   direction: str = "up", max_shift: int | None = None,
                   min_score: float = 0.55) -> tuple[int | None, float]:
    """Return (pixels the content moved, match score).

    ``direction='up'`` means we scrolled towards older messages, so content
    moves downwards on screen (positive result).  ``direction='down'`` is the
    opposite.  ``None`` means no reliable motion could be measured.
    """
    a = _gray(prev)
    b = _gray(cur)
    if a.shape != b.shape:
        b = np.asarray(cur.convert("L").resize(prev.size))
    h, w = a.shape[:2]
    if h < 90 or w < 40:
        return None, 0.0
    if max_shift is None:
        max_shift = int(h * 0.62)
    max_shift = max(24, min(int(max_shift), h - 60))
    band_h = int(max(48, min(76, h // 5)))
    if band_h >= h:
        return None, 0.0
    top_limit = max(0, h - band_h - max_shift - 2)
    if direction == "up":
        candidates = sorted({0, top_limit // 2, top_limit})
    else:
        base = h - band_h
        candidates = sorted({base, max(0, base - top_limit // 2),
                             max(0, base - top_limit)}, reverse=True)
    # Prefer textured bands; a flat band matches everywhere with a zero result.
    scored: list[tuple[float, int]] = []
    for y0 in candidates:
        if y0 < 0 or y0 + band_h > h:
            continue
        band = a[y0:y0 + band_h, 4:w - 4]
        scored.append((float(band.std()), y0))
    scored.sort(reverse=True)
    best_delta: int | None = None
    best_score = 0.0
    for std, y0 in scored[:3]:
        if std < 7.0:
            continue
        tpl = a[y0:y0 + band_h, 4:w - 4]
        if tpl.size == 0:
            continue
        res = _match(b, tpl)
        if res is None:
            continue
        _, score, _, loc = res
        delta = int(loc[1] - y0)
        if direction == "up":
            if not (-4 <= delta <= max_shift):
                continue
        else:
            if not (-max_shift <= delta <= 4):
                continue
        if score > best_score:
            best_score = float(score)
            best_delta = delta
    if best_delta is None or best_score < min_score:
        return None, best_score
    if abs(best_delta) < 2:
        return 0, best_score
    return best_delta, best_score


def _match(image: np.ndarray, template: np.ndarray):
    import cv2
    if template.shape[0] > image.shape[0] or template.shape[1] > image.shape[1]:
        return None
    res = cv2.matchTemplate(image, template, cv2.TM_CCOEFF_NORMED)
    np.nan_to_num(res, copy=False, nan=0.0, posinf=0.0, neginf=0.0)
    _, max_val, _, max_loc = cv2.minMaxLoc(res)
    return None, max_val, None, max_loc


def pair_shift(prev: dict[str, list], cur: dict[str, list],
               expected: int | None, max_shift: int) -> int | None:
    """Median vertical delta from matching same-label avatars in both frames.

    ``prev``/``cur`` map label -> list of objects with ``cx``/``cy`` (or x/y/w/h).
    """
    deltas: list[int] = []
    for label, prev_items in prev.items():
        cur_items = cur.get(label, [])
        if not cur_items:
            continue
        used: set[int] = set()
        for p in prev_items:
            px, py = _center(p)
            best = None
            best_d = 1e9
            for idx, c in enumerate(cur_items):
                if idx in used:
                    continue
                cx, cy = _center(c)
                if abs(cx - px) > 10:
                    continue
                if expected is not None:
                    target = py + expected
                    dist = abs(cy - target)
                else:
                    dist = abs(cy - py)
                if dist < best_d and dist <= (12 if expected is not None else max_shift):
                    best_d = dist
                    best = idx
            if best is not None:
                used.add(best)
                cx, cy = _center(cur_items[best])
                deltas.append(int(round(cy - py)))
    if len(deltas) < 2:
        return None
    deltas.sort()
    med = deltas[len(deltas) // 2]
    if max(deltas) - min(deltas) > 4:
        return None
    return med


def _center(item) -> tuple[float, float]:
    if hasattr(item, "cx"):
        return float(item.cx), float(item.cy)
    if hasattr(item, "x"):
        return float(item.x + item.w / 2), float(item.y + item.h / 2)
    return float(item[0]), float(item[1])
