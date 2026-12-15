"""Global Windows WH_MOUSE_LL hook for long right-click + Ctrl+Alt+Space backup hotkey."""

from __future__ import annotations

import ctypes
import math
import queue
import threading
from ctypes import wintypes
from typing import Callable

WH_MOUSE_LL = 14
WM_MOUSEMOVE = 0x0200
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_NOREPEAT = 0x4000
VK_SPACE = 0x20

INPUT_MOUSE = 0
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_RIGHTDOWN = 0x0008
MOUSEEVENTF_RIGHTUP = 0x0010
MOUSEEVENTF_ABSOLUTE = 0x8000

SYNTHETIC_TAG = 0x41495243  # 'AIRC'

LRESULT = ctypes.c_ssize_t
WPARAM = ctypes.c_size_t
LPARAM = ctypes.c_ssize_t
ULONG_PTR = ctypes.c_size_t


class _MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", wintypes.POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class _MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ULONG_PTR),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", _MOUSEINPUT)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("union", _INPUT_UNION)]


HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, WPARAM, LPARAM)


def _setup_win32_sigs() -> tuple[ctypes.WinDLL, ctypes.WinDLL]:
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wintypes.HMODULE
    kernel32.GetCurrentThreadId.argtypes = []
    kernel32.GetCurrentThreadId.restype = wintypes.DWORD

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
    user32.SetWindowsHookExW.restype = wintypes.HHOOK
    user32.UnhookWindowsHookEx.argtypes = [wintypes.HHOOK]
    user32.UnhookWindowsHookEx.restype = wintypes.BOOL
    user32.CallNextHookEx.argtypes = [wintypes.HHOOK, ctypes.c_int, WPARAM, LPARAM]
    user32.CallNextHookEx.restype = LRESULT
    user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
    user32.GetMessageW.restype = wintypes.BOOL
    user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, WPARAM, LPARAM]
    user32.PostThreadMessageW.restype = wintypes.BOOL
    return user32, kernel32


def _replay_right_mouse(x: int, y: int, down: bool, up: bool) -> None:
    """Replay a tagged right-click or right-down event so normal Windows menus/drags work."""
    user32 = ctypes.windll.user32
    sw = max(1, user32.GetSystemMetrics(0))
    sh = max(1, user32.GetSystemMetrics(1))
    abs_x = int(x * 65535 / max(1, sw - 1))
    abs_y = int(y * 65535 / max(1, sh - 1))

    events: list[_INPUT] = []
    if down:
        events.append(
            _INPUT(
                type=INPUT_MOUSE,
                union=_INPUT_UNION(
                    mi=_MOUSEINPUT(
                        dx=abs_x,
                        dy=abs_y,
                        dwFlags=MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_RIGHTDOWN,
                        dwExtraInfo=SYNTHETIC_TAG,
                    )
                ),
            )
        )
    if up:
        events.append(
            _INPUT(
                type=INPUT_MOUSE,
                union=_INPUT_UNION(
                    mi=_MOUSEINPUT(
                        dx=abs_x,
                        dy=abs_y,
                        dwFlags=MOUSEEVENTF_MOVE | MOUSEEVENTF_ABSOLUTE | MOUSEEVENTF_RIGHTUP,
                        dwExtraInfo=SYNTHETIC_TAG,
                    )
                ),
            )
        )
    if events:
        arr = (_INPUT * len(events))(*events)
        user32.SendInput(len(events), arr, ctypes.sizeof(_INPUT))


class LongRightClickHook:
    """Detects a long right-click (hold without dragging) globally via WH_MOUSE_LL."""

    def __init__(
        self,
        on_trigger: Callable[[int, int], None],
        hold_ms: int = 420,
        move_tolerance_px: int = 12,
    ) -> None:
        self.on_trigger = on_trigger
        self.hold_ms = max(200, hold_ms)
        self.move_tolerance_px = max(4, move_tolerance_px)
        self.paused = False

        self._user32, self._kernel32 = _setup_win32_sigs()
        self._hook_id: wintypes.HHOOK | None = None
        self._hook_proc: HOOKPROC | None = None
        self._thread: threading.Thread | None = None
        self._replay_thread: threading.Thread | None = None
        self._replay_queue: queue.Queue[tuple[int, int, bool, bool] | None] = queue.Queue()
        self._thread_id: int = 0
        self._ready = threading.Event()

        self._state_lock = threading.Lock()
        self._seq = 0
        self._pending: tuple[int, int] | None = None
        self._triggered = False
        self._timer: threading.Timer | None = None

    def start(self) -> bool:
        """Start the background mouse hook + hotkey message loop."""
        if self._thread is not None and self._thread.is_alive():
            return True
        self._ready.clear()
        self._replay_thread = threading.Thread(target=self._replay_worker, daemon=True)
        self._replay_thread.start()
        self._thread = threading.Thread(target=self._hook_loop, daemon=True)
        self._thread.start()
        self._ready.wait(timeout=2.0)
        return self._hook_id is not None

    def stop(self) -> None:
        """Unhook WH_MOUSE_LL and stop background threads cleanly."""
        with self._state_lock:
            if self._timer is not None:
                self._timer.cancel()
                self._timer = None
            self._pending = None
            self._triggered = False

        if self._thread_id:
            self._user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        self._replay_queue.put(None)
        if self._thread is not None:
            self._thread.join(timeout=1.5)
            self._thread = None
        if self._replay_thread is not None:
            self._replay_thread.join(timeout=1.0)
            self._replay_thread = None

    def _replay_worker(self) -> None:
        while True:
            item = self._replay_queue.get()
            if item is None:
                break
            x, y, down, up = item
            _replay_right_mouse(x, y, down=down, up=up)

    def _on_hold_elapsed(self, seq: int) -> None:
        coords: tuple[int, int] | None = None
        with self._state_lock:
            if seq == self._seq and self._pending is not None:
                self._triggered = True
                coords = self._pending
                self._pending = None
                self._timer = None
        if coords is not None:
            self.on_trigger(coords[0], coords[1])

    def _cancel_pending_locked(self) -> tuple[int, int] | None:
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        pos = self._pending
        self._pending = None
        self._seq += 1
        return pos

    def _low_level_handler(self, n_code: int, w_param: int, l_param: int) -> int:
        if n_code >= 0 and not self.paused:
            info = ctypes.cast(l_param, ctypes.POINTER(_MSLLHOOKSTRUCT)).contents
            if info.dwExtraInfo != SYNTHETIC_TAG:
                x, y = int(info.pt.x), int(info.pt.y)
                if w_param == WM_RBUTTONDOWN:
                    with self._state_lock:
                        self._cancel_pending_locked()
                        self._triggered = False
                        self._pending = (x, y)
                        seq = self._seq
                        self._timer = threading.Timer(self.hold_ms / 1000.0, self._on_hold_elapsed, args=(seq,))
                        self._timer.daemon = True
                        self._timer.start()
                    return 1

                if w_param == WM_MOUSEMOVE:
                    replay_pos: tuple[int, int] | None = None
                    with self._state_lock:
                        if self._pending is not None:
                            px, py = self._pending
                            if math.hypot(x - px, y - py) > self.move_tolerance_px:
                                replay_pos = self._cancel_pending_locked()
                    if replay_pos is not None:
                        self._replay_queue.put((replay_pos[0], replay_pos[1], True, False))

                elif w_param == WM_RBUTTONUP:
                    swallow = False
                    replay_pos = None
                    with self._state_lock:
                        if self._triggered:
                            self._triggered = False
                            self._pending = None
                            swallow = True
                        elif self._pending is not None:
                            replay_pos = self._cancel_pending_locked()
                    if swallow:
                        return 1
                    if replay_pos is not None:
                        self._replay_queue.put((replay_pos[0], replay_pos[1], True, True))
                        return 1

        return self._user32.CallNextHookEx(self._hook_id, n_code, w_param, l_param)

    def _hook_loop(self) -> None:
        self._thread_id = int(self._kernel32.GetCurrentThreadId())
        h_mod = self._kernel32.GetModuleHandleW(None)
        self._hook_proc = HOOKPROC(self._low_level_handler)
        self._hook_id = self._user32.SetWindowsHookExW(WH_MOUSE_LL, self._hook_proc, h_mod, 0)
        if not self._hook_id:
            self._hook_id = self._user32.SetWindowsHookExW(WH_MOUSE_LL, self._hook_proc, None, 0)
        # Backup keyboard trigger: Ctrl + Alt + Space
        self._user32.RegisterHotKey(None, 1, MOD_CONTROL | MOD_ALT | MOD_NOREPEAT, VK_SPACE)
        self._ready.set()

        msg = wintypes.MSG()
        while self._user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY and not self.paused:
                pt = wintypes.POINT()
                self._user32.GetCursorPos(ctypes.byref(pt))
                self.on_trigger(int(pt.x), int(pt.y))
            self._user32.TranslateMessage(ctypes.byref(msg))
            self._user32.DispatchMessageW(ctypes.byref(msg))

        self._user32.UnregisterHotKey(None, 1)
        if self._hook_id:
            self._user32.UnhookWindowsHookEx(self._hook_id)
            self._hook_id = None
