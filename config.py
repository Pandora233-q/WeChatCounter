"""Persistent settings and avatar storage."""
from __future__ import annotations

import json
import os
import shutil
import time
from dataclasses import dataclass, field

from PIL import Image, ImageOps

APP_NAME = "WeChatAvatarCounter"


def data_dir() -> str:
    base = os.environ.get("APPDATA") or os.path.expanduser("~")
    path = os.path.join(base, APP_NAME)
    os.makedirs(path, exist_ok=True)
    return path


def avatars_dir() -> str:
    path = os.path.join(data_dir(), "avatars")
    os.makedirs(path, exist_ok=True)
    return path


def exports_dir() -> str:
    path = os.path.join(data_dir(), "exports")
    os.makedirs(path, exist_ok=True)
    return path


def _config_path() -> str:
    return os.path.join(data_dir(), "config.json")


@dataclass
class Settings:
    region: list[int] | None = None          # absolute screen rect [x, y, w, h]
    other_avatar: str = ""
    self_avatar: str = ""
    other_name: str = "对方"
    self_name: str = "我"
    threshold: float = 0.78
    step_ratio: float = 0.42
    max_frames: int = 900
    other_side: str = "left"                 # left / right / any
    self_side: str = "right"
    last_export_dir: str = ""

    # ---------------------------------------------------------------- helpers
    @property
    def region_tuple(self) -> tuple[int, int, int, int] | None:
        if not self.region or len(self.region) != 4:
            return None
        x, y, w, h = (int(v) for v in self.region)
        if w <= 0 or h <= 0:
            return None
        return x, y, w, h

    def set_region(self, rect: tuple[int, int, int, int] | None) -> None:
        self.region = list(rect) if rect else None

    # -------------------------------------------------------------- avatar io
    def import_avatar(self, src: str, who: str) -> str:
        """Copy an image into the app data dir, square-crop it and return path."""
        im = Image.open(src)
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
        dest = os.path.join(avatars_dir(), f"{who}.png")
        im.save(dest)
        if who == "other":
            self.other_avatar = dest
        else:
            self.self_avatar = dest
        return dest

    def save_avatar_image(self, im: Image.Image, who: str) -> str:
        im = im.convert("RGB")
        s = min(im.size)
        left = (im.width - s) // 2
        top = (im.height - s) // 2
        im = im.crop((left, top, left + s, top + s))
        if im.width > 512:
            im = im.resize((512, 512), Image.LANCZOS)
        dest = os.path.join(avatars_dir(), f"{who}.png")
        im.save(dest)
        if who == "other":
            self.other_avatar = dest
        else:
            self.self_avatar = dest
        return dest

    def avatar_path(self, who: str) -> str:
        return self.other_avatar if who == "other" else self.self_avatar

    def side_for(self, who: str) -> str | None:
        side = self.other_side if who == "other" else self.self_side
        return None if side == "any" else side

    # ------------------------------------------------------------ persistence
    @classmethod
    def load(cls) -> "Settings":
        path = _config_path()
        s = cls()
        try:
            with open(path, "r", encoding="utf-8") as fh:
                raw = json.load(fh)
        except (OSError, ValueError):
            return s
        for key in (
            "region", "other_avatar", "self_avatar", "other_name", "self_name",
            "threshold", "step_ratio", "max_frames", "other_side", "self_side",
            "last_export_dir",
        ):
            if key in raw:
                setattr(s, key, raw[key])
        for attr in ("other_avatar", "self_avatar"):
            p = getattr(s, attr)
            if p and not os.path.isfile(p):
                setattr(s, attr, "")
        if s.other_name.strip() == "":
            s.other_name = "对方"
        if s.self_name.strip() == "":
            s.self_name = "我"
        return s

    def save(self) -> None:
        raw = {
            "region": self.region,
            "other_avatar": self.other_avatar,
            "self_avatar": self.self_avatar,
            "other_name": self.other_name,
            "self_name": self.self_name,
            "threshold": self.threshold,
            "step_ratio": self.step_ratio,
            "max_frames": self.max_frames,
            "other_side": self.other_side,
            "self_side": self.self_side,
            "last_export_dir": self.last_export_dir,
        }
        tmp = _config_path() + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as fh:
                json.dump(raw, fh, ensure_ascii=False, indent=2)
            os.replace(tmp, _config_path())
        except OSError:
            pass


def default_export_name(kind: str, ext: str) -> str:
    stamp = time.strftime("%Y%m%d_%H%M%S")
    return f"wechat_counts_{stamp}.{ext}"
