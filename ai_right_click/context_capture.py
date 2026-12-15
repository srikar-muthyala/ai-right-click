"""Context capture under cursor: window metadata, safe selection read, screenshot, and menu options."""

from __future__ import annotations

import base64
import ctypes
import io
import re
import time
from ctypes import wintypes
from dataclasses import dataclass

import psutil
import win32clipboard
import win32con
import win32gui
import win32process
from PIL import Image, ImageGrab

GA_ROOT = 2
INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
VK_CONTROL = 0x11
VK_INSERT = 0x2D

TERMINAL_PROCESSES = {
    "windowsterminal.exe",
    "wt.exe",
    "cmd.exe",
    "powershell.exe",
    "pwsh.exe",
    "conhost.exe",
    "mintty.exe",
}

BROWSER_PROCESSES = {
    "msedge.exe",
    "chrome.exe",
    "firefox.exe",
    "brave.exe",
    "opera.exe",
    "arc.exe",
}

EDITOR_PROCESSES = {
    "code.exe",
    "antigravity.exe",
    "cursor.exe",
    "notepad.exe",
    "notepad++.exe",
    "devenv.exe",
    "pycharm64.exe",
}

ERROR_PATTERNS = (
    re.compile(r"\b(error|exception|traceback|fatal|panic|failed|failure|segfault|unhandled)\b", re.I),
    re.compile(r"\b(SyntaxError|TypeError|ValueError|KeyError|AttributeError|ImportError|NameError|RuntimeError|OSError)\b"),
    re.compile(r"\b(ERR_[A-Z0-9_]+|ENOENT|EACCES|ECONNREFUSED|ETIMEDOUT|EADDRINUSE|STATUS_[A-Z0-9_]+)\b"),
    re.compile(r"\b0x[0-9a-fA-F]{4,}\b"),
    re.compile(r"\b(HTTP|status)\s*(4\d{2}|5\d{2})\b", re.I),
    re.compile(r"\bexit(?:ed with)? code\s*[1-9]\d*\b", re.I),
)

CODE_PATTERNS = (
    re.compile(r"\b(def |class |function |const |let |var |import |from |SELECT |INSERT |UPDATE |curl |git |python |npm )\b"),
    re.compile(r"[{};()=>]{2,}|</?[a-zA-Z]+>"),
)


def enable_dpi_awareness() -> None:
    """Enable Per-Monitor V2 DPI awareness so Win32 coordinates match physical pixels."""
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


class _KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT), ("ki", _KEYBDINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", _INPUT_UNION)]


def _send_key_combo(vk1: int, vk2: int) -> None:
    events = [
        _INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=vk1))),
        _INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=vk2))),
        _INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=vk2, dwFlags=KEYEVENTF_KEYUP))),
        _INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=vk1, dwFlags=KEYEVENTF_KEYUP))),
    ]
    arr = (_INPUT * len(events))(*events)
    ctypes.windll.user32.SendInput(len(events), arr, ctypes.sizeof(_INPUT))


def _read_clipboard_text() -> tuple[bool, str]:
    """Return (had_unicode_text, text) safely."""
    try:
        win32clipboard.OpenClipboard()
        try:
            if win32clipboard.IsClipboardFormatAvailable(win32con.CF_UNICODETEXT):
                data = win32clipboard.GetClipboardData(win32con.CF_UNICODETEXT)
                return True, str(data)
            return False, ""
        finally:
            win32clipboard.CloseClipboard()
    except Exception:
        return False, ""


def _write_clipboard_text(text: str) -> None:
    try:
        win32clipboard.OpenClipboard()
        try:
            win32clipboard.EmptyClipboard()
            win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, text)
        finally:
            win32clipboard.CloseClipboard()
    except Exception:
        pass


def copy_selection_safely(process_name: str) -> str:
    """Copy currently selected text without sending SIGINT to terminals, restoring prior text."""
    user32 = ctypes.windll.user32
    had_prev, prev_text = _read_clipboard_text()
    seq_before = user32.GetClipboardSequenceNumber()

    # Ctrl+Insert copies selection in editors, browsers, AND terminals without SIGINT.
    _send_key_combo(VK_CONTROL, VK_INSERT)
    time.sleep(0.09)
    seq_after = user32.GetClipboardSequenceNumber()

    # Fallback to Ctrl+C only on non-terminal GUI apps if Ctrl+Insert didn't change clipboard.
    if seq_after == seq_before and process_name.lower() not in TERMINAL_PROCESSES:
        _send_key_combo(VK_CONTROL, ord("C"))
        time.sleep(0.09)
        seq_after = user32.GetClipboardSequenceNumber()

    if seq_after == seq_before:
        return ""

    _, selected = _read_clipboard_text()
    if had_prev:
        _write_clipboard_text(prev_text)
    return selected.strip()


@dataclass
class MenuAction:
    """One contextual option displayed in the AI Right-Click popup menu."""

    id: str
    label: str
    subtitle: str
    highlight: bool = False


@dataclass
class DesktopContext:
    """Snapshot of the app, selection, and screen at the moment of AI Right-Click."""

    cursor_x: int
    cursor_y: int
    hwnd: int
    window_title: str
    process_name: str
    app_category: str  # terminal | browser | editor | desktop
    selected_text: str
    context_kind: str  # error | code | text | window
    window_rect: tuple[int, int, int, int]
    jpeg_bytes: bytes
    image_width: int
    image_height: int

    @property
    def base64_jpeg(self) -> str:
        return base64.b64encode(self.jpeg_bytes).decode("ascii")


def classify_app_category(process_name: str) -> str:
    """Categorize the target window's application type."""
    lower = process_name.lower()
    if lower in TERMINAL_PROCESSES:
        return "terminal"
    if lower in BROWSER_PROCESSES:
        return "browser"
    if lower in EDITOR_PROCESSES:
        return "editor"
    return "desktop"


def classify_selection_kind(selected_text: str) -> str:
    """Determine whether selected text looks like an error, code/CLI, plain text, or empty."""
    text = selected_text.strip()
    if not text:
        return "window"
    if any(pat.search(text) for pat in ERROR_PATTERNS):
        return "error"
    if any(pat.search(text) for pat in CODE_PATTERNS):
        return "code"
    return "text"


def build_menu_actions(ctx: DesktopContext) -> list[MenuAction]:
    """Build context-sensitive menu choices tailored to selection and app type."""
    if ctx.context_kind == "error":
        return [
            MenuAction(
                id="find_solution",
                label="Find Solution for Error",
                subtitle="Diagnose error code & suggest an applicable fix",
                highlight=True,
            ),
            MenuAction(
                id="explain_selection",
                label="Explain This Error",
                subtitle="Break down what triggered it in plain English",
            ),
            MenuAction(
                id="explain_window",
                label="Explain Full Window",
                subtitle=f"Inspect {ctx.process_name} screen for context",
            ),
            MenuAction(
                id="custom_ask",
                label="Ask Custom Question...",
                subtitle="Ask anything about this error or window",
            ),
        ]

    if ctx.context_kind == "code":
        return [
            MenuAction(
                id="explain_selection",
                label="Explain Code / Command",
                subtitle="Walk through what the selected snippet does",
                highlight=True,
            ),
            MenuAction(
                id="find_solution",
                label="Find Bugs or Fix",
                subtitle="Check for errors, edge cases, or a safer rewrite",
            ),
            MenuAction(
                id="explain_window",
                label="Explain Full Window",
                subtitle=f"Inspect {ctx.process_name} screen",
            ),
            MenuAction(
                id="custom_ask",
                label="Ask Custom Question...",
                subtitle="Ask anything about this selection",
            ),
        ]

    if ctx.context_kind == "text":
        return [
            MenuAction(
                id="explain_selection",
                label="Explain Selection",
                subtitle="Clarify meaning & key context",
                highlight=True,
            ),
            MenuAction(
                id="summarize",
                label="Summarize / Key Points",
                subtitle="Short bullet summary of selected text",
            ),
            MenuAction(
                id="find_solution",
                label="Check for Issues / Fixes",
                subtitle="Spot problems or actionable next steps",
            ),
            MenuAction(
                id="custom_ask",
                label="Ask Custom Question...",
                subtitle="Ask anything about this selection",
            ),
        ]

    return [
        MenuAction(
            id="explain_window",
            label="Explain This Window",
            subtitle=f"Describe what {ctx.process_name} is showing",
            highlight=True,
        ),
        MenuAction(
            id="find_solution",
            label="Find Errors / What's Wrong?",
            subtitle="Scan the window for errors, warnings, or fixes",
        ),
        MenuAction(
            id="next_steps",
            label="Suggest Next Steps",
            subtitle="Recommended actions for what is on screen",
        ),
        MenuAction(
            id="custom_ask",
            label="Ask About This Screen...",
            subtitle="Ask any question about this window",
        ),
    ]


def _window_under_point(x: int, y: int) -> tuple[int, str, str, tuple[int, int, int, int]]:
    """Return (root_hwnd, title, process_name, rect) for the window at (x, y)."""
    user32 = ctypes.windll.user32
    hwnd = user32.WindowFromPoint(wintypes.POINT(x, y))
    if hwnd:
        root = user32.GetAncestor(hwnd, GA_ROOT)
        if root:
            hwnd = root
    if not hwnd:
        hwnd = win32gui.GetForegroundWindow()

    title = ""
    rect = (0, 0, user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))
    proc_name = "unknown"
    if hwnd:
        try:
            title = win32gui.GetWindowText(hwnd).strip()
            rect = win32gui.GetWindowRect(hwnd)
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if pid:
                proc_name = psutil.Process(pid).name()
        except Exception:
            pass
    return int(hwnd or 0), title, proc_name, rect


def capture_context_at(
    cursor_x: int,
    cursor_y: int,
    max_image_width: int = 1280,
    jpeg_quality: int = 75,
    grab_selection: bool = True,
) -> DesktopContext:
    """Capture target window metadata, selected text, and a cropped screenshot."""
    enable_dpi_awareness()
    hwnd, title, proc_name, rect = _window_under_point(cursor_x, cursor_y)

    if hwnd:
        try:
            win32gui.SetForegroundWindow(hwnd)
            time.sleep(0.03)
        except Exception:
            pass

    selected_text = copy_selection_safely(proc_name) if grab_selection else ""
    if len(selected_text) > 4000:
        selected_text = selected_text[:4000] + "\n...[truncated]"

    screen_w = ctypes.windll.user32.GetSystemMetrics(0)
    screen_h = ctypes.windll.user32.GetSystemMetrics(1)
    left = max(0, rect[0])
    top = max(0, rect[1])
    right = min(screen_w, rect[2])
    bottom = min(screen_h, rect[3])

    if right - left < 120 or bottom - top < 120:
        bbox = None
    else:
        bbox = (left, top, right, bottom)

    shot: Image.Image = ImageGrab.grab(bbox=bbox)
    if max_image_width > 0 and shot.width > max_image_width:
        ratio = max_image_width / float(shot.width)
        shot = shot.resize((max_image_width, max(1, round(shot.height * ratio))), Image.Resampling.LANCZOS)
    if shot.mode != "RGB":
        shot = shot.convert("RGB")

    buf = io.BytesIO()
    shot.save(buf, format="JPEG", quality=jpeg_quality, optimize=True)

    return DesktopContext(
        cursor_x=cursor_x,
        cursor_y=cursor_y,
        hwnd=hwnd,
        window_title=title,
        process_name=proc_name,
        app_category=classify_app_category(proc_name),
        selected_text=selected_text,
        context_kind=classify_selection_kind(selected_text),
        window_rect=rect,
        jpeg_bytes=buf.getvalue(),
        image_width=shot.width,
        image_height=shot.height,
    )
