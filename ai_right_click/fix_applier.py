"""Safe, explicit user-confirmed fix application and clipboard helpers."""

from __future__ import annotations

import ctypes
import subprocess
import time
import webbrowser
from ctypes import wintypes
from urllib.parse import urlparse

import win32clipboard
import win32con
import win32gui

from .analyzer import AnalysisResult

INPUT_KEYBOARD = 1
KEYEVENTF_KEYUP = 0x0002
VK_CONTROL = 0x11
VK_RETURN = 0x0D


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


def copy_to_clipboard(text: str) -> None:
    """Copy plain text onto the Windows clipboard."""
    win32clipboard.OpenClipboard()
    try:
        win32clipboard.EmptyClipboard()
        win32clipboard.SetClipboardData(win32con.CF_UNICODETEXT, text)
    finally:
        win32clipboard.CloseClipboard()


def _send_ctrl_v() -> None:
    events = [
        _INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=VK_CONTROL))),
        _INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=ord("V")))),
        _INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=ord("V"), dwFlags=KEYEVENTF_KEYUP))),
        _INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=VK_CONTROL, dwFlags=KEYEVENTF_KEYUP))),
    ]
    arr = (_INPUT * len(events))(*events)
    ctypes.windll.user32.SendInput(len(events), arr, ctypes.sizeof(_INPUT))


def _send_enter() -> None:
    events = [
        _INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=VK_RETURN))),
        _INPUT(type=INPUT_KEYBOARD, union=_INPUT_UNION(ki=_KEYBDINPUT(wVk=VK_RETURN, dwFlags=KEYEVENTF_KEYUP))),
    ]
    arr = (_INPUT * len(events))(*events)
    ctypes.windll.user32.SendInput(len(events), arr, ctypes.sizeof(_INPUT))


def describe_apply_preview(result: AnalysisResult) -> str:
    """Return a clear preview string before asking the user to confirm applying a fix."""
    if result.apply_mode in ("replace_selection", "paste_text"):
        return f"Focus target window, paste, and press Enter:\n\n{result.apply_payload}"
    if result.apply_mode == "run_command":
        return f"Open a new PowerShell window and run:\n\n{result.apply_payload}"
    if result.apply_mode == "open_url":
        return f"Open URL in your default browser:\n\n{result.apply_payload}"
    return "No automatic fix action available."


def apply_fix(result: AnalysisResult, target_hwnd: int, press_enter: bool = True) -> str:
    """Apply an approved fix safely and return a status message."""
    mode = result.apply_mode
    payload = result.apply_payload.strip()
    if mode == "none" or not payload:
        return "Nothing to apply."

    if mode in ("replace_selection", "paste_text"):
        clean_payload = payload.rstrip("\r\n")
        copy_to_clipboard(clean_payload)
        if target_hwnd:
            try:
                ctypes.windll.user32.AllowSetForegroundWindow(-1)
                win32gui.SetForegroundWindow(target_hwnd)
                time.sleep(0.14)
            except Exception:
                pass
        _send_ctrl_v()
        if press_enter:
            time.sleep(0.07)
            _send_enter()
            return "Pasted fix into target window and pressed Enter."
        return "Pasted fix into target window."

    if mode == "run_command":
        subprocess.Popen(
            ["powershell", "-NoExit", "-Command", payload],
            creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0),
        )
        return "Launched PowerShell window with command."

    if mode == "open_url":
        parsed = urlparse(payload)
        if parsed.scheme not in ("http", "https"):
            raise ValueError(f"Blocked non-HTTP(S) URL scheme: {parsed.scheme}")
        webbrowser.open(payload)
        return f"Opened {payload}"

    return f"Unsupported apply mode: {mode}"
