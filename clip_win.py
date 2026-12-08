"""Win32 原生能力：读取剪贴板（文本/图片/文件）、全局热键、前台窗口、模拟粘贴、开机自启。

全部使用 ctypes 直接调用系统 API，不依赖 pywin32。
"""
from __future__ import annotations

import ctypes
import os
import struct
import sys
import time
from ctypes import (POINTER, Structure, Union, byref, c_size_t, c_ulong, c_void_p,
                    sizeof, wintypes)

if sys.platform == "win32":
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
else:  # pragma: no cover
    user32 = kernel32 = shell32 = None  # type: ignore

# --- 剪贴板格式 ---------------------------------------------------------
CF_TEXT = 1
CF_BITMAP = 2
CF_DIB = 8
CF_UNICODETEXT = 13
CF_HDROP = 15
CF_DIBV5 = 17

WM_HOTKEY = 0x0312

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_WIN = 0x0008
MOD_NOREPEAT = 0x4000

VK_CTRL = 0x11
VK_V = 0x56

GMEM_MOVEABLE = 0x0042
PROCESS_QUERY_LIMITED_INFORMATION = 0x1000


# --------------------------------------------------------------- 函数签名
def _sign() -> None:
    if not user32:
        return
    user32.OpenClipboard.argtypes = [c_void_p]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.restype = wintypes.BOOL
    user32.IsClipboardFormatAvailable.argtypes = [wintypes.UINT]
    user32.IsClipboardFormatAvailable.restype = wintypes.BOOL
    user32.GetClipboardData.argtypes = [wintypes.UINT]
    user32.GetClipboardData.restype = c_void_p
    user32.EnumClipboardFormats.argtypes = [wintypes.UINT]
    user32.EnumClipboardFormats.restype = wintypes.UINT
    user32.GetClipboardSequenceNumber.restype = wintypes.DWORD
    user32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
    user32.RegisterClipboardFormatW.restype = wintypes.UINT
    user32.GetClipboardOwner.restype = wintypes.HWND
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    user32.SetFocus.argtypes = [wintypes.HWND]
    user32.SetFocus.restype = wintypes.HWND
    user32.BringWindowToTop.argtypes = [wintypes.HWND]
    user32.keybd_event.argtypes = [wintypes.BYTE, wintypes.BYTE, wintypes.DWORD, c_size_t]
    user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, POINTER(wintypes.DWORD)]
    user32.GetWindowThreadProcessId.restype = wintypes.DWORD
    user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
    user32.RegisterHotKey.restype = wintypes.BOOL
    user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.IsWindow.argtypes = [wintypes.HWND]
    user32.IsWindow.restype = wintypes.BOOL
    user32.IsIconic.argtypes = [wintypes.HWND]
    kernel32.GlobalLock.argtypes = [c_void_p]
    kernel32.GlobalLock.restype = c_void_p
    kernel32.GlobalUnlock.argtypes = [c_void_p]
    kernel32.GlobalSize.argtypes = [c_void_p]
    kernel32.GlobalSize.restype = c_size_t
    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, c_size_t]
    kernel32.GlobalAlloc.restype = c_void_p
    kernel32.GlobalFree.argtypes = [c_void_p]
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = c_void_p
    kernel32.CloseHandle.argtypes = [c_void_p]
    kernel32.QueryFullProcessImageNameW.argtypes = [
        c_void_p, wintypes.DWORD, wintypes.LPWSTR, POINTER(wintypes.DWORD)]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    shell32.DragQueryFileW.argtypes = [c_void_p, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]
    shell32.DragQueryFileW.restype = wintypes.UINT
    user32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD
    user32.SetClipboardData.argtypes = [wintypes.UINT, c_void_p]
    user32.SetClipboardData.restype = c_void_p
    user32.EmptyClipboard.restype = wintypes.BOOL


_sign()


# --------------------------------------------------------------- 剪贴板读取
class ClipContent:
    __slots__ = ("kind", "text", "image_bytes", "paths", "size", "error")

    def __init__(self, kind="", text="", image_bytes=b"", paths=None, size=0, error=""):
        self.kind = kind
        self.text = text
        self.image_bytes = image_bytes
        self.paths = paths or []
        self.size = size
        self.error = error

    def __repr__(self) -> str:
        return f"<ClipContent {self.kind} size={self.size} paths={len(getattr(self,'paths',[]) or [])}>"


def _open_clipboard(retries: int = 12, delay: float = 0.02) -> bool:
    for _ in range(retries):
        if user32.OpenClipboard(None):
            return True
        time.sleep(delay)
    return False


def _fmt_id(name: str) -> int:
    try:
        return int(user32.RegisterClipboardFormatW(name))
    except Exception:
        return 0


EXCLUDE_FMT = 0
PNG_FMT = 0
IGNORE_FMT = 0
try:
    EXCLUDE_FMT = _fmt_id("ExcludeClipboardContentFromMonitorProcessing")
    PNG_FMT = _fmt_id("PNG")
    IGNORE_FMT = _fmt_id("Clipboard Viewer Ignore")
except Exception:
    pass


def _read_global(fmt: int) -> bytes:
    h = user32.GetClipboardData(fmt)
    if not h:
        return b""
    size = int(kernel32.GlobalSize(h))
    if size <= 0:
        return b""
    ptr = kernel32.GlobalLock(h)
    if not ptr:
        return b""
    try:
        return ctypes.string_at(ptr, size)
    finally:
        kernel32.GlobalUnlock(h)


def _read_hdrop() -> list[str]:
    h = user32.GetClipboardData(CF_HDROP)
    if not h:
        return []
    try:
        count = shell32.DragQueryFileW(h, 0xFFFFFFFF, None, 0)
        out = []
        for i in range(min(count, 500)):
            n = shell32.DragQueryFileW(h, i, None, 0)
            buf = ctypes.create_unicode_buffer(n + 1)
            shell32.DragQueryFileW(h, i, buf, n + 1)
            if buf.value:
                out.append(buf.value)
        return out
    except Exception:
        return []


def _dib_to_png(dib: bytes) -> bytes:
    """把 CF_DIB / CF_DIBV5 数据转成 PNG 字节。"""
    if len(dib) < 40:
        return b""
    bi_size = struct.unpack_from("<I", dib, 0)[0]
    w = struct.unpack_from("<i", dib, 4)[0]
    h = struct.unpack_from("<i", dib, 8)[0]
    planes = struct.unpack_from("<H", dib, 12)[0]
    bpp = struct.unpack_from("<H", dib, 14)[0]
    comp = struct.unpack_from("<I", dib, 16)[0]
    if w <= 0 or h == 0 or bpp not in (1, 4, 8, 16, 24, 32):
        return b""
    abs_h = abs(h)
    top_down = h < 0
    # 计算像素数据起始位置（DIB 头部 + 调色板 + 位域掩码）
    palette = 0
    if bpp <= 8:
        palette = 4 * (1 << bpp)
    elif comp == 3:  # BI_BITFIELDS
        palette = 12
    offset = bi_size + palette
    if bi_size == 40 and comp == 3:
        offset = 40 + 12
    if bi_size >= 108:  # V4/V5 头自带掩码
        offset = bi_size
        if bpp <= 8:
            offset += 4 * (1 << bpp)
    stride = ((w * bpp + 31) // 32) * 4
    need = stride * abs_h
    if offset + need > len(dib):
        need = max(0, len(dib) - offset)
        if need < stride:
            return b""
        abs_h = need // stride
    pixels = dib[offset: offset + stride * abs_h]

    from PIL import Image
    import io
    # PIL raw 解码的 orientation：1 = 首行是顶行（top-down），-1 = 首行是底行（bottom-up）。
    # DIB 默认 biHeight>0 为自底向上，因此 bottom-up 要传 -1；传反了整幅图会上下颠倒。
    orient = 1 if top_down else -1
    try:
        if bpp == 32:
            im = Image.frombuffer("RGB", (w, abs_h), pixels, "raw", "BGRX", stride, orient)
            # 尝试利用 alpha（仅当大部分像素 alpha 非零时）
            if comp in (0, 3):
                try:
                    im_a = Image.frombuffer("RGBA", (w, abs_h), pixels, "raw", "BGRA", stride, orient)
                    lo, hi = im_a.getchannel("A").getextrema()
                    # alpha 全 0（多数截图工具不填 alpha）= 该当不透明处理，否则整幅图会变透明
                    if 0 < lo or hi < 255:
                        im = im_a
                except Exception:
                    pass
        elif bpp == 24:
            im = Image.frombuffer("RGB", (w, abs_h), pixels, "raw", "BGR", stride, orient)
        elif bpp == 16:
            im = Image.frombuffer("RGB", (w, abs_h), pixels, "raw", "BGR;16", stride, orient)
        else:
            # 低色深：拼 BMP 交给 PIL
            im = None
            raise ValueError("low bpp")
        out = io.BytesIO()
        im.save(out, "PNG")
        return out.getvalue()
    except Exception:
        # 兜底：组装完整 BMP 文件再用 PIL 打开
        try:
            return _dib_as_bmp_png(dib, offset, palette, bpp)
        except Exception:
            return b""


def _dib_as_bmp_png(dib: bytes, offset: int, palette: int, bpp: int) -> bytes:
    from PIL import Image
    import io
    bi_size = struct.unpack_from("<I", dib, 0)[0]
    palette_bytes = palette if palette else (4 * (1 << bpp) if bpp <= 8 else 0)
    off_bits = 14 + bi_size + palette_bytes
    body = dib
    bfh = b"BM" + struct.pack("<IHHI", 14 + len(body), 0, 0, off_bits)
    bmp = bfh + body
    im = Image.open(io.BytesIO(bmp))
    out = io.BytesIO()
    im.save(out, "PNG")
    return out.getvalue()


def read_clipboard() -> ClipContent:
    """读取当前剪贴板，返回归一化内容。"""
    if not user32:
        return ClipContent(error="非 Windows 平台")
    cf = ClipContent()
    if not _open_clipboard():
        return ClipContent(error="剪贴板被占用")
    try:
        # 1) 密码管理器等设置了排除标记 → 跳过
        if EXCLUDE_FMT and user32.IsClipboardFormatAvailable(EXCLUDE_FMT):
            return ClipContent(error="excluded")
        if IGNORE_FMT and user32.IsClipboardFormatAvailable(IGNORE_FMT):
            return ClipContent(error="ignored")

        # 2) 文件（优先，避免把文件路径同时记成文本）
        if user32.IsClipboardFormatAvailable(CF_HDROP):
            paths = _read_hdrop()
            if paths:
                return ClipContent(kind="files", paths=paths, size=0)

        # 3) 图片
        if PNG_FMT and user32.IsClipboardFormatAvailable(PNG_FMT):
            raw = _read_global(PNG_FMT)
            if raw and raw[:8] == b"\x89PNG\r\n\x1a\n":
                return ClipContent(kind="image", image_bytes=raw, size=len(raw))
        for fmt in (CF_DIBV5, CF_DIB):
            if user32.IsClipboardFormatAvailable(fmt):
                dib = _read_global(fmt)
                if dib:
                    png = _dib_to_png(dib)
                    if png:
                        return ClipContent(kind="image", image_bytes=png, size=len(png))

        # 4) 文本
        if user32.IsClipboardFormatAvailable(CF_UNICODETEXT):
            raw = _read_global(CF_UNICODETEXT)
            if raw:
                try:
                    s = raw.decode("utf-16-le", "ignore").split("\x00")[0]
                except Exception:
                    s = ""
                if s:
                    return ClipContent(kind="text", text=s, size=len(s.encode("utf-8", "ignore")))
        if user32.IsClipboardFormatAvailable(CF_TEXT):
            raw = _read_global(CF_TEXT)
            if raw:
                for enc in ("utf-8", "gbk", "mbcs"):
                    try:
                        s = raw.decode(enc).split("\x00")[0]
                        if s:
                            return ClipContent(kind="text", text=s, size=len(s.encode("utf-8", "ignore")))
                    except Exception:
                        continue
    finally:
        try:
            user32.CloseClipboard()
        except Exception:
            pass
    return ClipContent(error="empty")


def clipboard_seq() -> int:
    if not user32:
        return 0
    try:
        return int(user32.GetClipboardSequenceNumber())
    except Exception:
        return 0


# --------------------------------------------------------------- 进程名
_pname_cache: dict[int, str] = {}


def clipboard_owner_name() -> str:
    """当前剪贴板内容的所有者进程名，用于显示来源。"""
    if not user32:
        return ""
    try:
        hwnd = int(user32.GetClipboardOwner() or 0)
        if not hwnd:
            return ""
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, byref(pid))
        pid = pid.value
        if pid in _pname_cache:
            return _pname_cache[pid]
        h = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not h:
            return ""
        try:
            buf = ctypes.create_unicode_buffer(1024)
            size = wintypes.DWORD(1024)
            if kernel32.QueryFullProcessImageNameW(h, 0, buf, byref(size)):
                name = os.path.splitext(os.path.basename(buf.value))[0]
                _pname_cache[pid] = name
                return name
        finally:
            kernel32.CloseHandle(h)
    except Exception:
        pass
    return ""


# --------------------------------------------------------------- 全局热键
_VK_NAMES = {
    "0": 0x30, "1": 0x31, "2": 0x32, "3": 0x33, "4": 0x34, "5": 0x35, "6": 0x36,
    "7": 0x37, "8": 0x38, "9": 0x39,
    "space": 0x20, "enter": 0x0D, "tab": 0x09, "esc": 0x1B, "backspace": 0x08,
    "insert": 0x2D, "delete": 0x2E, "home": 0x24, "end": 0x23,
    "pgup": 0x21, "pgdn": 0x22, "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
    "`": 0xC0, "-": 0xBD, "=": 0xBB, "[": 0xDB, "]": 0xDD, ";": 0xBA, "'": 0xDE,
    ",": 0xBC, ".": 0xBE, "/": 0xBF, "\\": 0xDC, "+": 0xBB,
}
for _i in range(1, 25):
    _VK_NAMES[f"f{_i}"] = 0x6F + _i


def parse_hotkey(spec: str) -> tuple[int, int]:
    """'win+shift+v' → (modifiers, vk)。无法解析返回 (0,0)。"""
    parts = [p.strip().lower() for p in spec.replace(" ", "").split("+") if p.strip()]
    if len(parts) < 2:
        return 0, 0
    mods = 0
    vk = 0
    for p in parts:
        if p in ("win", "meta", "super"):
            mods |= MOD_WIN
        elif p in ("ctrl", "control"):
            mods |= MOD_CONTROL
        elif p in ("shift",):
            mods |= MOD_SHIFT
        elif p in ("alt",):
            mods |= MOD_ALT
        else:
            if p in _VK_NAMES:
                vk = _VK_NAMES[p]
            elif len(p) == 1:
                ch = p.upper()
                vk = ord(ch)
            else:
                vk = 0
    return mods, vk


HOTKEY_ID = 0xB001


class HotkeyManager:
    def __init__(self) -> None:
        self.hwnd = 0
        self.spec = ""
        self.ok = False

    def register(self, hwnd: int, spec: str) -> bool:
        self.unregister()
        mods, vk = parse_hotkey(spec)
        if not (mods and vk):
            return False
        ok = bool(user32.RegisterHotKey(wintypes.HWND(hwnd), HOTKEY_ID,
                                       mods | MOD_NOREPEAT, vk))
        self.hwnd, self.spec, self.ok = int(hwnd), spec, ok
        return ok

    def unregister(self) -> None:
        if self.ok and self.hwnd:
            try:
                user32.UnregisterHotKey(wintypes.HWND(self.hwnd), HOTKEY_ID)
            except Exception:
                pass
        self.ok = False

    def probe(self, spec: str) -> bool:
        """试探某个组合是否可用（注册后立即注销）。"""
        mods, vk = parse_hotkey(spec)
        if not (mods and vk):
            return False
        h = user32.RegisterHotKey(None, HOTKEY_ID + 1, mods | MOD_NOREPEAT, vk)
        if h:
            user32.UnregisterHotKey(None, HOTKEY_ID + 1)
            return True
        return False


# --------------------------------------------------------------- 窗口/粘贴
def get_foreground() -> int:
    try:
        return int(user32.GetForegroundWindow() or 0)
    except Exception:
        return 0


def force_foreground(hwnd: int) -> bool:
    """把窗口强行拉到前台并获得键盘焦点（带 AttachThreadInput + Alt 键技巧）。"""
    if not hwnd or not user32:
        return False
    try:
        if int(user32.GetForegroundWindow() or 0) == hwnd:
            return True
        fg = int(user32.GetForegroundWindow() or 0)
        tid_fg = user32.GetWindowThreadProcessId(wintypes.HWND(fg), None) if fg else 0
        tid_cur = int(kernel32.GetCurrentThreadId())
        attached = False
        if tid_fg and tid_fg != tid_cur:
            attached = bool(user32.AttachThreadInput(tid_cur, tid_fg, True))
        try:
            user32.ShowWindow(wintypes.HWND(hwnd), 9)   # SW_RESTORE
            user32.BringWindowToTop(wintypes.HWND(hwnd))
            user32.SetForegroundWindow(wintypes.HWND(hwnd))
            user32.SetFocus(wintypes.HWND(hwnd))
        finally:
            if attached:
                user32.AttachThreadInput(tid_cur, tid_fg, False)
        return int(user32.GetForegroundWindow() or 0) == hwnd
    except Exception:
        return False


class _MOUSEINPUT(Structure):
    _fields_ = [("dx", wintypes.LONG), ("dy", wintypes.LONG), ("mouseData", wintypes.DWORD),
                ("dwFlags", wintypes.DWORD), ("time", wintypes.DWORD),
                ("dwExtraInfo", c_size_t)]


class _KEYBDINPUT(Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", c_size_t)]


class _HARDWAREINPUT(Structure):
    _fields_ = [("uMsg", wintypes.DWORD), ("wParamL", wintypes.WORD), ("wParamH", wintypes.WORD)]


class _INPUTUNION(Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT), ("hi", _HARDWAREINPUT)]


class _INPUT(Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", _INPUTUNION)]


KEYEVENTF_KEYUP = 0x0002
INPUT_KEYBOARD = 1

if user32:
    user32.SendInput.argtypes = [wintypes.UINT, ctypes.POINTER(_INPUT), ctypes.c_int]
    user32.SendInput.restype = wintypes.UINT


def send_paste() -> int:
    """向前台窗口发送 Ctrl+V，返回 SendInput 实际投递的事件数。"""
    if not user32:
        return 0
    try:
        n = 4
        arr = (_INPUT * n)()

        def fill(i, vk, up=False):
            arr[i].type = INPUT_KEYBOARD
            arr[i].union.ki.wVk = vk
            arr[i].union.ki.wScan = 0
            arr[i].union.ki.dwFlags = KEYEVENTF_KEYUP if up else 0
            arr[i].union.ki.time = 0
            arr[i].union.ki.dwExtraInfo = 0

        fill(0, VK_CTRL, False)
        fill(1, VK_V, False)
        fill(2, VK_V, True)
        fill(3, VK_CTRL, True)
        return int(user32.SendInput(n, ctypes.byref(arr), sizeof(_INPUT)))
    except Exception:
        # 退化方案
        try:
            user32.keybd_event(VK_CTRL, 0, 0, 0)
            user32.keybd_event(VK_V, 0, 0, 0)
            user32.keybd_event(VK_V, 0, KEYEVENTF_KEYUP, 0)
            user32.keybd_event(VK_CTRL, 0, KEYEVENTF_KEYUP, 0)
            return 4
        except Exception:
            return 0


# --------------------------------------------------------------- 开机自启
# 两种手段并存：
#   run  —— 写 HKCU\...\Run（免管理员，但会被 Windows 启动项排队拖到登录后几分钟）
#   task —— 登录触发的计划任务（登录后 8 秒触发，绕开排队；创建需管理员授权一次）
TASK_NAME = "ClipBoardX Autostart"
_RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
_APP_VALUE = "ClipBoardX"
_AUTOSTART_FLAG = "--autostart"


def boot_seconds() -> float:
    """本次开机至今的秒数，用于在日志里量化自启延迟。"""
    try:
        return kernel32.GetTickCount64() / 1000.0
    except Exception:
        return -1.0


def _launch_parts() -> tuple[str, str]:
    """返回 (可执行文件, 参数串)，两种自启方式共用。"""
    if getattr(sys, "frozen", False):
        return sys.executable, _AUTOSTART_FLAG
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    exe = pyw if os.path.exists(pyw) else sys.executable
    script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.py")
    return exe, f'"{script}" {_AUTOSTART_FLAG}'


def startup_command() -> str:
    exe, args = _launch_parts()
    return f'"{exe}" {args}'


# --- 注册表 Run ---------------------------------------------------------
def _read_run() -> str | None:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_READ) as key:
            return str(winreg.QueryValueEx(key, _APP_VALUE)[0])
    except (FileNotFoundError, OSError):
        return None


def _write_run(value: str | None) -> None:
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
        if value is None:
            try:
                winreg.DeleteValue(key, _APP_VALUE)
            except FileNotFoundError:
                pass
        else:
            winreg.SetValueEx(key, _APP_VALUE, 0, winreg.REG_SZ, value)


# --- 计划任务 -----------------------------------------------------------
def _schtasks(args: list[str], timeout: float = 25.0) -> tuple[int, str]:
    import subprocess
    try:
        proc = subprocess.run(["schtasks.exe", *args], capture_output=True,
                              timeout=timeout, creationflags=0x08000000)
    except Exception as exc:                       # noqa: BLE001
        return 1, str(exc)
    raw = (proc.stdout or b"") + (proc.stderr or b"")
    for enc in ("utf-8", "gbk"):
        try:
            return proc.returncode, raw.decode(enc).strip()
        except UnicodeDecodeError:
            continue
    return proc.returncode, raw.decode("utf-8", "replace").strip()


def _xml_escape(text: str) -> str:
    return (text.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


def _task_xml(command: str, arguments: str) -> str:
    user = f"{os.environ.get('COMPUTERNAME', '')}\\{os.environ.get('USERNAME', '')}"
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>ClipBoardX 登录时自动启动（登录后 8 秒触发，不受启动项排队影响）</Description>
  </RegistrationInfo>
  <Triggers>
    <LogonTrigger>
      <Enabled>true</Enabled>
      <Delay>PT8S</Delay>
      <UserId>{_xml_escape(user)}</UserId>
    </LogonTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <UserId>{_xml_escape(user)}</UserId>
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>false</RunOnlyIfNetworkAvailable>
    <IdleSettings>
      <StopOnIdleEnd>false</StopOnIdleEnd>
      <RestartOnIdle>false</RestartOnIdle>
    </IdleSettings>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>false</Hidden>
    <RunOnlyIfIdle>false</RunOnlyIfIdle>
    <WakeToRun>false</WakeToRun>
    <ExecutionTimeLimit>PT0S</ExecutionTimeLimit>
    <Priority>7</Priority>
    <RestartOnFailure>
      <Interval>PT1M</Interval>
      <Count>3</Count>
    </RestartOnFailure>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{_xml_escape(command)}</Command>
      <Arguments>{_xml_escape(arguments)}</Arguments>
    </Exec>
  </Actions>
</Task>
"""


def _create_task_xml(xml: str) -> tuple[bool, str]:
    import tempfile
    fd, path = tempfile.mkstemp(prefix="cbx_task_", suffix=".xml")
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(xml.encode("utf-16"))   # 自带 BOM，schtasks 要求 Unicode
        rc, out = _schtasks(["/Create", "/TN", TASK_NAME, "/XML", path, "/F"])
    finally:
        try:
            os.remove(path)
        except OSError:
            pass
    return rc == 0, (out or f"返回码 {rc}")


def _support_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    path = os.path.join(base, "ClipBoardX")
    try:
        os.makedirs(path, exist_ok=True)
    except OSError:
        pass
    return path


def _write_vbs(exe: str, args: str) -> str:
    """写一个隐藏窗口启动器。有些安全软件会拒绝"直接以未签名 exe 作为任务动作"。"""
    path = os.path.join(_support_dir(), "launch.vbs")
    body = ('Set sh = CreateObject("WScript.Shell")\r\n'
            f'sh.Run """{exe}"" {args}", 0, False\r\n')
    with open(path, "w", encoding="utf-16") as fh:      # WSH 认带 BOM 的 UTF-16
        fh.write(body)
    return path


def task_installed() -> bool:
    rc, _ = _schtasks(["/Query", "/TN", TASK_NAME])
    return rc == 0


def install_logon_task() -> tuple[bool, str]:
    """创建登录计划任务，按"最干净 → 最兜底"顺序试三种动作。"""
    exe, args = _launch_parts()
    root = os.environ.get("SystemRoot", r"C:\Windows")
    sys32 = os.path.join(root, "System32")
    variants: list[tuple[str, str, str]] = [("直接调用", exe, args)]
    try:
        variants.append(("隐藏启动器", os.path.join(sys32, "wscript.exe"),
                         f'//nologo "{_write_vbs(exe, args)}"'))
    except OSError:
        pass
    variants.append(("cmd 中转", os.path.join(sys32, "cmd.exe"),
                     f'/c start "" "{exe}" {args}'))
    errors = []
    for label, command, arguments in variants:
        ok, out = _create_task_xml(_task_xml(command, arguments))
        if ok:
            return True, f"已创建登录计划任务（{label}），下次登录约 8 秒内启动"
        errors.append(f"{label}：{out}")
    return False, "创建失败 —— " + "；".join(errors)


def remove_logon_task() -> tuple[bool, str]:
    rc, out = _schtasks(["/Delete", "/TN", TASK_NAME, "/F"])
    try:
        os.remove(os.path.join(_support_dir(), "launch.vbs"))
    except OSError:
        pass
    if rc == 0:
        return True, "已删除登录计划任务"
    return False, (out or f"返回码 {rc}")


# --- 对外接口 -----------------------------------------------------------
def autostart_mode() -> str:
    """当前生效的自启方式：task / run / none。"""
    if task_installed():
        return "task"
    return "run" if _read_run() else "none"


def is_auto_start() -> bool:
    return autostart_mode() != "none"


def _refresh_vbs() -> None:
    """隐藏启动器里的 exe 路径跟随程序当前位置（换目录后仍能起来）。"""
    path = os.path.join(_support_dir(), "launch.vbs")
    if not os.path.exists(path):
        return
    exe, args = _launch_parts()
    try:
        _write_vbs(exe, args)
    except OSError:
        pass


def set_auto_start(enable: bool) -> tuple[bool, str]:
    """开启/关闭开机自启。

    开启后：计划任务（若有）+ 注册表 Run 双保险。两者都带 --autostart，
    后到的那个只发 ping 静默退出，所以重复触发不会弹窗。
    """
    try:
        if enable:
            want = startup_command()
            if _read_run() != want:
                _write_run(want)
            _refresh_vbs()
            if task_installed():
                return True, "开机自启：登录计划任务 + 注册表兜底"
            return True, "开机自启：注册表 Run"
        _write_run(None)
        if task_installed():
            ok, msg = remove_logon_task()
            if not ok:
                return False, f"注册表项已删除，但计划任务删除失败（{msg}）"
        return True, "已关闭开机自启"
    except Exception as exc:                       # noqa: BLE001
        return False, str(exc)


def run_elevated(flag: str) -> bool:
    """以管理员身份重新运行本程序并带上 flag（会弹 UAC）。"""
    try:
        if getattr(sys, "frozen", False):
            exe, args = sys.executable, flag
        else:
            pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
            exe = pyw if os.path.exists(pyw) else sys.executable
            script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "app.py")
            args = f'"{script}" {flag}'
        rc = shell32.ShellExecuteW(None, "runas", exe, args, None, 1)
        return int(rc) > 32
    except Exception:
        return False
