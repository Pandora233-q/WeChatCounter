"""Thin Win32 layer: DPI, screen capture, wheel input, window focus.

No third-party dependency beyond Pillow/numpy.  Everything here assumes a
Windows desktop session; the rest of the app degrades gracefully when a call
fails and reports the error to the UI.
"""
from __future__ import annotations

import ctypes
import os
import time
from ctypes import wintypes as wt

import numpy as np
from PIL import Image

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

# ---------------------------------------------------------------- structures
SRCCOPY = 0x00CC0020
CAPTUREBLT = 0x40000000
SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79
GA_ROOT = 2
SW_RESTORE = 9
MOUSEEVENTF_WHEEL = 0x0800
INPUT_MOUSE = 0
WHEEL_DELTA = 120
VK_ESCAPE = 0x1B
DIB_RGB_COLORS = 0


class POINT(ctypes.Structure):
    _fields_ = [("x", wt.LONG), ("y", wt.LONG)]


class RECT(ctypes.Structure):
    _fields_ = [("left", wt.LONG), ("top", wt.LONG),
                ("right", wt.LONG), ("bottom", wt.LONG)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
        ("biPlanes", wt.WORD), ("biBitCount", wt.WORD),
        ("biCompression", wt.DWORD), ("biSizeImage", wt.DWORD),
        ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG),
        ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD),
    ]


class RGBQUAD(ctypes.Structure):
    _fields_ = [("rgbBlue", ctypes.c_ubyte), ("rgbGreen", ctypes.c_ubyte),
                ("rgbRed", ctypes.c_ubyte), ("rgbReserved", ctypes.c_ubyte)]


class BITMAPINFO(ctypes.Structure):
    _fields_ = [("bmiHeader", BITMAPINFOHEADER), ("bmiColors", RGBQUAD * 1)]


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [("dx", wt.LONG), ("dy", wt.LONG), ("mouseData", wt.DWORD),
                ("dwFlags", wt.DWORD), ("time", wt.DWORD),
                ("dwExtraInfo", ctypes.c_size_t)]


class _INPUTUNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wt.DWORD), ("u", _INPUTUNION)]


WNDENUMPROC = ctypes.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)


# ------------------------------------------------------------------ prototypes
user32.GetDC.argtypes = [wt.HWND]
user32.GetDC.restype = ctypes.c_void_p
user32.ReleaseDC.argtypes = [wt.HWND, ctypes.c_void_p]
user32.ReleaseDC.restype = ctypes.c_int
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int
user32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
user32.WindowFromPoint.argtypes = [POINT]
user32.WindowFromPoint.restype = wt.HWND
user32.GetAncestor.argtypes = [wt.HWND, wt.UINT]
user32.GetAncestor.restype = wt.HWND
user32.GetWindowTextLengthW.argtypes = [wt.HWND]
user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
user32.GetForegroundWindow.restype = wt.HWND
user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
user32.GetWindowThreadProcessId.restype = wt.DWORD
user32.AttachThreadInput.argtypes = [wt.DWORD, wt.DWORD, wt.BOOL]
user32.SetForegroundWindow.argtypes = [wt.HWND]
user32.BringWindowToTop.argtypes = [wt.HWND]
user32.ShowWindow.argtypes = [wt.HWND, ctypes.c_int]
user32.IsWindow.argtypes = [wt.HWND]
user32.GetClassNameW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]
kernel32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
kernel32.OpenProcess.restype = ctypes.c_void_p
kernel32.QueryFullProcessImageNameW.argtypes = [
    ctypes.c_void_p, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
user32.IsIconic.argtypes = [wt.HWND]
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.SendInput.argtypes = [wt.UINT, ctypes.POINTER(INPUT), ctypes.c_int]
user32.SendInput.restype = wt.UINT
user32.GetWindowRect.argtypes = [wt.HWND, ctypes.POINTER(RECT)]
user32.IsWindowVisible.argtypes = [wt.HWND]
user32.EnumWindows.argtypes = [WNDENUMPROC, wt.LPARAM]
user32.EnumWindows.restype = wt.BOOL

gdi32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
gdi32.CreateCompatibleDC.restype = ctypes.c_void_p
gdi32.CreateCompatibleBitmap.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int]
gdi32.CreateCompatibleBitmap.restype = ctypes.c_void_p
gdi32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
gdi32.SelectObject.restype = ctypes.c_void_p
gdi32.BitBlt.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
                         ctypes.c_int, ctypes.c_int, ctypes.c_void_p,
                         ctypes.c_int, ctypes.c_int, wt.DWORD]
gdi32.BitBlt.restype = wt.BOOL
gdi32.GetDIBits.argtypes = [ctypes.c_void_p, ctypes.c_void_p, wt.UINT, wt.UINT,
                            ctypes.c_void_p, ctypes.POINTER(BITMAPINFO), wt.UINT]
gdi32.GetDIBits.restype = ctypes.c_int
gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
gdi32.DeleteDC.argtypes = [ctypes.c_void_p]

kernel32.GetCurrentThreadId.restype = wt.DWORD


# --------------------------------------------------------------------- helpers
def enable_dpi_awareness() -> None:
    """Must run before Tk creates its first window."""
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # per-monitor aware
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass


def virtual_rect() -> tuple[int, int, int, int]:
    x = user32.GetSystemMetrics(SM_XVIRTUALSCREEN)
    y = user32.GetSystemMetrics(SM_YVIRTUALSCREEN)
    w = user32.GetSystemMetrics(SM_CXVIRTUALSCREEN)
    h = user32.GetSystemMetrics(SM_CYVIRTUALSCREEN)
    if w <= 0 or h <= 0:
        w, h = user32.GetSystemMetrics(0), user32.GetSystemMetrics(1)
        x = y = 0
    return x, y, w, h


def capture_rect(x: int, y: int, w: int, h: int) -> Image.Image:
    """Grab a rectangle of the physical screen.  The cursor is not included."""
    if w <= 0 or h <= 0:
        raise ValueError("截图区域为空")
    hdc_screen = user32.GetDC(None)
    if not hdc_screen:
        raise OSError("无法获取屏幕 DC")
    hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
    bmp = gdi32.CreateCompatibleBitmap(hdc_screen, w, h)
    old = None
    try:
        old = gdi32.SelectObject(hdc_mem, bmp)
        if not gdi32.BitBlt(hdc_mem, 0, 0, w, h, hdc_screen, x, y,
                            SRCCOPY | CAPTUREBLT):
            raise OSError("BitBlt 失败（屏幕可能被锁定）")
        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = w
        bmi.bmiHeader.biHeight = -h
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0  # BI_RGB
        buf = ctypes.create_string_buffer(w * h * 4)
        lines = gdi32.GetDIBits(hdc_mem, bmp, 0, h, buf, ctypes.byref(bmi),
                                DIB_RGB_COLORS)
        if lines != h:
            raise OSError("GetDIBits 读取像素失败")
        arr = np.frombuffer(buf, dtype=np.uint8, count=w * h * 4)
        arr = arr.reshape(h, w, 4)[:, :, :3][:, :, ::-1]
        return Image.fromarray(np.ascontiguousarray(arr), "RGB")
    finally:
        if old:
            gdi32.SelectObject(hdc_mem, old)
        if bmp:
            gdi32.DeleteObject(bmp)
        if hdc_mem:
            gdi32.DeleteDC(hdc_mem)
        user32.ReleaseDC(None, hdc_screen)


def capture_region(rect: tuple[int, int, int, int]) -> Image.Image:
    return capture_rect(int(rect[0]), int(rect[1]), int(rect[2]), int(rect[3]))


def cursor_pos() -> tuple[int, int]:
    pt = POINT()
    user32.GetCursorPos(ctypes.byref(pt))
    return int(pt.x), int(pt.y)


def window_title(hwnd: int) -> str:
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    return buf.value


def window_rect(hwnd: int) -> tuple[int, int, int, int] | None:
    r = RECT()
    if not user32.GetWindowRect(hwnd, ctypes.byref(r)):
        return None
    return int(r.left), int(r.top), int(r.right - r.left), int(r.bottom - r.top)


def force_foreground(hwnd: int) -> bool:
    """Set foreground even when the calling process is not focused (Win10+)."""
    if not hwnd:
        return False
    fg = user32.GetForegroundWindow()
    cur_tid = kernel32.GetCurrentThreadId()
    fg_tid = user32.GetWindowThreadProcessId(fg, None) if fg else 0
    attached = False
    if fg_tid and fg_tid != cur_tid:
        attached = bool(user32.AttachThreadInput(cur_tid, fg_tid, True))
    try:
        if user32.IsIconic(hwnd):
            user32.ShowWindow(hwnd, SW_RESTORE)
        user32.BringWindowToTop(hwnd)
        user32.SetForegroundWindow(hwnd)
        return user32.GetForegroundWindow() == hwnd
    finally:
        if attached:
            user32.AttachThreadInput(cur_tid, fg_tid, False)


def focus_window_under_point(x: int, y: int) -> tuple[int, str, bool]:
    """Bring the top-level window under a screen point to the foreground."""
    hwnd = user32.WindowFromPoint(POINT(int(x), int(y)))
    if not hwnd:
        return 0, "", False
    root = user32.GetAncestor(hwnd, GA_ROOT) or hwnd
    ok = force_foreground(root)
    return int(root), window_title(root), ok


def root_window_at(x: int, y: int) -> tuple[int, str]:
    hwnd = user32.WindowFromPoint(POINT(int(x), int(y)))
    if not hwnd:
        return 0, ""
    root = user32.GetAncestor(hwnd, GA_ROOT) or hwnd
    return int(root), window_title(root)


def is_window(hwnd: int) -> bool:
    return bool(hwnd) and bool(user32.IsWindow(hwnd))


def process_exe(pid: int) -> str:
    """Executable file name of a process, empty on failure."""
    handle = kernel32.OpenProcess(0x1000, False, int(pid))  # LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        buf = ctypes.create_unicode_buffer(1024)
        size = wt.DWORD(len(buf))
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf,
                                               ctypes.byref(size)):
            return os.path.basename(buf.value)
        return ""
    finally:
        kernel32.CloseHandle(handle)


def find_wechat_window() -> int:
    """Largest visible top-level window owned by Weixin.exe / WeChat.exe."""
    mine = os.getpid()
    best = [0, 0]

    def _callback(hwnd, _lparam):
        try:
            if not user32.IsWindowVisible(hwnd):
                return True
            proc = wt.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(proc))
            if not proc.value or proc.value == mine:
                return True
            exe = process_exe(proc.value).lower()
            cls = ctypes.create_unicode_buffer(128)
            user32.GetClassNameW(hwnd, cls, 128)
            title = window_title(hwnd)
            looks = (exe in ("weixin.exe", "wechat.exe")
                     or cls.value == "Qt51514QWindowIcon"
                     or title in ("Weixin", "WeChat"))
            if not looks:
                return True
            rect = RECT()
            if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                return True
            area = max(0, rect.right - rect.left) * max(0, rect.bottom - rect.top)
            if area > best[1]:
                best[:] = [int(hwnd), area]
        except Exception:
            pass
        return True

    user32.EnumWindows(WNDENUMPROC(_callback), 0)
    return best[0]


def rect_inside(outer: tuple[int, int, int, int],
                inner: tuple[int, int, int, int], margin: int = 0) -> bool:
    ox, oy, ow, oh = outer
    ix, iy, iw, ih = inner
    return (ix >= ox - margin and iy >= oy - margin
            and ix + iw <= ox + ow + margin and iy + ih <= oy + oh + margin)


def window_at_point_excluding_pid(x: int, y: int,
                                  pid: int | None = None) -> tuple[int, str]:
    """Topmost visible top-level window containing the point, skipping our own
    process (the Tk overlay may be covering the target while selecting)."""
    import os
    mine = os.getpid() if pid is None else pid
    found: list[int] = []

    def _callback(hwnd, _lparam):
        try:
            if not user32.IsWindowVisible(hwnd):
                return True
            proc = wt.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(proc))
            if proc.value == mine:
                return True
            rect = RECT()
            if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
                return True
            if (rect.left <= x < rect.right and rect.top <= y < rect.bottom):
                found.append(int(hwnd))
                return False
        except Exception:
            pass
        return True

    user32.EnumWindows(WNDENUMPROC(_callback), 0)
    if not found:
        return 0, ""
    return found[0], window_title(found[0])


def send_wheel(notches: int, x: int | None = None, y: int | None = None,
               gap: float = 0.014) -> None:
    """Positive notches scroll up (older chat), negative scroll down."""
    if x is not None and y is not None:
        user32.SetCursorPos(int(x), int(y))
    direction = 1 if notches >= 0 else -1
    inp = INPUT()
    inp.type = INPUT_MOUSE
    inp.u.mi.dwFlags = MOUSEEVENTF_WHEEL
    inp.u.mi.mouseData = (WHEEL_DELTA * direction) & 0xFFFFFFFF
    for _ in range(abs(int(notches))):
        user32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))
        if gap:
            time.sleep(gap)


def escape_pressed() -> bool:
    return bool(user32.GetAsyncKeyState(VK_ESCAPE) & 0x8000)


def frame_equal(a: Image.Image, b: Image.Image, tolerance: float = 0.8) -> bool:
    """Cheap perceived-equality check on downscaled grayscale copies."""
    if a.size != b.size:
        return False
    ga = np.asarray(a.convert("L").resize((max(1, a.width // 4),
                                           max(1, a.height // 4))))
    gb = np.asarray(b.convert("L").resize((max(1, b.width // 4),
                                           max(1, b.height // 4))))
    return float(np.abs(ga.astype(np.int16) - gb.astype(np.int16)).mean()) < tolerance
