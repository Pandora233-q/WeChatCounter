"""Scroll the chat and turn avatar detections into a message count."""
from __future__ import annotations

import time
import traceback
from dataclasses import dataclass, field
from types import SimpleNamespace

from PIL import Image

import numpy as np

import motion
import winutil
from detect import AvatarMatcher, Detection, detect_both


def _bgr(img: Image.Image) -> np.ndarray:
    """PIL RGB screenshot -> contiguous OpenCV BGR array."""
    return np.ascontiguousarray(np.asarray(img, dtype=np.uint8)[:, :, ::-1])


@dataclass
class Message:
    uid: int
    label: str
    x: float
    content_y: float
    first_frame: int
    first_time: float
    last_frame: int
    last_screen_y: float
    score: float


@dataclass
class _Chain:
    label: str
    cx: float
    cy: float
    s0: float
    frames: list[tuple[int, float]] = field(default_factory=list)
    ids: set[int] = field(default_factory=set)
    misses: int = 0
    static: bool = False
    active: bool = False


@dataclass
class RunResult:
    self_count: int
    other_count: int
    messages: list[Message]
    frames: int
    scroll_px: int
    elapsed: float
    stopped: str
    window_title: str = ""
    warning: str = ""


class CountState:
    """Pure counting logic, independent from screen capture (easy to test)."""

    def __init__(self) -> None:
        self.messages: dict[str, list[Message]] = {"self": [], "other": []}
        self.chains: dict[str, list[_Chain]] = {"self": [], "other": []}
        self._uid = 0
        self.pinned_removed = 0

    # ------------------------------------------------------------------ ingest
    def ingest(self, frame_idx: int, scroll: float, delta: float,
               detections: dict[str, list[Detection]],
               elapsed: float = 0.0) -> dict[str, int]:
        filtered: dict[str, list[Detection]] = {"self": [], "other": []}
        for label in ("self", "other"):
            dets = detections.get(label, [])
            filtered[label] = self._assign_chains(label, dets, scroll, frame_idx)
        for label in ("self", "other"):
            self._update_messages(label, filtered[label], frame_idx, scroll,
                                  delta, elapsed)
        return self.counts()

    def counts(self) -> dict[str, int]:
        other = len(self.messages["other"])
        mine = len(self.messages["self"])
        return {"self": mine, "other": other, "total": mine + other}

    # ------------------------------------------------------------------ chains
    def _assign_chains(self, label: str, dets: list[Detection], scroll: float,
                       frame_idx: int) -> list[Detection]:
        chains = self.chains[label]
        for c in chains:
            c.active = False
        usable: list[Detection] = []
        for d in dets:
            chosen = None
            best_dist = 1e9
            for c in chains:
                if c.active:
                    continue
                dist = abs(c.cx - d.cx) + abs(c.cy - d.y)
                if dist <= 12 and dist < best_dist:
                    chosen = c
                    best_dist = dist
            if chosen is not None:
                chosen.active = True
                chosen.misses = 0
                # A pinned chain keeps absorbing its avatar so it cannot be
                # counted again from a new chain every frame.
                if chosen.static:
                    continue
                chosen.cx = (chosen.cx * 0.6 + d.cx * 0.4)
                chosen.cy = (chosen.cy * 0.4 + d.y * 0.6)
                chosen.frames.append((frame_idx, float(d.y)))
                chain = chosen
            else:
                chain = _Chain(label=label, cx=d.cx, cy=float(d.y),
                               s0=scroll, frames=[(frame_idx, float(d.y))],
                               active=True)
                chains.append(chain)
            if chain.static:
                continue
            # A fixed UI avatar keeps its screen position while the content moves.
            recent = chain.frames[-5:]
            if (len(recent) >= 4
                    and max(y for _, y in recent) - min(y for _, y in recent) <= 2.5
                    and abs(scroll - chain.s0) >= 12):
                chain.static = True
                self.pinned_removed += self._drop_messages(chain.ids)
                continue
            usable.append(d)
        kept: list[_Chain] = []
        for c in chains:
            if not c.active and not c.static:
                c.misses += 1
            if c.static or c.misses <= 2:
                kept.append(c)
        self.chains[label] = kept
        return usable

    def _drop_messages(self, ids: set[int]) -> int:
        if not ids:
            return 0
        removed = 0
        for label in ("self", "other"):
            before = len(self.messages[label])
            self.messages[label] = [m for m in self.messages[label]
                                    if m.uid not in ids]
            removed += before - len(self.messages[label])
        return removed

    # ---------------------------------------------------------------- messages
    def _update_messages(self, label: str, dets: list[Detection], frame_idx: int,
                         scroll: float, delta: float, elapsed: float) -> None:
        msgs = self.messages[label]
        used: set[int] = set()
        for d in sorted(dets, key=lambda item: item.y):
            best: Message | None = None
            best_dist = 1e9
            for m in msgs:
                if m.uid in used or abs(m.x - d.cx) > 10:
                    continue
                predicted = m.last_screen_y + delta
                dist = abs(predicted - d.y)
                if dist <= 10 and dist < best_dist:
                    best = m
                    best_dist = dist
            if best is None:
                # Same message seen again after a missed frame: compare in
                # content coordinates so a hiccup cannot double-count it.
                content_y = d.y - scroll
                for m in msgs:
                    if m.uid in used or abs(m.x - d.cx) > 10:
                        continue
                    if (m.last_frame >= frame_idx - 6
                            and abs(m.content_y - content_y) <= 7):
                        best = m
                        break
            if best is not None:
                best.last_screen_y = float(d.y)
                best.last_frame = frame_idx
                best.score = max(best.score, d.score)
                used.add(best.uid)
                continue
            self._uid += 1
            msg = Message(uid=self._uid, label=label, x=d.cx,
                          content_y=float(d.y - scroll), first_frame=frame_idx,
                          first_time=elapsed, last_frame=frame_idx,
                          last_screen_y=float(d.y), score=d.score)
            msgs.append(msg)
            # attach to the chain that produced it (for pinned rollback)
            for c in self.chains[label]:
                if c.active and abs(c.cx - d.cx) <= 12 and abs(c.cy - d.y) <= 12:
                    c.ids.add(msg.uid)
                    break


class ScrollCounter:
    def __init__(self, region: tuple[int, int, int, int],
                 matchers: list[AvatarMatcher], *, step_ratio: float = 0.42,
                 max_frames: int = 900, on_status=None, on_stats=None,
                 max_seconds: float = 900.0, target_hwnd: int = 0):
        self.region = region
        self.x, self.y, self.w, self.h = region
        self.cx = self.x + self.w // 2
        self.cy = self.y + self.h // 2
        self.target_hwnd = int(target_hwnd or 0)
        self.matchers = matchers
        self.step_ratio = step_ratio
        self.max_frames = max_frames
        self.on_status = on_status or (lambda text: None)
        self.on_stats = on_stats or (lambda stats: None)
        self.max_seconds = max_seconds
        self.state = CountState()
        self._stop = False
        self._per_notch = 0.0
        self._notches = 3
        self._scroll = 0.0
        self._title = ""
        self._started = 0.0
        self._frames = 0
        self._last_frame = None
        self._last_dets: dict[str, list[Detection]] = {"self": [], "other": []}
        self.warning = ""

    # ----------------------------------------------------------------- public
    def stop(self) -> None:
        self._stop = True

    def _focus_target(self) -> None:
        """Bring the framed window forward; refuse to scan if something else
        covers the region (e.g. the app's own editor/browser overlapping)."""
        hwnd = self.target_hwnd
        if hwnd and not winutil.is_window(hwnd):
            hwnd = 0
        if hwnd:
            self._title = winutil.window_title(hwnd)
            winutil.force_foreground(hwnd)
            time.sleep(0.28)
            actual, _ = winutil.window_at_point_excluding_pid(self.cx, self.cy)
            if actual and actual != hwnd:
                winutil.force_foreground(hwnd)
                time.sleep(0.2)
                actual, _ = winutil.window_at_point_excluding_pid(self.cx, self.cy)
            if actual and actual != hwnd:
                over = winutil.window_title(actual)[:24] or "未知窗口"
                raise RuntimeError(
                    f"框选区域现在被「{over}」挡住了，不是微信窗口。"
                    "请把微信窗口移到最前面（且完整覆盖框选区域）再重新开始。")
            return
        fallback, title, ok = winutil.focus_window_under_point(self.cx, self.cy)
        self._title = title
        time.sleep(0.25)
        if fallback and not ok:
            self.warning = "未能确认微信窗口获得焦点，如果结果不对请重新开始"

    def run(self) -> RunResult:
        self._started = time.time()
        stopped = "top"
        try:
            self.on_status("正在让微信窗口获得焦点…")
            self._focus_target()
            if self._stop:
                return self._result("user")
            self.on_status("正在定位到最新消息…")
            self._goto_bottom()
            if self._stop:
                return self._result("user")
            self.state = CountState()
            self._scroll = 0.0
            self.on_status("正在向上翻找聊天记录…")
            frame = self._settled()
            self._last_frame = frame
            dets = detect_both(_bgr(frame), self.matchers)
            self.state.ingest(0, 0.0, 0.0, dets, 0.0)
            self._last_dets = dets
            self._emit_stats(0, 0.0, "counting")
            stopped = self._up_loop()
        except Exception as exc:  # noqa: BLE001 - surfaced in UI
            stopped = "error"
            self.warning = f"{exc}"
            traceback.print_exc()
        elapsed = time.time() - self._started
        return self._result(stopped, elapsed)

    # ------------------------------------------------------------------ loops
    def _goto_bottom(self) -> None:
        prev = self._settled()
        still = 0
        for round_idx in range(14):
            if self._stop or winutil.escape_pressed():
                self._stop = True
                return
            winutil.send_wheel(-12, self.cx, self.cy)
            time.sleep(0.2)
            cur = self._settled()
            moved = not winutil.frame_equal(prev, cur, 0.35)
            still = 0 if moved else still + 1
            self.on_status(f"正在定位到最新消息…（第 {round_idx + 1} 次）")
            self._last_frame = cur
            prev = cur
            if still >= 2:
                return
        self.warning = "未能确认已经到最新消息，结果可能不完整"

    def _up_loop(self) -> str:
        prev = self._last_frame
        target = self.step_ratio * self.h
        still = 0
        self._frames = 0
        for frame_idx in range(1, self.max_frames + 1):
            self._frames = frame_idx
            if self._stop or winutil.escape_pressed():
                return "user"
            if time.time() - self._started > self.max_seconds:
                self.warning = "已达到时间上限，结果可能不完整"
                return "limit"
            if self._per_notch > 4:
                self._notches = max(1, min(8, round(target / self._per_notch)))
            winutil.send_wheel(self._notches, self.cx, self.cy)
            time.sleep(0.12)
            cur = self._settled()
            max_shift = int(target * 1.5) + 40
            delta, score = motion.estimate_shift(prev, cur, "up",
                                                 max_shift=max_shift)
            if delta is None:
                time.sleep(0.22)
                cur = self._settled()
                delta, score = motion.estimate_shift(prev, cur, "up",
                                                     max_shift=max_shift)
            if delta is None or delta < 2:
                still += 1
                if delta is not None:
                    # ingest the static view once to catch lazily shown rows
                    dets = detect_both(_bgr(cur), self.matchers)
                    self.state.ingest(frame_idx, self._scroll, 0.0, dets,
                                      time.time() - self._started)
                    self._last_dets = dets
                    self._emit_stats(frame_idx, 0.0, "counting")
                self.on_status("已经到聊天记录的开头…" if still >= 2
                               else "正在确认是否到底…")
                if still >= 3:
                    return "top"
                prev = cur
                continue
            still = 0
            self._scroll += delta
            if self._per_notch <= 0:
                self._per_notch = delta / max(1, self._notches)
            else:
                self._per_notch = 0.7 * self._per_notch + 0.3 * (delta / max(1, self._notches))
            dets = detect_both(_bgr(cur), self.matchers)
            self._last_dets = dets
            self.state.ingest(frame_idx, self._scroll, float(delta), dets,
                              time.time() - self._started)
            prev = cur
            self._emit_stats(frame_idx, delta, "counting")
        self.warning = "已达到最大步数，结果可能不完整"
        return "limit"

    # ----------------------------------------------------------------- helpers
    def _settled(self) -> Image.Image:
        img = winutil.capture_region(self.region)
        for _ in range(3):
            time.sleep(0.07)
            nxt = winutil.capture_region(self.region)
            if winutil.frame_equal(img, nxt, 0.6):
                return nxt
            img = nxt
        return img

    def _emit_stats(self, frame: int, delta: int, phase: str) -> None:
        counts = self.state.counts()
        self.on_stats({
            "phase": phase,
            "frame": frame,
            "self": counts["self"],
            "other": counts["other"],
            "total": counts["total"],
            "scroll": int(self._scroll),
            "delta": int(delta),
            "elapsed": round(time.time() - self._started, 1),
        })

    def _result(self, stopped: str, elapsed: float | None = None) -> RunResult:
        counts = self.state.counts()
        if elapsed is None:
            elapsed = time.time() - self._started
        messages = sorted(self.state.messages["self"] + self.state.messages["other"],
                          key=lambda m: (m.first_frame, m.label))
        return RunResult(
            self_count=counts["self"], other_count=counts["other"],
            messages=messages, frames=self._frames,
            scroll_px=int(self._scroll), elapsed=elapsed, stopped=stopped,
            window_title=self._title, warning=self.warning,
        )
